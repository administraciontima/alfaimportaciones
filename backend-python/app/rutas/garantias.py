from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
import json
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.configuracion import configuracion
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, Usuario
from app.modelos_admin import AuditLog
from app.modelos_contabilidad import AsientoContable, AsientoDetalle, PlanCuenta
from app.modelos_finanzas import Venta
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    MovimientoInventario,
    Tercero,
    TipoMovimientoInventario,
    TipoTercero,
)
from app.modelos_taller import EstadoOrdenRecepcion, OrdenRecepcionTecnica, TipoOrdenRecepcion
from app.rutas.logistica import generar_correlativo
from app.rutas.recepcion_tecnica import (
    ROLES_CREAR_RECEPCION,
    ROLES_VER_RECEPCION,
    _serializar_orden,
)
from app.rutas.tasas import obtener_fecha_hoy
from app.rutas.ventas import obtener_precio_y_costo_articulo
from app.seguridad import requerir_roles
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.servicios.pdf_recepcion_tecnica import generar_pdf_recepcion_tecnica

enrutador = APIRouter(prefix="/api/garantias", tags=["Garantías y Garantías Históricas"])

ROLES_EXCEPCION_PLAZO = {
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.DIRECTOR.value,
}
ROLES_RESOLVER_GARANTIA = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.DIRECTOR.value,
    RolUsuario.ENCARGADO_TIENDA.value,
    RolUsuario.LIDER.value,
    RolUsuario.LIDER_VENTAS.value,
    RolUsuario.TECNICO.value,
)


def _ahora_caracas() -> datetime:
    return datetime.now(ZoneInfo(getattr(configuracion, "ZONA_HORARIA", "America/Caracas")))


def _r2(val: Decimal | float | int | None) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _registrar_asiento_gasto_garantia(
    bd: Session,
    *,
    fecha: date,
    descripcion: str,
    origen_id: str,
    cuenta_haber_codigo: str,
    monto_usd: Decimal,
    creado_por: str,
) -> None:
    monto = _r2(monto_usd)
    if monto <= Decimal("0.00"):
        return
    ejecutar_semilla_contabilidad(bd)
    cta_gasto = bd.query(PlanCuenta).filter(PlanCuenta.codigo == "6.1.03").first()
    cta_inv = bd.query(PlanCuenta).filter(PlanCuenta.codigo == cuenta_haber_codigo).first()
    if cta_gasto is None or cta_inv is None:
        return
    asiento = AsientoContable(
        fecha=fecha,
        descripcion=descripcion[:255],
        origen_tipo="GARANTIA",
        origen_id=origen_id,
        estado="CONTABILIZADO",
        creado_por=creado_por,
    )
    bd.add(asiento)
    bd.flush()
    bd.add(
        AsientoDetalle(
            asiento_id=asiento.id,
            cuenta_contable_id=cta_gasto.id,
            debe_usd=monto,
            haber_usd=Decimal("0.00"),
            moneda_origen="USD",
        )
    )
    bd.add(
        AsientoDetalle(
            asiento_id=asiento.id,
            cuenta_contable_id=cta_inv.id,
            debe_usd=Decimal("0.00"),
            haber_usd=monto,
            moneda_origen="USD",
        )
    )


class GarantiaCrearEntrada(BaseModel):
    es_venta_historica: bool = False
    tipo_item: Literal["EQUIPO", "COMPONENTE"] = "EQUIPO"

    sucursal_id: int | None = None
    tecnico_asignado_id: int | None = None
    enviar_a_tecnico: bool = True

    # Cliente (seleccionado o creación rápida)
    cliente_id: int | None = None
    cliente_nombre: str = Field(default="", max_length=160)
    cliente_documento: str = Field(default="", max_length=50)
    cliente_telefono: str = Field(default="", max_length=40)

    # Venta del ERP (cuando es_venta_historica == False)
    venta_id: int | None = None
    numero_nota_venta: str | None = Field(default=None, max_length=40)
    equipo_id: int | None = None

    # Campos de Garantía Histórica (cuando es_venta_historica == True)
    fecha_compra_original: date | None = None
    nro_nota_historica: str | None = Field(default=None, max_length=80)
    serial_historico: str | None = Field(default=None, max_length=120)
    marca_modelo_historico: str | None = Field(default=None, max_length=200)
    descripcion_componente_historico: str | None = Field(default=None, max_length=1000)
    sucursal_venta_original: str | None = Field(default=None, max_length=120)
    trae_cargador: bool = False
    excepcion_fuera_plazo: bool = False

    # Detalles del ítem y falla
    marca: str = Field(default="", max_length=100)
    modelo: str = Field(default="", max_length=160)
    serial: str = Field(default="", max_length=120)
    especificaciones: str = Field(default="", max_length=255)
    clave_acceso: str = Field(default="", max_length=100)
    falla_declarada_cliente: str = Field(min_length=3, max_length=2000)
    accesorios_entregados: list[str] = Field(default_factory=list)
    accesorios_otros: str = Field(default="", max_length=255)
    detalles_esteticos: str = Field(default="", max_length=2000)
    detalles_sistema_recepcion: str = Field(default="", max_length=2000)
    equipo_llega_apagado: bool = False
    condiciones_aceptadas: bool = True

    @field_validator(
        "venta_id",
        "equipo_id",
        "cliente_id",
        "tecnico_asignado_id",
        "sucursal_id",
        mode="before",
    )
    @classmethod
    def vacio_a_none_int(cls, v: Any) -> Any:
        if v == "" or v is None:
            return None
        return v

    @field_validator(
        "numero_nota_venta",
        "nro_nota_historica",
        "serial_historico",
        "marca_modelo_historico",
        "descripcion_componente_historico",
        "sucursal_venta_original",
        "fecha_compra_original",
        mode="before",
    )
    @classmethod
    def vacio_a_none_str(cls, v: Any) -> Any:
        if isinstance(v, str) and not v.strip():
            return None
        return v


class RepuestoConsumoEntrada(BaseModel):
    articulo_id: int
    cantidad: int = Field(default=1, ge=1)


class GarantiaResolverEntrada(BaseModel):
    tipo_resolucion: Literal["REPARADO", "MANTENIMIENTO", "CAMBIO_EQUIPO", "CAMBIO_COMPONENTE"]
    diagnostico_tecnico: str = Field(default="", max_length=3000)
    solucion_aplicada: str = Field(default="", max_length=3000)
    repuestos_usados: list[RepuestoConsumoEntrada] = Field(default_factory=list)
    equipo_sustituto_id: int | None = None
    articulo_sustituto_id: int | None = None
    cantidad_sustituto: int = Field(default=1, ge=1)


def _enriquecer_garantia(orden: OrdenRecepcionTecnica, es_tecnico: bool = False) -> dict[str, Any]:
    base = _serializar_orden(orden, es_tecnico=es_tecnico)
    dias = orden.dias_transcurridos_garantia
    if dias is None:
        vigencia = "SIN_FECHA"
    elif dias <= 180:
        vigencia = "VIGENTE"
    else:
        vigencia = "FUERA_PLAZO_EXCEPCION" if orden.excepcion_fuera_plazo else "VENCIDA"
    base["estado_vigencia"] = vigencia
    return base


@enrutador.get("")
def listar_garantias(
    es_venta_historica: bool | None = Query(default=None),
    estado: str | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    q: str | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_VER_RECEPCION)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    es_tecnico = usuario_actual.rol == RolUsuario.TECNICO.value
    consulta = (
        bd.query(OrdenRecepcionTecnica)
        .options(
            joinedload(OrdenRecepcionTecnica.sucursal),
            joinedload(OrdenRecepcionTecnica.recibido_por),
            joinedload(OrdenRecepcionTecnica.tecnico_asignado),
        )
        .filter(OrdenRecepcionTecnica.tipo_orden == TipoOrdenRecepcion.GARANTIA.value)
    )
    if es_venta_historica is not None:
        consulta = consulta.filter(OrdenRecepcionTecnica.es_venta_historica.is_(es_venta_historica))
    if estado:
        consulta = consulta.filter(OrdenRecepcionTecnica.estado == estado.upper())
    if sucursal_id is not None:
        consulta = consulta.filter(OrdenRecepcionTecnica.sucursal_id == sucursal_id)
    if q and q.strip():
        patron = f"%{q.strip()}%"
        consulta = consulta.filter(
            or_(
                OrdenRecepcionTecnica.codigo.ilike(patron),
                OrdenRecepcionTecnica.cliente_nombre.ilike(patron),
                OrdenRecepcionTecnica.serial.ilike(patron),
                OrdenRecepcionTecnica.serial_historico.ilike(patron),
                OrdenRecepcionTecnica.modelo.ilike(patron),
                OrdenRecepcionTecnica.nro_nota_historica.ilike(patron),
                OrdenRecepcionTecnica.numero_nota_venta.ilike(patron),
            )
        )
    ordenes = consulta.order_by(OrdenRecepcionTecnica.id.desc()).limit(2000).all()
    return [_enriquecer_garantia(o, es_tecnico=es_tecnico) for o in ordenes]


@enrutador.post("", status_code=status.HTTP_201_CREATED)
def crear_garantia(
    datos: GarantiaCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_CREAR_RECEPCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    sucursal_id = datos.sucursal_id or usuario_actual.sucursal_id
    if sucursal_id is None:
        suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
        if suc is None:
            raise HTTPException(status_code=400, detail="No hay sucursales registradas.")
        sucursal_id = suc.id
    elif bd.query(Sucursal).filter(Sucursal.id == sucursal_id).first() is None:
        raise HTTPException(status_code=404, detail="La sucursal indicada no existe.")

    hoy = obtener_fecha_hoy()
    ahora = _ahora_caracas()

    # Resolver o crear cliente rápido (NUNCA crea ventas ni comisiones)
    cliente_id = datos.cliente_id
    cliente_nombre = datos.cliente_nombre.strip()
    cliente_documento = datos.cliente_documento.strip()
    cliente_telefono = datos.cliente_telefono.strip()

    if cliente_id is not None:
        cli = bd.query(Tercero).filter(Tercero.id == cliente_id).first()
        if cli is None:
            raise HTTPException(status_code=404, detail="El cliente seleccionado no existe.")
        cliente_nombre = cliente_nombre or cli.nombre
        cliente_documento = cliente_documento or cli.documento or cli.rif_cedula
        cliente_telefono = cliente_telefono or cli.telefono
    elif cliente_nombre:
        nuevo_cli = Tercero(
            nombre=cliente_nombre,
            tipo=TipoTercero.CLIENTE.value,
            documento=cliente_documento,
            rif_cedula=cliente_documento,
            telefono=cliente_telefono,
            activo=True,
        )
        bd.add(nuevo_cli)
        bd.flush()
        cliente_id = nuevo_cli.id

    venta_id: int | None = None
    numero_nota_venta: str | None = None
    fecha_venta: date | None = None
    dias_garantia: int | None = None
    equipo_id = datos.equipo_id
    serial_norm = (datos.serial_historico or datos.serial or "").strip().upper()
    modelo_final = (datos.modelo or "").strip()
    marca_final = (datos.marca or "").strip()

    if datos.es_venta_historica:
        if datos.fecha_compra_original is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="La fecha de compra original es obligatoria para garantías históricas.",
            )
        if datos.tipo_item == "EQUIPO" and not serial_norm:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="El serial del equipo (serial_historico) es obligatorio para garantías históricas de equipos.",
            )
        if datos.tipo_item == "COMPONENTE" and not (
            (datos.descripcion_componente_historico or "").strip() or modelo_final
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Debes indicar la descripción del componente para garantías históricas de componentes.",
            )

        dias_garantia = max(0, (hoy - datos.fecha_compra_original).days)
        if dias_garantia > 180:
            if not datos.excepcion_fuera_plazo:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=(
                        f"La compra original supera los 6 meses de garantía ({dias_garantia} días). "
                        "Requiere aprobación de excepción fuera de plazo por Dirección o Administración."
                    ),
                )
            if usuario_actual.rol not in ROLES_EXCEPCION_PLAZO:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Solo Dirección o Administración pueden aprobar una excepción de garantía fuera de plazo (>180 días).",
                )

        fecha_venta = datos.fecha_compra_original
        numero_nota_venta = (datos.nro_nota_historica or "").strip() or None
        if not modelo_final:
            modelo_final = (
                (datos.marca_modelo_historico or "").strip()
                or (datos.descripcion_componente_historico or "").strip()[:160]
                or "Ítem Histórico"
            )
        if not cliente_nombre:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Debes indicar el nombre del cliente para registrar la garantía histórica.",
            )
    else:
        venta_obj: Venta | None = None
        if datos.venta_id is not None:
            venta_obj = (
                bd.query(Venta)
                .options(joinedload(Venta.cliente))
                .filter(Venta.id == datos.venta_id)
                .first()
            )
            if venta_obj is None:
                raise HTTPException(status_code=404, detail="La Nota de Venta indicada no existe.")
        elif datos.numero_nota_venta:
            venta_obj = (
                bd.query(Venta)
                .options(joinedload(Venta.cliente))
                .filter(Venta.numero_venta.ilike(datos.numero_nota_venta.strip()))
                .first()
            )
            numero_nota_venta = datos.numero_nota_venta.strip()

        if venta_obj is not None:
            venta_id = venta_obj.id
            numero_nota_venta = venta_obj.numero_venta
            fecha_venta = venta_obj.fecha
            dias_garantia = max(0, (hoy - venta_obj.fecha).days) if venta_obj.fecha else 0
            if not cliente_nombre and venta_obj.cliente is not None:
                cliente_id = venta_obj.cliente_id
                cliente_nombre = venta_obj.cliente.nombre
                cliente_documento = venta_obj.cliente.documento or venta_obj.cliente.rif_cedula
                cliente_telefono = venta_obj.cliente.telefono
        if not cliente_nombre:
            raise HTTPException(
                status_code=400,
                detail="Debes seleccionar una Nota de Venta o indicar el nombre del cliente.",
            )
        if not modelo_final:
            raise HTTPException(
                status_code=422,
                detail="Debes indicar el modelo del equipo o producto.",
            )

    accesorios_limpios = [a.strip() for a in datos.accesorios_entregados if a and a.strip()]
    if datos.trae_cargador and not any("cargador" in a.lower() for a in accesorios_limpios):
        accesorios_limpios.append("Cargador")

    estado_inicial = (
        EstadoOrdenRecepcion.ENVIADO_A_TECNICO.value
        if (datos.enviar_a_tecnico and datos.tecnico_asignado_id is not None)
        else EstadoOrdenRecepcion.RECIBIDO_EN_TIENDA.value
    )
    codigo = generar_correlativo(bd, OrdenRecepcionTecnica, OrdenRecepcionTecnica.codigo, "GAR")

    orden = OrdenRecepcionTecnica(
        codigo=codigo,
        tipo_orden=TipoOrdenRecepcion.GARANTIA.value,
        sucursal_id=sucursal_id,
        recibido_por_id=usuario_actual.id,
        tecnico_asignado_id=datos.tecnico_asignado_id,
        cliente_id=cliente_id,
        cliente_nombre=cliente_nombre,
        cliente_documento=cliente_documento,
        cliente_telefono=cliente_telefono,
        venta_id=venta_id,
        numero_nota_venta=numero_nota_venta,
        fecha_venta=fecha_venta,
        dias_transcurridos_garantia=dias_garantia,
        equipo_id=equipo_id,
        marca=marca_final,
        modelo=modelo_final[:160],
        serial=serial_norm,
        especificaciones=datos.especificaciones.strip(),
        clave_acceso=datos.clave_acceso.strip(),
        falla_declarada_cliente=datos.falla_declarada_cliente.strip(),
        accesorios_entregados_json=json.dumps(accesorios_limpios, ensure_ascii=False),
        accesorios_otros=datos.accesorios_otros.strip(),
        detalles_esteticos=datos.detalles_esteticos.strip(),
        detalles_sistema_recepcion=datos.detalles_sistema_recepcion.strip(),
        equipo_llega_apagado=bool(datos.equipo_llega_apagado),
        condiciones_aceptadas=bool(datos.condiciones_aceptadas),
        costo_revision_usd=Decimal("0.00"),
        reparacion_aprobada=False,
        es_venta_historica=bool(datos.es_venta_historica),
        tipo_item=datos.tipo_item,
        fecha_compra_original=datos.fecha_compra_original,
        nro_nota_historica=(datos.nro_nota_historica or "").strip() or None,
        serial_historico=serial_norm or None if datos.es_venta_historica else None,
        marca_modelo_historico=(datos.marca_modelo_historico or "").strip() or None,
        descripcion_componente_historico=(datos.descripcion_componente_historico or "").strip() or None,
        sucursal_venta_original=(datos.sucursal_venta_original or "").strip() or None,
        trae_cargador=bool(datos.trae_cargador),
        excepcion_fuera_plazo=bool(datos.excepcion_fuera_plazo),
        estado=estado_inicial,
        fecha_recepcion=ahora,
        fecha_envio_tecnico=ahora if estado_inicial == EstadoOrdenRecepcion.ENVIADO_A_TECNICO.value else None,
    )
    bd.add(orden)
    bd.flush()

    if datos.es_venta_historica and datos.excepcion_fuera_plazo and (dias_garantia or 0) > 180:
        bd.add(
            AuditLog(
                usuario_id=usuario_actual.id,
                usuario_nombre=usuario_actual.nombre,
                rol=usuario_actual.rol,
                modulo="GARANTIAS",
                accion="EXCEPCION_GARANTIA_FUERA_PLAZO",
                entidad_id=str(orden.id),
                datos_nuevos_json=json.dumps(
                    {
                        "codigo": orden.codigo,
                        "dias_transcurridos": dias_garantia,
                        "fecha_compra_original": str(datos.fecha_compra_original),
                        "serial_historico": orden.serial_historico,
                    },
                    ensure_ascii=False,
                ),
            )
        )

    bd.commit()
    orden_rec = (
        bd.query(OrdenRecepcionTecnica)
        .options(
            joinedload(OrdenRecepcionTecnica.sucursal),
            joinedload(OrdenRecepcionTecnica.recibido_por),
            joinedload(OrdenRecepcionTecnica.tecnico_asignado),
        )
        .filter(OrdenRecepcionTecnica.id == orden.id)
        .first()
    )
    return _enriquecer_garantia(orden_rec or orden)


@enrutador.patch("/{garantia_id}/resolver")
def resolver_garantia(
    garantia_id: int,
    datos: GarantiaResolverEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_RESOLVER_GARANTIA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    orden = (
        bd.query(OrdenRecepcionTecnica)
        .options(
            joinedload(OrdenRecepcionTecnica.sucursal),
            joinedload(OrdenRecepcionTecnica.recibido_por),
            joinedload(OrdenRecepcionTecnica.tecnico_asignado),
        )
        .filter(
            OrdenRecepcionTecnica.id == garantia_id,
            OrdenRecepcionTecnica.tipo_orden == TipoOrdenRecepcion.GARANTIA.value,
        )
        .first()
    )
    if orden is None:
        raise HTTPException(status_code=404, detail="Garantía no encontrada.")
    if orden.estado == EstadoOrdenRecepcion.RESUELTO_ENTREGADO.value and orden.tipo_resolucion:
        raise HTTPException(status_code=400, detail="Esta garantía ya fue resuelta y cerrada.")

    hoy = obtener_fecha_hoy()
    ahora = _ahora_caracas()
    costo_total_garantia = Decimal("0.00")
    repuestos_registrados: list[dict[str, Any]] = []

    if datos.tipo_resolucion in ("REPARADO", "MANTENIMIENTO"):
        for rep in datos.repuestos_usados:
            art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == rep.articulo_id).first()
            if art is None:
                raise HTTPException(status_code=404, detail=f"Repuesto ID {rep.articulo_id} no encontrado.")
            _, _, costo_ref_art = obtener_precio_y_costo_articulo(bd, art.id, hoy)
            costo_u = _r2(costo_ref_art)
            subtotal = _r2(costo_u * Decimal(rep.cantidad))
            costo_total_garantia += subtotal
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.TALLER.value,
                    articulo_id=art.id,
                    sucursal_id=orden.sucursal_id,
                    cantidad=-int(rep.cantidad),
                    costo_unitario_usd=costo_u,
                    documento_ref=orden.codigo,
                    motivo=f"Consumo de repuesto en garantía {orden.codigo}",
                    usuario_id=usuario_actual.id,
                )
            )
            repuestos_registrados.append(
                {
                    "articulo_id": art.id,
                    "sku": art.sku,
                    "descripcion": art.descripcion,
                    "cantidad": rep.cantidad,
                    "costo_unitario_usd": float(costo_u),
                }
            )
        if costo_total_garantia > Decimal("0.00"):
            _registrar_asiento_gasto_garantia(
                bd,
                fecha=hoy,
                descripcion=f"Gasto por repuestos en garantía {orden.codigo}",
                origen_id=orden.codigo,
                cuenta_haber_codigo="1.1.05",
                monto_usd=costo_total_garantia,
                creado_por=usuario_actual.nombre,
            )

    elif datos.tipo_resolucion == "CAMBIO_EQUIPO":
        if datos.equipo_sustituto_id is None:
            raise HTTPException(
                status_code=422,
                detail="Debes seleccionar el equipo sustituto (equipo_sustituto_id) para el cambio de equipo.",
            )
        sustituto = bd.query(Equipo).filter(Equipo.id == datos.equipo_sustituto_id).first()
        if sustituto is None:
            raise HTTPException(status_code=404, detail="El equipo sustituto indicado no existe.")
        if sustituto.estado not in (EstadoEquipo.LISTO.value, EstadoEquipo.POR_PREPARAR.value):
            raise HTTPException(
                status_code=400,
                detail=f"El equipo sustituto ({sustituto.serial}) no está disponible (estado actual: {sustituto.estado}).",
            )

        # 1. Ingresar/mover el equipo defectuoso al inventario en estado HOSPITAL
        serial_danado = (orden.serial_historico or orden.serial or "").strip().upper()
        eq_danado: Equipo | None = None
        if orden.equipo_id is not None:
            eq_danado = bd.query(Equipo).filter(Equipo.id == orden.equipo_id).first()
        if eq_danado is None and serial_danado:
            eq_danado = bd.query(Equipo).filter(Equipo.serial == serial_danado).first()

        nota_hospital = f"Ingreso por cambio de garantía histórica ({orden.codigo})"
        if eq_danado is not None:
            eq_danado.estado = EstadoEquipo.HOSPITAL.value
            eq_danado.ubicacion_id = orden.sucursal_id
            eq_danado.nota = nota_hospital
        else:
            serial_final = serial_danado or f"HIST-{orden.codigo}"
            eq_danado = Equipo(
                serial=serial_final,
                marca=(orden.marca or "").strip(),
                modelo=(orden.marca_modelo_historico or orden.modelo or "Equipo Garantía Histórica")[:160],
                ubicacion_id=orden.sucursal_id,
                estado=EstadoEquipo.HOSPITAL.value,
                costo_compra_usd=Decimal("0.00"),
                costo_flete_usd=Decimal("0.00"),
                costo_taller_usd=Decimal("0.00"),
                precio_promo_usd=Decimal("0.00"),
                nota=nota_hospital,
            )
            bd.add(eq_danado)
            bd.flush()
            orden.equipo_id = eq_danado.id

        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.TALLER.value,
                equipo_id=eq_danado.id,
                sucursal_id=orden.sucursal_id,
                cantidad=1,
                costo_unitario_usd=Decimal("0.00"),
                documento_ref=orden.codigo,
                motivo=nota_hospital,
                usuario_id=usuario_actual.id,
            )
        )

        # 2. Descontar del inventario el equipo sustituto y contabilizar en 6.1.03 Gastos por Garantías
        costo_calc = (
            Decimal(sustituto.costo_final_usd or 0)
            if Decimal(sustituto.costo_final_usd or 0) > 0
            else (
                Decimal(sustituto.costo_compra_usd or 0)
                + Decimal(sustituto.costo_flete_usd or 0)
                + Decimal(sustituto.costo_taller_usd or 0)
            )
        )
        costo_sust = _r2(costo_calc)
        costo_total_garantia = costo_sust
        sustituto.estado = EstadoEquipo.VENDIDO.value
        sustituto.nota = f"Entregado como cambio por garantía {orden.codigo}"
        orden.equipo_sustituto_id = sustituto.id
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.BAJA.value,
                equipo_id=sustituto.id,
                sucursal_id=sustituto.ubicacion_id,
                cantidad=-1,
                costo_unitario_usd=costo_sust,
                documento_ref=orden.codigo,
                motivo=f"Entrega de equipo sustituto por garantía {orden.codigo}",
                usuario_id=usuario_actual.id,
            )
        )
        _registrar_asiento_gasto_garantia(
            bd,
            fecha=hoy,
            descripcion=f"Cambio de equipo por garantía {orden.codigo} (Sustituto {sustituto.serial})",
            origen_id=orden.codigo,
            cuenta_haber_codigo="1.1.03",
            monto_usd=costo_sust,
            creado_por=usuario_actual.nombre,
        )

    elif datos.tipo_resolucion == "CAMBIO_COMPONENTE":
        if datos.articulo_sustituto_id is None:
            raise HTTPException(
                status_code=422,
                detail="Debes seleccionar el componente sustituto (articulo_sustituto_id).",
            )
        art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == datos.articulo_sustituto_id).first()
        if art is None:
            raise HTTPException(status_code=404, detail="El componente sustituto no existe.")
        costo_u = _r2(art.costo_referencia_usd)
        costo_total_garantia = _r2(costo_u * Decimal(datos.cantidad_sustituto))
        orden.articulo_sustituto_id = art.id
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.BAJA.value,
                articulo_id=art.id,
                sucursal_id=orden.sucursal_id,
                cantidad=-int(datos.cantidad_sustituto),
                costo_unitario_usd=costo_u,
                documento_ref=orden.codigo,
                motivo=f"Cambio de componente por garantía {orden.codigo}",
                usuario_id=usuario_actual.id,
            )
        )
        _registrar_asiento_gasto_garantia(
            bd,
            fecha=hoy,
            descripcion=f"Cambio de componente por garantía {orden.codigo} ({art.sku} x{datos.cantidad_sustituto})",
            origen_id=orden.codigo,
            cuenta_haber_codigo="1.1.05",
            monto_usd=costo_total_garantia,
            creado_por=usuario_actual.nombre,
        )

    orden.tipo_resolucion = datos.tipo_resolucion
    orden.costo_garantia_usd = _r2(costo_total_garantia)
    if datos.diagnostico_tecnico.strip():
        orden.diagnostico_tecnico = datos.diagnostico_tecnico.strip()
    if datos.solucion_aplicada.strip():
        orden.solucion_aplicada = datos.solucion_aplicada.strip()
    if repuestos_registrados:
        orden.repuestos_usados_json = json.dumps(repuestos_registrados, ensure_ascii=False)
    orden.estado = EstadoOrdenRecepcion.RESUELTO_ENTREGADO.value
    orden.fecha_resolucion = ahora

    bd.add(
        AuditLog(
            usuario_id=usuario_actual.id,
            usuario_nombre=usuario_actual.nombre,
            rol=usuario_actual.rol,
            modulo="GARANTIAS",
            accion="RESOLVER_GARANTIA",
            entidad_id=str(orden.id),
            datos_nuevos_json=json.dumps(
                {
                    "codigo": orden.codigo,
                    "es_venta_historica": orden.es_venta_historica,
                    "tipo_resolucion": datos.tipo_resolucion,
                    "costo_garantia_usd": float(orden.costo_garantia_usd),
                    "equipo_sustituto_id": orden.equipo_sustituto_id,
                    "articulo_sustituto_id": orden.articulo_sustituto_id,
                },
                ensure_ascii=False,
            ),
        )
    )
    bd.commit()
    bd.refresh(orden)
    return _enriquecer_garantia(orden)


@enrutador.get("/{garantia_id}/comprobante-pdf")
def descargar_comprobante_garantia_pdf(
    garantia_id: int,
    _usuario: Usuario = Depends(requerir_roles(*ROLES_VER_RECEPCION)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    orden = (
        bd.query(OrdenRecepcionTecnica)
        .options(
            joinedload(OrdenRecepcionTecnica.sucursal),
            joinedload(OrdenRecepcionTecnica.recibido_por),
            joinedload(OrdenRecepcionTecnica.tecnico_asignado),
        )
        .filter(
            OrdenRecepcionTecnica.id == garantia_id,
            OrdenRecepcionTecnica.tipo_orden == TipoOrdenRecepcion.GARANTIA.value,
        )
        .first()
    )
    if orden is None:
        raise HTTPException(status_code=404, detail="Garantía no encontrada.")
    pdf_bytes = generar_pdf_recepcion_tecnica(orden)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="garantia_{orden.codigo}.pdf"'},
    )
