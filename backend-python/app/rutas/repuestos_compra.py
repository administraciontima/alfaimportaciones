"""
Módulo de Requerimientos de Repuestos (Individual y Masivo por Modelo/Selección)
y Generación de Requisición de Compra Consolidada (RQC-YYYYMMDD-NNN).

Accesible desde Logística (ALM-01) y Taller (INCIDENCIAS / PREPARACIONES).
NOTA CONTABLE: Este módulo es puramente de planificación y abastecimiento;
NO genera asientos contables ni altera el Balance General ($0.00).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import io
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.core.brand import dibujar_encabezado_y_marca_agua_alfa
from app.modelos import CatalogoArticulo, RolUsuario, Usuario
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    EstadoRequisicionComponente,
    EstadoRequisicionItem,
    RequisicionComponente,
    RequisicionComponenteItem,
    StockComponentePonderado,
    SubAlmacenGuaparo,
    TabuladorComponente,
)
from app.modelos_repuestos_compra import (
    CategoriaRepuestoRequerido,
    EquipoRepuestoRequerido,
    EstadoRepuestoRequerido,
    EstadoRequisicionCompra,
    OrigenRepuestoRequerido,
    PrioridadRepuesto,
    RequisicionCompraRepuesto,
)
from app.rutas.almacen_control import _generar_codigo_req
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import requerir_roles
from app.servicios.subalmacenes_servicio import obtener_almacen_guaparo

enrutador = APIRouter(
    prefix="/api/almacen",
    tags=["Requerimientos y Requisición de Compra de Repuestos"],
)

ROLES_REPUESTOS_COMPRA: tuple[str, ...] = (
    RolUsuario.TECNICO.value,
    RolUsuario.LOGISTICA.value,
    RolUsuario.ENCARGADO_ALMACEN.value,
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.DIRECTOR.value,
)

ROLES_VER_COSTO: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.DIRECTOR.value,
)

CATEGORIAS_VALIDAS = {c.value for c in CategoriaRepuestoRequerido}
PRIORIDADES_VALIDAS = {p.value for p in PrioridadRepuesto}
ORIGENES_VALIDOS = {o.value for o in OrigenRepuestoRequerido}
ESTADOS_RQC_VALIDOS = {e.value for e in EstadoRequisicionCompra}


def _q2(val: Decimal | float | int | str | None) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _puede_ver_costo(usuario: Usuario) -> bool:
    return str(usuario.rol or "").upper() in ROLES_VER_COSTO


def _generar_codigo_rqc(bd: Session, fecha_op: date) -> str:
    pref = f"RQC-{fecha_op.strftime('%Y%m%d')}-"
    existentes = (
        bd.query(func.count(RequisicionCompraRepuesto.id))
        .filter(RequisicionCompraRepuesto.codigo.like(f"{pref}%"))
        .scalar()
        or 0
    )
    seq = int(existentes) + 1
    while True:
        cand = f"{pref}{seq:03d}"
        if (
            not bd.query(RequisicionCompraRepuesto.id)
            .filter(RequisicionCompraRepuesto.codigo == cand)
            .first()
        ):
            return cand
        seq += 1


def _obtener_stock_y_costo_guaparo(
    bd: Session,
    guaparo_id: int | None,
    skus: set[str],
) -> tuple[dict[str, int], dict[str, Decimal]]:
    """
    Consulta en vivo el stock SANO en ALM-01 Componentes (excluyendo COMPONENTES_DANADOS)
    y el costo unitario de referencia por SKU (para uso meramente informativo).
    """
    stock_map: dict[str, int] = {}
    costo_map: dict[str, Decimal] = {}
    skus_limpios = {s.strip().upper() for s in skus if s and s.strip()}
    if not skus_limpios:
        return stock_map, costo_map

    if guaparo_id is not None:
        filas_stock = (
            bd.query(StockComponentePonderado)
            .filter(
                StockComponentePonderado.sucursal_id == guaparo_id,
                StockComponentePonderado.sub_almacen == SubAlmacenGuaparo.COMPONENTES.value,
                func.upper(StockComponentePonderado.sku).in_(skus_limpios),
            )
            .all()
        )
        for fila in filas_stock:
            clave = (fila.sku or "").strip().upper()
            stock_map[clave] = stock_map.get(clave, 0) + max(0, int(fila.cantidad or 0))
            if Decimal(str(fila.costo_promedio_usd or 0)) > 0:
                costo_map[clave] = _q2(fila.costo_promedio_usd)

    faltantes_costo = skus_limpios - set(costo_map.keys())
    if faltantes_costo:
        tabs = (
            bd.query(TabuladorComponente)
            .filter(func.upper(TabuladorComponente.sku).in_(faltantes_costo))
            .all()
        )
        for t in tabs:
            clave = (t.sku or "").strip().upper()
            if Decimal(str(t.costo_usd or 0)) > 0:
                costo_map[clave] = _q2(t.costo_usd)

    faltantes_costo = skus_limpios - set(costo_map.keys())
    if faltantes_costo:
        arts = (
            bd.query(CatalogoArticulo)
            .filter(func.upper(CatalogoArticulo.sku).in_(faltantes_costo))
            .all()
        )
        for a in arts:
            clave = (a.sku or "").strip().upper()
            if Decimal(str(a.costo_referencia_usd or 0)) > 0:
                costo_map[clave] = _q2(a.costo_referencia_usd)

    return stock_map, costo_map


def _consolidar_registros(
    bd: Session,
    registros: list[EquipoRepuestoRequerido],
    incluir_costos: bool,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    alm = obtener_almacen_guaparo(bd)
    guaparo_id = alm.id if alm else None
    skus = {
        (r.sku_componente or "").strip().upper()
        for r in registros
        if (r.sku_componente or "").strip()
    }
    stock_map, costo_map = _obtener_stock_y_costo_guaparo(bd, guaparo_id, skus)

    grupos: dict[tuple[str, str, str], dict[str, Any]] = {}
    for r in registros:
        sku_norm = (r.sku_componente or "").strip().upper()
        cat_norm = (r.categoria or CategoriaRepuestoRequerido.OTRO.value).strip().upper()
        desc_norm = (r.descripcion_repuesto or "").strip()
        if sku_norm:
            llave = (sku_norm, "", cat_norm)
        else:
            llave = ("", desc_norm.lower(), cat_norm)

        if llave not in grupos:
            grupos[llave] = {
                "clave_grupo": f"{sku_norm or desc_norm.lower()}|{cat_norm}",
                "sku_componente": sku_norm or None,
                "categoria": cat_norm,
                "descripcion_repuesto": desc_norm,
                "cantidad_requerida": 0,
                "stock_disponible_guaparo": stock_map.get(sku_norm, 0) if sku_norm else 0,
                "cantidad_a_comprar": 0,
                "costo_unitario_ref_decimal": costo_map.get(sku_norm, Decimal("0.00")) if sku_norm else Decimal("0.00"),
                "requerimiento_ids": [],
                "seriales_afectados": [],
                "prioridades": set(),
                "origenes": set(),
            }
        g = grupos[llave]
        g["cantidad_requerida"] += int(r.cantidad or 1)
        g["requerimiento_ids"].append(r.id)
        g["prioridades"].add(r.prioridad)
        g["origenes"].add(r.origen)
        eq = r.equipo
        g["seriales_afectados"].append(
            {
                "requerimiento_id": r.id,
                "equipo_id": r.equipo_id,
                "serial": r.serial,
                "marca": eq.marca if eq else "",
                "modelo": eq.modelo if eq else "",
                "cantidad": int(r.cantidad or 1),
                "prioridad": r.prioridad,
                "origen": r.origen,
                "observaciones": r.observaciones or "",
            }
        )

    items_out: list[dict[str, Any]] = []
    total_req = 0
    total_comprar = 0
    costo_total = Decimal("0.00")

    prioridad_orden = {"ALTA": 0, "MEDIA": 1, "BAJA": 2}

    for g in grupos.values():
        cant_req = int(g["cantidad_requerida"])
        stock_disp = int(g["stock_disponible_guaparo"])
        cant_comprar = max(0, cant_req - stock_disp)
        costo_u: Decimal = g["costo_unitario_ref_decimal"]
        subtotal_compra = _q2(costo_u * Decimal(cant_comprar))

        total_req += cant_req
        total_comprar += cant_comprar
        costo_total += subtotal_compra

        prio_max = sorted(g["prioridades"], key=lambda p: prioridad_orden.get(p, 9))[0]

        items_out.append(
            {
                "clave_grupo": g["clave_grupo"],
                "sku_componente": g["sku_componente"],
                "categoria": g["categoria"],
                "descripcion_repuesto": g["descripcion_repuesto"],
                "cantidad_requerida": cant_req,
                "stock_disponible_guaparo": stock_disp,
                "cantidad_a_comprar": cant_comprar,
                "prioridad_max": prio_max,
                "origenes": sorted(g["origenes"]),
                "requerimiento_ids": g["requerimiento_ids"],
                "total_equipos": len(g["seriales_afectados"]),
                "seriales_afectados": g["seriales_afectados"],
                "costo_unitario_ref_usd": float(costo_u) if incluir_costos else None,
                "subtotal_estimado_compra_usd": float(subtotal_compra) if incluir_costos else None,
            }
        )

    items_out.sort(
        key=lambda x: (
            0 if x["cantidad_a_comprar"] > 0 else 1,
            prioridad_orden.get(x["prioridad_max"], 9),
            -x["cantidad_a_comprar"],
            x["descripcion_repuesto"].lower(),
        )
    )

    resumen = {
        "total_items": len(items_out),
        "total_unidades_requeridas": total_req,
        "total_unidades_a_comprar": total_comprar,
        "costo_estimado_usd": float(_q2(costo_total)) if incluir_costos else None,
        "_costo_estimado_decimal": _q2(costo_total),
    }
    return items_out, resumen


# ------------------------------------------------------------------------------
# Schemas Pydantic
# ------------------------------------------------------------------------------


class RepuestoRequeridoEntrada(BaseModel):
    categoria: str = Field(default="OTRO", min_length=2, max_length=30)
    sku_componente: str | None = Field(default=None, max_length=80)
    descripcion_repuesto: str = Field(min_length=2, max_length=255)
    cantidad: int = Field(default=1, ge=1, le=50)
    prioridad: str = Field(default="MEDIA", max_length=20)
    observaciones: str = Field(default="", max_length=500)


class RepuestosLoteEntrada(BaseModel):
    equipo_ids: list[int | str] | None = None
    marca: str | None = Field(default=None, max_length=100)
    modelo: str | None = Field(default=None, max_length=160)
    sub_almacen: str | None = Field(default=None, max_length=30)
    estado_equipo: str | None = Field(default=None, max_length=30)
    limite_cantidad: int | None = Field(default=None, ge=1, le=500)
    origen: str = Field(default="LOGISTICA", max_length=20)
    repuestos: list[RepuestoRequeridoEntrada] = Field(min_length=1)


class CrearRequisicionCompraEntrada(BaseModel):
    requerimiento_ids: list[int] | None = None
    notas: str = Field(default="", max_length=1000)
    estado: str = Field(default="BORRADOR", max_length=30)


class ActualizarEstadoRqcEntrada(BaseModel):
    estado: str = Field(min_length=3, max_length=30)
    notas: str | None = Field(default=None, max_length=1000)


class CubrirConStockEntrada(BaseModel):
    requerimiento_ids: list[int] = Field(min_length=1)
    observaciones: str = Field(default="", max_length=500)


# ------------------------------------------------------------------------------
# 1. ASIGNACIÓN MASIVA / INDIVIDUAL DE REPUESTOS REQUERIDOS
# ------------------------------------------------------------------------------


@enrutador.post("/repuestos-requeridos/lote", status_code=status.HTTP_201_CREATED)
def asignar_repuestos_en_lote(
    datos: RepuestosLoteEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_REPUESTOS_COMPRA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    origen = (datos.origen or OrigenRepuestoRequerido.LOGISTICA.value).strip().upper()
    if origen not in ORIGENES_VALIDOS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Origen inválido '{origen}'. Valores permitidos: {', '.join(sorted(ORIGENES_VALIDOS))}.",
        )

    # Validar catálogo de categorías y prioridades
    repuestos_norm: list[dict[str, Any]] = []
    for rep in datos.repuestos:
        cat = rep.categoria.strip().upper()
        if cat not in CATEGORIAS_VALIDAS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Categoría inválida '{cat}'. Valores permitidos: {', '.join(sorted(CATEGORIAS_VALIDAS))}.",
            )
        prio = rep.prioridad.strip().upper()
        if prio not in PRIORIDADES_VALIDAS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Prioridad inválida '{prio}'. Valores permitidos: {', '.join(sorted(PRIORIDADES_VALIDAS))}.",
            )
        sku = (rep.sku_componente or "").strip().upper() or None
        desc = rep.descripcion_repuesto.strip()
        repuestos_norm.append(
            {
                "categoria": cat,
                "sku_componente": sku,
                "descripcion_repuesto": desc,
                "cantidad": int(rep.cantidad),
                "prioridad": prio,
                "observaciones": (rep.observaciones or "").strip(),
            }
        )

    # Resolver equipos objetivo por selección directa (IDs o seriales) o por filtros
    if datos.equipo_ids:
        ids_int: list[int] = []
        seriales_str: list[str] = []
        for item in datos.equipo_ids:
            if isinstance(item, int):
                ids_int.append(item)
            else:
                s = str(item).strip()
                if s.isdigit():
                    ids_int.append(int(s))
                elif s:
                    seriales_str.append(s.upper())
        condiciones = []
        if ids_int:
            condiciones.append(Equipo.id.in_(ids_int))
        if seriales_str:
            condiciones.append(func.upper(Equipo.serial).in_(seriales_str))
        if not condiciones:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Debes indicar al menos un equipo válido (ID o serial).",
            )
        equipos = bd.query(Equipo).filter(or_(*condiciones)).order_by(Equipo.id.asc()).all()
    else:
        if not any([datos.marca, datos.modelo, datos.sub_almacen, datos.estado_equipo]):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Debes enviar equipo_ids o al menos un filtro (marca, modelo, sub_almacen o estado_equipo).",
            )
        q = bd.query(Equipo).filter(Equipo.estado != EstadoEquipo.VENDIDO.value)
        if datos.marca and datos.marca.strip():
            q = q.filter(Equipo.marca.ilike(f"%{datos.marca.strip()}%"))
        if datos.modelo and datos.modelo.strip():
            q = q.filter(Equipo.modelo.ilike(f"%{datos.modelo.strip()}%"))
        if datos.sub_almacen and datos.sub_almacen.strip():
            q = q.filter(func.upper(Equipo.sub_almacen) == datos.sub_almacen.strip().upper())
        if datos.estado_equipo and datos.estado_equipo.strip():
            q = q.filter(func.upper(Equipo.estado) == datos.estado_equipo.strip().upper())
        q = q.order_by(Equipo.id.asc())
        if datos.limite_cantidad:
            q = q.limit(int(datos.limite_cantidad))
        equipos = q.all()

    if not equipos:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No se encontraron equipos que coincidan con la selección o filtros indicados.",
        )

    eq_ids = [eq.id for eq in equipos]
    existentes_pendientes = (
        bd.query(EquipoRepuestoRequerido)
        .filter(
            EquipoRepuestoRequerido.equipo_id.in_(eq_ids),
            EquipoRepuestoRequerido.estado == EstadoRepuestoRequerido.PENDIENTE.value,
        )
        .all()
    )

    claves_existentes: set[tuple[int, str, str, str]] = set()
    for ex in existentes_pendientes:
        sku_ex = (ex.sku_componente or "").strip().upper()
        desc_ex = "" if sku_ex else (ex.descripcion_repuesto or "").strip().lower()
        claves_existentes.add((ex.equipo_id, ex.categoria.upper(), sku_ex, desc_ex))

    creados_objs: list[EquipoRepuestoRequerido] = []
    duplicados_omitidos = 0

    for eq in equipos:
        for rep in repuestos_norm:
            sku_k = rep["sku_componente"] or ""
            desc_k = "" if sku_k else rep["descripcion_repuesto"].lower()
            llave = (eq.id, rep["categoria"], sku_k, desc_k)
            if llave in claves_existentes:
                duplicados_omitidos += 1
                continue
            claves_existentes.add(llave)
            nuevo = EquipoRepuestoRequerido(
                equipo_id=eq.id,
                serial=eq.serial,
                origen=origen,
                sku_componente=rep["sku_componente"],
                categoria=rep["categoria"],
                descripcion_repuesto=rep["descripcion_repuesto"],
                cantidad=rep["cantidad"],
                prioridad=rep["prioridad"],
                estado=EstadoRepuestoRequerido.PENDIENTE.value,
                observaciones=rep["observaciones"],
                created_by=usuario_actual.id,
            )
            bd.add(nuevo)
            creados_objs.append(nuevo)

    bd.commit()
    for obj in creados_objs:
        bd.refresh(obj)

    return {
        "creados": len(creados_objs),
        "duplicados_omitidos": duplicados_omitidos,
        "equipos_procesados": len(equipos),
        "ids_creados": [obj.id for obj in creados_objs],
        "seriales_procesados": [eq.serial for eq in equipos],
    }


@enrutador.delete("/repuestos-requeridos/{requerimiento_id}")
def cancelar_repuesto_requerido(
    requerimiento_id: int,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_REPUESTOS_COMPRA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    req = bd.query(EquipoRepuestoRequerido).filter(EquipoRepuestoRequerido.id == requerimiento_id).first()
    if not req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Requerimiento no encontrado.")
    if req.estado != EstadoRepuestoRequerido.PENDIENTE.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Solo se pueden cancelar requerimientos en estado PENDIENTE (actual: {req.estado}).",
        )
    req.estado = EstadoRepuestoRequerido.CANCELADO.value
    bd.commit()
    return {"id": req.id, "estado": req.estado}


# ------------------------------------------------------------------------------
# 2. CONSOLIDACIÓN CON CRUCE DE STOCK VIVO EN ALM-01 GUAPARO
# ------------------------------------------------------------------------------


@enrutador.get("/repuestos-requeridos/consolidado")
def obtener_consolidado_repuestos(
    origen: str = Query(default="TODOS", description="TODOS | LOGISTICA | TALLER"),
    modelo: str | None = Query(default=None),
    categoria: str | None = Query(default=None),
    solo_con_deficit: bool = Query(default=False),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_REPUESTOS_COMPRA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    q = (
        bd.query(EquipoRepuestoRequerido)
        .options(joinedload(EquipoRepuestoRequerido.equipo))
        .filter(EquipoRepuestoRequerido.estado == EstadoRepuestoRequerido.PENDIENTE.value)
    )
    origen_norm = (origen or "TODOS").strip().upper()
    if origen_norm != "TODOS":
        if origen_norm not in ORIGENES_VALIDOS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Origen inválido '{origen_norm}'.",
            )
        q = q.filter(EquipoRepuestoRequerido.origen == origen_norm)

    if categoria and categoria.strip() and categoria.strip().upper() != "TODOS":
        q = q.filter(EquipoRepuestoRequerido.categoria == categoria.strip().upper())

    if modelo and modelo.strip():
        pat = f"%{modelo.strip()}%"
        q = q.join(Equipo, Equipo.id == EquipoRepuestoRequerido.equipo_id).filter(
            or_(Equipo.modelo.ilike(pat), Equipo.marca.ilike(pat))
        )

    registros = q.order_by(EquipoRepuestoRequerido.id.asc()).all()
    incluir_costos = _puede_ver_costo(usuario_actual)
    items, resumen = _consolidar_registros(bd, registros, incluir_costos=incluir_costos)

    if solo_con_deficit:
        items = [it for it in items if it["cantidad_a_comprar"] > 0]
        total_req = sum(it["cantidad_requerida"] for it in items)
        total_comp = sum(it["cantidad_a_comprar"] for it in items)
        costo_sum = sum(
            (Decimal(str(it["subtotal_estimado_compra_usd"] or 0)) for it in items),
            Decimal("0.00"),
        )
        resumen = {
            "total_items": len(items),
            "total_unidades_requeridas": total_req,
            "total_unidades_a_comprar": total_comp,
            "costo_estimado_usd": float(_q2(costo_sum)) if incluir_costos else None,
        }
    else:
        resumen.pop("_costo_estimado_decimal", None)

    return {"items": items, "resumen": resumen}


# ------------------------------------------------------------------------------
# 3. CUBRIR CON STOCK INTERNO DE GUAPARO (CREAR REQUISICIÓN INTERNA REQ-*)
# ------------------------------------------------------------------------------


@enrutador.post("/repuestos-requeridos/cubrir-con-stock", status_code=status.HTTP_201_CREATED)
def cubrir_repuestos_con_stock_guaparo(
    datos: CubrirConStockEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_REPUESTOS_COMPRA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Cuando un repuesto requerido tiene stock suficiente en ALM-01 Componentes (Neto a Comprar = 0),
    genera una Requisición Interna a Guaparo (REQ-YYYYMMDD-NNN en estado PENDIENTE_APROBACION)
    y marca los requerimientos como CUBIERTO_CON_STOCK. No altera Balance General.
    """
    reqs = (
        bd.query(EquipoRepuestoRequerido)
        .options(joinedload(EquipoRepuestoRequerido.equipo))
        .filter(
            EquipoRepuestoRequerido.id.in_(datos.requerimiento_ids),
            EquipoRepuestoRequerido.estado == EstadoRepuestoRequerido.PENDIENTE.value,
        )
        .all()
    )
    if not reqs:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No se encontraron requerimientos PENDIENTE para cubrir con stock.",
        )

    sin_sku = [r.serial for r in reqs if not (r.sku_componente or "").strip()]
    if sin_sku:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Los requerimientos deben tener un SKU de catálogo asignado para solicitar a Guaparo (seriales sin SKU: {', '.join(sin_sku[:5])}).",
        )

    alm = obtener_almacen_guaparo(bd)
    skus = {(r.sku_componente or "").strip().upper() for r in reqs}
    stock_map, costo_map = _obtener_stock_y_costo_guaparo(bd, alm.id if alm else None, skus)

    # Validar suficiencia de stock por SKU
    demanda_sku: dict[str, int] = {}
    for r in reqs:
        k = (r.sku_componente or "").strip().upper()
        demanda_sku[k] = demanda_sku.get(k, 0) + int(r.cantidad or 1)
    for k, cant in demanda_sku.items():
        if stock_map.get(k, 0) < cant:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Stock insuficiente en ALM-01 Componentes para '{k}' (disponible: {stock_map.get(k, 0)}, requerido: {cant}).",
            )

    fecha_op = obtener_fecha_hoy()
    codigo_req = _generar_codigo_req(bd, fecha_op)
    req_interna = RequisicionComponente(
        codigo=codigo_req,
        tecnico_id=usuario_actual.id,
        estado=EstadoRequisicionComponente.PENDIENTE_APROBACION.value,
        observaciones=(datos.observaciones or "Generada desde Consolidado de Repuestos Requeridos").strip(),
    )
    bd.add(req_interna)
    bd.flush()

    for r in reqs:
        sku_k = (r.sku_componente or "").strip().upper()
        bd.add(
            RequisicionComponenteItem(
                requisicion_id=req_interna.id,
                equipo_id=r.equipo_id,
                serial=r.serial,
                sku_componente=sku_k,
                cantidad=int(r.cantidad or 1),
                costo_unitario_usd=costo_map.get(sku_k, Decimal("0.00")),
                estado_item=EstadoRequisicionItem.SOLICITADO.value,
            )
        )
        r.estado = EstadoRepuestoRequerido.CUBIERTO_CON_STOCK.value

    bd.commit()
    return {
        "requisicion_interna_id": req_interna.id,
        "codigo_requisicion_interna": req_interna.codigo,
        "requerimientos_cubiertos": len(reqs),
    }


# ------------------------------------------------------------------------------
# 4. GENERAR Y LISTAR DOCUMENTOS DE REQUISICIÓN DE COMPRA (RQC-YYYYMMDD-NNN)
# ------------------------------------------------------------------------------


def _serializar_rqc(rqc: RequisicionCompraRepuesto, incluir_costos: bool) -> dict[str, Any]:
    return {
        "id": rqc.id,
        "codigo": rqc.codigo,
        "estado": rqc.estado,
        "total_items": int(rqc.total_items or 0),
        "total_unidades_requeridas": int(rqc.total_unidades_requeridas or 0),
        "total_unidades_a_comprar": int(rqc.total_unidades_a_comprar or 0),
        "costo_estimado_usd": float(_q2(rqc.costo_estimado_usd)) if incluir_costos else None,
        "notas": rqc.notas or "",
        "created_by": rqc.created_by,
        "creado_por_nombre": rqc.creador.nombre if rqc.creador else None,
        "created_at": rqc.created_at.isoformat() if rqc.created_at else None,
    }


@enrutador.get("/requisiciones-compra")
def listar_requisiciones_compra(
    estado: str | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_REPUESTOS_COMPRA)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    q = bd.query(RequisicionCompraRepuesto).options(joinedload(RequisicionCompraRepuesto.creador))
    if estado and estado.strip():
        q = q.filter(RequisicionCompraRepuesto.estado == estado.strip().upper())
    filas = q.order_by(RequisicionCompraRepuesto.id.desc()).limit(100).all()
    incluir_costos = _puede_ver_costo(usuario_actual)
    return [_serializar_rqc(r, incluir_costos) for r in filas]


@enrutador.post("/requisiciones-compra", status_code=status.HTTP_201_CREATED)
def generar_requisicion_compra(
    datos: CrearRequisicionCompraEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_REPUESTOS_COMPRA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    estado_rqc = (datos.estado or EstadoRequisicionCompra.BORRADOR.value).strip().upper()
    if estado_rqc not in ESTADOS_RQC_VALIDOS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Estado inválido '{estado_rqc}'.",
        )

    q = (
        bd.query(EquipoRepuestoRequerido)
        .options(joinedload(EquipoRepuestoRequerido.equipo))
        .filter(EquipoRepuestoRequerido.estado == EstadoRepuestoRequerido.PENDIENTE.value)
    )
    if datos.requerimiento_ids:
        q = q.filter(EquipoRepuestoRequerido.id.in_(datos.requerimiento_ids))
        seleccionados = q.all()
    else:
        todos_pendientes = q.all()
        grupos_todos, _ = _consolidar_registros(bd, todos_pendientes, incluir_costos=True)
        ids_con_deficit: set[int] = set()
        for g in grupos_todos:
            if g["cantidad_a_comprar"] > 0:
                ids_con_deficit.update(g["requerimiento_ids"])
        seleccionados = [r for r in todos_pendientes if r.id in ids_con_deficit]

    if not seleccionados:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No hay requerimientos PENDIENTE con déficit de compra para generar la Requisición de Compra.",
        )

    grupos, resumen = _consolidar_registros(bd, seleccionados, incluir_costos=True)
    fecha_op = obtener_fecha_hoy()
    codigo = _generar_codigo_rqc(bd, fecha_op)

    rqc = RequisicionCompraRepuesto(
        codigo=codigo,
        estado=estado_rqc,
        total_items=int(resumen["total_items"]),
        total_unidades_requeridas=int(resumen["total_unidades_requeridas"]),
        total_unidades_a_comprar=int(resumen["total_unidades_a_comprar"]),
        costo_estimado_usd=resumen["_costo_estimado_decimal"],
        notas=(datos.notas or "").strip(),
        created_by=usuario_actual.id,
    )
    bd.add(rqc)
    bd.flush()

    for r in seleccionados:
        r.estado = EstadoRepuestoRequerido.EN_REQUISICION_COMPRA.value
        r.requisicion_compra_id = rqc.id

    bd.commit()
    bd.refresh(rqc)

    incluir_costos = _puede_ver_costo(usuario_actual)
    salida = _serializar_rqc(rqc, incluir_costos)
    if not incluir_costos:
        for g in grupos:
            g["costo_unitario_ref_usd"] = None
            g["subtotal_estimado_compra_usd"] = None
    salida["items_consolidados"] = grupos
    salida["requerimientos_vinculados"] = len(seleccionados)
    return salida


@enrutador.patch("/requisiciones-compra/{rqc_id}/estado")
def actualizar_estado_requisicion_compra(
    rqc_id: int,
    datos: ActualizarEstadoRqcEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_REPUESTOS_COMPRA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    rqc = bd.query(RequisicionCompraRepuesto).filter(RequisicionCompraRepuesto.id == rqc_id).first()
    if not rqc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Requisición de compra no encontrada.")
    nuevo = datos.estado.strip().upper()
    if nuevo not in ESTADOS_RQC_VALIDOS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Estado inválido '{nuevo}'.")

    rqc.estado = nuevo
    if datos.notas is not None:
        rqc.notas = datos.notas.strip()

    if nuevo == EstadoRequisicionCompra.ANULADA.value:
        for req in rqc.requerimientos:
            if req.estado == EstadoRepuestoRequerido.EN_REQUISICION_COMPRA.value:
                req.estado = EstadoRepuestoRequerido.PENDIENTE.value
                req.requisicion_compra_id = None
    elif nuevo == EstadoRequisicionCompra.CERRADA.value:
        for req in rqc.requerimientos:
            if req.estado == EstadoRepuestoRequerido.EN_REQUISICION_COMPRA.value:
                req.estado = EstadoRepuestoRequerido.RECIBIDO.value

    bd.commit()
    bd.refresh(rqc)
    return _serializar_rqc(rqc, _puede_ver_costo(usuario_actual))


# ------------------------------------------------------------------------------
# 5. EXPORTACIÓN EXCEL Y PDF (RESUMEN CONSOLIDADO + ANEXO DE TRAZABILIDAD)
# ------------------------------------------------------------------------------


@enrutador.get("/requisiciones-compra/{rqc_id}/exportar")
def exportar_requisicion_compra(
    rqc_id: int,
    formato: str = Query(default="excel", pattern="^(excel|pdf)$"),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_REPUESTOS_COMPRA)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    rqc = (
        bd.query(RequisicionCompraRepuesto)
        .options(
            joinedload(RequisicionCompraRepuesto.creador),
            joinedload(RequisicionCompraRepuesto.requerimientos).joinedload(EquipoRepuestoRequerido.equipo),
        )
        .filter(RequisicionCompraRepuesto.id == rqc_id)
        .first()
    )
    if not rqc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Requisición de compra no encontrada.")

    incluir_costos = _puede_ver_costo(usuario_actual)
    grupos, _ = _consolidar_registros(bd, list(rqc.requerimientos), incluir_costos=incluir_costos)
    from app.utils.timezone import format_datetime_caracas

    fecha_str = format_datetime_caracas(rqc.created_at) if rqc.created_at else str(obtener_fecha_hoy())

    if formato == "excel":
        wb = Workbook()
        navy_fill = PatternFill(start_color="003566", end_color="003566", fill_type="solid")
        sub_fill = PatternFill(start_color="EDF3FA", end_color="EDF3FA", fill_type="solid")
        white_font = Font(color="FFFFFF", bold=True, size=10)
        bold_font = Font(bold=True, size=10)

        # Hoja 1: Resumen Consolidado
        ws1 = wb.active
        ws1.title = "Resumen Compra"
        ws1["A1"] = f"REQUISICIÓN DE COMPRA DE REPUESTOS — {rqc.codigo}"
        ws1["A1"].font = Font(bold=True, size=13, color="003566")
        ws1["A2"] = f"Fecha: {fecha_str} | Estado: {rqc.estado} | Solicitado por: {rqc.creador.nombre if rqc.creador else 'Sistema'}"
        ws1["A3"] = f"Notas: {rqc.notas or '—'}"

        headers_1 = ["SKU", "Categoría", "Descripción del Repuesto", "Equipos", "Requerido", "En Stock Guaparo", "Neto a Comprar"]
        if incluir_costos:
            headers_1.extend(["Costo Ref. (USD)", "Subtotal Est. (USD)"])

        fila_hdr = 5
        for col_idx, h in enumerate(headers_1, start=1):
            celda = ws1.cell(row=fila_hdr, column=col_idx, value=h)
            celda.fill = navy_fill
            celda.font = white_font
            celda.alignment = Alignment(horizontal="center", vertical="center")

        fila = fila_hdr + 1
        for g in grupos:
            valores = [
                g["sku_componente"] or "SIN-SKU",
                g["categoria"],
                g["descripcion_repuesto"],
                g["total_equipos"],
                g["cantidad_requerida"],
                g["stock_disponible_guaparo"],
                g["cantidad_a_comprar"],
            ]
            if incluir_costos:
                valores.extend([g["costo_unitario_ref_usd"] or 0.0, g["subtotal_estimado_compra_usd"] or 0.0])
            for c_idx, val in enumerate(valores, start=1):
                cell = ws1.cell(row=fila, column=c_idx, value=val)
                if c_idx == 7:
                    cell.font = bold_font
            fila += 1

        # Fila totales
        ws1.cell(row=fila, column=3, value="TOTALES").font = bold_font
        ws1.cell(row=fila, column=5, value=rqc.total_unidades_requeridas).font = bold_font
        ws1.cell(row=fila, column=7, value=rqc.total_unidades_a_comprar).font = bold_font
        if incluir_costos:
            ws1.cell(row=fila, column=9, value=float(_q2(rqc.costo_estimado_usd))).font = bold_font
        for c_idx in range(1, len(headers_1) + 1):
            ws1.cell(row=fila, column=c_idx).fill = sub_fill

        for col_idx in range(1, len(headers_1) + 1):
            ws1.column_dimensions[get_column_letter(col_idx)].width = 20 if col_idx != 3 else 36

        # Hoja 2: Anexo de Trazabilidad por Serial
        ws2 = wb.create_sheet(title="Anexo Seriales")
        ws2["A1"] = f"ANEXO DE TRAZABILIDAD POR SERIAL — {rqc.codigo}"
        ws2["A1"].font = Font(bold=True, size=12, color="003566")
        headers_2 = ["SKU", "Categoría", "Repuesto", "Serial", "Marca", "Modelo", "Cantidad", "Prioridad", "Origen", "Observaciones"]
        for col_idx, h in enumerate(headers_2, start=1):
            celda = ws2.cell(row=3, column=col_idx, value=h)
            celda.fill = navy_fill
            celda.font = white_font
            celda.alignment = Alignment(horizontal="center")

        f2 = 4
        for g in grupos:
            for s in g["seriales_afectados"]:
                vals = [
                    g["sku_componente"] or "SIN-SKU",
                    g["categoria"],
                    g["descripcion_repuesto"],
                    s["serial"],
                    s["marca"],
                    s["modelo"],
                    s["cantidad"],
                    s["prioridad"],
                    s["origen"],
                    s["observaciones"],
                ]
                for c_idx, val in enumerate(vals, start=1):
                    ws2.cell(row=f2, column=c_idx, value=val)
                f2 += 1
        for col_idx in range(1, len(headers_2) + 1):
            ws2.column_dimensions[get_column_letter(col_idx)].width = 18 if col_idx not in (3, 6, 10) else 28

        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return Response(
            content=buf.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{rqc.codigo}.xlsx"'},
        )

    # Formato PDF
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=letter)

    def _nueva_pagina(subtitulo: str) -> float:
        return dibujar_encabezado_y_marca_agua_alfa(
            pdf,
            f"REQUISICIÓN DE COMPRA {rqc.codigo}",
            subtitulo,
        )

    y = _nueva_pagina(f"Fecha: {fecha_str} | Estado: {rqc.estado} | Solicitante: {rqc.creador.nombre if rqc.creador else 'Sistema'}")

    pdf.setFont("Helvetica-Bold", 10)
    pdf.drawString(40, y, "1. RESUMEN CONSOLIDADO DE PIEZAS A COMPRAR")
    y -= 16
    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawString(40, y, "SKU")
    pdf.drawString(125, y, "CAT.")
    pdf.drawString(185, y, "DESCRIPCIÓN")
    pdf.drawRightString(410, y, "REQ.")
    pdf.drawRightString(465, y, "STOCK")
    pdf.drawRightString(530, y, "A COMPRAR")
    if incluir_costos:
        pdf.drawRightString(580, y, "EST. USD")
    y -= 5
    pdf.line(40, y, 580, y)
    y -= 13

    pdf.setFont("Helvetica", 8)
    for g in grupos:
        if y < 70:
            pdf.showPage()
            y = _nueva_pagina("Continuación — Resumen Consolidado")
            pdf.setFont("Helvetica", 8)
        pdf.drawString(40, y, (g["sku_componente"] or "SIN-SKU")[:16])
        pdf.drawString(125, y, g["categoria"][:10])
        pdf.drawString(185, y, g["descripcion_repuesto"][:38])
        pdf.drawRightString(410, y, str(g["cantidad_requerida"]))
        pdf.drawRightString(465, y, str(g["stock_disponible_guaparo"]))
        pdf.setFont("Helvetica-Bold", 8)
        pdf.drawRightString(530, y, str(g["cantidad_a_comprar"]))
        pdf.setFont("Helvetica", 8)
        if incluir_costos:
            pdf.drawRightString(580, y, f"${float(g['subtotal_estimado_compra_usd'] or 0):,.2f}")
        y -= 13

    y -= 6
    pdf.line(40, y, 580, y)
    y -= 14
    pdf.setFont("Helvetica-Bold", 9)
    pdf.drawString(40, y, f"TOTALES — Ítems: {rqc.total_items} | Requerido: {rqc.total_unidades_requeridas} | Neto a Comprar: {rqc.total_unidades_a_comprar}")
    if incluir_costos:
        pdf.drawRightString(580, y, f"Est. Ref.: ${float(_q2(rqc.costo_estimado_usd)):,.2f}")
    y -= 24

    # Sección 2: Anexo de Trazabilidad
    if y < 120:
        pdf.showPage()
        y = _nueva_pagina("Anexo de Trazabilidad por Serial")

    pdf.setFont("Helvetica-Bold", 10)
    pdf.drawString(40, y, "2. ANEXO DE TRAZABILIDAD (EQUIPOS / SERIALES AFECTADOS)")
    y -= 16
    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawString(40, y, "SERIAL")
    pdf.drawString(130, y, "MODELO")
    pdf.drawString(270, y, "REPUESTO / SKU")
    pdf.drawRightString(475, y, "CANT.")
    pdf.drawString(490, y, "ORIGEN / PRIO.")
    y -= 5
    pdf.line(40, y, 580, y)
    y -= 13

    pdf.setFont("Helvetica", 8)
    for g in grupos:
        etiqueta_rep = f"{g['sku_componente']} - {g['descripcion_repuesto']}" if g["sku_componente"] else g["descripcion_repuesto"]
        for s in g["seriales_afectados"]:
            if y < 60:
                pdf.showPage()
                y = _nueva_pagina("Continuación — Anexo de Trazabilidad")
                pdf.setFont("Helvetica", 8)
            pdf.drawString(40, y, str(s["serial"])[:16])
            pdf.drawString(130, y, f"{s['marca']} {s['modelo']}".strip()[:26])
            pdf.drawString(270, y, etiqueta_rep[:36])
            pdf.drawRightString(475, y, str(s["cantidad"]))
            pdf.drawString(490, y, f"{s['origen']}/{s['prioridad']}")
            y -= 12

    pdf.save()
    buf.seek(0)
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{rqc.codigo}.pdf"'},
    )
