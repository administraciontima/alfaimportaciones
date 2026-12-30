from __future__ import annotations

import calendar
import io
import json
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import RolUsuario, Sucursal, TasaDiaria, TipoArticulo, Usuario
from app.modelos_comisiones_st import PagoComisionServicioTecnico
from app.modelos_finanzas import (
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
from app.modelos_taller import (
    CasoPostventa,
    EstadoCasoPostventa,
    EstadoOrdenRecepcion,
    OrdenRecepcionTecnica,
    TipoCasoPostventa,
    TipoOrdenRecepcion,
)
from app.rutas.tasas import obtener_fecha_hoy
from app.rutas.ventas import redondear_usd
from app.seguridad import obtener_usuario_actual

enrutador = APIRouter(
    prefix="/api/comisiones/servicio-tecnico",
    tags=["Comisiones Quincenales de Servicio Técnico"],
)

ROLES_GESTION_COMISIONES_ST = {
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.DIRECTOR.value,
    "ADMIN",
    "GERENCIA",
}

ROLES_LIQUIDACION_ST = {
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.DIRECTOR.value,
    "ADMIN",
}

PORCENTAJE_TECNICO_ST = Decimal("50.00")
PORCENTAJE_ASESOR_ST_DEFAULT = Decimal("5.00")
NOTA_REGLA_PROMO = "Todas las comisiones de ventas y servicio técnico se liquidan sobre Precio Promo."


def _obtener_recargo_vigente_pct(bd: Session) -> Decimal:
    tasa = bd.query(TasaDiaria).order_by(TasaDiaria.fecha.desc()).first()
    if tasa is not None:
        rec = getattr(tasa, "recargo_porcentaje", None)
        if rec is not None and Decimal(str(rec)) > Decimal("0"):
            return Decimal(str(rec))
    return Decimal("15.00")


def _revertir_regular_a_promo(monto_regular: Decimal, recargo_pct: Decimal) -> Decimal:
    if monto_regular <= Decimal("0.00"):
        return Decimal("0.00")
    factor = Decimal("1.00") + (max(Decimal("0.00"), recargo_pct) / Decimal("100.00"))
    return (monto_regular / factor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _rango_quincena_actual(hoy: date) -> tuple[date, date]:
    if hoy.day <= 15:
        return date(hoy.year, hoy.month, 1), date(hoy.year, hoy.month, 15)
    ultimo_dia = calendar.monthrange(hoy.year, hoy.month)[1]
    return date(hoy.year, hoy.month, 16), date(hoy.year, hoy.month, ultimo_dia)


def _porcentaje_asesor_st(usuario: Usuario | None, origen: str = "PASILLO") -> Decimal:
    if usuario is None:
        return PORCENTAJE_ASESOR_ST_DEFAULT
    try:
        from app.servicios.nomina_calculo import obtener_tasas_comision_empleado

        pct_pas, pct_lead = obtener_tasas_comision_empleado(usuario)
        pct = pct_lead if (origen or "").upper() == OrigenVenta.LEAD.value else pct_pas
        if pct and pct > Decimal("0"):
            return Decimal(str(pct)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except Exception:
        pass
    return PORCENTAJE_ASESOR_ST_DEFAULT


def _costo_repuestos_json(raw_json: str | None) -> Decimal:
    if not raw_json:
        return Decimal("0.00")
    try:
        items = json.loads(raw_json)
        if not isinstance(items, list):
            return Decimal("0.00")
        total = Decimal("0.00")
        for it in items:
            if not isinstance(it, dict):
                continue
            cant = Decimal(str(it.get("cantidad", 1) or 1))
            costo = Decimal(
                str(
                    it.get("costo_unitario_usd")
                    or it.get("costo_usd")
                    or it.get("precio_usd")
                    or 0
                )
            )
            if costo > 0 and cant > 0:
                total += costo * cant
        return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except Exception:
        return Decimal("0.00")


def _recolectar_lineas_comision_st(
    bd: Session,
    fecha_desde: date,
    fecha_hasta: date,
    rol_filtro: str = "TODOS",
    empleado_id: int | None = None,
    sucursal_id: int | None = None,
    estado_pago_filtro: str = "PENDIENTE_PAGO",
) -> dict[str, Any]:
    usuarios_map = {
        u.id: u
        for u in bd.query(Usuario).options(joinedload(Usuario.sucursal)).all()
    }
    sucursales_map = {s.id: s.nombre for s in bd.query(Sucursal).all()}

    pagos_existentes = {
        (p.origen_tipo, p.origen_id, p.empleado_id, p.rol_comision): p
        for p in bd.query(PagoComisionServicioTecnico).all()
    }
    recargo_vigente_pct = _obtener_recargo_vigente_pct(bd)

    lineas_crudas: list[dict[str, Any]] = []

    def _agregar_linea(
        origen_tipo: str,
        origen_id: int,
        codigo_os: str,
        fecha_cierre: date,
        cliente: str,
        equipo: str,
        suc_id: int | None,
        emp_id: int | None,
        rol_com: str,
        monto_cobrado_cliente_usd: Decimal,
        costo_repuestos_usd: Decimal,
        base_precio_promo_usd: Decimal,
        porcentaje: Decimal,
        es_promo_referencial: bool = False,
    ) -> None:
        if emp_id is None or emp_id not in usuarios_map:
            return
        if base_precio_promo_usd <= Decimal("0.00") or porcentaje <= Decimal("0.00"):
            return
        comision = (base_precio_promo_usd * porcentaje / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if comision <= Decimal("0.00"):
            return

        pago_prev = pagos_existentes.get((origen_tipo, origen_id, emp_id, rol_com))
        estado_pago = "PAGADA" if pago_prev is not None else "PENDIENTE_PAGO"

        if rol_filtro != "TODOS" and rol_com != rol_filtro:
            return
        if empleado_id is not None and emp_id != empleado_id:
            return
        if sucursal_id is not None and suc_id != sucursal_id:
            return
        if estado_pago_filtro != "TODAS" and estado_pago != estado_pago_filtro:
            return

        emp = usuarios_map[emp_id]
        suc_nombre = (
            sucursales_map.get(suc_id, "")
            if suc_id is not None
            else (emp.sucursal.nombre if emp.sucursal else "Sin sucursal")
        )
        promo_red = redondear_usd(base_precio_promo_usd)
        cobrado_red = redondear_usd(monto_cobrado_cliente_usd)
        lineas_crudas.append(
            {
                "origen_tipo": origen_tipo,
                "origen_id": origen_id,
                "codigo_os": codigo_os,
                "fecha_cierre": fecha_cierre.isoformat(),
                "cliente": cliente or "Cliente General",
                "equipo": equipo or "Servicio Técnico",
                "sucursal_id": suc_id,
                "sucursal": suc_nombre or "Sin sucursal",
                "empleado_id": emp_id,
                "empleado_nombre": emp.nombre,
                "rol": rol_com,
                "monto_cobrado_cliente_usd": cobrado_red,
                "monto_servicio_usd": cobrado_red,
                "costo_repuestos_usd": redondear_usd(costo_repuestos_usd),
                "base_precio_promo_usd": promo_red,
                "base_neta_usd": promo_red,
                "es_promo_referencial": es_promo_referencial,
                "porcentaje": float(porcentaje),
                "comision_usd": redondear_usd(comision),
                "estado_pago": estado_pago,
                "fecha_pago": pago_prev.fecha_pago.isoformat() if pago_prev else None,
                "codigo_lote": pago_prev.codigo_lote if pago_prev else None,
                "referencia_pago": pago_prev.referencia if pago_prev else None,
            }
        )

    # 1. Ventas POS de Servicio Técnico (ESTRICTAMENTE estado CUADRADA/pagada; excluye ANULADA, DEVUELTA, CON_SALDO)
    ventas_st = (
        bd.query(Venta)
        .options(
            joinedload(Venta.cliente),
            joinedload(Venta.detalles).joinedload(VentaDetalle.articulo),
        )
        .filter(
            Venta.estado == EstadoVenta.CUADRADA.value,
            Venta.fecha >= fecha_desde,
            Venta.fecha <= fecha_hasta,
        )
        .order_by(Venta.fecha.desc(), Venta.id.desc())
        .all()
    )
    for v in ventas_st:
        monto_promo_serv = Decimal("0.00")
        monto_cobrado_serv = Decimal("0.00")
        costo_rep = Decimal("0.00")
        descs_serv: list[str] = []
        for det in v.detalles:
            es_serv = det.articulo is not None and det.articulo.tipo == TipoArticulo.SERVICIO.value
            if es_serv:
                sub_promo = (Decimal(str(det.precio_promo_usd or 0)) * Decimal(det.cantidad)).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                precio_cob_unit = (
                    det.precio_pactado_usd
                    if det.precio_pactado_usd is not None and det.precio_pactado_usd > 0
                    else (
                        det.precio_regular_usd
                        if det.precio_regular_usd is not None and det.precio_regular_usd > 0
                        else det.precio_promo_usd
                    )
                )
                sub_cob = (Decimal(str(precio_cob_unit or 0)) * Decimal(det.cantidad)).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                monto_promo_serv += sub_promo
                monto_cobrado_serv += sub_cob
                descs_serv.append(det.descripcion_servicio or det.descripcion or "Servicio Técnico")
            else:
                costo_rep += Decimal(str(getattr(det, "costo_total_snapshot_usd", 0) or 0)).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )

        es_ref_vta = False
        if monto_promo_serv <= Decimal("0.00") and monto_cobrado_serv > Decimal("0.00"):
            rec_vta = Decimal(str(getattr(v, "recargo_porcentaje_snapshot", 0) or 0))
            monto_promo_serv = _revertir_regular_a_promo(
                monto_cobrado_serv, rec_vta if rec_vta > 0 else recargo_vigente_pct
            )
            es_ref_vta = True

        if monto_promo_serv <= Decimal("0.00"):
            continue

        cliente_nom = v.cliente.nombre if v.cliente else "Cliente General"
        equipo_desc = " | ".join(descs_serv)[:160]
        origen_vta = getattr(v, "origen_venta", OrigenVenta.PASILLO.value) or OrigenVenta.PASILLO.value

        if v.tecnico_id is not None:
            _agregar_linea(
                origen_tipo="VENTA_POS",
                origen_id=v.id,
                codigo_os=v.numero_venta,
                fecha_cierre=v.fecha,
                cliente=cliente_nom,
                equipo=equipo_desc,
                suc_id=v.sucursal_id,
                emp_id=v.tecnico_id,
                rol_com="TECNICO",
                monto_cobrado_cliente_usd=monto_cobrado_serv,
                costo_repuestos_usd=costo_rep,
                base_precio_promo_usd=monto_promo_serv,
                porcentaje=PORCENTAJE_TECNICO_ST,
                es_promo_referencial=es_ref_vta,
            )

        if v.asesor_id is not None:
            asesor_u = usuarios_map.get(v.asesor_id)
            pct_as = _porcentaje_asesor_st(asesor_u, origen_vta)
            _agregar_linea(
                origen_tipo="VENTA_POS",
                origen_id=v.id,
                codigo_os=v.numero_venta,
                fecha_cierre=v.fecha,
                cliente=cliente_nom,
                equipo=equipo_desc,
                suc_id=v.sucursal_id,
                emp_id=v.asesor_id,
                rol_com="ASESOR",
                monto_cobrado_cliente_usd=monto_cobrado_serv,
                costo_repuestos_usd=costo_rep,
                base_precio_promo_usd=monto_promo_serv,
                porcentaje=pct_as,
                es_promo_referencial=es_ref_vta,
            )

    # 2. Casos Postventa de Servicio Técnico (TERMINADO / LISTO_PARA_ENTREGAR / ENTREGADO, sin venta_id duplicada)
    estados_caso_ok = {
        EstadoCasoPostventa.TERMINADO.value,
        EstadoCasoPostventa.LISTO_PARA_ENTREGAR.value,
        EstadoCasoPostventa.ENTREGADO.value,
    }
    casos_st = (
        bd.query(CasoPostventa)
        .options(
            joinedload(CasoPostventa.cliente),
            joinedload(CasoPostventa.presupuestos),
            joinedload(CasoPostventa.repuestos_usados),
        )
        .filter(
            CasoPostventa.tipo == TipoCasoPostventa.SERVICIO.value,
            CasoPostventa.estado.in_(estados_caso_ok),
        )
        .all()
    )
    for c in casos_st:
        if getattr(c, "venta_id", None) is not None:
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
        base_promo_caso = (
            Decimal(str(pres.precio_promo_usd))
            if getattr(pres, "precio_promo_usd", None) is not None and Decimal(str(pres.precio_promo_usd)) > Decimal("0.00")
            else Decimal(str(pres.mano_obra_usd or 0))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if base_promo_caso <= Decimal("0.00"):
            continue

        costo_rep = sum(
            (
                (r.costo_unitario_snapshot_usd * Decimal(r.cantidad))
                for r in (c.repuestos_usados or [])
            ),
            Decimal("0.00"),
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        monto_cob_caso = (
            Decimal(str(pres.monto_cobrado_usd))
            if getattr(pres, "monto_cobrado_usd", None) is not None and Decimal(str(pres.monto_cobrado_usd)) > Decimal("0.00")
            else (pres.total_promo_usd if pres.total_promo_usd > Decimal("0.00") else base_promo_caso)
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        if c.tecnico_id is not None:
            _agregar_linea(
                origen_tipo="CASO_POSTVENTA",
                origen_id=c.id,
                codigo_os=c.numero_caso,
                fecha_cierre=f_cierre,
                cliente=c.cliente.nombre if c.cliente else "Cliente General",
                equipo=c.descripcion_equipo,
                suc_id=c.sucursal_id,
                emp_id=c.tecnico_id,
                rol_com="TECNICO",
                monto_cobrado_cliente_usd=monto_cob_caso,
                costo_repuestos_usd=costo_rep,
                base_precio_promo_usd=base_promo_caso,
                porcentaje=PORCENTAJE_TECNICO_ST,
                es_promo_referencial=False,
            )

    # 3. Órdenes de Recepción Técnica de Servicio Técnico (RESUELTO_ENTREGADO con cobro > $0)
    ordenes_st = (
        bd.query(OrdenRecepcionTecnica)
        .filter(
            OrdenRecepcionTecnica.tipo_orden == TipoOrdenRecepcion.SERVICIO_TECNICO.value,
            OrdenRecepcionTecnica.estado == EstadoOrdenRecepcion.RESUELTO_ENTREGADO.value,
        )
        .all()
    )
    for o in ordenes_st:
        monto_cob_ord = (
            Decimal(str(o.monto_cobrado_usd))
            if getattr(o, "monto_cobrado_usd", None) is not None and Decimal(str(o.monto_cobrado_usd)) > Decimal("0.00")
            else Decimal(str(o.monto_pagado_ingreso_usd or 0))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if monto_cob_ord <= Decimal("0.00"):
            continue
        dt_ref = o.fecha_resolucion or o.fecha_recepcion
        if dt_ref is None:
            continue
        f_cierre = dt_ref.date() if isinstance(dt_ref, datetime) else dt_ref
        if f_cierre < fecha_desde or f_cierre > fecha_hasta:
            continue

        costo_rep = _costo_repuestos_json(o.repuestos_usados_json)
        if getattr(o, "precio_promo_usd", None) is not None and Decimal(str(o.precio_promo_usd)) > Decimal("0.00"):
            base_promo_ord = max(
                Decimal("0.00"), Decimal(str(o.precio_promo_usd)) - costo_rep
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            es_ref_ord = False
        else:
            promo_rev = _revertir_regular_a_promo(monto_cob_ord, recargo_vigente_pct)
            base_promo_ord = max(Decimal("0.00"), promo_rev - costo_rep).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            es_ref_ord = True

        if base_promo_ord <= Decimal("0.00"):
            continue

        equipo_txt = f"{o.marca} {o.modelo}".strip() or "Equipo Servicio Técnico"
        if o.tecnico_asignado_id is not None:
            _agregar_linea(
                origen_tipo="ORDEN_RECEPCION",
                origen_id=o.id,
                codigo_os=o.codigo,
                fecha_cierre=f_cierre,
                cliente=o.cliente_nombre,
                equipo=equipo_txt,
                suc_id=o.sucursal_id,
                emp_id=o.tecnico_asignado_id,
                rol_com="TECNICO",
                monto_cobrado_cliente_usd=monto_cob_ord,
                costo_repuestos_usd=costo_rep,
                base_precio_promo_usd=base_promo_ord,
                porcentaje=PORCENTAJE_TECNICO_ST,
                es_promo_referencial=es_ref_ord,
            )

        if o.recibido_por_id is not None and o.recibido_por_id != o.tecnico_asignado_id:
            asesor_u = usuarios_map.get(o.recibido_por_id)
            pct_as = _porcentaje_asesor_st(asesor_u, OrigenVenta.PASILLO.value)
            _agregar_linea(
                origen_tipo="ORDEN_RECEPCION",
                origen_id=o.id,
                codigo_os=o.codigo,
                fecha_cierre=f_cierre,
                cliente=o.cliente_nombre,
                equipo=equipo_txt,
                suc_id=o.sucursal_id,
                emp_id=o.recibido_por_id,
                rol_com="ASESOR",
                monto_cobrado_cliente_usd=monto_cob_ord,
                costo_repuestos_usd=costo_rep,
                base_precio_promo_usd=base_promo_ord,
                porcentaje=pct_as,
                es_promo_referencial=es_ref_ord,
            )

    # Agrupar por (empleado_id, rol)
    agrupado: dict[tuple[int, str], dict[str, Any]] = {}
    ordenes_unicas: set[tuple[str, int]] = set()
    empleados_unicos: set[int] = set()

    for ln in lineas_crudas:
        ordenes_unicas.add((ln["origen_tipo"], ln["origen_id"]))
        empleados_unicos.add(ln["empleado_id"])
        clave = (ln["empleado_id"], ln["rol"])
        if clave not in agrupado:
            agrupado[clave] = {
                "empleado_id": ln["empleado_id"],
                "nombre": ln["empleado_nombre"],
                "rol": ln["rol"],
                "sucursal": ln["sucursal"],
                "ordenes_atendidas": 0,
                "base_comisionable_usd": Decimal("0.00"),
                "porcentajes": set(),
                "total_comision_usd": Decimal("0.00"),
                "pendiente_usd": Decimal("0.00"),
                "pagado_usd": Decimal("0.00"),
                "estados": set(),
            }
        g = agrupado[clave]
        g["ordenes_atendidas"] += 1
        g["base_comisionable_usd"] += Decimal(str(ln["base_neta_usd"]))
        g["porcentajes"].add(ln["porcentaje"])
        com_d = Decimal(str(ln["comision_usd"]))
        g["total_comision_usd"] += com_d
        if ln["estado_pago"] == "PAGADA":
            g["pagado_usd"] += com_d
        else:
            g["pendiente_usd"] += com_d
        g["estados"].add(ln["estado_pago"])

    por_empleado: list[dict[str, Any]] = []
    for g in agrupado.values():
        pcts = sorted(g["porcentajes"])
        pct_aplicado = pcts[0] if len(pcts) == 1 else (
            float(
                (g["total_comision_usd"] * Decimal("100") / g["base_comisionable_usd"]).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            )
            if g["base_comisionable_usd"] > 0
            else 0.0
        )
        est_set = g["estados"]
        estado_emp = (
            "PAGADA"
            if est_set == {"PAGADA"}
            else ("PENDIENTE_PAGO" if est_set == {"PENDIENTE_PAGO"} else "PARCIAL")
        )
        por_empleado.append(
            {
                "empleado_id": g["empleado_id"],
                "nombre": g["nombre"],
                "rol": g["rol"],
                "sucursal": g["sucursal"],
                "ordenes_atendidas": g["ordenes_atendidas"],
                "base_comisionable_usd": redondear_usd(g["base_comisionable_usd"]),
                "porcentaje_aplicado": pct_aplicado,
                "total_comision_usd": redondear_usd(g["total_comision_usd"]),
                "pendiente_usd": redondear_usd(g["pendiente_usd"]),
                "pagado_usd": redondear_usd(g["pagado_usd"]),
                "estado_pago": estado_emp,
            }
        )

    por_empleado.sort(key=lambda x: (-x["total_comision_usd"], x["nombre"]))
    lineas_crudas.sort(key=lambda x: (x["fecha_cierre"], x["codigo_os"]), reverse=True)

    total_tec = sum(
        (Decimal(str(e["total_comision_usd"])) for e in por_empleado if e["rol"] == "TECNICO"),
        Decimal("0.00"),
    )
    total_ase = sum(
        (Decimal(str(e["total_comision_usd"])) for e in por_empleado if e["rol"] == "ASESOR"),
        Decimal("0.00"),
    )
    total_general = total_tec + total_ase

    return {
        "fecha_desde": fecha_desde.isoformat(),
        "fecha_hasta": fecha_hasta.isoformat(),
        "rol": rol_filtro,
        "estado_pago": estado_pago_filtro,
        "nota_regla_promo": NOTA_REGLA_PROMO,
        "resumen_quincena": {
            "total_a_pagar_usd": redondear_usd(total_general),
            "total_tecnicos_usd": redondear_usd(total_tec),
            "total_asesores_usd": redondear_usd(total_ase),
            "cantidad_ordenes_liquidadas": len(ordenes_unicas),
            "cantidad_empleados": len(empleados_unicos),
        },
        "por_empleado": por_empleado,
        "detalle_ordenes": lineas_crudas,
    }


@enrutador.get("/quincenal")
def obtener_comisiones_servicio_tecnico_quincenal(
    fecha_desde: date | None = Query(default=None),
    fecha_hasta: date | None = Query(default=None),
    rol: str = Query(default="TODOS"),
    empleado_id: int | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    estado_pago: str = Query(default="PENDIENTE_PAGO"),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    def_ini, def_fin = _rango_quincena_actual(hoy)
    f_desde = fecha_desde or def_ini
    f_hasta = fecha_hasta or def_fin
    if f_desde > f_hasta:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="fecha_desde no puede ser mayor que fecha_hasta.",
        )

    rol_norm = (rol or "TODOS").strip().upper()
    if rol_norm not in ("TODOS", "TECNICO", "ASESOR"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El parámetro rol debe ser TODOS, TECNICO o ASESOR.",
        )

    estado_norm = (estado_pago or "PENDIENTE_PAGO").strip().upper()
    if estado_norm not in ("PENDIENTE_PAGO", "PAGADA", "TODAS"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El parámetro estado_pago debe ser PENDIENTE_PAGO, PAGADA o TODAS.",
        )

    # Control de permisos: solo Dirección/Admin/Gerencia ven a todos; los demás solo sus propias comisiones
    if usuario_actual.rol not in ROLES_GESTION_COMISIONES_ST:
        empleado_id = usuario_actual.id

    return _recolectar_lineas_comision_st(
        bd=bd,
        fecha_desde=f_desde,
        fecha_hasta=f_hasta,
        rol_filtro=rol_norm,
        empleado_id=empleado_id,
        sucursal_id=sucursal_id,
        estado_pago_filtro=estado_norm,
    )


class MarcarPagadasSTEntrada(BaseModel):
    fecha_desde: date
    fecha_hasta: date
    empleado_id: int | None = None
    rol: str = "TODOS"
    sucursal_id: int | None = None
    caja_origen_id: int | None = None
    fecha_pago: date | None = None
    referencia: str = Field(default="", max_length=120)
    observaciones: str = Field(default="", max_length=400)


def _generar_codigo_lote_st(bd: Session, fecha_ref: date) -> str:
    prefijo = f"LCST-{fecha_ref.strftime('%Y%m')}-"
    cant = (
        bd.query(func.count(func.distinct(PagoComisionServicioTecnico.codigo_lote)))
        .filter(PagoComisionServicioTecnico.codigo_lote.like(f"{prefijo}%"))
        .scalar()
        or 0
    )
    seq = int(cant) + 1
    while True:
        cand = f"{prefijo}{seq:04d}"
        existe = (
            bd.query(PagoComisionServicioTecnico.id)
            .filter(PagoComisionServicioTecnico.codigo_lote == cand)
            .first()
        )
        if not existe:
            return cand
        seq += 1


@enrutador.post("/marcar-pagadas", status_code=status.HTTP_201_CREATED)
def marcar_comisiones_st_pagadas(
    datos: MarcarPagadasSTEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if usuario_actual.rol not in ROLES_LIQUIDACION_ST:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo Administración o Dirección pueden registrar el pago de comisiones de servicio técnico.",
        )
    if datos.fecha_desde > datos.fecha_hasta:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="fecha_desde no puede ser mayor que fecha_hasta.",
        )

    rol_norm = (datos.rol or "TODOS").strip().upper()
    if rol_norm not in ("TODOS", "TECNICO", "ASESOR"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El rol debe ser TODOS, TECNICO o ASESOR.",
        )

    # Verificar si ya existen líneas pagadas y obtener las pendientes
    pendientes_rep = _recolectar_lineas_comision_st(
        bd=bd,
        fecha_desde=datos.fecha_desde,
        fecha_hasta=datos.fecha_hasta,
        rol_filtro=rol_norm,
        empleado_id=datos.empleado_id,
        sucursal_id=datos.sucursal_id,
        estado_pago_filtro="PENDIENTE_PAGO",
    )
    lineas_a_pagar = pendientes_rep["detalle_ordenes"]
    if not lineas_a_pagar:
        # Revisar si hay órdenes ya pagadas para devolver 409 claro anti-doble-pago
        pagadas_rep = _recolectar_lineas_comision_st(
            bd=bd,
            fecha_desde=datos.fecha_desde,
            fecha_hasta=datos.fecha_hasta,
            rol_filtro=rol_norm,
            empleado_id=datos.empleado_id,
            sucursal_id=datos.sucursal_id,
            estado_pago_filtro="PAGADA",
        )
        if pagadas_rep["detalle_ordenes"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Las comisiones de servicio técnico seleccionadas ya fueron pagadas anteriormente (doble pago bloqueado).",
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No existen comisiones de servicio técnico pendientes por pagar en el rango seleccionado.",
        )

    # Resolver caja/banco de origen
    instrumento: InstrumentoFinanciero | None = None
    if datos.caja_origen_id is not None:
        instrumento = (
            bd.query(InstrumentoFinanciero)
            .filter(
                InstrumentoFinanciero.id == datos.caja_origen_id,
                InstrumentoFinanciero.activo.is_(True),
            )
            .first()
        )
        if instrumento is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="La caja/banco de origen seleccionada no existe o está inactiva.",
            )
    else:
        instrumento = (
            bd.query(InstrumentoFinanciero)
            .filter(
                InstrumentoFinanciero.activo.is_(True),
                InstrumentoFinanciero.moneda != MonedaInstrumento.BS.value,
            )
            .order_by(InstrumentoFinanciero.id.asc())
            .first()
        ) or (
            bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.activo.is_(True))
            .order_by(InstrumentoFinanciero.id.asc())
            .first()
        )
        if instrumento is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No hay instrumentos financieros activos para registrar el egreso.",
            )

    hoy = obtener_fecha_hoy()
    f_pago = datos.fecha_pago or hoy
    monto_total = sum(
        (Decimal(str(ln["comision_usd"])) for ln in lineas_a_pagar),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    es_bs = instrumento.moneda == MonedaInstrumento.BS.value
    tasa_bcv = Decimal("0.00")
    monto_origen = monto_total
    if es_bs:
        tasa_dia = bd.query(TasaDiaria).order_by(TasaDiaria.fecha.desc()).first()
        if tasa_dia and tasa_dia.tasa_bcv > 0:
            tasa_bcv = tasa_dia.tasa_bcv
            monto_origen = (monto_total * tasa_bcv).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    codigo_lote = _generar_codigo_lote_st(bd, f_pago)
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
            categoria="Comisiones Servicio Técnico",
            origen_tipo="LIQUIDACION_COMISION_ST",
            origen_id=0,
            nota=(
                f"Pago quincenal comisiones ST {codigo_lote} "
                f"({datos.fecha_desde.isoformat()} al {datos.fecha_hasta.isoformat()})"
            ),
        )
        bd.add(pago_egreso)
        bd.flush()

        for ln in lineas_a_pagar:
            reg = PagoComisionServicioTecnico(
                codigo_lote=codigo_lote,
                origen_tipo=ln["origen_tipo"],
                origen_id=ln["origen_id"],
                codigo_os=ln["codigo_os"],
                empleado_id=ln["empleado_id"],
                rol_comision=ln["rol"],
                sucursal_id=ln["sucursal_id"],
                fecha_desde=datos.fecha_desde,
                fecha_hasta=datos.fecha_hasta,
                fecha_pago=f_pago,
                base_neta_usd=Decimal(str(ln["base_neta_usd"])),
                porcentaje_aplicado=Decimal(str(ln["porcentaje"])),
                comision_usd=Decimal(str(ln["comision_usd"])),
                caja_origen_id=instrumento.id,
                referencia=ref_limpia,
                observaciones=datos.observaciones.strip(),
                movimiento_pago_id=pago_egreso.id,
                pagado_por_id=usuario_actual.id,
            )
            bd.add(reg)

        # Asiento contable cuadrado ($0.00 diferencia):
        # Debe 6.1.01 (Gasto Comisiones) / Haber 1.1.01 (Cajas y Bancos)
        from app.servicios.contabilidad import crear_asiento_contable

        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=f_pago,
            descripcion=(
                f"Pago Comisiones Servicio Técnico {codigo_lote} "
                f"({datos.fecha_desde.isoformat()} al {datos.fecha_hasta.isoformat()})"
            ),
            origen_tipo="LIQUIDACION_COMISION_ST",
            origen_id=pago_egreso.id,
            lineas=[
                {
                    "cuenta_codigo": "6.1.01",
                    "debe_usd": monto_total,
                    "haber_usd": 0,
                    "nota": f"Gasto comisiones servicio técnico ({codigo_lote})",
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
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error al registrar el pago de comisiones de servicio técnico: {exc}",
        ) from exc

    return {
        "codigo_lote": codigo_lote,
        "fecha_pago": f_pago.isoformat(),
        "cantidad_lineas_pagadas": len(lineas_a_pagar),
        "monto_total_usd": redondear_usd(monto_total),
        "caja_origen": instrumento.nombre,
        "referencia": ref_limpia,
        "estado": "PAGADA",
    }


def _generar_excel_st_quincenal(datos: dict[str, Any]) -> bytes:
    wb = Workbook()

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
        f"Rol: {datos['rol']}  |  Estado: {datos['estado_pago']}  |  {NOTA_REGLA_PROMO}"
    )

    # Hoja 1: Resumen_Por_Empleado
    ws1 = wb.active
    ws1.title = "Resumen_Por_Empleado"
    cols1 = [
        "Empleado",
        "Rol",
        "Sucursal",
        "Órdenes Atendidas",
        "Base Comisionable — Precio Promo ($)",
        "% Comisión",
        "Comisión a Pagar ($)",
        "Estado Pago",
    ]
    ws1.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(cols1))
    ws1.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(cols1))
    ws1.cell(1, 1, "ALFA IMPORTACIONES — NÓMINA QUINCENAL DE COMISIONES DE SERVICIO TÉCNICO").font = font_title
    ws1.cell(1, 1).fill = fill_title
    ws1.cell(2, 1, sub).font = font_sub
    ws1.cell(2, 1).fill = fill_title
    ws1.row_dimensions[1].height = 24
    ws1.row_dimensions[2].height = 18

    for idx, col_name in enumerate(cols1, start=1):
        c = ws1.cell(4, idx, col_name)
        c.font = font_hdr
        c.fill = fill_hdr
        c.border = borde
        c.alignment = Alignment(horizontal="center", vertical="center")
    ws1.freeze_panes = "A5"

    empleados = datos.get("por_empleado", [])
    for i, e in enumerate(empleados):
        r = 5 + i
        vals = [
            e["nombre"],
            e["rol"],
            e["sucursal"],
            e["ordenes_atendidas"],
            float(e["base_comisionable_usd"]),
            float(e["porcentaje_aplicado"]) / 100.0,
            float(e["total_comision_usd"]),
            e["estado_pago"],
        ]
        for ci, val in enumerate(vals, start=1):
            c = ws1.cell(r, ci, val)
            c.font = font_bold if ci == 7 else font_norm
            c.border = borde
            if i % 2 == 1:
                c.fill = fill_alt
            if ci in (5, 7):
                c.number_format = "$#,##0.00"
                c.alignment = Alignment(horizontal="right")
            elif ci == 6:
                c.number_format = "0.00%"
                c.alignment = Alignment(horizontal="right")
            elif ci == 4:
                c.alignment = Alignment(horizontal="center")

    r_tot = 5 + len(empleados)
    tots1 = [
        "TOTAL QUINCENA",
        f"{len(empleados)} registro(s)",
        "",
        sum(int(e["ordenes_atendidas"]) for e in empleados),
        sum(float(e["base_comisionable_usd"]) for e in empleados),
        "",
        sum(float(e["total_comision_usd"]) for e in empleados),
        "",
    ]
    for ci, val in enumerate(tots1, start=1):
        c = ws1.cell(r_tot, ci, val)
        c.font = font_bold
        c.fill = fill_tot
        c.border = borde
        if ci in (5, 7):
            c.number_format = "$#,##0.00"
            c.alignment = Alignment(horizontal="right")
        elif ci == 4:
            c.alignment = Alignment(horizontal="center")

    # Hoja 2: Detalle_Ordenes
    ws2 = wb.create_sheet("Detalle_Ordenes")
    cols2 = [
        "Código OS / Nota",
        "Fecha Cierre",
        "Empleado",
        "Rol",
        "Sucursal",
        "Cliente",
        "Equipo / Servicio",
        "Monto Cobrado Cliente ($)",
        "Costo Repuestos ($)",
        "Base Comisionable — Precio Promo ($)",
        "Promo Ref.",
        "% Comisión",
        "Comisión a Pagar ($)",
        "Estado Pago",
        "Fecha Pago",
        "Referencia",
    ]
    ws2.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(cols2))
    ws2.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(cols2))
    ws2.cell(1, 1, "DETALLE AUDITABLE DE ÓRDENES DE SERVICIO TÉCNICO (BASE PRECIO PROMO)").font = font_title
    ws2.cell(1, 1).fill = fill_title
    ws2.cell(2, 1, sub).font = font_sub
    ws2.cell(2, 1).fill = fill_title

    for idx, col_name in enumerate(cols2, start=1):
        c = ws2.cell(4, idx, col_name)
        c.font = font_hdr
        c.fill = fill_hdr
        c.border = borde
        c.alignment = Alignment(horizontal="center", vertical="center")
    ws2.freeze_panes = "A5"

    detalles = datos.get("detalle_ordenes", [])
    for i, d in enumerate(detalles):
        r = 5 + i
        vals = [
            d["codigo_os"],
            d["fecha_cierre"],
            d["empleado_nombre"],
            d["rol"],
            d["sucursal"],
            d["cliente"],
            d["equipo"],
            float(d.get("monto_cobrado_cliente_usd", d["monto_servicio_usd"])),
            float(d["costo_repuestos_usd"]),
            float(d.get("base_precio_promo_usd", d["base_neta_usd"])),
            "SÍ" if d.get("es_promo_referencial") else "NO",
            float(d["porcentaje"]) / 100.0,
            float(d["comision_usd"]),
            d["estado_pago"],
            d.get("fecha_pago") or "",
            d.get("referencia_pago") or "",
        ]
        for ci, val in enumerate(vals, start=1):
            c = ws2.cell(r, ci, val)
            c.font = font_bold if ci == 13 else font_norm
            c.border = borde
            if i % 2 == 1:
                c.fill = fill_alt
            if ci in (8, 9, 10, 13):
                c.number_format = "$#,##0.00"
                c.alignment = Alignment(horizontal="right")
            elif ci == 12:
                c.number_format = "0.00%"
                c.alignment = Alignment(horizontal="right")
            elif ci == 11:
                c.alignment = Alignment(horizontal="center")

    for ws in (ws1, ws2):
        for col in ws.columns:
            col_i = col[0].column
            w = 12
            for cell in col:
                if cell.row <= 2:
                    continue
                w = max(w, min(len(str(cell.value or "")) + 3, 42))
            ws.column_dimensions[get_column_letter(col_i)].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _generar_pdf_st_quincenal(datos: dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    w, h = letter
    y = h - 42

    def _nueva_pagina() -> float:
        c.showPage()
        return h - 42

    # Cabecera
    c.setFillColorRGB(0.0, 0.21, 0.4)
    c.rect(36, y - 46, w - 72, 54, fill=1, stroke=0)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 12.5)
    c.drawString(48, y - 12, "ALFA IMPORTACIONES — NÓMINA DE COMISIONES DE SERVICIO TÉCNICO")
    c.setFont("Helvetica", 8.5)
    c.drawString(
        48,
        y - 25,
        f"Quincena: {datos['fecha_desde']} al {datos['fecha_hasta']}  |  Rol: {datos['rol']}  |  Estado: {datos['estado_pago']}",
    )
    c.setFont("Helvetica-Oblique", 8)
    c.drawString(48, y - 38, NOTA_REGLA_PROMO)
    y -= 64

    res = datos["resumen_quincena"]
    c.setFillColorRGB(0.06, 0.09, 0.16)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(
        36,
        y,
        f"Total a Pagar: ${res['total_a_pagar_usd']:,.2f}   |   "
        f"Técnicos: ${res['total_tecnicos_usd']:,.2f}   |   "
        f"Asesores: ${res['total_asesores_usd']:,.2f}   |   "
        f"Órdenes: {res['cantidad_ordenes_liquidadas']}",
    )
    y -= 20

    # Tabla resumen por empleado con columna de firma
    c.setFillColorRGB(0.93, 0.95, 0.98)
    c.rect(36, y - 14, w - 72, 18, fill=1, stroke=0)
    c.setFillColorRGB(0, 0.21, 0.4)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(40, y - 9, "EMPLEADO")
    c.drawString(175, y - 9, "ROL")
    c.drawString(235, y - 9, "ÓRD.")
    c.drawRightString(330, y - 9, "BASE PROMO ($)")
    c.drawRightString(410, y - 9, "COMISIÓN ($)")
    c.drawString(425, y - 9, "ESTADO")
    c.drawString(500, y - 9, "FIRMA RECIBIDO")
    y -= 22

    c.setFont("Helvetica", 8.5)
    c.setFillColorRGB(0.06, 0.09, 0.16)
    for emp in datos.get("por_empleado", []):
        if y < 95:
            y = _nueva_pagina()
        c.drawString(40, y, str(emp["nombre"])[:26])
        c.drawString(185, y, str(emp["rol"]))
        c.drawString(250, y, str(emp["ordenes_atendidas"]))
        c.drawRightString(330, y, f"${emp['base_comisionable_usd']:,.2f}")
        c.setFont("Helvetica-Bold", 8.5)
        c.drawRightString(410, y, f"${emp['total_comision_usd']:,.2f}")
        c.setFont("Helvetica", 8)
        c.drawString(425, y, str(emp["estado_pago"]))
        c.line(498, y - 2, w - 40, y - 2)
        y -= 20

    # Bloque de firmas de cierre
    if y < 110:
        y = _nueva_pagina()
    y -= 28
    c.setStrokeColorRGB(0.4, 0.45, 0.52)
    c.line(48, y, 240, y)
    c.line(340, y, 540, y)
    c.setFont("Helvetica", 8.5)
    c.drawCentredString(144, y - 12, "Elaborado / Administración")
    c.drawCentredString(440, y - 12, "Aprobado / Dirección General")

    c.save()
    return buf.getvalue()


@enrutador.get("/quincenal/exportar")
def exportar_comisiones_st_quincenal(
    formato: str = Query(default="excel"),
    fecha_desde: date | None = Query(default=None),
    fecha_hasta: date | None = Query(default=None),
    rol: str = Query(default="TODOS"),
    empleado_id: int | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    estado_pago: str = Query(default="PENDIENTE_PAGO"),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    datos = obtener_comisiones_servicio_tecnico_quincenal(
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        rol=rol,
        empleado_id=empleado_id,
        sucursal_id=sucursal_id,
        estado_pago=estado_pago,
        usuario_actual=usuario_actual,
        bd=bd,
    )
    fmt = (formato or "excel").strip().lower()
    sufijo = f"{datos['fecha_desde']}_a_{datos['fecha_hasta']}"
    if fmt == "pdf":
        contenido = _generar_pdf_st_quincenal(datos)
        return Response(
            content=contenido,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="Nomina_Comisiones_ST_{sufijo}.pdf"'
            },
        )
    if fmt == "excel":
        contenido = _generar_excel_st_quincenal(datos)
        return Response(
            content=contenido,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f'attachment; filename="Comisiones_Servicio_Tecnico_{sufijo}.xlsx"'
            },
        )
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Formato inválido. Usa formato=excel o formato=pdf.",
    )
