"""
Control Interno de Sub-Almacenes en Almacén Guaparo (ALM-01):
- 6to Sub-Almacén COMPONENTES_DANADOS (1.1.05.02) separado de COMPONENTES sanos (1.1.05.01).
- Requisiciones de Componentes Casadas por Serial con Doble Control (Técnico solicita -> Encargado Almacén aprueba).
- Devolución de componentes sanos (con confirmación física del Encargado de Almacén).
- Reporte de componentes dañados (en mesa por serial o en estante) + Baja definitiva a Merma (7.3.02).
- Reporte Diario Automático del Técnico / ALM-01 (JSON, WhatsApp, Excel y PDF).
"""
from __future__ import annotations

from datetime import date, datetime, time, timezone
from decimal import Decimal, ROUND_HALF_UP
import io
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.core.brand import dibujar_encabezado_y_marca_agua_alfa
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, Usuario
from app.modelos_logistica import (
    ComponenteDanado,
    Equipo,
    EstadoComponenteDanado,
    EstadoEquipo,
    EstadoRequisicionComponente,
    EstadoRequisicionItem,
    HistorialCostoEquipo,
    MovimientoInventario,
    OrigenComponenteDanado,
    RequisicionComponente,
    RequisicionComponenteItem,
    StockComponentePonderado,
    SubAlmacenGuaparo,
    TabuladorComponente,
    Traslado,
)
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import obtener_usuario_actual, requerir_roles
from app.servicios.contabilidad import crear_asiento_contable
from app.servicios.subalmacenes_servicio import (
    descontar_componente_ponderado,
    ingresar_componente_ponderado,
    obtener_almacen_guaparo,
    resolver_sub_almacen_equipo,
)

enrutador = APIRouter(prefix="/api/almacen", tags=["Control Interno Almacén Guaparo (ALM-01)"])

ROLES_APROBADORES_ALMACEN: tuple[str, ...] = (
    RolUsuario.ENCARGADO_ALMACEN.value,
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.DIRECTOR.value,
)

ROLES_BAJA_MERMA: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.DIRECTOR.value,
)

ROLES_SOLICITANTES_ALMACEN: tuple[str, ...] = (
    RolUsuario.TECNICO.value,
    RolUsuario.LOGISTICA.value,
    RolUsuario.ENCARGADO_ALMACEN.value,
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.DIRECTOR.value,
)


def _q2(val: Decimal | float | int | str | None) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _generar_codigo_req(bd: Session, fecha_op: date) -> str:
    pref = f"REQ-{fecha_op.strftime('%Y%m%d')}-"
    existentes = (
        bd.query(func.count(RequisicionComponente.id))
        .filter(RequisicionComponente.codigo.like(f"{pref}%"))
        .scalar()
        or 0
    )
    seq = int(existentes) + 1
    while True:
        cand = f"{pref}{seq:03d}"
        if not bd.query(RequisicionComponente.id).filter(RequisicionComponente.codigo == cand).first():
            return cand
        seq += 1


def _generar_codigo_danado(bd: Session, fecha_op: date) -> str:
    pref = f"DAN-{fecha_op.strftime('%Y%m%d')}-"
    existentes = (
        bd.query(func.count(ComponenteDanado.id))
        .filter(ComponenteDanado.codigo.like(f"{pref}%"))
        .scalar()
        or 0
    )
    seq = int(existentes) + 1
    while True:
        cand = f"{pref}{seq:03d}"
        if not bd.query(ComponenteDanado.id).filter(ComponenteDanado.codigo == cand).first():
            return cand
        seq += 1


def _serializar_requisicion(req: RequisicionComponente) -> dict[str, Any]:
    total_usd = sum(
        (_q2(Decimal(str(it.costo_unitario_usd or 0)) * Decimal(int(it.cantidad or 1))) for it in req.items),
        Decimal("0.00"),
    )
    return {
        "id": req.id,
        "codigo": req.codigo,
        "tecnico_id": req.tecnico_id,
        "tecnico_nombre": req.tecnico.nombre if req.tecnico else f"Usuario #{req.tecnico_id}",
        "responsable_almacen_id": req.responsable_almacen_id,
        "responsable_almacen_nombre": req.responsable_almacen.nombre if req.responsable_almacen else None,
        "estado": req.estado,
        "observaciones": req.observaciones or "",
        "motivo_rechazo": req.motivo_rechazo or "",
        "created_at": req.created_at.isoformat() if req.created_at else None,
        "despachada_en": req.despachada_en.isoformat() if req.despachada_en else None,
        "total_items": len(req.items),
        "total_costo_usd": float(total_usd),
        "items": [
            {
                "id": it.id,
                "equipo_id": it.equipo_id,
                "serial": it.serial,
                "equipo_modelo": it.equipo.modelo if it.equipo else "",
                "sku_componente": it.sku_componente,
                "cantidad": int(it.cantidad),
                "costo_unitario_usd": float(_q2(it.costo_unitario_usd)),
                "subtotal_usd": float(_q2(Decimal(str(it.costo_unitario_usd or 0)) * Decimal(int(it.cantidad or 1)))),
                "estado_item": it.estado_item,
                "motivo_resolucion": it.motivo_resolucion or "",
                "devolucion_confirmada_en": (
                    it.devolucion_confirmada_en.isoformat() if it.devolucion_confirmada_en else None
                ),
            }
            for it in req.items
        ],
    }


def _serializar_danado_alm(item: ComponenteDanado) -> dict[str, Any]:
    return {
        "id": item.id,
        "codigo": item.codigo,
        "sku": item.sku,
        "descripcion": item.descripcion,
        "sucursal_id": item.sucursal_id,
        "sucursal_nombre": item.sucursal.nombre if item.sucursal else f"Sucursal #{item.sucursal_id}",
        "cantidad": int(item.cantidad),
        "origen": item.origen,
        "estado": item.estado,
        "motivo_falla": item.motivo_falla or "",
        "observacion_resolucion": item.observacion_resolucion or "",
        "equipo_id": item.equipo_id,
        "serial_equipo": item.serial_equipo or "",
        "documento_ref": item.documento_ref or "",
        "descontado_stock": bool(item.descontado_stock),
        "costo_unitario_usd": float(_q2(item.costo_unitario_usd)),
        "costo_total_usd": float(_q2(item.costo_total_usd)),
        "registrado_por": item.registrado_por.nombre if item.registrado_por else None,
        "actualizado_por": item.actualizado_por.nombre if item.actualizado_por else None,
        "fecha_registro": item.fecha_registro.isoformat() if item.fecha_registro else None,
    }


# ------------------------------------------------------------------------------
# Schemas Pydantic
# ------------------------------------------------------------------------------


class RequisicionItemEntrada(BaseModel):
    equipo_id: int | None = None
    serial: str | None = Field(default=None, max_length=100)
    sku_componente: str = Field(min_length=2, max_length=60)
    cantidad: int = Field(default=1, ge=1, le=20)
    autorizar_ram_adicional: bool = False


def _equipo_incluye_ram_en_costo_base(eq: Equipo) -> bool:
    """Detecta equipos cargados al costo completo con su RAM de fábrica incluida (Opción B Guaparo)."""
    lote = (getattr(eq, "lote_recepcion_codigo", "") or "").strip().upper()
    nota = (getattr(eq, "nota", "") or "").upper()
    if lote == "GUAPARO-297-OPCIONB-20261222" and "PRORRATEADO A 1.1.05.01: RAM-" not in nota:
        return True
    if "INCLUYE_RAM_COSTO_BASE" in nota:
        return True
    return False


class RequisicionCrearEntrada(BaseModel):
    observaciones: str = Field(default="", max_length=500)
    items: list[RequisicionItemEntrada] = Field(min_length=1)


class RequisicionRechazarEntrada(BaseModel):
    motivo: str = Field(min_length=3, max_length=500)


class DevolverItemsEntrada(BaseModel):
    item_ids: list[int] = Field(min_length=1)
    motivo: str = Field(default="Devolución de componente sano al almacén", min_length=3, max_length=500)
    confirmar_recepcion: bool = False


class ReportarDanadoEntrada(BaseModel):
    sku_componente: str = Field(min_length=2, max_length=60)
    cantidad: int = Field(default=1, ge=1, le=50)
    motivo: str = Field(min_length=3, max_length=500)
    origen: str = Field(default="ESTANTE", description="MESA (casado a serial) o ESTANTE (stock en COMPONENTES)")
    equipo_id: int | None = None
    serial: str | None = Field(default=None, max_length=100)
    requisicion_item_id: int | None = None
    costo_unitario_usd: Decimal | None = Field(default=None, ge=Decimal("0"))


class DarDeBajaDanadoEntrada(BaseModel):
    motivo: str = Field(min_length=3, max_length=500)


# ------------------------------------------------------------------------------
# 1. REQUISICIONES DE COMPONENTES CASADAS POR SERIAL
# ------------------------------------------------------------------------------


@enrutador.get("/requisiciones")
def listar_requisiciones_componentes(
    estado: str | None = Query(default=None),
    tecnico_id: int | None = Query(default=None),
    serial: str | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_SOLICITANTES_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    q = bd.query(RequisicionComponente).options(
        joinedload(RequisicionComponente.tecnico),
        joinedload(RequisicionComponente.responsable_almacen),
        joinedload(RequisicionComponente.items).joinedload(RequisicionComponenteItem.equipo),
    )
    if usuario_actual.rol == RolUsuario.TECNICO.value:
        q = q.filter(RequisicionComponente.tecnico_id == usuario_actual.id)
    elif tecnico_id is not None:
        q = q.filter(RequisicionComponente.tecnico_id == tecnico_id)

    if estado and estado.strip():
        q = q.filter(RequisicionComponente.estado == estado.strip().upper())

    reqs = q.order_by(RequisicionComponente.id.desc()).limit(200).all()
    if serial and serial.strip():
        s_up = serial.strip().upper()
        reqs = [r for r in reqs if any(s_up in (it.serial or "").upper() for it in r.items)]
    return [_serializar_requisicion(r) for r in reqs]


@enrutador.post("/requisiciones", status_code=status.HTTP_201_CREATED)
def crear_requisicion_componentes(
    datos: RequisicionCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_SOLICITANTES_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Paso 1 — El técnico solicita componentes casados a seriales en PREPARACION o INCIDENCIAS.
    Nace en PENDIENTE_APROBACION: NO descuenta stock ni genera asiento contable hasta aprobación del Encargado de Almacén.
    """
    alm = obtener_almacen_guaparo(bd)
    hoy = obtener_fecha_hoy()
    codigo = _generar_codigo_req(bd, hoy)

    req = RequisicionComponente(
        codigo=codigo,
        tecnico_id=usuario_actual.id,
        estado=EstadoRequisicionComponente.PENDIENTE_APROBACION.value,
        observaciones=(datos.observaciones or "").strip(),
    )
    bd.add(req)
    bd.flush()

    for item_in in datos.items:
        eq = None
        if item_in.equipo_id is not None:
            eq = bd.query(Equipo).filter(Equipo.id == item_in.equipo_id).first()
        elif item_in.serial and item_in.serial.strip():
            eq = bd.query(Equipo).filter(Equipo.serial == item_in.serial.strip().upper()).first()

        if eq is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Equipo/serial no encontrado ({item_in.serial or item_in.equipo_id}).",
            )
        sub_eq = resolver_sub_almacen_equipo(eq)
        if eq.estado in (EstadoEquipo.VENDIDO.value, EstadoEquipo.CEMENTERIO.value, EstadoEquipo.EN_TRANSITO.value) or sub_eq not in (
            SubAlmacenGuaparo.PREPARACION.value,
            SubAlmacenGuaparo.INCIDENCIAS.value,
            SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"El serial '{eq.serial}' está en sub-almacén '{sub_eq}' (estado '{eq.estado}'). "
                    "Solo se pueden solicitar componentes para equipos en PREPARACION, INCIDENCIAS o PRODUCTO_TERMINADO (LISTO)."
                ),
            )

        sku_norm = item_in.sku_componente.strip().upper()
        # Candado anti-duplicación de costo de RAM para equipos cargados con su RAM incluida en costo base
        if sku_norm.startswith("RAM-") and _equipo_incluye_ram_en_costo_base(eq):
            puede_autorizar = usuario_actual.rol in ROLES_APROBADORES_ALMACEN
            if not (item_in.autorizar_ram_adicional and puede_autorizar):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=(
                        f"Bloqueo anti-duplicación: el serial '{eq.serial}' ya incluye su RAM de fábrica en el costo base. "
                        "No solicites RAM para evitar sumar el costo dos veces; si requiere reemplazo o expansión adicional, "
                        "debe autorizarlo Encargado de Almacén, Administración o Dirección."
                    ),
                )
        # Verificar que el SKU no esté siendo solicitado desde dañados: debe existir en stock sano o catálogo/tabulador
        st_sano = (
            bd.query(StockComponentePonderado)
            .filter(
                StockComponentePonderado.sku == sku_norm,
                StockComponentePonderado.sucursal_id == alm.id,
                StockComponentePonderado.sub_almacen == SubAlmacenGuaparo.COMPONENTES.value,
            )
            .first()
        )
        tab = bd.query(TabuladorComponente).filter(TabuladorComponente.sku == sku_norm).first()
        art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.sku == sku_norm).first()
        if st_sano is None and tab is None and art is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"El SKU '{sku_norm}' no existe en el Almacén de Componentes sanos.",
            )

        costo_ref = (
            _q2(st_sano.costo_promedio_usd)
            if st_sano and Decimal(str(st_sano.costo_promedio_usd or 0)) > 0
            else (_q2(tab.costo_usd) if tab else Decimal("0.00"))
        )

        bd.add(
            RequisicionComponenteItem(
                requisicion_id=req.id,
                equipo_id=eq.id,
                serial=eq.serial,
                sku_componente=sku_norm,
                cantidad=item_in.cantidad,
                costo_unitario_usd=costo_ref,
                estado_item=EstadoRequisicionItem.SOLICITADO.value,
            )
        )

    bd.commit()
    req_full = (
        bd.query(RequisicionComponente)
        .options(
            joinedload(RequisicionComponente.tecnico),
            joinedload(RequisicionComponente.responsable_almacen),
            joinedload(RequisicionComponente.items).joinedload(RequisicionComponenteItem.equipo),
        )
        .filter(RequisicionComponente.id == req.id)
        .first()
    )
    return _serializar_requisicion(req_full)


@enrutador.post("/requisiciones/{req_id}/aprobar")
def aprobar_y_despachar_requisicion(
    req_id: int,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Paso 2 — Aprobación y despacho atómico por ENCARGADO_ALMACEN, ADMIN o DIRECTOR.
    Un técnico JAMÁS puede aprobar su propia solicitud (403 Forbidden).
    Descuenta de COMPONENTES (1.1.05.01), suma al costo del serial (1.1.04) y genera asiento cuadrado $0.00.
    """
    if usuario_actual.rol not in ROLES_APROBADORES_ALMACEN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo ENCARGADO_ALMACEN, Administración o Dirección pueden aprobar y despachar requisiciones.",
        )

    req = (
        bd.query(RequisicionComponente)
        .options(
            joinedload(RequisicionComponente.tecnico),
            joinedload(RequisicionComponente.responsable_almacen),
            joinedload(RequisicionComponente.items).joinedload(RequisicionComponenteItem.equipo),
        )
        .filter(RequisicionComponente.id == req_id)
        .first()
    )
    if req is None:
        raise HTTPException(status_code=404, detail="Requisición no encontrada.")
    if req.estado != EstadoRequisicionComponente.PENDIENTE_APROBACION.value:
        raise HTTPException(
            status_code=422,
            detail=f"La requisición '{req.codigo}' no está pendiente de aprobación (estado actual: {req.estado}).",
        )
    if usuario_actual.rol == RolUsuario.TECNICO.value or (
        req.tecnico_id == usuario_actual.id and usuario_actual.rol not in (RolUsuario.DIRECCION.value, RolUsuario.ADMINISTRACION.value)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Doble control: el solicitante no puede aprobar su propia requisición.",
        )

    alm = obtener_almacen_guaparo(bd)
    hoy = obtener_fecha_hoy()
    total_despacho_usd = Decimal("0.00")
    total_1103_usd = Decimal("0.00")
    total_1104_usd = Decimal("0.00")

    for it in req.items:
        eq = it.equipo or bd.query(Equipo).filter(Equipo.id == it.equipo_id).first()
        if eq is None:
            raise HTTPException(status_code=404, detail=f"Equipo #{it.equipo_id} no encontrado.")

        # Descontar del sub-almacén COMPONENTES sanos (1.1.05.01) a costo promedio ponderado
        _stock, costo_salida = descontar_componente_ponderado(
            bd,
            sku=it.sku_componente,
            cantidad=int(it.cantidad),
            sucursal_id=alm.id,
            referencia=req.codigo,
            motivo=f"Despacho requisición {req.codigo} para serial {eq.serial}",
            usuario_id=usuario_actual.id,
        )
        costo_unit_congelado = _q2(costo_salida / Decimal(int(it.cantidad)))
        it.costo_unitario_usd = costo_unit_congelado
        it.estado_item = EstadoRequisicionItem.INSTALADO.value

        # Sumar costo al serial (1.1.03 si ya está en PRODUCTO_TERMINADO/LISTO, o 1.1.04 si está en PREPARACION/INCIDENCIAS)
        eq.costo_taller_usd = _q2(Decimal(str(eq.costo_taller_usd or 0)) + costo_salida)
        eq.costo_prep_usd = _q2(Decimal(str(eq.costo_prep_usd or 0)) + costo_salida)
        eq.costo_componentes_usd = _q2(Decimal(str(eq.costo_componentes_usd or 0)) + costo_salida)
        base_eq = Decimal(str(eq.costo_base_usd or eq.costo_compra_usd or 0))
        eq.costo_final_usd = _q2(base_eq + Decimal(str(eq.costo_prep_usd or 0)))
        eq.valor_remanente_usd = _q2(Decimal(str(eq.valor_remanente_usd or 0)) + costo_salida)

        sub_dest = resolver_sub_almacen_equipo(eq)
        if sub_dest == SubAlmacenGuaparo.PRODUCTO_TERMINADO.value or eq.estado == EstadoEquipo.LISTO.value:
            total_1103_usd += costo_salida
        else:
            total_1104_usd += costo_salida

        bd.add(
            HistorialCostoEquipo(
                equipo_id=eq.id,
                evento="REQUISICION_APROBADA",
                descripcion=f"Instalado {it.cantidad}x {it.sku_componente} vía {req.codigo} (aprobado por {usuario_actual.nombre})",
                sku_componente=it.sku_componente,
                cantidad=int(it.cantidad),
                monto_delta_usd=costo_salida,
                costo_resultante_usd=eq.costo_final_usd,
                sub_almacen_destino=sub_dest,
                referencia=req.codigo,
                usuario_id=usuario_actual.id,
            )
        )
        total_despacho_usd += costo_salida

    req.estado = EstadoRequisicionComponente.APROBADA_DESPACHADA.value
    req.responsable_almacen_id = usuario_actual.id
    from app.utils.timezone import now_caracas

    req.despachada_en = now_caracas()

    if total_despacho_usd > Decimal("0.00"):
        lineas_asiento: list[dict[str, Any]] = []
        if total_1104_usd > Decimal("0.00"):
            lineas_asiento.append(
                {
                    "cuenta_codigo": "1.1.04",
                    "debe_usd": total_1104_usd,
                    "haber_usd": Decimal("0.00"),
                    "nota": f"Componentes asignados a Preparación vía {req.codigo}",
                }
            )
        if total_1103_usd > Decimal("0.00"):
            lineas_asiento.append(
                {
                    "cuenta_codigo": "1.1.03",
                    "debe_usd": total_1103_usd,
                    "haber_usd": Decimal("0.00"),
                    "nota": f"Reemplazo/cambio de componente en Producto Terminado vía {req.codigo}",
                }
            )
        lineas_asiento.append(
            {
                "cuenta_codigo": "1.1.05.01",
                "debe_usd": Decimal("0.00"),
                "haber_usd": total_despacho_usd,
                "nota": f"Salida stock sano ALM-01 ({req.codigo})",
            }
        )
        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=hoy,
            descripcion=f"Despacho requisición {req.codigo} (ALM-01)",
            origen_tipo="REQUISICION_COMPONENTES",
            origen_id=req.codigo,
            lineas=lineas_asiento,
        )

    bd.commit()
    bd.refresh(req)
    return _serializar_requisicion(req)


@enrutador.post("/requisiciones/{req_id}/rechazar")
def rechazar_requisicion(
    req_id: int,
    datos: RequisicionRechazarEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_APROBADORES_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    req = (
        bd.query(RequisicionComponente)
        .options(
            joinedload(RequisicionComponente.tecnico),
            joinedload(RequisicionComponente.responsable_almacen),
            joinedload(RequisicionComponente.items).joinedload(RequisicionComponenteItem.equipo),
        )
        .filter(RequisicionComponente.id == req_id)
        .first()
    )
    if req is None:
        raise HTTPException(status_code=404, detail="Requisición no encontrada.")
    if req.estado != EstadoRequisicionComponente.PENDIENTE_APROBACION.value:
        raise HTTPException(status_code=422, detail="Solo se pueden rechazar requisiciones en estado PENDIENTE_APROBACION.")

    req.estado = EstadoRequisicionComponente.RECHAZADA.value
    req.responsable_almacen_id = usuario_actual.id
    req.motivo_rechazo = datos.motivo.strip()
    bd.commit()
    return _serializar_requisicion(req)


@enrutador.post("/requisiciones/{req_id}/devolver-items")
def devolver_items_sanos_requisicion(
    req_id: int,
    datos: DevolverItemsEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_SOLICITANTES_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Paso 3 — Devolución de componentes sanos de un serial fallido:
    - Si lo invoca un TECNICO: marca los ítems como DEVOLUCION_PENDIENTE esperando confirmación física del ENCARGADO_ALMACEN.
    - Si lo invoca ENCARGADO_ALMACEN / ADMIN / DIRECTOR (con confirmar_recepcion=True o directo):
      reingresa al mismo costo_unitario_usd en COMPONENTES (1.1.05.01), descuenta del serial (1.1.04) y revierte el asiento.
    """
    req = (
        bd.query(RequisicionComponente)
        .options(
            joinedload(RequisicionComponente.tecnico),
            joinedload(RequisicionComponente.responsable_almacen),
            joinedload(RequisicionComponente.items).joinedload(RequisicionComponenteItem.equipo),
        )
        .filter(RequisicionComponente.id == req_id)
        .first()
    )
    if req is None:
        raise HTTPException(status_code=404, detail="Requisición no encontrada.")
    if req.estado not in (
        EstadoRequisicionComponente.APROBADA_DESPACHADA.value,
        EstadoRequisicionComponente.CERRADA.value,
    ):
        raise HTTPException(status_code=422, detail="Solo se pueden devolver ítems de una requisición ya despachada.")

    es_aprobador = usuario_actual.rol in ROLES_APROBADORES_ALMACEN
    confirmar_ahora = es_aprobador and datos.confirmar_recepcion

    items_map = {it.id: it for it in req.items}
    objetivos: list[RequisicionComponenteItem] = []
    for iid in datos.item_ids:
        it = items_map.get(iid)
        if it is None:
            raise HTTPException(status_code=404, detail=f"Ítem #{iid} no pertenece a la requisición {req.codigo}.")
        if not confirmar_ahora and it.estado_item != EstadoRequisicionItem.INSTALADO.value:
            raise HTTPException(status_code=422, detail=f"El ítem #{iid} no está en estado INSTALADO.")
        if confirmar_ahora and it.estado_item not in (
            EstadoRequisicionItem.INSTALADO.value,
            EstadoRequisicionItem.DEVOLUCION_PENDIENTE.value,
        ):
            raise HTTPException(status_code=422, detail=f"El ítem #{iid} no puede confirmarse como devuelto (estado: {it.estado_item}).")
        objetivos.append(it)

    if not confirmar_ahora:
        for it in objetivos:
            it.estado_item = EstadoRequisicionItem.DEVOLUCION_PENDIENTE.value
            it.motivo_resolucion = datos.motivo.strip()
            it.devolucion_solicitada_por_id = usuario_actual.id
        bd.commit()
        return {
            "modo": "SOLICITUD_PENDIENTE_CONFIRMACION",
            "mensaje": f"{len(objetivos)} ítem(s) marcados para devolución física. Pendiente confirmación del Encargado de Almacén.",
            "requisicion": _serializar_requisicion(req),
        }

    # Confirmación física por ENCARGADO_ALMACEN / ADMIN / DIRECTOR
    alm = obtener_almacen_guaparo(bd)
    hoy = obtener_fecha_hoy()
    total_reverso_usd = Decimal("0.00")

    for it in objetivos:
        eq = it.equipo or bd.query(Equipo).filter(Equipo.id == it.equipo_id).first()
        monto_item = _q2(Decimal(str(it.costo_unitario_usd or 0)) * Decimal(int(it.cantidad or 1)))
        tab = bd.query(TabuladorComponente).filter(TabuladorComponente.sku == it.sku_componente).first()
        nombre_comp = tab.nombre if tab else it.sku_componente
        cat_comp = tab.categoria if tab else "COMPONENTE"

        ingresar_componente_ponderado(
            bd,
            sku=it.sku_componente,
            nombre=nombre_comp,
            categoria=cat_comp,
            cantidad=int(it.cantidad),
            costo_total_entrada_usd=monto_item,
            sucursal_id=alm.id,
            referencia=f"DEV-{req.codigo}",
            motivo=f"Devolución sana desde serial {it.serial} ({datos.motivo.strip()})",
            usuario_id=usuario_actual.id,
        )

        if eq is not None:
            eq.costo_taller_usd = max(Decimal("0.00"), _q2(Decimal(str(eq.costo_taller_usd or 0)) - monto_item))
            eq.costo_prep_usd = max(Decimal("0.00"), _q2(Decimal(str(eq.costo_prep_usd or 0)) - monto_item))
            eq.costo_componentes_usd = max(Decimal("0.00"), _q2(Decimal(str(eq.costo_componentes_usd or 0)) - monto_item))
            base_eq = Decimal(str(eq.costo_base_usd or eq.costo_compra_usd or 0))
            eq.costo_final_usd = _q2(base_eq + Decimal(str(eq.costo_prep_usd or 0)))
            eq.valor_remanente_usd = max(Decimal("0.00"), _q2(Decimal(str(eq.valor_remanente_usd or 0)) - monto_item))

            bd.add(
                HistorialCostoEquipo(
                    equipo_id=eq.id,
                    evento="DEVOLUCION_COMPONENTE_SANO",
                    descripcion=f"Devuelto sano {it.cantidad}x {it.sku_componente} al almacén ({datos.motivo.strip()})",
                    sku_componente=it.sku_componente,
                    cantidad=-int(it.cantidad),
                    monto_delta_usd=-monto_item,
                    costo_resultante_usd=eq.costo_final_usd,
                    sub_almacen_destino=resolver_sub_almacen_equipo(eq),
                    referencia=f"DEV-{req.codigo}",
                    usuario_id=usuario_actual.id,
                )
            )

        it.estado_item = EstadoRequisicionItem.DEVUELTO_SANO.value
        it.motivo_resolucion = datos.motivo.strip()
        it.devolucion_confirmada_por_id = usuario_actual.id
        from app.utils.timezone import now_caracas

        it.devolucion_confirmada_en = now_caracas()
        total_reverso_usd += monto_item

    if total_reverso_usd > Decimal("0.00"):
        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=hoy,
            descripcion=f"Reverso devolución sana {req.codigo} a Almacén Componentes",
            origen_tipo="DEVOLUCION_REQUISICION_SANA",
            origen_id=f"{req.codigo}-{len(objetivos)}",
            lineas=[
                {
                    "cuenta_codigo": "1.1.05.01",
                    "debe_usd": total_reverso_usd,
                    "haber_usd": Decimal("0.00"),
                    "nota": f"Reingreso piezas sanas a COMPONENTES ({req.codigo})",
                },
                {
                    "cuenta_codigo": "1.1.04",
                    "debe_usd": Decimal("0.00"),
                    "haber_usd": total_reverso_usd,
                    "nota": f"Descargo costo de seriales fallidos ({req.codigo})",
                },
            ],
        )

    bd.commit()
    return {
        "modo": "DEVOLUCION_CONFIRMADA",
        "monto_revertido_usd": float(total_reverso_usd),
        "requisicion": _serializar_requisicion(req),
    }


# ------------------------------------------------------------------------------
# 2. 6TO SUB-ALMACÉN: COMPONENTES DAÑADOS (1.1.05.02) Y BAJA A MERMA (7.3.02)
# ------------------------------------------------------------------------------


@enrutador.get("/componentes-danados")
def listar_componentes_danados_almacen(
    estado: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_SOLICITANTES_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    q = bd.query(ComponenteDanado).options(
        joinedload(ComponenteDanado.sucursal),
        joinedload(ComponenteDanado.registrado_por),
        joinedload(ComponenteDanado.actualizado_por),
    )
    if estado and estado.strip():
        q = q.filter(ComponenteDanado.estado == estado.strip().upper())
    items = q.order_by(ComponenteDanado.id.desc()).limit(300).all()

    activos = [
        x
        for x in items
        if x.estado not in (EstadoComponenteDanado.DESECHO_MERMA.value, EstadoComponenteDanado.RESUELTO_PROVEEDOR.value)
    ]
    valor_cuarentena = sum((Decimal(str(x.costo_total_usd or 0)) for x in activos), Decimal("0.00"))
    unidades_cuarentena = sum((int(x.cantidad or 0) for x in activos), 0)
    return {
        "cuenta_contable": "1.1.05.02",
        "unidades_cuarentena": unidades_cuarentena,
        "valor_cuarentena_usd": float(_q2(valor_cuarentena)),
        "items": [_serializar_danado_alm(x) for x in items],
    }


@enrutador.post("/componentes-danados/reportar", status_code=status.HTTP_201_CREATED)
def reportar_componente_danado(
    datos: ReportarDanadoEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_SOLICITANTES_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Paso 4 — Reporte de componente defectuoso hacia COMPONENTES_DANADOS (1.1.05.02):
    - Si está casado a un serial (mesa): resta del costo del serial (1.1.04) -> Débito 1.1.05.02 / Crédito 1.1.04.
    - Si se detectó en estante: descuenta de COMPONENTES sanos (1.1.05.01) -> Débito 1.1.05.02 / Crédito 1.1.05.01.
    """
    alm = obtener_almacen_guaparo(bd)
    hoy = obtener_fecha_hoy()
    sku_norm = datos.sku_componente.strip().upper()
    codigo = _generar_codigo_danado(bd, hoy)

    tab = bd.query(TabuladorComponente).filter(TabuladorComponente.sku == sku_norm).first()
    art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.sku == sku_norm).first()
    desc = tab.nombre if tab else (art.descripcion if art else sku_norm)

    req_item = None
    if datos.requisicion_item_id is not None:
        req_item = bd.query(RequisicionComponenteItem).filter(RequisicionComponenteItem.id == datos.requisicion_item_id).first()
        if req_item is None:
            raise HTTPException(status_code=404, detail="Ítem de requisición no encontrado.")

    eq = None
    if datos.equipo_id is not None:
        eq = bd.query(Equipo).filter(Equipo.id == datos.equipo_id).first()
    elif datos.serial and datos.serial.strip():
        eq = bd.query(Equipo).filter(Equipo.serial == datos.serial.strip().upper()).first()
    elif req_item is not None:
        eq = bd.query(Equipo).filter(Equipo.id == req_item.equipo_id).first()

    origen_up = (datos.origen or "ESTANTE").strip().upper()
    es_garantia = origen_up == "GARANTIA"
    es_mesa = (not es_garantia) and (eq is not None or origen_up == "MESA")

    if es_garantia:
        # Pieza devuelta por garantía de cliente: ya fue vendida antes ($0.00 en inventario, NO descuenta stock sano)
        costo_unit = Decimal("0.00")
        costo_total = Decimal("0.00")
        cuenta_haber = None
        origen_reg = OrigenComponenteDanado.GARANTIA.value
        descontado_flag = False
    elif es_mesa:
        if eq is None:
            raise HTTPException(status_code=422, detail="Para reportar un daño en mesa debes indicar el serial o equipo_id.")
        if req_item is not None and Decimal(str(req_item.costo_unitario_usd or 0)) > 0:
            costo_unit = _q2(req_item.costo_unitario_usd)
        elif datos.costo_unitario_usd is not None:
            costo_unit = _q2(datos.costo_unitario_usd)
        elif tab is not None:
            costo_unit = _q2(tab.costo_usd)
        else:
            st_ref = (
                bd.query(StockComponentePonderado)
                .filter(StockComponentePonderado.sku == sku_norm, StockComponentePonderado.sucursal_id == alm.id)
                .first()
            )
            costo_unit = _q2(st_ref.costo_promedio_usd) if st_ref else Decimal("0.00")

        costo_total = _q2(costo_unit * Decimal(datos.cantidad))
        # Restar del costo del serial (1.1.04)
        eq.costo_taller_usd = max(Decimal("0.00"), _q2(Decimal(str(eq.costo_taller_usd or 0)) - costo_total))
        eq.costo_prep_usd = max(Decimal("0.00"), _q2(Decimal(str(eq.costo_prep_usd or 0)) - costo_total))
        eq.costo_componentes_usd = max(Decimal("0.00"), _q2(Decimal(str(eq.costo_componentes_usd or 0)) - costo_total))
        base_eq = Decimal(str(eq.costo_base_usd or eq.costo_compra_usd or 0))
        eq.costo_final_usd = _q2(base_eq + Decimal(str(eq.costo_prep_usd or 0)))
        eq.valor_remanente_usd = max(Decimal("0.00"), _q2(Decimal(str(eq.valor_remanente_usd or 0)) - costo_total))

        bd.add(
            HistorialCostoEquipo(
                equipo_id=eq.id,
                evento="COMPONENTE_REPORTADO_DANADO",
                descripcion=f"Pieza dañada {datos.cantidad}x {sku_norm} enviada a Cuarentena ({datos.motivo.strip()})",
                sku_componente=sku_norm,
                cantidad=-datos.cantidad,
                monto_delta_usd=-costo_total,
                costo_resultante_usd=eq.costo_final_usd,
                sub_almacen_destino=SubAlmacenGuaparo.COMPONENTES_DANADOS.value,
                referencia=codigo,
                usuario_id=usuario_actual.id,
            )
        )
        if req_item is not None:
            req_item.estado_item = EstadoRequisicionItem.REPORTADO_DANADO.value
            req_item.motivo_resolucion = datos.motivo.strip()

        sub_eq_dan = resolver_sub_almacen_equipo(eq)
        cuenta_haber = (
            "1.1.03"
            if (sub_eq_dan == SubAlmacenGuaparo.PRODUCTO_TERMINADO.value or eq.estado == EstadoEquipo.LISTO.value)
            else "1.1.04"
        )
        origen_reg = OrigenComponenteDanado.TALLER_PREPARACION.value
        descontado_flag = True
    else:
        # Detectado en estante -> descontar de COMPONENTES sanos (1.1.05.01) sin afectar el promedio de lo que queda
        _st, costo_total = descontar_componente_ponderado(
            bd,
            sku=sku_norm,
            cantidad=datos.cantidad,
            sucursal_id=alm.id,
            referencia=codigo,
            motivo=f"Traslado a COMPONENTES_DANADOS: {datos.motivo.strip()}",
            usuario_id=usuario_actual.id,
        )
        costo_unit = _q2(costo_total / Decimal(datos.cantidad))
        cuenta_haber = "1.1.05.01"
        origen_reg = OrigenComponenteDanado.STOCK_DANADO.value
        descontado_flag = True

    serial_txt = eq.serial if eq else ((datos.serial or "").strip().upper())
    danado = ComponenteDanado(
        codigo=codigo,
        articulo_id=art.id if art else None,
        descripcion=desc,
        sku=sku_norm,
        sucursal_id=alm.id,
        cantidad=datos.cantidad,
        origen=origen_reg,
        estado=EstadoComponenteDanado.PENDIENTE_REVISION.value,
        motivo_falla=datos.motivo.strip(),
        equipo_id=eq.id if eq else None,
        serial_equipo=serial_txt,
        documento_ref=codigo,
        descontado_stock=descontado_flag,
        costo_unitario_usd=costo_unit,
        costo_total_usd=costo_total,
        registrado_por_id=usuario_actual.id,
        fecha_registro=hoy,
    )
    bd.add(danado)
    bd.flush()

    if costo_total > Decimal("0.00") and cuenta_haber:
        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=hoy,
            descripcion=f"Cuarentena componente dañado {codigo} ({sku_norm} x{datos.cantidad})",
            origen_tipo="COMPONENTE_DANADO_CUARENTENA",
            origen_id=codigo,
            lineas=[
                {
                    "cuenta_codigo": "1.1.05.02",
                    "debe_usd": costo_total,
                    "haber_usd": Decimal("0.00"),
                    "nota": f"Ingreso a COMPONENTES_DANADOS ({sku_norm} x{datos.cantidad})",
                },
                {
                    "cuenta_codigo": cuenta_haber,
                    "debe_usd": Decimal("0.00"),
                    "haber_usd": costo_total,
                    "nota": f"Salida desde {'serial ' + eq.serial if eq else 'COMPONENTES sanos'} ({codigo})",
                },
            ],
        )

    if eq is None:
        from app.modelos_alertas_auditoria import SeveridadAlertaAuditoria, TipoAlertaAuditoria
        from app.servicios.alertas_auditoria_servicio import registrar_alerta_auditoria

        registrar_alerta_auditoria(
            bd,
            tipo_alerta=TipoAlertaAuditoria.REPUESTO_SIN_EQUIPO,
            severidad=SeveridadAlertaAuditoria.ALTA,
            usuario_actor_id=usuario_actual.id,
            entidad_tipo="COMPONENTE_DANADO",
            entidad_id=codigo,
            valor_anterior={"sku": sku_norm, "origen": datos.origen},
            valor_nuevo={"cantidad": int(datos.cantidad), "costo_total_usd": float(costo_total), "serial": None},
            motivo=datos.motivo.strip(),
        )

    bd.commit()
    bd.refresh(danado)
    return _serializar_danado_alm(danado)


@enrutador.post("/componentes-danados/{danado_id}/dar-de-baja")
def dar_de_baja_componente_danado(
    danado_id: int,
    datos: DarDeBajaDanadoEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Baja definitiva (Merma / Desecho) — EXCLUSIVO de ADMIN y DIRECTOR.
    Genera asiento Débito 7.3.02 (Merma / Desecho) vs. Crédito 1.1.05.02 (Componentes Dañados) con cuadre $0.00.
    """
    if usuario_actual.rol not in ROLES_BAJA_MERMA:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo Administración o Dirección pueden ejecutar la baja definitiva (merma) de componentes dañados.",
        )

    item = (
        bd.query(ComponenteDanado)
        .options(
            joinedload(ComponenteDanado.sucursal),
            joinedload(ComponenteDanado.registrado_por),
            joinedload(ComponenteDanado.actualizado_por),
        )
        .filter(ComponenteDanado.id == danado_id)
        .first()
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Registro de componente dañado no encontrado.")
    if item.estado == EstadoComponenteDanado.DESECHO_MERMA.value:
        raise HTTPException(status_code=422, detail="Este componente ya fue dado de baja anteriormente.")

    hoy = obtener_fecha_hoy()
    monto_baja = _q2(item.costo_total_usd)
    item.estado = EstadoComponenteDanado.DESECHO_MERMA.value
    item.observacion_resolucion = datos.motivo.strip()
    item.actualizado_por_id = usuario_actual.id

    if monto_baja > Decimal("0.00"):
        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=hoy,
            descripcion=f"Baja definitiva por merma {item.codigo} ({item.sku} x{item.cantidad})",
            origen_tipo="BAJA_MERMA_COMPONENTE",
            origen_id=item.codigo,
            lineas=[
                {
                    "cuenta_codigo": "7.3.02",
                    "debe_usd": monto_baja,
                    "haber_usd": Decimal("0.00"),
                    "nota": f"Gasto por merma/desecho {item.codigo}: {datos.motivo.strip()[:120]}",
                },
                {
                    "cuenta_codigo": "1.1.05.02",
                    "debe_usd": Decimal("0.00"),
                    "haber_usd": monto_baja,
                    "nota": f"Baja inventario COMPONENTES_DANADOS ({item.codigo})",
                },
            ],
        )

    from app.modelos_alertas_auditoria import SeveridadAlertaAuditoria, TipoAlertaAuditoria
    from app.servicios.alertas_auditoria_servicio import registrar_alerta_auditoria

    registrar_alerta_auditoria(
        bd,
        tipo_alerta=TipoAlertaAuditoria.AJUSTE_MANUAL_INVENTARIO,
        severidad=SeveridadAlertaAuditoria.CRITICA,
        usuario_actor_id=usuario_actual.id,
        entidad_tipo="MERMA_7302",
        entidad_id=item.codigo,
        valor_anterior={"sku": item.sku, "cantidad": int(item.cantidad), "estado": "PENDIENTE_REVISION"},
        valor_nuevo={"estado": item.estado, "monto_merma_usd": float(monto_baja)},
        motivo=datos.motivo.strip(),
    )

    bd.commit()
    bd.refresh(item)
    return {
        "mensaje": f"Componente {item.codigo} dado de baja por merma (${monto_baja:.2f}).",
        "monto_merma_usd": float(monto_baja),
        "item": _serializar_danado_alm(item),
    }


# ------------------------------------------------------------------------------
# 3. REPORTE DIARIO AUTOMÁTICO DEL TÉCNICO / ALM-01 (JSON, WHATSAPP, EXCEL, PDF)
# ------------------------------------------------------------------------------


def _construir_reporte_diario_alm(
    bd: Session,
    *,
    fecha_op: date,
    tecnico_id: int | None = None,
) -> dict[str, Any]:
    from app.utils.timezone import rango_dia_caracas

    ini_dt, fin_dt = rango_dia_caracas(fecha_op, fecha_op)
    alm = obtener_almacen_guaparo(bd)

    # 1. Recepciones por Compras (equipos recibidos en fecha_op + piezas extraídas en HistorialCostoEquipo)
    q_rec_eq = bd.query(Equipo).filter(Equipo.fecha_recepcion == fecha_op)
    if tecnico_id is not None:
        q_rec_eq = q_rec_eq.filter(Equipo.recibido_por_id == tecnico_id)
    eqs_recibidos = q_rec_eq.all()
    lotes_map: dict[str, dict[str, Any]] = {}
    for eq in eqs_recibidos:
        lote = eq.lote_recepcion_codigo or f"REC-{fecha_op.strftime('%Y%m%d')}"
        if lote not in lotes_map:
            lotes_map[lote] = {"lote": lote, "cantidad_laptops": 0, "piezas_extraidas": 0}
        lotes_map[lote]["cantidad_laptops"] += 1

    q_ext = bd.query(HistorialCostoEquipo).filter(
        HistorialCostoEquipo.fecha >= ini_dt,
        HistorialCostoEquipo.fecha <= fin_dt,
        HistorialCostoEquipo.evento.in_(["DESPIECE_RECEPCION", "EXTRACCION_RECEPCION", "DESARME_RECEPCION"]),
    )
    if tecnico_id is not None:
        q_ext = q_ext.filter(HistorialCostoEquipo.usuario_id == tecnico_id)
    piezas_ext_total = 0
    for h in q_ext.all():
        cant_h = abs(int(h.cantidad or 1))
        piezas_ext_total += cant_h
        ref = h.referencia or f"REC-{fecha_op.strftime('%Y%m%d')}"
        if ref in lotes_map:
            lotes_map[ref]["piezas_extraidas"] += cant_h

    bloque_recepciones_compras = {
        "total_laptops": len(eqs_recibidos),
        "total_piezas_extraidas": piezas_ext_total,
        "lotes": list(lotes_map.values()),
    }

    # 2. Recepciones por Devoluciones de Tienda (traslados recibidos hacia ALM-01)
    q_dev_tienda = (
        bd.query(Traslado)
        .options(joinedload(Traslado.origen), joinedload(Traslado.detalles))
        .filter(
            Traslado.destino_id == alm.id,
            Traslado.fecha_envio >= ini_dt,
            Traslado.fecha_envio <= fin_dt,
        )
    )
    if tecnico_id is not None:
        q_dev_tienda = q_dev_tienda.filter(
            (Traslado.recibido_por_id == tecnico_id) | (Traslado.enviado_por_id == tecnico_id)
        )
    devoluciones_tienda = []
    for tr in q_dev_tienda.all():
        origen_nom = tr.origen.nombre if tr.origen else "Tienda"
        for det in tr.detalles:
            if det.equipo_id:
                eq_d = bd.query(Equipo).filter(Equipo.id == det.equipo_id).first()
                devoluciones_tienda.append(
                    {
                        "traslado": tr.numero_traslado,
                        "origen": origen_nom,
                        "serial": eq_d.serial if eq_d else f"EQ#{det.equipo_id}",
                        "modelo": eq_d.modelo if eq_d else "",
                        "motivo": tr.nota or "Retorno desde tienda",
                    }
                )

    # 3. Movimientos de Componentes (requisiciones aprobadas + componentes sanos devueltos)
    q_reqs = (
        bd.query(RequisicionComponente)
        .options(
            joinedload(RequisicionComponente.tecnico),
            joinedload(RequisicionComponente.responsable_almacen),
            joinedload(RequisicionComponente.items),
        )
        .filter(
            RequisicionComponente.created_at >= ini_dt,
            RequisicionComponente.created_at <= fin_dt,
            RequisicionComponente.estado == EstadoRequisicionComponente.APROBADA_DESPACHADA.value,
        )
    )
    if tecnico_id is not None:
        q_reqs = q_reqs.filter(RequisicionComponente.tecnico_id == tecnico_id)
    reqs_aprobadas = q_reqs.all()
    despachados_lista = []
    devueltos_sanos_lista = []
    for r in reqs_aprobadas:
        for it in r.items:
            row_it = {
                "requisicion": r.codigo,
                "tecnico": r.tecnico.nombre if r.tecnico else "",
                "serial": it.serial,
                "sku": it.sku_componente,
                "cantidad": int(it.cantidad),
                "costo_unitario_usd": float(_q2(it.costo_unitario_usd)),
                "estado_item": it.estado_item,
            }
            despachados_lista.append(row_it)
            if it.estado_item == EstadoRequisicionItem.DEVUELTO_SANO.value:
                devueltos_sanos_lista.append(row_it)

    # También buscar devoluciones confirmadas hoy de requisiciones de días anteriores
    q_dev_hoy = (
        bd.query(RequisicionComponenteItem)
        .options(joinedload(RequisicionComponenteItem.requisicion).joinedload(RequisicionComponente.tecnico))
        .filter(
            RequisicionComponenteItem.estado_item == EstadoRequisicionItem.DEVUELTO_SANO.value,
            RequisicionComponenteItem.devolucion_confirmada_en >= ini_dt,
            RequisicionComponenteItem.devolucion_confirmada_en <= fin_dt,
        )
    )
    ids_dev_ya = {(d["requisicion"], d["serial"], d["sku"]) for d in devueltos_sanos_lista}
    for it in q_dev_hoy.all():
        if tecnico_id is not None and it.requisicion and it.requisicion.tecnico_id != tecnico_id:
            continue
        k = (it.requisicion.codigo if it.requisicion else "", it.serial, it.sku_componente)
        if k not in ids_dev_ya:
            devueltos_sanos_lista.append(
                {
                    "requisicion": k[0],
                    "tecnico": it.requisicion.tecnico.nombre if (it.requisicion and it.requisicion.tecnico) else "",
                    "serial": it.serial,
                    "sku": it.sku_componente,
                    "cantidad": int(it.cantidad),
                    "costo_unitario_usd": float(_q2(it.costo_unitario_usd)),
                    "estado_item": it.estado_item,
                }
            )

    # 4. Equipos Preparados (PRODUCTO_TERMINADO en el día)
    q_prep = (
        bd.query(HistorialCostoEquipo)
        .options(joinedload(HistorialCostoEquipo.equipo))
        .filter(
            HistorialCostoEquipo.fecha >= ini_dt,
            HistorialCostoEquipo.fecha <= fin_dt,
            HistorialCostoEquipo.sub_almacen_destino == SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
        )
    )
    if tecnico_id is not None:
        q_prep = q_prep.filter(HistorialCostoEquipo.usuario_id == tecnico_id)
    equipos_preparados = []
    vistos_prep: set[int] = set()
    for h in q_prep.all():
        if h.equipo_id in vistos_prep or not h.equipo:
            continue
        vistos_prep.add(h.equipo_id)
        equipos_preparados.append(
            {
                "equipo_id": h.equipo.id,
                "serial": h.equipo.serial,
                "marca": h.equipo.marca or "",
                "modelo": h.equipo.modelo or "",
                "costo_final_usd": float(_q2(h.costo_resultante_usd or h.equipo.costo_final_usd)),
            }
        )

    # 5. Equipos enviados a INCIDENCIAS y CEMENTERIO en el día
    q_inc = (
        bd.query(HistorialCostoEquipo)
        .options(joinedload(HistorialCostoEquipo.equipo))
        .filter(
            HistorialCostoEquipo.fecha >= ini_dt,
            HistorialCostoEquipo.fecha <= fin_dt,
            HistorialCostoEquipo.sub_almacen_destino.in_(
                [SubAlmacenGuaparo.INCIDENCIAS.value, SubAlmacenGuaparo.CEMENTERIO.value]
            ),
        )
    )
    if tecnico_id is not None:
        q_inc = q_inc.filter(HistorialCostoEquipo.usuario_id == tecnico_id)
    incidencias_cementerio = []
    for h in q_inc.all():
        if not h.equipo:
            continue
        incidencias_cementerio.append(
            {
                "equipo_id": h.equipo.id,
                "serial": h.equipo.serial,
                "modelo": h.equipo.modelo or "",
                "destino": h.sub_almacen_destino,
                "motivo": h.descripcion or "",
            }
        )

    # 6. Componentes enviados a COMPONENTES_DANADOS en el día
    q_dan = (
        bd.query(ComponenteDanado)
        .options(joinedload(ComponenteDanado.registrado_por))
        .filter(ComponenteDanado.fecha_registro == fecha_op)
    )
    if tecnico_id is not None:
        q_dan = q_dan.filter(ComponenteDanado.registrado_por_id == tecnico_id)
    danados_hoy = [
        {
            "codigo": d.codigo,
            "sku": d.sku,
            "descripcion": d.descripcion,
            "cantidad": int(d.cantidad),
            "costo_total_usd": float(_q2(d.costo_total_usd)),
            "serial_origen": d.serial_equipo or "ESTANTE",
            "motivo": d.motivo_falla or "",
        }
        for d in q_dan.all()
    ]

    tec_nombre = "Consolidado ALM-01"
    if tecnico_id is not None:
        u_t = bd.query(Usuario).filter(Usuario.id == tecnico_id).first()
        if u_t:
            tec_nombre = u_t.nombre

    lineas_wa = [
        f"🔧 *REPORTE DIARIO DE ALMACÉN / TALLER (ALM-01)*",
        f"📅 Fecha: *{fecha_op.isoformat()}* | Responsable: *{tec_nombre}*",
        "━━━━━━━━━━━━━━━━━━━━",
        f"1️⃣ *Recepciones por Compras:* {bloque_recepciones_compras['total_laptops']} laptop(s) | {bloque_recepciones_compras['total_piezas_extraidas']} pieza(s) extraída(s)",
        f"2️⃣ *Devoluciones de Tienda:* {len(devoluciones_tienda)} equipo(s)",
        f"3️⃣ *Componentes:* {len(despachados_lista)} despachado(s) | {len(devueltos_sanos_lista)} devuelto(s) sano(s)",
        f"4️⃣ *Equipos Preparados (Listos):* {len(equipos_preparados)}",
        f"5️⃣ *Incidencias / Cementerio:* {len(incidencias_cementerio)}",
        f"6️⃣ *Componentes Dañados:* {len(danados_hoy)}",
    ]
    if equipos_preparados:
        lineas_wa.append("")
        lineas_wa.append("✅ *Seriales Listos para Despacho:*")
        for ep in equipos_preparados[:20]:
            lineas_wa.append(f"• `{ep['serial']}` — {ep['marca']} {ep['modelo']}")

    return {
        "fecha": fecha_op.isoformat(),
        "tecnico_id": tecnico_id,
        "responsable": tec_nombre,
        "recepciones_compras": bloque_recepciones_compras,
        "devoluciones_tienda": devoluciones_tienda,
        "movimientos_componentes": {
            "despachados": despachados_lista,
            "devueltos_sanos": devueltos_sanos_lista,
        },
        "equipos_preparados": equipos_preparados,
        "incidencias_cementerio": incidencias_cementerio,
        "componentes_danados": danados_hoy,
        "texto_whatsapp": "\n".join(lineas_wa),
    }


@enrutador.get("/reporte-diario")
def obtener_reporte_diario_almacen(
    fecha: date | None = Query(default=None),
    tecnico_id: int | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_SOLICITANTES_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    fecha_op = fecha or obtener_fecha_hoy()
    tec_filtro = usuario_actual.id if usuario_actual.rol == RolUsuario.TECNICO.value else tecnico_id
    return _construir_reporte_diario_alm(bd, fecha_op=fecha_op, tecnico_id=tec_filtro)


@enrutador.get("/reporte-diario/excel")
def exportar_reporte_diario_excel(
    fecha: date | None = Query(default=None),
    tecnico_id: int | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_SOLICITANTES_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    fecha_op = fecha or obtener_fecha_hoy()
    tec_filtro = usuario_actual.id if usuario_actual.rol == RolUsuario.TECNICO.value else tecnico_id
    data = _construir_reporte_diario_alm(bd, fecha_op=fecha_op, tecnico_id=tec_filtro)

    wb = Workbook()
    ws = wb.active
    ws.title = "Resumen_Diario"
    fill_hdr = PatternFill(start_color="003566", end_color="003566", fill_type="solid")
    font_hdr = Font(color="FFFFFF", bold=True)

    ws.append(["REPORTE DIARIO DE ALMACÉN GUAPARO (ALM-01)"])
    ws.append([f"Fecha: {data['fecha']} | Responsable: {data['responsable']}"])
    ws.append([])
    ws.append(["Bloque", "Cantidad / Resumen"])
    for c_i in (1, 2):
        ws.cell(row=4, column=c_i).fill = fill_hdr
        ws.cell(row=4, column=c_i).font = font_hdr

    ws.append(["1. Recepciones por Compras (Laptops)", data["recepciones_compras"]["total_laptops"]])
    ws.append(["1b. Piezas extraídas a COMPONENTES", data["recepciones_compras"]["total_piezas_extraidas"]])
    ws.append(["2. Devoluciones de Tienda", len(data["devoluciones_tienda"])])
    ws.append(["3a. Componentes Despachados", len(data["movimientos_componentes"]["despachados"])])
    ws.append(["3b. Componentes Devueltos Sanos", len(data["movimientos_componentes"]["devueltos_sanos"])])
    ws.append(["4. Equipos Preparados (Producto Terminado)", len(data["equipos_preparados"])])
    ws.append(["5. Enviados a Incidencias / Cementerio", len(data["incidencias_cementerio"])])
    ws.append(["6. Componentes Dañados (Cuarentena)", len(data["componentes_danados"])])

    ws2 = wb.create_sheet("Detalle_Movimientos")
    ws2.append(["Sección", "Referencia", "Serial", "SKU / Modelo", "Cantidad", "Monto USD", "Detalle / Motivo"])
    for c_i in range(1, 8):
        ws2.cell(row=1, column=c_i).fill = fill_hdr
        ws2.cell(row=1, column=c_i).font = font_hdr

    for d in data["movimientos_componentes"]["despachados"]:
        ws2.append(["COMPONENTE_DESPACHADO", d["requisicion"], d["serial"], d["sku"], d["cantidad"], d["costo_unitario_usd"], d["estado_item"]])
    for ep in data["equipos_preparados"]:
        ws2.append(["EQUIPO_PREPARADO", "", ep["serial"], f"{ep['marca']} {ep['modelo']}", 1, ep["costo_final_usd"], "PRODUCTO_TERMINADO"])
    for ic in data["incidencias_cementerio"]:
        ws2.append([ic["destino"], "", ic["serial"], ic["modelo"], 1, 0, ic["motivo"]])
    for dn in data["componentes_danados"]:
        ws2.append(["COMPONENTE_DANADO", dn["codigo"], dn["serial_origen"], dn["sku"], dn["cantidad"], dn["costo_total_usd"], dn["motivo"]])

    for sh in (ws, ws2):
        for col in sh.columns:
            w = max((len(str(c.value or "")) for c in col), default=12)
            sh.column_dimensions[col[0].column_letter].width = min(max(w + 3, 14), 45)

    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="reporte_diario_alm01_{data["fecha"]}.xlsx"'},
    )


@enrutador.get("/reporte-diario/pdf")
def exportar_reporte_diario_pdf(
    fecha: date | None = Query(default=None),
    tecnico_id: int | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_SOLICITANTES_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    fecha_op = fecha or obtener_fecha_hoy()
    tec_filtro = usuario_actual.id if usuario_actual.rol == RolUsuario.TECNICO.value else tecnico_id
    data = _construir_reporte_diario_alm(bd, fecha_op=fecha_op, tecnico_id=tec_filtro)

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = dibujar_encabezado_y_marca_agua_alfa(
        c,
        "REPORTE DIARIO — ALMACÉN GUAPARO (ALM-01)",
        f"Fecha: {data['fecha']}  |  Responsable: {data['responsable']}",
    )
    secciones = [
        f"1. Recepciones por Compras: {data['recepciones_compras']['total_laptops']} laptops | {data['recepciones_compras']['total_piezas_extraidas']} piezas extraídas",
        f"2. Devoluciones de Tienda: {len(data['devoluciones_tienda'])} equipo(s)",
        f"3. Movimientos de Componentes: {len(data['movimientos_componentes']['despachados'])} despachados | {len(data['movimientos_componentes']['devueltos_sanos'])} devueltos sanos",
        f"4. Equipos Preparados (Producto Terminado): {len(data['equipos_preparados'])}",
        f"5. Incidencias / Cementerio: {len(data['incidencias_cementerio'])}",
        f"6. Componentes Dañados (Cuarentena): {len(data['componentes_danados'])}",
    ]
    c.setFont("Helvetica-Bold", 10)
    for lin in secciones:
        c.drawString(42, y, lin)
        y -= 18

    y -= 10
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(42, y, "Equipos Preparados (Seriales Listos):")
    y -= 14
    c.setFont("Helvetica", 8.5)
    if not data["equipos_preparados"]:
        c.drawString(50, y, "Sin equipos finalizados en esta fecha.")
        y -= 14
    else:
        for ep in data["equipos_preparados"][:30]:
            if y < 60:
                c.showPage()
                y = dibujar_encabezado_y_marca_agua_alfa(c, "REPORTE DIARIO ALM-01 (CONT.)", "")
                c.setFont("Helvetica", 8.5)
            c.drawString(50, y, f"- {ep['serial']} | {ep['marca']} {ep['modelo']} | Costo Final: ${ep['costo_final_usd']:.2f}")
            y -= 13

    c.showPage()
    c.save()
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="reporte_diario_alm01_{data["fecha"]}.pdf"'},
    )
