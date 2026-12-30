from __future__ import annotations

import calendar
import io
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import RolUsuario, Sucursal, TasaDiaria, TipoArticulo, Usuario
from app.modelos_comisiones_st import PagoComisionServicioTecnico
from app.modelos_finanzas import (
    ConfiguracionAlertas,
    EstadoComision,
    EstadoVenta,
    EstadoVerificacionPago,
    InstrumentoFinanciero,
    MonedaInstrumento,
    OrigenVenta,
    Pago,
    TipoDocumentoPago,
    TipoMovimientoPago,
    Venta,
    VentaDetalle,
)
from app.modelos_logistica import HistorialEstadoEquipo
from app.modelos_taller import (
    CasoPostventa,
    EstadoCasoPostventa,
    EstadoOrdenRecepcion,
    OrdenRecepcionTecnica,
    Preparacion,
    ResultadoPreparacion,
    TipoCasoPostventa,
    TipoOrdenRecepcion,
)
from app.rutas.comisiones_servicio_tecnico import (
    NOTA_REGLA_PROMO,
    PORCENTAJE_TECNICO_ST,
    ROLES_GESTION_COMISIONES_ST,
    ROLES_LIQUIDACION_ST,
    _costo_repuestos_json,
    _obtener_recargo_vigente_pct,
    _porcentaje_asesor_st,
    _rango_quincena_actual,
    _revertir_regular_a_promo,
)
from app.rutas.tasas import obtener_fecha_hoy
from app.rutas.ventas import redondear_usd
from app.seguridad import obtener_usuario_actual

enrutador = APIRouter(
    prefix="/api/comisiones/quincenal",
    tags=["Comisiones Quincenales Unificadas (Asesores y Técnicos)"],
)

ESTADOS_EQUIPO_EXCLUIDOS_PREP = {
    "POR_INCIDENCIA",
    "INCIDENCIA",
    "HOSPITAL",
    "CEMENTERIO",
    "DEFECTUOSO",
}
SUBALMACENES_EXCLUIDOS_PREP = {"INCIDENCIAS", "CEMENTERIO"}


def _exigir_gestion(usuario: Usuario) -> None:
    if usuario.rol not in ROLES_GESTION_COMISIONES_ST:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso restringido a Dirección, Administración o Gerencia.",
        )


def _porcentaje_venta_tecnico(usuario: Usuario) -> Decimal:
    pct_pas = Decimal(str(getattr(usuario, "comision_pasillo_pct", 0) or 0))
    if pct_pas > Decimal("0"):
        return pct_pas.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return Decimal("2.00")


def _normalizar_texto_nombre(texto: str) -> str:
    s = unicodedata.normalize("NFKD", (texto or "").strip().lower())
    return "".join(ch for ch in s if not unicodedata.combining(ch))


def _obtener_tarifa_preparacion_usd(bd: Session) -> Decimal:
    cfg = bd.query(ConfiguracionAlertas).first()
    if cfg is not None and getattr(cfg, "tarifa_preparacion_usd", None) is not None:
        return Decimal(str(cfg.tarifa_preparacion_usd)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return Decimal("1.00")


def _extraer_nombre_tecnico_nota(nota: str) -> str:
    if not nota:
        return ""
    m1 = re.search(r"t[eé]cnico:\s*([^·|\n]+)", nota, flags=re.IGNORECASE)
    if m1:
        return m1.group(1).strip()
    m2 = re.search(r"preparaci[oó]n\s+finalizada\s+por\s+([^:·|\n]+)", nota, flags=re.IGNORECASE)
    if m2:
        return m2.group(1).strip()
    return ""


def _resolver_usuario_por_nombre(nombre_raw: str, usuarios_map: dict[int, Usuario]) -> Usuario | None:
    clave = _normalizar_texto_nombre(nombre_raw)
    if not clave:
        return None
    # 1. Coincidencia exacta
    for u in usuarios_map.values():
        if _normalizar_texto_nombre(u.nombre) == clave:
            return u
    # 2. Coincidencia parcial priorizando rol TECNICO
    candidatos = sorted(
        usuarios_map.values(),
        key=lambda u: (0 if u.rol == RolUsuario.TECNICO.value else 1, 0 if u.activo else 1, u.id),
    )
    for u in candidatos:
        nom_u = _normalizar_texto_nombre(u.nombre)
        if not nom_u:
            continue
        if clave in nom_u or nom_u in clave:
            return u
    return None


def _recolectar_asesores(
    bd: Session,
    fecha_desde: date,
    fecha_hasta: date,
    asesor_id: int | None = None,
    sucursal_id: int | None = None,
    estado_pago_filtro: str = "PENDIENTE_PAGO",
) -> dict[str, Any]:
    usuarios_map = {
        u.id: u
        for u in bd.query(Usuario).options(joinedload(Usuario.sucursal)).all()
    }
    sucursales_map = {s.id: s.nombre for s in bd.query(Sucursal).all()}
    pagos_map = {
        (p.origen_tipo, p.origen_id, p.empleado_id, p.rol_comision): p
        for p in bd.query(PagoComisionServicioTecnico)
        .filter(PagoComisionServicioTecnico.rol_comision == "ASESOR")
        .all()
    }
    recargo_vigente = _obtener_recargo_vigente_pct(bd)

    detalle: list[dict[str, Any]] = []

    def _add(
        origen_tipo: str,
        origen_id: int,
        tipo_op: str,
        fecha_op: date,
        codigo_doc: str,
        cliente_equipo: str,
        suc_id: int | None,
        emp_id: int,
        monto_cobrado: Decimal,
        base_promo: Decimal,
        pct: Decimal,
        es_pagada_legacy: bool = False,
        es_ref: bool = False,
    ) -> None:
        if emp_id not in usuarios_map:
            return
        u = usuarios_map[emp_id]
        # Si no se filtró por asesor_id específico, excluir técnicos puros de la pestaña Asesores
        if asesor_id is None and u.rol == RolUsuario.TECNICO.value:
            return
        if asesor_id is not None and emp_id != asesor_id:
            return
        if sucursal_id is not None and suc_id != sucursal_id:
            return
        if base_promo <= Decimal("0.00") or pct <= Decimal("0.00"):
            return

        comision = (base_promo * pct / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if comision <= Decimal("0.00"):
            return

        pago_prev = pagos_map.get((origen_tipo, origen_id, emp_id, "ASESOR"))
        estado_p = "PAGADA" if (pago_prev is not None or es_pagada_legacy) else "PENDIENTE_PAGO"
        if estado_pago_filtro != "TODAS" and estado_p != estado_pago_filtro:
            return

        suc_nom = (
            sucursales_map.get(suc_id, "")
            if suc_id is not None
            else (u.sucursal.nombre if u.sucursal else "Sin sucursal")
        )
        detalle.append(
            {
                "origen_tipo": origen_tipo,
                "origen_id": origen_id,
                "tipo": tipo_op,  # VENTA | SERVICIO_TECNICO
                "fecha": fecha_op.isoformat(),
                "codigo": codigo_doc,
                "cliente_equipo": cliente_equipo,
                "sucursal_id": suc_id,
                "sucursal": suc_nom or "Sin sucursal",
                "empleado_id": emp_id,
                "empleado_nombre": u.nombre,
                "monto_cobrado_usd": redondear_usd(monto_cobrado),
                "base_precio_promo_usd": redondear_usd(base_promo),
                "es_promo_referencial": es_ref,
                "porcentaje": float(pct),
                "comision_usd": redondear_usd(comision),
                "estado_pago": estado_p,
                "fecha_pago": pago_prev.fecha_pago.isoformat() if pago_prev else None,
            }
        )

    # 1. Ventas POS (CUADRADA) -> separa líneas de productos (VENTA) y líneas de servicio (SERVICIO_TECNICO)
    ventas = (
        bd.query(Venta)
        .options(
            joinedload(Venta.cliente),
            joinedload(Venta.detalles).joinedload(VentaDetalle.articulo),
        )
        .filter(
            Venta.estado == EstadoVenta.CUADRADA.value,
            Venta.asesor_id.isnot(None),
            Venta.fecha >= fecha_desde,
            Venta.fecha <= fecha_hasta,
        )
        .order_by(Venta.fecha.desc(), Venta.id.desc())
        .all()
    )

    for v in ventas:
        if v.asesor_id is None or v.asesor_id not in usuarios_map:
            continue
        u = usuarios_map[v.asesor_id]
        origen_vta = getattr(v, "origen_venta", OrigenVenta.PASILLO.value) or OrigenVenta.PASILLO.value
        pct_as = _porcentaje_asesor_st(u, origen_vta)
        cliente_nom = v.cliente.nombre if v.cliente else "Cliente General"
        est_com_legacy = (getattr(v, "estado_comision", "") or "").upper() == EstadoComision.PAGADA.value

        promo_prod = Decimal("0.00")
        cob_prod = Decimal("0.00")
        descs_prod: list[str] = []

        promo_serv = Decimal("0.00")
        cob_serv = Decimal("0.00")
        descs_serv: list[str] = []

        if not v.detalles:
            promo_prod = Decimal(str(v.total_promo_usd or 0))
            cob_prod = Decimal(str(v.total_regular_usd or 0)) or promo_prod
            descs_prod.append("Venta general")
        else:
            for det in v.detalles:
                es_serv = det.articulo is not None and det.articulo.tipo == TipoArticulo.SERVICIO.value
                sub_p = (Decimal(str(det.precio_promo_usd or 0)) * Decimal(det.cantidad)).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                p_cob_u = (
                    det.precio_pactado_usd
                    if det.precio_pactado_usd is not None and det.precio_pactado_usd > 0
                    else (
                        det.precio_regular_usd
                        if det.precio_regular_usd is not None and det.precio_regular_usd > 0
                        else det.precio_promo_usd
                    )
                )
                sub_c = (Decimal(str(p_cob_u or 0)) * Decimal(det.cantidad)).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                if es_serv:
                    promo_serv += sub_p
                    cob_serv += sub_c
                    descs_serv.append(det.descripcion_servicio or det.descripcion or "Servicio Técnico")
                else:
                    promo_prod += sub_p
                    cob_prod += sub_c
                    descs_prod.append(det.descripcion or (det.articulo.descripcion if det.articulo else "Equipo"))

        if promo_prod > Decimal("0.00"):
            _add(
                origen_tipo="VENTA_PROD",
                origen_id=v.id,
                tipo_op="VENTA",
                fecha_op=v.fecha,
                codigo_doc=v.numero_venta,
                cliente_equipo=f"{cliente_nom} · {', '.join(descs_prod)}"[:160],
                suc_id=v.sucursal_id,
                emp_id=v.asesor_id,
                monto_cobrado=cob_prod,
                base_promo=promo_prod,
                pct=pct_as,
                es_pagada_legacy=est_com_legacy,
            )

        if promo_serv > Decimal("0.00"):
            _add(
                origen_tipo="VENTA_ST",
                origen_id=v.id,
                tipo_op="SERVICIO_TECNICO",
                fecha_op=v.fecha,
                codigo_doc=v.numero_venta,
                cliente_equipo=f"{cliente_nom} · {', '.join(descs_serv)}"[:160],
                suc_id=v.sucursal_id,
                emp_id=v.asesor_id,
                monto_cobrado=cob_serv,
                base_promo=promo_serv,
                pct=pct_as,
            )

    # 2. Órdenes de Recepción Técnica de Servicio Técnico (RESUELTO_ENTREGADO)
    ordenes_st = (
        bd.query(OrdenRecepcionTecnica)
        .filter(
            OrdenRecepcionTecnica.tipo_orden == TipoOrdenRecepcion.SERVICIO_TECNICO.value,
            OrdenRecepcionTecnica.estado == EstadoOrdenRecepcion.RESUELTO_ENTREGADO.value,
        )
        .all()
    )
    for o in ordenes_st:
        if o.recibido_por_id is None or o.recibido_por_id == o.tecnico_asignado_id:
            continue
        dt_ref = o.fecha_resolucion or o.fecha_recepcion
        if dt_ref is None:
            continue
        f_cierre = dt_ref.date() if isinstance(dt_ref, datetime) else dt_ref
        if f_cierre < fecha_desde or f_cierre > fecha_hasta:
            continue
        monto_cob = (
            Decimal(str(o.monto_cobrado_usd))
            if getattr(o, "monto_cobrado_usd", None) is not None and Decimal(str(o.monto_cobrado_usd)) > 0
            else Decimal(str(o.monto_pagado_ingreso_usd or 0))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if monto_cob <= Decimal("0.00"):
            continue
        costo_rep = _costo_repuestos_json(o.repuestos_usados_json)
        if getattr(o, "precio_promo_usd", None) is not None and Decimal(str(o.precio_promo_usd)) > 0:
            base_p = max(Decimal("0.00"), Decimal(str(o.precio_promo_usd)) - costo_rep)
            es_ref = False
        else:
            base_p = max(Decimal("0.00"), _revertir_regular_a_promo(monto_cob, recargo_vigente) - costo_rep)
            es_ref = True
        if base_p <= Decimal("0.00"):
            continue
        u_as = usuarios_map.get(o.recibido_por_id)
        pct_as = _porcentaje_asesor_st(u_as, OrigenVenta.PASILLO.value)
        _add(
            origen_tipo="ORDEN_ST",
            origen_id=o.id,
            tipo_op="SERVICIO_TECNICO",
            fecha_op=f_cierre,
            codigo_doc=o.codigo,
            cliente_equipo=f"{o.cliente_nombre} · {o.marca} {o.modelo}".strip()[:160],
            suc_id=o.sucursal_id,
            emp_id=o.recibido_por_id,
            monto_cobrado=monto_cob,
            base_promo=base_p,
            pct=pct_as,
            es_ref=es_ref,
        )

    # Consolidar por asesor
    agrupado: dict[int, dict[str, Any]] = {}
    for ln in detalle:
        eid = ln["empleado_id"]
        if eid not in agrupado:
            agrupado[eid] = {
                "asesor_id": eid,
                "nombre": ln["empleado_nombre"],
                "sucursal": ln["sucursal"],
                "comision_ventas_usd": Decimal("0.00"),
                "comision_servicio_tecnico_usd": Decimal("0.00"),
                "total_a_pagar_usd": Decimal("0.00"),
                "pendiente_usd": Decimal("0.00"),
                "pagado_usd": Decimal("0.00"),
                "operaciones": 0,
                "estados": set(),
            }
        g = agrupado[eid]
        com_d = Decimal(str(ln["comision_usd"]))
        g["operaciones"] += 1
        if ln["tipo"] == "VENTA":
            g["comision_ventas_usd"] += com_d
        else:
            g["comision_servicio_tecnico_usd"] += com_d
        g["total_a_pagar_usd"] += com_d
        if ln["estado_pago"] == "PAGADA":
            g["pagado_usd"] += com_d
        else:
            g["pendiente_usd"] += com_d
        g["estados"].add(ln["estado_pago"])

    por_asesor = []
    for g in agrupado.values():
        est_s = g["estados"]
        est_lbl = "PAGADA" if est_s == {"PAGADA"} else ("PENDIENTE_PAGO" if est_s == {"PENDIENTE_PAGO"} else "PARCIAL")
        por_asesor.append(
            {
                "asesor_id": g["asesor_id"],
                "nombre": g["nombre"],
                "sucursal": g["sucursal"],
                "operaciones": g["operaciones"],
                "comision_ventas_usd": redondear_usd(g["comision_ventas_usd"]),
                "comision_servicio_tecnico_usd": redondear_usd(g["comision_servicio_tecnico_usd"]),
                "total_a_pagar_usd": redondear_usd(g["total_a_pagar_usd"]),
                "pendiente_usd": redondear_usd(g["pendiente_usd"]),
                "pagado_usd": redondear_usd(g["pagado_usd"]),
                "estado_pago": est_lbl,
            }
        )

    por_asesor.sort(key=lambda x: (-x["total_a_pagar_usd"], x["nombre"]))
    detalle.sort(key=lambda x: (x["fecha"], x["codigo"]), reverse=True)

    tot_ventas = sum((Decimal(str(x["comision_ventas_usd"])) for x in por_asesor), Decimal("0.00"))
    tot_st = sum((Decimal(str(x["comision_servicio_tecnico_usd"])) for x in por_asesor), Decimal("0.00"))

    return {
        "tipo": "ASESORES",
        "fecha_desde": fecha_desde.isoformat(),
        "fecha_hasta": fecha_hasta.isoformat(),
        "estado_pago": estado_pago_filtro,
        "nota_regla_promo": NOTA_REGLA_PROMO,
        "resumen": {
            "total_a_pagar_usd": redondear_usd(tot_ventas + tot_st),
            "subtotal_ventas_usd": redondear_usd(tot_ventas),
            "subtotal_servicio_tecnico_usd": redondear_usd(tot_st),
            "cantidad_operaciones": len(detalle),
            "cantidad_asesores": len(por_asesor),
        },
        "por_asesor": por_asesor,
        "detalle": detalle,
    }


def _recolectar_tecnicos(
    bd: Session,
    fecha_desde: date,
    fecha_hasta: date,
    tecnico_id: int | None = None,
    sucursal_id: int | None = None,
    estado_pago_filtro: str = "PENDIENTE_PAGO",
) -> dict[str, Any]:
    usuarios_map = {
        u.id: u
        for u in bd.query(Usuario).options(joinedload(Usuario.sucursal)).all()
    }
    sucursales_map = {s.id: s.nombre for s in bd.query(Sucursal).all()}
    pagos_map = {
        (p.origen_tipo, p.origen_id, p.empleado_id, p.rol_comision): p
        for p in bd.query(PagoComisionServicioTecnico)
        .filter(PagoComisionServicioTecnico.rol_comision == "TECNICO")
        .all()
    }
    recargo_vigente = _obtener_recargo_vigente_pct(bd)
    tarifa_prep_vigente = _obtener_tarifa_preparacion_usd(bd)
    equipos_tarifa_cero = 0

    detalle: list[dict[str, Any]] = []

    def _add(
        origen_tipo: str,
        origen_id: int,
        tipo_op: str,  # SERVICIO_TECNICO | PREPARACION | VENTA
        fecha_op: date,
        codigo_doc: str,
        cliente_equipo: str,
        suc_id: int | None,
        emp_id: int,
        monto_cobrado: Decimal,
        base_promo: Decimal,
        pct: Decimal,
        comision_fija: Decimal | None = None,
        es_ref: bool = False,
        permitir_cero: bool = False,
    ) -> None:
        if emp_id not in usuarios_map:
            return
        if tecnico_id is not None and emp_id != tecnico_id:
            return
        if sucursal_id is not None and suc_id != sucursal_id:
            return

        if comision_fija is not None:
            comision = comision_fija.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            if base_promo <= Decimal("0.00") or pct <= Decimal("0.00"):
                return
            comision = (base_promo * pct / Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        if comision <= Decimal("0.00") and not permitir_cero:
            return

        pago_prev = pagos_map.get((origen_tipo, origen_id, emp_id, "TECNICO"))
        estado_p = "PAGADA" if pago_prev is not None else "PENDIENTE_PAGO"
        if estado_pago_filtro != "TODAS" and estado_p != estado_pago_filtro:
            return

        u = usuarios_map[emp_id]
        suc_nom = (
            sucursales_map.get(suc_id, "")
            if suc_id is not None
            else (u.sucursal.nombre if u.sucursal else "Sin sucursal")
        )
        detalle.append(
            {
                "origen_tipo": origen_tipo,
                "origen_id": origen_id,
                "tipo": tipo_op,
                "fecha": fecha_op.isoformat(),
                "codigo": codigo_doc,
                "cliente_equipo": cliente_equipo,
                "sucursal_id": suc_id,
                "sucursal": suc_nom or "Sin sucursal",
                "empleado_id": emp_id,
                "empleado_nombre": u.nombre,
                "monto_cobrado_usd": redondear_usd(monto_cobrado),
                "base_precio_promo_usd": redondear_usd(base_promo),
                "es_promo_referencial": es_ref,
                "porcentaje": float(pct),
                "comision_usd": redondear_usd(comision),
                "estado_pago": estado_p,
                "fecha_pago": pago_prev.fecha_pago.isoformat() if pago_prev else None,
            }
        )

    # 1A. Servicio Técnico desde Ventas POS (CUADRADA) -> 50% sobre Precio Promo
    ventas_st = (
        bd.query(Venta)
        .options(
            joinedload(Venta.cliente),
            joinedload(Venta.detalles).joinedload(VentaDetalle.articulo),
        )
        .filter(
            Venta.estado == EstadoVenta.CUADRADA.value,
            Venta.tecnico_id.isnot(None),
            Venta.fecha >= fecha_desde,
            Venta.fecha <= fecha_hasta,
        )
        .all()
    )
    for v in ventas_st:
        if v.tecnico_id is None:
            continue
        promo_serv = Decimal("0.00")
        cob_serv = Decimal("0.00")
        descs: list[str] = []
        for det in v.detalles:
            if det.articulo is not None and det.articulo.tipo == TipoArticulo.SERVICIO.value:
                promo_serv += (Decimal(str(det.precio_promo_usd or 0)) * Decimal(det.cantidad)).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                p_cob_u = (
                    det.precio_pactado_usd
                    if det.precio_pactado_usd is not None and det.precio_pactado_usd > 0
                    else (
                        det.precio_regular_usd
                        if det.precio_regular_usd is not None and det.precio_regular_usd > 0
                        else det.precio_promo_usd
                    )
                )
                cob_serv += (Decimal(str(p_cob_u or 0)) * Decimal(det.cantidad)).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                descs.append(det.descripcion_servicio or det.descripcion or "Servicio Técnico")
        if promo_serv <= Decimal("0.00"):
            continue
        cli = v.cliente.nombre if v.cliente else "Cliente General"
        _add(
            origen_tipo="VENTA_ST",
            origen_id=v.id,
            tipo_op="SERVICIO_TECNICO",
            fecha_op=v.fecha,
            codigo_doc=v.numero_venta,
            cliente_equipo=f"{cli} · {', '.join(descs)}"[:160],
            suc_id=v.sucursal_id,
            emp_id=v.tecnico_id,
            monto_cobrado=cob_serv,
            base_promo=promo_serv,
            pct=PORCENTAJE_TECNICO_ST,
        )

    # 1B. Servicio Técnico desde CasoPostventa (TERMINADO / LISTO_PARA_ENTREGAR / ENTREGADO, sin venta_id)
    casos_st = (
        bd.query(CasoPostventa)
        .options(joinedload(CasoPostventa.cliente), joinedload(CasoPostventa.presupuestos))
        .filter(
            CasoPostventa.tipo == TipoCasoPostventa.SERVICIO.value,
            CasoPostventa.tecnico_id.isnot(None),
            CasoPostventa.estado.in_(
                [
                    EstadoCasoPostventa.TERMINADO.value,
                    EstadoCasoPostventa.LISTO_PARA_ENTREGAR.value,
                    EstadoCasoPostventa.ENTREGADO.value,
                ]
            ),
        )
        .all()
    )
    for c in casos_st:
        if getattr(c, "venta_id", None) is not None or c.tecnico_id is None:
            continue
        dt_ref = c.fecha_cierre or c.fecha_ingreso
        if dt_ref is None:
            continue
        f_cierre = dt_ref.date() if isinstance(dt_ref, datetime) else dt_ref
        if f_cierre < fecha_desde or f_cierre > fecha_hasta:
            continue
        pres = next((p for p in c.presupuestos if p.aprobado_cliente is True), None)
        if pres is None:
            continue
        base_p = (
            Decimal(str(pres.precio_promo_usd))
            if getattr(pres, "precio_promo_usd", None) is not None and Decimal(str(pres.precio_promo_usd)) > 0
            else Decimal(str(pres.mano_obra_usd or 0))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if base_p <= Decimal("0.00"):
            continue
        cob = (
            Decimal(str(pres.monto_cobrado_usd))
            if getattr(pres, "monto_cobrado_usd", None) is not None and Decimal(str(pres.monto_cobrado_usd)) > 0
            else (pres.total_promo_usd if pres.total_promo_usd > 0 else base_p)
        )
        _add(
            origen_tipo="CASO_ST",
            origen_id=c.id,
            tipo_op="SERVICIO_TECNICO",
            fecha_op=f_cierre,
            codigo_doc=c.numero_caso,
            cliente_equipo=f"{c.cliente.nombre if c.cliente else 'Cliente'} · {c.descripcion_equipo}"[:160],
            suc_id=c.sucursal_id,
            emp_id=c.tecnico_id,
            monto_cobrado=cob,
            base_promo=base_p,
            pct=PORCENTAJE_TECNICO_ST,
        )

    # 1C. Servicio Técnico desde OrdenRecepcionTecnica (RESUELTO_ENTREGADO)
    ordenes_st = (
        bd.query(OrdenRecepcionTecnica)
        .filter(
            OrdenRecepcionTecnica.tipo_orden == TipoOrdenRecepcion.SERVICIO_TECNICO.value,
            OrdenRecepcionTecnica.estado == EstadoOrdenRecepcion.RESUELTO_ENTREGADO.value,
            OrdenRecepcionTecnica.tecnico_asignado_id.isnot(None),
        )
        .all()
    )
    for o in ordenes_st:
        if o.tecnico_asignado_id is None:
            continue
        dt_ref = o.fecha_resolucion or o.fecha_recepcion
        if dt_ref is None:
            continue
        f_cierre = dt_ref.date() if isinstance(dt_ref, datetime) else dt_ref
        if f_cierre < fecha_desde or f_cierre > fecha_hasta:
            continue
        monto_cob = (
            Decimal(str(o.monto_cobrado_usd))
            if getattr(o, "monto_cobrado_usd", None) is not None and Decimal(str(o.monto_cobrado_usd)) > 0
            else Decimal(str(o.monto_pagado_ingreso_usd or 0))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if monto_cob <= Decimal("0.00"):
            continue
        costo_rep = _costo_repuestos_json(o.repuestos_usados_json)
        if getattr(o, "precio_promo_usd", None) is not None and Decimal(str(o.precio_promo_usd)) > 0:
            base_p = max(Decimal("0.00"), Decimal(str(o.precio_promo_usd)) - costo_rep)
            es_ref = False
        else:
            base_p = max(Decimal("0.00"), _revertir_regular_a_promo(monto_cob, recargo_vigente) - costo_rep)
            es_ref = True
        if base_p <= Decimal("0.00"):
            continue
        _add(
            origen_tipo="ORDEN_ST",
            origen_id=o.id,
            tipo_op="SERVICIO_TECNICO",
            fecha_op=f_cierre,
            codigo_doc=o.codigo,
            cliente_equipo=f"{o.cliente_nombre} · {o.marca} {o.modelo}".strip()[:160],
            suc_id=o.sucursal_id,
            emp_id=o.tecnico_asignado_id,
            monto_cobrado=monto_cob,
            base_promo=base_p,
            pct=PORCENTAJE_TECNICO_ST,
            es_ref=es_ref,
        )

    # 2. Preparaciones finalizadas a PRODUCTO_TERMINADO / LISTO (excluye INCIDENCIAS / CEMENTERIO / HOSPITAL)
    preps = (
        bd.query(Preparacion)
        .options(joinedload(Preparacion.equipo))
        .filter(
            Preparacion.resultado == ResultadoPreparacion.LISTO.value,
            Preparacion.fecha >= fecha_desde,
            Preparacion.fecha <= fecha_hasta,
        )
        .order_by(Preparacion.fecha.desc(), Preparacion.id.desc())
        .all()
    )
    equipos_cubiertos_prep: set[int] = set()
    for p in preps:
        eq = p.equipo
        if eq is not None:
            est_eq = (getattr(eq, "estado", "") or "").upper()
            sub_eq = (getattr(eq, "sub_almacen", "") or "").upper()
            if est_eq in ESTADOS_EQUIPO_EXCLUIDOS_PREP or sub_eq in SUBALMACENES_EXCLUIDOS_PREP:
                continue
            equipos_cubiertos_prep.add(eq.id)
        pago_prep = Decimal(str(p.pago_tecnico_usd or 0))
        serial_txt = eq.serial if eq else f"PREP-{p.id}"
        modelo_txt = eq.modelo if eq else f"Preparación {p.tipo}"
        suc_eq = getattr(eq, "ubicacion_id", None) if eq else None
        _add(
            origen_tipo="PREPARACION",
            origen_id=p.id,
            tipo_op="PREPARACION",
            fecha_op=p.fecha,
            codigo_doc=serial_txt,
            cliente_equipo=f"{modelo_txt} ({p.tipo})"[:160],
            suc_id=suc_eq,
            emp_id=p.tecnico_id,
            monto_cobrado=pago_prep,
            base_promo=pago_prep,
            pct=Decimal("100.00"),
            comision_fija=pago_prep,
            permitir_cero=True,
        )

    # 2B. Respaldo histórico desde historial_estados_equipo (carga masiva 28 columnas) para equipos sin fila en preparaciones
    tz_ve = ZoneInfo("America/Caracas")
    hist_listo = (
        bd.query(HistorialEstadoEquipo)
        .options(joinedload(HistorialEstadoEquipo.equipo))
        .filter(HistorialEstadoEquipo.estado_nuevo == "LISTO")
        .order_by(HistorialEstadoEquipo.fecha.desc(), HistorialEstadoEquipo.id.desc())
        .all()
    )
    for h in hist_listo:
        eq = h.equipo
        if eq is None or eq.id in equipos_cubiertos_prep:
            continue
        est_eq = (getattr(eq, "estado", "") or "").upper()
        sub_eq = (getattr(eq, "sub_almacen", "") or "").upper()
        if est_eq in ESTADOS_EQUIPO_EXCLUIDOS_PREP or sub_eq in SUBALMACENES_EXCLUIDOS_PREP:
            continue
        dt_h = h.fecha
        if dt_h is None:
            continue
        if isinstance(dt_h, datetime):
            f_h = dt_h.astimezone(tz_ve).date() if dt_h.tzinfo else dt_h.date()
        else:
            f_h = dt_h
        if f_h < fecha_desde or f_h > fecha_hasta:
            continue

        nom_tec = _extraer_nombre_tecnico_nota(h.nota_tecnica or "")
        u_res = _resolver_usuario_por_nombre(nom_tec, usuarios_map)
        emp_id_h = u_res.id if u_res is not None else h.usuario_id
        if emp_id_h is None:
            continue

        equipos_cubiertos_prep.add(eq.id)
        pago_h = tarifa_prep_vigente
        _add(
            origen_tipo="HIST_PREPARACION",
            origen_id=h.id,
            tipo_op="PREPARACION",
            fecha_op=f_h,
            codigo_doc=eq.serial or f"HIST-{h.id}",
            cliente_equipo=f"{eq.modelo or 'Equipo'} (Carga Masiva)"[:160],
            suc_id=getattr(eq, "ubicacion_id", None),
            emp_id=emp_id_h,
            monto_cobrado=pago_h,
            base_promo=pago_h,
            pct=Decimal("100.00"),
            comision_fija=pago_h,
            permitir_cero=True,
        )

    # 3. Ventas cerradas por un técnico (donde asesor_id es técnico) -> Precio Promo
    ventas_tec = (
        bd.query(Venta)
        .options(
            joinedload(Venta.cliente),
            joinedload(Venta.detalles).joinedload(VentaDetalle.articulo),
        )
        .filter(
            Venta.estado == EstadoVenta.CUADRADA.value,
            Venta.asesor_id.isnot(None),
            Venta.fecha >= fecha_desde,
            Venta.fecha <= fecha_hasta,
        )
        .all()
    )
    for v in ventas_tec:
        if v.asesor_id is None or v.asesor_id not in usuarios_map:
            continue
        u = usuarios_map[v.asesor_id]
        if u.rol != RolUsuario.TECNICO.value:
            continue
        promo_prod = Decimal("0.00")
        cob_prod = Decimal("0.00")
        descs: list[str] = []
        if not v.detalles:
            promo_prod = Decimal(str(v.total_promo_usd or 0))
            cob_prod = Decimal(str(v.total_regular_usd or 0)) or promo_prod
            descs.append("Venta general")
        else:
            for det in v.detalles:
                es_serv = det.articulo is not None and det.articulo.tipo == TipoArticulo.SERVICIO.value
                if not es_serv:
                    promo_prod += (Decimal(str(det.precio_promo_usd or 0)) * Decimal(det.cantidad)).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                    p_cob_u = (
                        det.precio_pactado_usd
                        if det.precio_pactado_usd is not None and det.precio_pactado_usd > 0
                        else (
                            det.precio_regular_usd
                            if det.precio_regular_usd is not None and det.precio_regular_usd > 0
                            else det.precio_promo_usd
                        )
                    )
                    cob_prod += (Decimal(str(p_cob_u or 0)) * Decimal(det.cantidad)).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                    descs.append(det.descripcion or "Producto")
        if promo_prod <= Decimal("0.00"):
            continue
        pct_vt = _porcentaje_venta_tecnico(u)
        cli = v.cliente.nombre if v.cliente else "Cliente General"
        _add(
            origen_tipo="VENTA_PROD",
            origen_id=v.id,
            tipo_op="VENTA",
            fecha_op=v.fecha,
            codigo_doc=v.numero_venta,
            cliente_equipo=f"{cli} · {', '.join(descs)}"[:160],
            suc_id=v.sucursal_id,
            emp_id=v.asesor_id,
            monto_cobrado=cob_prod,
            base_promo=promo_prod,
            pct=pct_vt,
        )

    # Consolidar por técnico
    agrupado: dict[int, dict[str, Any]] = {}
    for ln in detalle:
        eid = ln["empleado_id"]
        if eid not in agrupado:
            agrupado[eid] = {
                "tecnico_id": eid,
                "nombre": ln["empleado_nombre"],
                "sucursal": ln["sucursal"],
                "comision_servicio_tecnico_usd": Decimal("0.00"),
                "comision_preparacion_usd": Decimal("0.00"),
                "comision_ventas_usd": Decimal("0.00"),
                "total_a_pagar_usd": Decimal("0.00"),
                "pendiente_usd": Decimal("0.00"),
                "pagado_usd": Decimal("0.00"),
                "operaciones": 0,
                "estados": set(),
            }
        g = agrupado[eid]
        com_d = Decimal(str(ln["comision_usd"]))
        g["operaciones"] += 1
        if ln["tipo"] == "SERVICIO_TECNICO":
            g["comision_servicio_tecnico_usd"] += com_d
        elif ln["tipo"] == "PREPARACION":
            g["comision_preparacion_usd"] += com_d
        else:
            g["comision_ventas_usd"] += com_d
        g["total_a_pagar_usd"] += com_d
        if ln["estado_pago"] == "PAGADA":
            g["pagado_usd"] += com_d
        else:
            g["pendiente_usd"] += com_d
        g["estados"].add(ln["estado_pago"])

    por_tecnico = []
    for g in agrupado.values():
        est_s = g["estados"]
        est_lbl = "PAGADA" if est_s == {"PAGADA"} else ("PENDIENTE_PAGO" if est_s == {"PENDIENTE_PAGO"} else "PARCIAL")
        por_tecnico.append(
            {
                "tecnico_id": g["tecnico_id"],
                "nombre": g["nombre"],
                "sucursal": g["sucursal"],
                "operaciones": g["operaciones"],
                "comision_servicio_tecnico_usd": redondear_usd(g["comision_servicio_tecnico_usd"]),
                "comision_preparacion_usd": redondear_usd(g["comision_preparacion_usd"]),
                "comision_ventas_usd": redondear_usd(g["comision_ventas_usd"]),
                "total_a_pagar_usd": redondear_usd(g["total_a_pagar_usd"]),
                "pendiente_usd": redondear_usd(g["pendiente_usd"]),
                "pagado_usd": redondear_usd(g["pagado_usd"]),
                "estado_pago": est_lbl,
            }
        )

    por_tecnico.sort(key=lambda x: (-x["total_a_pagar_usd"], x["nombre"]))
    detalle.sort(key=lambda x: (x["fecha"], x["codigo"]), reverse=True)

    tot_st = sum((Decimal(str(x["comision_servicio_tecnico_usd"])) for x in por_tecnico), Decimal("0.00"))
    tot_pr = sum((Decimal(str(x["comision_preparacion_usd"])) for x in por_tecnico), Decimal("0.00"))
    tot_vt = sum((Decimal(str(x["comision_ventas_usd"])) for x in por_tecnico), Decimal("0.00"))

    equipos_tarifa_cero = sum(
        1 for d in detalle if d["tipo"] == "PREPARACION" and float(d["comision_usd"]) <= 0.0
    )
    advertencias: list[str] = []
    if equipos_tarifa_cero > 0:
        advertencias.append(
            f"Hay {equipos_tarifa_cero} equipo(s) preparado(s) con tarifa de comisión en $0.00. Configura la tarifa por preparación arriba."
        )

    return {
        "tipo": "TECNICOS",
        "fecha_desde": fecha_desde.isoformat(),
        "fecha_hasta": fecha_hasta.isoformat(),
        "estado_pago": estado_pago_filtro,
        "nota_regla_promo": NOTA_REGLA_PROMO,
        "tarifa_preparacion_usd": float(tarifa_prep_vigente),
        "equipos_con_tarifa_cero": equipos_tarifa_cero,
        "advertencias": advertencias,
        "resumen": {
            "total_a_pagar_usd": redondear_usd(tot_st + tot_pr + tot_vt),
            "subtotal_servicio_tecnico_usd": redondear_usd(tot_st),
            "subtotal_preparacion_usd": redondear_usd(tot_pr),
            "subtotal_ventas_usd": redondear_usd(tot_vt),
            "cantidad_operaciones": len(detalle),
            "cantidad_tecnicos": len(por_tecnico),
        },
        "por_tecnico": por_tecnico,
        "detalle": detalle,
    }


@enrutador.get("/asesores")
def obtener_quincenal_asesores(
    fecha_desde: date | None = Query(default=None),
    fecha_hasta: date | None = Query(default=None),
    asesor_id: int | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    estado_pago: str = Query(default="PENDIENTE_PAGO"),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    _exigir_gestion(usuario_actual)
    hoy = obtener_fecha_hoy()
    d_ini, d_fin = _rango_quincena_actual(hoy)
    f_desde = fecha_desde or d_ini
    f_hasta = fecha_hasta or d_fin
    if f_desde > f_hasta:
        raise HTTPException(status_code=400, detail="fecha_desde no puede ser mayor que fecha_hasta.")
    est = (estado_pago or "PENDIENTE_PAGO").strip().upper()
    if est not in ("PENDIENTE_PAGO", "PAGADA", "TODAS"):
        raise HTTPException(status_code=400, detail="estado_pago debe ser PENDIENTE_PAGO, PAGADA o TODAS.")
    return _recolectar_asesores(bd, f_desde, f_hasta, asesor_id, sucursal_id, est)


@enrutador.get("/tecnicos")
def obtener_quincenal_tecnicos(
    fecha_desde: date | None = Query(default=None),
    fecha_hasta: date | None = Query(default=None),
    tecnico_id: int | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    estado_pago: str = Query(default="PENDIENTE_PAGO"),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    _exigir_gestion(usuario_actual)
    hoy = obtener_fecha_hoy()
    d_ini, d_fin = _rango_quincena_actual(hoy)
    f_desde = fecha_desde or d_ini
    f_hasta = fecha_hasta or d_fin
    if f_desde > f_hasta:
        raise HTTPException(status_code=400, detail="fecha_desde no puede ser mayor que fecha_hasta.")
    est = (estado_pago or "PENDIENTE_PAGO").strip().upper()
    if est not in ("PENDIENTE_PAGO", "PAGADA", "TODAS"):
        raise HTTPException(status_code=400, detail="estado_pago debe ser PENDIENTE_PAGO, PAGADA o TODAS.")
    return _recolectar_tecnicos(bd, f_desde, f_hasta, tecnico_id, sucursal_id, est)


def _generar_excel_unificado(datos: dict[str, Any]) -> bytes:
    wb = Workbook()
    tipo = datos["tipo"]

    fill_title = PatternFill("solid", fgColor="001D3D")
    fill_hdr = PatternFill("solid", fgColor="003566")
    fill_tot = PatternFill("solid", fgColor="EDF3FA")
    fill_alt = PatternFill("solid", fgColor="F8FAFC")
    font_title = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
    font_sub = Font(name="Calibri", size=10, italic=True, color="E2E8F0")
    font_hdr = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_norm = Font(name="Calibri", size=10, color="0F172A")
    font_bold = Font(name="Calibri", size=10, bold=True, color="0F172A")
    borde = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    sub = (
        f"Quincena: {datos['fecha_desde']} al {datos['fecha_hasta']}  |  "
        f"Estado: {datos['estado_pago']}  |  {NOTA_REGLA_PROMO}"
    )

    # Hoja 1: Resumen_Pago
    ws1 = wb.active
    ws1.title = "Resumen_Pago"
    if tipo == "ASESORES":
        cols1 = [
            "Asesor",
            "Sucursal",
            "Operaciones",
            "Comisión Ventas (USD)",
            "Comisión Serv. Técnico (USD)",
            "Total a Pagar (USD)",
            "Estado Pago",
        ]
        filas_res = datos["por_asesor"]
        usd_cols = {4, 5, 6}
    else:
        cols1 = [
            "Técnico",
            "Sucursal",
            "Operaciones",
            "Servicio Técnico (USD)",
            "Preparación (USD)",
            "Ventas (USD)",
            "Total a Pagar (USD)",
            "Estado Pago",
        ]
        filas_res = datos["por_tecnico"]
        usd_cols = {4, 5, 6, 7}

    ws1.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(cols1))
    ws1.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(cols1))
    ws1.cell(1, 1, f"ALFA IMPORTACIONES — COMISIONES QUINCENALES ({tipo})").font = font_title
    ws1.cell(1, 1).fill = fill_title
    ws1.cell(2, 1, sub).font = font_sub
    ws1.cell(2, 1).fill = fill_title
    ws1.row_dimensions[1].height = 24
    ws1.row_dimensions[2].height = 18

    for idx, col in enumerate(cols1, start=1):
        c = ws1.cell(4, idx, col)
        c.font = font_hdr
        c.fill = fill_hdr
        c.border = borde
        c.alignment = Alignment(horizontal="center", vertical="center")
    ws1.freeze_panes = "A5"

    for i, row in enumerate(filas_res):
        r = 5 + i
        if tipo == "ASESORES":
            vals = [
                row["nombre"],
                row["sucursal"],
                row["operaciones"],
                float(row["comision_ventas_usd"]),
                float(row["comision_servicio_tecnico_usd"]),
                float(row["total_a_pagar_usd"]),
                row["estado_pago"],
            ]
        else:
            vals = [
                row["nombre"],
                row["sucursal"],
                row["operaciones"],
                float(row["comision_servicio_tecnico_usd"]),
                float(row["comision_preparacion_usd"]),
                float(row["comision_ventas_usd"]),
                float(row["total_a_pagar_usd"]),
                row["estado_pago"],
            ]
        for ci, val in enumerate(vals, start=1):
            c = ws1.cell(r, ci, val)
            c.font = font_bold if ci == (6 if tipo == "ASESORES" else 7) else font_norm
            c.border = borde
            if i % 2 == 1:
                c.fill = fill_alt
            if ci in usd_cols:
                c.number_format = "$#,##0.00"
                c.alignment = Alignment(horizontal="right")
            elif ci == 3:
                c.alignment = Alignment(horizontal="center")

    r_tot = 5 + len(filas_res)
    if tipo == "ASESORES":
        tots = [
            "TOTAL QUINCENA",
            "",
            sum(int(x["operaciones"]) for x in filas_res),
            sum(float(x["comision_ventas_usd"]) for x in filas_res),
            sum(float(x["comision_servicio_tecnico_usd"]) for x in filas_res),
            sum(float(x["total_a_pagar_usd"]) for x in filas_res),
            "",
        ]
    else:
        tots = [
            "TOTAL QUINCENA",
            "",
            sum(int(x["operaciones"]) for x in filas_res),
            sum(float(x["comision_servicio_tecnico_usd"]) for x in filas_res),
            sum(float(x["comision_preparacion_usd"]) for x in filas_res),
            sum(float(x["comision_ventas_usd"]) for x in filas_res),
            sum(float(x["total_a_pagar_usd"]) for x in filas_res),
            "",
        ]
    for ci, val in enumerate(tots, start=1):
        c = ws1.cell(r_tot, ci, val)
        c.font = font_bold
        c.fill = fill_tot
        c.border = borde
        if ci in usd_cols:
            c.number_format = "$#,##0.00"
            c.alignment = Alignment(horizontal="right")
        elif ci == 3:
            c.alignment = Alignment(horizontal="center")

    # Hoja 2: Detalle_Quincena
    ws2 = wb.create_sheet("Detalle_Quincena")
    cols2 = [
        "Fecha",
        "Empleado",
        "Tipo",
        "N° Nota / Orden / Serial",
        "Cliente / Equipo",
        "Sucursal",
        "Monto Cobrado ($)",
        "Base Precio Promo ($)",
        "% Comisión",
        "Comisión a Pagar ($)",
        "Estado Pago",
    ]
    ws2.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(cols2))
    ws2.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(cols2))
    ws2.cell(1, 1, f"DETALLE DE QUINCENA — {tipo}").font = font_title
    ws2.cell(1, 1).fill = fill_title
    ws2.cell(2, 1, sub).font = font_sub
    ws2.cell(2, 1).fill = fill_title

    for idx, col in enumerate(cols2, start=1):
        c = ws2.cell(4, idx, col)
        c.font = font_hdr
        c.fill = fill_hdr
        c.border = borde
        c.alignment = Alignment(horizontal="center", vertical="center")
    ws2.freeze_panes = "A5"

    for i, d in enumerate(datos["detalle"]):
        r = 5 + i
        vals = [
            d["fecha"],
            d["empleado_nombre"],
            d["tipo"],
            d["codigo"],
            d["cliente_equipo"],
            d["sucursal"],
            float(d["monto_cobrado_usd"]),
            float(d["base_precio_promo_usd"]),
            float(d["porcentaje"]) / 100.0,
            float(d["comision_usd"]),
            d["estado_pago"],
        ]
        for ci, val in enumerate(vals, start=1):
            c = ws2.cell(r, ci, val)
            c.font = font_bold if ci == 10 else font_norm
            c.border = borde
            if i % 2 == 1:
                c.fill = fill_alt
            if ci in (7, 8, 10):
                c.number_format = "$#,##0.00"
                c.alignment = Alignment(horizontal="right")
            elif ci == 9:
                c.number_format = "0.00%"
                c.alignment = Alignment(horizontal="right")

    for ws in (ws1, ws2):
        for col in ws.columns:
            col_i = col[0].column
            w = 12
            for cell in col:
                if cell.row <= 2:
                    continue
                w = max(w, min(len(str(cell.value or "")) + 3, 44))
            ws.column_dimensions[get_column_letter(col_i)].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class TarifaPreparacionEntrada(BaseModel):
    tarifa_preparacion_usd: Decimal = Field(..., ge=Decimal("0.00"), le=Decimal("500.00"))


@enrutador.get("/tarifa-preparacion")
def obtener_tarifa_preparacion(
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    _exigir_gestion(usuario_actual)
    return {"tarifa_preparacion_usd": float(_obtener_tarifa_preparacion_usd(bd))}


@enrutador.put("/tarifa-preparacion")
def actualizar_tarifa_preparacion(
    datos: TarifaPreparacionEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if usuario_actual.rol not in ROLES_LIQUIDACION_ST:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo Administración o Dirección pueden modificar la tarifa por preparación.",
        )
    cfg = bd.query(ConfiguracionAlertas).first()
    if cfg is None:
        cfg = ConfiguracionAlertas(
            stock_minimo_global=2,
            dias_alerta_cxp=5,
            tarifa_preparacion_usd=datos.tarifa_preparacion_usd,
            actualizado_por=usuario_actual.nombre,
        )
        bd.add(cfg)
    else:
        cfg.tarifa_preparacion_usd = datos.tarifa_preparacion_usd
        cfg.actualizado_por = usuario_actual.nombre
    bd.commit()
    return {
        "tarifa_preparacion_usd": float(datos.tarifa_preparacion_usd),
        "actualizado_por": usuario_actual.nombre,
    }


@enrutador.get("/exportar-excel")
def exportar_excel_quincenal(
    tipo: str = Query(default="ASESORES"),
    fecha_desde: date | None = Query(default=None),
    fecha_hasta: date | None = Query(default=None),
    empleado_id: int | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    estado_pago: str = Query(default="PENDIENTE_PAGO"),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    _exigir_gestion(usuario_actual)
    hoy = obtener_fecha_hoy()
    d_ini, d_fin = _rango_quincena_actual(hoy)
    f_desde = fecha_desde or d_ini
    f_hasta = fecha_hasta or d_fin
    tipo_norm = (tipo or "ASESORES").strip().upper()
    est = (estado_pago or "PENDIENTE_PAGO").strip().upper()

    if tipo_norm == "ASESORES":
        datos = _recolectar_asesores(bd, f_desde, f_hasta, empleado_id, sucursal_id, est)
    elif tipo_norm == "TECNICOS":
        datos = _recolectar_tecnicos(bd, f_desde, f_hasta, empleado_id, sucursal_id, est)
    else:
        raise HTTPException(status_code=400, detail="tipo debe ser ASESORES o TECNICOS.")

    contenido = _generar_excel_unificado(datos)
    nombre = f"Comisiones_Quincenal_{tipo_norm}_{f_desde.isoformat()}_a_{f_hasta.isoformat()}.xlsx"
    return Response(
        content=contenido,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )


class MarcarPagadasUnificadoEntrada(BaseModel):
    tipo: str = Field(..., description="ASESORES o TECNICOS")
    fecha_desde: date
    fecha_hasta: date
    empleado_id: int | None = None
    sucursal_id: int | None = None
    caja_origen_id: int | None = None
    fecha_pago: date | None = None
    referencia: str = Field(default="", max_length=120)
    observaciones: str = Field(default="", max_length=400)


def _generar_codigo_lote_quincena(bd: Session, pref: str, fecha_ref: date) -> str:
    prefijo = f"{pref}-{fecha_ref.strftime('%Y%m')}-"
    cant = (
        bd.query(func.count(func.distinct(PagoComisionServicioTecnico.codigo_lote)))
        .filter(PagoComisionServicioTecnico.codigo_lote.like(f"{prefijo}%"))
        .scalar()
        or 0
    )
    seq = int(cant) + 1
    while True:
        cand = f"{prefijo}{seq:04d}"
        if not bd.query(PagoComisionServicioTecnico.id).filter(PagoComisionServicioTecnico.codigo_lote == cand).first():
            return cand
        seq += 1


@enrutador.post("/marcar-pagadas", status_code=status.HTTP_201_CREATED)
def marcar_pagadas_quincena_unificada(
    datos: MarcarPagadasUnificadoEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if usuario_actual.rol not in ROLES_LIQUIDACION_ST:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo Administración o Dirección pueden liquidar comisiones.",
        )
    tipo_norm = (datos.tipo or "").strip().upper()
    if tipo_norm not in ("ASESORES", "TECNICOS"):
        raise HTTPException(status_code=400, detail="tipo debe ser ASESORES o TECNICOS.")
    if datos.fecha_desde > datos.fecha_hasta:
        raise HTTPException(status_code=400, detail="fecha_desde no puede ser mayor que fecha_hasta.")

    rol_com = "ASESOR" if tipo_norm == "ASESORES" else "TECNICO"
    if tipo_norm == "ASESORES":
        rep = _recolectar_asesores(
            bd, datos.fecha_desde, datos.fecha_hasta, datos.empleado_id, datos.sucursal_id, "PENDIENTE_PAGO"
        )
    else:
        rep = _recolectar_tecnicos(
            bd, datos.fecha_desde, datos.fecha_hasta, datos.empleado_id, datos.sucursal_id, "PENDIENTE_PAGO"
        )

    lineas = rep["detalle"]
    if not lineas:
        # Revisar si ya estaban pagadas -> 409 anti doble pago
        rep_pag = (
            _recolectar_asesores(bd, datos.fecha_desde, datos.fecha_hasta, datos.empleado_id, datos.sucursal_id, "PAGADA")
            if tipo_norm == "ASESORES"
            else _recolectar_tecnicos(bd, datos.fecha_desde, datos.fecha_hasta, datos.empleado_id, datos.sucursal_id, "PAGADA")
        )
        if rep_pag["detalle"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Las comisiones seleccionadas ya fueron pagadas anteriormente (doble pago bloqueado).",
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No hay comisiones pendientes por pagar en el rango seleccionado.",
        )

    # Resolver caja/banco
    if datos.caja_origen_id is not None:
        instrumento = (
            bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.id == datos.caja_origen_id, InstrumentoFinanciero.activo.is_(True))
            .first()
        )
        if instrumento is None:
            raise HTTPException(status_code=404, detail="Caja/banco de origen no encontrado o inactivo.")
    else:
        instrumento = (
            bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.activo.is_(True), InstrumentoFinanciero.moneda != MonedaInstrumento.BS.value)
            .order_by(InstrumentoFinanciero.id.asc())
            .first()
        ) or (
            bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.activo.is_(True))
            .order_by(InstrumentoFinanciero.id.asc())
            .first()
        )
        if instrumento is None:
            raise HTTPException(status_code=400, detail="No hay instrumentos financieros activos.")

    hoy = obtener_fecha_hoy()
    f_pago = datos.fecha_pago or hoy
    monto_total = sum((Decimal(str(ln["comision_usd"])) for ln in lineas), Decimal("0.00")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    es_bs = instrumento.moneda == MonedaInstrumento.BS.value
    tasa_bcv = Decimal("0.00")
    monto_origen = monto_total
    if es_bs:
        tasa_dia = bd.query(TasaDiaria).order_by(TasaDiaria.fecha.desc()).first()
        if tasa_dia and tasa_dia.tasa_bcv > 0:
            tasa_bcv = tasa_dia.tasa_bcv
            monto_origen = (monto_total * tasa_bcv).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    pref = "LQAS" if tipo_norm == "ASESORES" else "LQTC"
    codigo_lote = _generar_codigo_lote_quincena(bd, pref, f_pago)
    ref_limpia = datos.referencia.strip() or codigo_lote

    try:
        pago_egreso = Pago(
            venta_id=None,
            instrumento_id=instrumento.id,
            fecha=f_pago,
            tipo_movimiento=TipoMovimientoPago.EGRESO.value,
            tipo_documento=TipoDocumentoPago.COMISION.value,
            monto_moneda_origen=monto_origen,
            moneda=instrumento.moneda,
            tasa_bcv_dia=tasa_bcv,
            tasa_usdt_dia=Decimal("0"),
            usd_nominal=monto_total,
            usd_real=monto_total,
            cubre_promo_usd=Decimal("0"),
            referencia=ref_limpia,
            estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
            verificado_por_id=usuario_actual.id,
            conciliado=False,
            anulado=False,
            categoria=f"Comisiones Quincenales ({tipo_norm})",
            origen_tipo="LIQUIDACION_QUINCENAL",
            origen_id=0,
            nota=f"Pago quincenal {tipo_norm} {codigo_lote} ({datos.fecha_desde} al {datos.fecha_hasta})",
        )
        bd.add(pago_egreso)
        bd.flush()

        ventas_prod_ids_pagadas: set[int] = set()
        for ln in lineas:
            bd.add(
                PagoComisionServicioTecnico(
                    codigo_lote=codigo_lote,
                    origen_tipo=ln["origen_tipo"],
                    origen_id=ln["origen_id"],
                    codigo_os=ln["codigo"],
                    empleado_id=ln["empleado_id"],
                    rol_comision=rol_com,
                    sucursal_id=ln["sucursal_id"],
                    fecha_desde=datos.fecha_desde,
                    fecha_hasta=datos.fecha_hasta,
                    fecha_pago=f_pago,
                    base_neta_usd=Decimal(str(ln["base_precio_promo_usd"])),
                    porcentaje_aplicado=Decimal(str(ln["porcentaje"])),
                    comision_usd=Decimal(str(ln["comision_usd"])),
                    caja_origen_id=instrumento.id,
                    referencia=ref_limpia,
                    observaciones=datos.observaciones.strip(),
                    movimiento_pago_id=pago_egreso.id,
                    pagado_por_id=usuario_actual.id,
                )
            )
            if ln["origen_tipo"] == "VENTA_PROD" and rol_com == "ASESOR":
                ventas_prod_ids_pagadas.add(ln["origen_id"])

        if ventas_prod_ids_pagadas:
            bd.query(Venta).filter(Venta.id.in_(ventas_prod_ids_pagadas)).update(
                {Venta.estado_comision: EstadoComision.PAGADA.value},
                synchronize_session=False,
            )

        from app.servicios.contabilidad import crear_asiento_contable

        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=f_pago,
            descripcion=f"Pago Comisiones Quincenales {tipo_norm} {codigo_lote} ({datos.fecha_desde} al {datos.fecha_hasta})",
            origen_tipo="LIQUIDACION_QUINCENAL",
            origen_id=pago_egreso.id,
            lineas=[
                {
                    "cuenta_codigo": "6.1.01",
                    "debe_usd": monto_total,
                    "haber_usd": 0,
                    "nota": f"Gasto comisiones {tipo_norm} ({codigo_lote})",
                },
                {
                    "cuenta_codigo": "1.1.01",
                    "debe_usd": 0,
                    "haber_usd": monto_total,
                    "nota": f"Egreso {instrumento.nombre} Ref: {ref_limpia}",
                },
            ],
        )

        bd.commit()
    except HTTPException:
        bd.rollback()
        raise
    except Exception as exc:
        bd.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"Error al registrar la liquidación quincenal: {exc}",
        ) from exc

    return {
        "codigo_lote": codigo_lote,
        "tipo": tipo_norm,
        "fecha_pago": f_pago.isoformat(),
        "cantidad_operaciones_pagadas": len(lineas),
        "monto_total_usd": redondear_usd(monto_total),
        "caja_origen": instrumento.nombre,
        "referencia": ref_limpia,
        "estado": "PAGADA",
    }
