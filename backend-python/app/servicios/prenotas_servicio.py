from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import json
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy.orm import Session, joinedload

from app.configuracion import configuracion
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_finanzas import Venta, VentaDetalle
from app.modelos_logistica import Equipo, EstadoEquipo
from app.modelos_prenotas import EstadoPreNota, PreNotaHistorial, PreNotaItem, PreNotaVenta
from app.servicios.supabase_storage import obtener_url_firmada_cedula

HORAS_VIGENCIA_PRENOTA = 48

ROLES_AUDITORIA_PRENOTAS = {
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.DIRECTOR.value,
    RolUsuario.LIDER_VENTAS.value,
    RolUsuario.LIDER.value,
}

ROLES_OPERATIVOS_PRENOTAS = ROLES_AUDITORIA_PRENOTAS | {
    RolUsuario.ENCARGADO_TIENDA.value,
    RolUsuario.ASESORA.value,
}


def _q2(val: Decimal | float | int | str | None) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def ahora_ve() -> datetime:
    return datetime.now(ZoneInfo(configuracion.ZONA_HORARIA))


def _como_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        # SQLite devuelve datetimes naive; asumimos UTC o zona local consistente
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _ahora_utc() -> datetime:
    return datetime.now(timezone.utc)


def generar_codigo_prenota(bd: Session) -> str:
    hoy = ahora_ve().strftime("%Y%m%d")
    prefijo = f"PN-{hoy}-"
    existentes = (
        bd.query(PreNotaVenta.codigo)
        .filter(PreNotaVenta.codigo.like(f"{prefijo}%"))
        .all()
    )
    max_n = 0
    for (cod,) in existentes:
        if not cod:
            continue
        suf = str(cod)[len(prefijo):]
        if suf.isdigit():
            max_n = max(max_n, int(suf))
    return f"{prefijo}{max_n + 1:03d}"


def registrar_historial_prenota(
    bd: Session,
    *,
    pre_nota_id: int,
    evento: str,
    usuario: Usuario | None = None,
    campo_modificado: str | None = None,
    valor_anterior: str | None = None,
    valor_nuevo: str | None = None,
    motivo: str | None = None,
) -> PreNotaHistorial:
    h = PreNotaHistorial(
        pre_nota_id=pre_nota_id,
        evento=evento,
        usuario_id=usuario.id if usuario else None,
        rol=usuario.rol if usuario else "SISTEMA",
        campo_modificado=campo_modificado,
        valor_anterior=valor_anterior,
        valor_nuevo=valor_nuevo,
        motivo=motivo,
    )
    bd.add(h)
    bd.flush()
    return h


def verificar_y_vencer_prenota(bd: Session, pn: PreNotaVenta) -> bool:
    """
    Si la Pre-Nota está PENDIENTE y superó vence_en (48h), la marca automáticamente
    como VENCIDA y registra VENCIMIENTO_AUTO_48H en pre_nota_historial.
    Retorna True si venció en esta evaluación.
    """
    if pn.estado != EstadoPreNota.PENDIENTE.value:
        return False
    vence_utc = _como_utc(pn.vence_en)
    if vence_utc is not None and _ahora_utc() > vence_utc:
        pn.estado = EstadoPreNota.VENCIDA.value
        registrar_historial_prenota(
            bd,
            pre_nota_id=pn.id,
            evento="VENCIMIENTO_AUTO_48H",
            usuario=None,
            campo_modificado="estado",
            valor_anterior=EstadoPreNota.PENDIENTE.value,
            valor_nuevo=EstadoPreNota.VENCIDA.value,
            motivo="Vencimiento automático al superar las 48 horas de vigencia.",
        )
        bd.flush()
        return True
    return False


def vencer_prenotas_expiradas_en_lote(bd: Session) -> int:
    """Marca como VENCIDA todas las Pre-Notas PENDIENTE cuya fecha vence_en ya expiró."""
    pendientes = (
        bd.query(PreNotaVenta)
        .filter(PreNotaVenta.estado == EstadoPreNota.PENDIENTE.value)
        .all()
    )
    vencidas = 0
    for pn in pendientes:
        if verificar_y_vencer_prenota(bd, pn):
            vencidas += 1
    if vencidas > 0:
        bd.commit()
    return vencidas


def _parsear_pagos_estimados(raw: str | None) -> list[dict[str, Any]]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if not isinstance(data, list):
            return []
        salida: list[dict[str, Any]] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            metodo = str(item.get("metodo") or "").strip()
            monto = float(_q2(item.get("monto_usd") or 0))
            if not metodo or monto <= 0:
                continue
            inst_id = item.get("instrumento_id")
            salida.append({
                "instrumento_id": int(inst_id) if inst_id not in (None, "", 0) else None,
                "metodo": metodo,
                "monto_usd": monto,
                "referencia": str(item.get("referencia") or "").strip(),
            })
        return salida
    except Exception:
        return []


def _segundos_restantes(pn: PreNotaVenta) -> int:
    if pn.estado != EstadoPreNota.PENDIENTE.value:
        return 0
    vence_utc = _como_utc(pn.vence_en)
    if vence_utc is None:
        return 0
    diff = int((vence_utc - _ahora_utc()).total_seconds())
    return max(0, diff)


def serializar_items_prenota(pn: PreNotaVenta) -> list[dict[str, Any]]:
    raw_items = list(getattr(pn, "items", None) or [])
    if raw_items:
        raw_items.sort(key=lambda x: (int(x.orden or 1), int(x.id or 0)))
        return [
            {
                "id": it.id,
                "orden": int(it.orden or idx + 1),
                "modelo_ofrecido_original": it.modelo_ofrecido_original,
                "modelo_ofrecido_actual": it.modelo_ofrecido_actual,
                "cantidad": int(it.cantidad or 1),
                "precio_unitario_original_usd": float(_q2(it.precio_unitario_original_usd)),
                "precio_unitario_actual_usd": float(_q2(it.precio_unitario_actual_usd)),
                "subtotal_usd": float(_q2(it.subtotal_usd)),
                "detalle_expansion": (it.detalle_expansion or "").strip(),
            }
            for idx, it in enumerate(raw_items)
        ]
    # Fallback 100% compatible con Pre-Notas históricas sin filas en pre_nota_items
    return [
        {
            "id": None,
            "orden": 1,
            "modelo_ofrecido_original": pn.modelo_ofrecido_original,
            "modelo_ofrecido_actual": pn.modelo_ofrecido_actual,
            "cantidad": 1,
            "precio_unitario_original_usd": float(_q2(pn.precio_ofrecido_original_usd)),
            "precio_unitario_actual_usd": float(_q2(pn.precio_ofrecido_actual_usd)),
            "subtotal_usd": float(_q2(pn.precio_ofrecido_actual_usd)),
            "detalle_expansion": "",
        }
    ]


def resumen_modelos_prenota(items: list[dict[str, Any]]) -> str:
    if not items:
        return ""
    if len(items) == 1 and int(items[0].get("cantidad") or 1) == 1:
        mod = str(items[0].get("modelo_ofrecido_actual") or items[0].get("modelo_ofrecido") or "").strip()
        exp = str(items[0].get("detalle_expansion") or "").strip()
        return (f"{mod} ({exp})" if exp and exp.lower() not in mod.lower() else mod)[:220]
    partes = []
    for it in items:
        cant = int(it.get("cantidad") or 1)
        mod = str(it.get("modelo_ofrecido_actual") or it.get("modelo_ofrecido") or "").strip()
        exp = str(it.get("detalle_expansion") or "").strip()
        etq = f"{mod} ({exp})" if exp and exp.lower() not in mod.lower() else mod
        partes.append(f"{cant}x {etq}")
    return " + ".join(partes)[:220]


def serializar_prenota(
    pn: PreNotaVenta,
    *,
    incluir_historial: bool = False,
    incluir_comparativa_venta: bool = False,
) -> dict[str, Any]:
    items_ser = serializar_items_prenota(pn)
    cantidad_equipos_total = sum(int(it["cantidad"]) for it in items_ser)
    foto_firmada = obtener_url_firmada_cedula(pn.foto_cedula_url)
    foto_comp_raw = getattr(pn, "foto_comprobante_url", None)
    foto_comp_firmada = obtener_url_firmada_cedula(foto_comp_raw) if foto_comp_raw else None
    pagos_est = _parsear_pagos_estimados(getattr(pn, "pagos_estimados_json", "[]"))
    usa_cashea_val = bool(getattr(pn, "usa_cashea", False)) or any(
        "cashea" in (p.get("metodo") or "").lower() for p in pagos_est
    )
    nro_cashea_val = (getattr(pn, "numero_orden_cashea", "") or "").strip()
    metodo_ent_val = (getattr(pn, "metodo_entrega", None) or "Tienda").strip()
    datos_ent_raw = (getattr(pn, "datos_entrega_json", "") or "").strip()
    datos_ent_val: dict[str, Any] | None = None
    if datos_ent_raw:
        try:
            parsed_ent = json.loads(datos_ent_raw)
            if isinstance(parsed_ent, dict):
                datos_ent_val = parsed_ent
        except Exception:
            datos_ent_val = None
    historial_items = list(getattr(pn, "historial", None) or [])
    reasigs = [h for h in historial_items if getattr(h, "evento", None) == "REASIGNACION_TIENDA"]
    ultima_reasig = None
    if reasigs:
        ult = sorted(reasigs, key=lambda x: x.id or 0)[-1]
        ultima_reasig = {
            "desde": ult.valor_anterior or "",
            "hacia": ult.valor_nuevo or "",
            "motivo": ult.motivo or "",
            "usuario_nombre": ult.usuario.nombre if ult.usuario else "",
            "timestamp": ult.timestamp.isoformat() if ult.timestamp else None,
        }

    data: dict[str, Any] = {
        "id": pn.id,
        "codigo": pn.codigo,
        "asesor_online_id": pn.asesor_online_id,
        "asesor_online_nombre": pn.asesor_online.nombre if pn.asesor_online else "",
        "sucursal_destino_id": pn.sucursal_destino_id,
        "sucursal_destino_nombre": pn.sucursal_destino.nombre if pn.sucursal_destino else "",
        "fue_reasignada": bool(reasigs),
        "ultima_reasignacion": ultima_reasig,
        "origen_venta": (getattr(pn, "origen_venta", None) or "LEAD").strip().upper(),
        "cliente_nombre": pn.cliente_nombre,
        "cliente_cedula": pn.cliente_cedula,
        "cliente_telefono": pn.cliente_telefono,
        "tiene_foto_cedula": bool(pn.foto_cedula_url),
        "foto_cedula_firmada_url": foto_firmada,
        "tiene_foto_comprobante": bool(foto_comp_raw),
        "foto_comprobante_firmada_url": foto_comp_firmada,
        # Snapshot Original Inmutable
        "modelo_ofrecido_original": pn.modelo_ofrecido_original,
        "precio_ofrecido_original_usd": float(_q2(pn.precio_ofrecido_original_usd)),
        "observaciones_online_original": pn.observaciones_online_original,
        # Oferta Vigente
        "modelo_ofrecido_actual": pn.modelo_ofrecido_actual,
        "precio_ofrecido_actual_usd": float(_q2(pn.precio_ofrecido_actual_usd)),
        "cantidad_equipos_total": cantidad_equipos_total,
        "items": items_ser,
        "forma_pago_estimada": pn.forma_pago_estimada,
        "pagos_estimados": pagos_est,
        "usa_cashea": usa_cashea_val,
        "numero_orden_cashea": nro_cashea_val,
        "metodo_entrega": metodo_ent_val,
        "datos_entrega": datos_ent_val,
        "observaciones_online": pn.observaciones_online,
        # Vigencia y cierre
        "estado": pn.estado,
        "vence_en": pn.vence_en.isoformat() if pn.vence_en else None,
        "segundos_restantes": _segundos_restantes(pn),
        "venta_id": pn.venta_id,
        "asesor_tienda_id": pn.asesor_tienda_id,
        "asesor_tienda_nombre": pn.asesor_tienda.nombre if pn.asesor_tienda else None,
        "motivo_cambio_tienda": pn.motivo_cambio_tienda,
        "tiene_diferencia_vs_prenota": bool(pn.tiene_diferencia_vs_prenota),
        "hubo_edicion_online": (
            pn.modelo_ofrecido_actual != pn.modelo_ofrecido_original
            or _q2(pn.precio_ofrecido_actual_usd) != _q2(pn.precio_ofrecido_original_usd)
            or (pn.observaciones_online or "") != (pn.observaciones_online_original or "")
        ),
        "created_at": pn.created_at.isoformat() if pn.created_at else None,
        "updated_at": pn.updated_at.isoformat() if pn.updated_at else None,
    }

    if incluir_comparativa_venta and pn.venta is not None:
        v: Venta = pn.venta
        equipos_vendidos = []
        for det in (v.detalles or []):
            eq = det.equipo
            if eq is not None:
                equipos_vendidos.append(
                    {
                        "serial": eq.serial,
                        "modelo": f"{eq.marca} {eq.modelo}".strip(),
                        "precio_promo_usd": float(_q2(det.precio_promo_usd)),
                    }
                )
        data["venta_final"] = {
            "venta_id": v.id,
            "numero_venta": v.numero_venta,
            "fecha": v.fecha.isoformat() if v.fecha else None,
            "origen_venta": v.origen_venta,
            "total_promo_usd": float(_q2(v.total_promo_usd)),
            "equipos": equipos_vendidos,
        }

    if incluir_historial:
        data["historial"] = [
            {
                "id": h.id,
                "evento": h.evento,
                "usuario_id": h.usuario_id,
                "usuario_nombre": h.usuario.nombre if h.usuario else "Sistema",
                "rol": h.rol,
                "campo_modificado": h.campo_modificado,
                "valor_anterior": h.valor_anterior,
                "valor_nuevo": h.valor_nuevo,
                "motivo": h.motivo,
                "timestamp": h.timestamp.isoformat() if h.timestamp else None,
            }
            for h in (pn.historial or [])
        ]
    return data


def _coincide_modelo_item(modelo_item: str, modelo_equipo: str) -> bool:
    a = (modelo_item or "").strip().lower()
    b = (modelo_equipo or "").strip().lower()
    if not a or not b:
        return False
    if a in b or b in a:
        return True
    toks_a = {t for t in a.replace("/", " ").replace("-", " ").replace("(", " ").replace(")", " ").split() if len(t) >= 2}
    toks_b = {t for t in b.replace("/", " ").replace("-", " ").replace("(", " ").replace(")", " ").split() if len(t) >= 2}
    return bool(toks_a and toks_b and len(toks_a & toks_b) >= min(2, len(toks_b)))


def validar_y_preparar_prenota_para_venta(
    bd: Session,
    *,
    pre_nota_id: int,
    equipos_seleccionados: list[Equipo],
    motivo_cambio_tienda: str | None,
) -> PreNotaVenta:
    """
    Valida que la Pre-Nota esté PENDIENTE y dentro de sus 48h vigentes antes de crear la Venta.
    Valida cantidad exacta de equipos físicos (soporte multi-equipo), seriales no duplicados y tienda destino.
    Si venció, persiste VENCIMIENTO_AUTO_48H y rechaza con 422.
    Si cambió de modelo en tienda y no trae motivo_cambio_tienda, rechaza con 422.
    """
    pn = (
        bd.query(PreNotaVenta)
        .options(
            joinedload(PreNotaVenta.asesor_online),
            joinedload(PreNotaVenta.items),
        )
        .filter(PreNotaVenta.id == pre_nota_id)
        .first()
    )
    if pn is None:
        raise HTTPException(status_code=404, detail=f"Pre-Nota ID {pre_nota_id} no encontrada.")

    if verificar_y_vencer_prenota(bd, pn):
        bd.commit()
        raise HTTPException(
            status_code=422,
            detail=f"La Pre-Nota {pn.codigo} venció automáticamente (superó las 48 horas). Solicita reactivación a Líder de Ventas o Administración.",
        )

    if pn.estado != EstadoPreNota.PENDIENTE.value:
        raise HTTPException(
            status_code=422,
            detail=f"La Pre-Nota {pn.codigo} está en estado '{pn.estado}' y no puede facturarse.",
        )

    if not equipos_seleccionados:
        raise HTTPException(
            status_code=422,
            detail="Para cerrar una Pre-Nota en tienda debes seleccionar al menos un equipo físico con Serial real.",
        )

    # Validar seriales no duplicados
    vistos_ids: set[int] = set()
    vistos_seriales: set[str] = set()
    for eq in equipos_seleccionados:
        sn = (eq.serial or "").strip().upper()
        if eq.id in vistos_ids or (sn and sn in vistos_seriales):
            raise HTTPException(
                status_code=422,
                detail=f"El serial '{eq.serial}' está duplicado en el cierre de la Pre-Nota {pn.codigo}. Cada unidad debe tener un serial distinto.",
            )
        vistos_ids.add(eq.id)
        if sn:
            vistos_seriales.add(sn)

    # Validar cantidad exacta de unidades físicas requeridas por la Pre-Nota
    items_pn = list(getattr(pn, "items", None) or [])
    cantidad_requerida = sum(int(it.cantidad or 1) for it in items_pn) if items_pn else 1
    if len(equipos_seleccionados) != cantidad_requerida:
        raise HTTPException(
            status_code=422,
            detail=(
                f"La Pre-Nota {pn.codigo} requiere exactamente {cantidad_requerida} equipo(s) físico(s) "
                f"con serial único (seleccionaste {len(equipos_seleccionados)})."
            ),
        )

    # Validar pertenencia a sucursal destino y estado LISTO/DISPONIBLE
    for eq in equipos_seleccionados:
        if eq.ubicacion_id != pn.sucursal_destino_id:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"El equipo '{eq.serial}' no pertenece a la sucursal destino de la Pre-Nota {pn.codigo}."
                ),
            )
        if (eq.estado or "").strip().upper() not in (EstadoEquipo.LISTO.value, "DISPONIBLE"):
            raise HTTPException(
                status_code=422,
                detail=f"El equipo '{eq.serial}' no está en estado LISTO (estado actual: {eq.estado}).",
            )

    modelos_vendidos = [f"{e.marca} {e.modelo}".strip().lower() for e in equipos_seleccionados]
    if items_pn:
        coincide_modelo = all(
            any(_coincide_modelo_item(it.modelo_ofrecido_actual, m) for m in modelos_vendidos)
            for it in items_pn
        )
    else:
        modelo_prenota_norm = (pn.modelo_ofrecido_actual or "").strip().lower()
        coincide_modelo = any(
            _coincide_modelo_item(modelo_prenota_norm, m)
            for m in modelos_vendidos
        )

    if not coincide_modelo and not (motivo_cambio_tienda or "").strip():
        raise HTTPException(
            status_code=422,
            detail=(
                f"El modelo vendido difiere del ofrecido en la Pre-Nota ({pn.modelo_ofrecido_actual}). "
                "Debes indicar el motivo del cambio en tienda."
            ),
        )
    return pn


def cerrar_prenota_con_venta(
    bd: Session,
    *,
    pn: PreNotaVenta,
    venta: Venta,
    equipos_vendidos: list[Equipo],
    asesor_tienda: Usuario,
    motivo_cambio_tienda: str | None,
) -> None:
    """Completa la Pre-Nota dentro de la misma transacción atómica de la Venta y audita diferencias."""
    modelo_vendido_txt = ", ".join(f"{e.marca} {e.modelo} (S/N: {e.serial})".strip() for e in equipos_vendidos)
    precio_vendido = _q2(venta.total_promo_usd)
    precio_prenota = _q2(pn.precio_ofrecido_actual_usd)
    precio_original = _q2(pn.precio_ofrecido_original_usd)

    items_pn = list(getattr(pn, "items", None) or [])
    modelos_norm = [f"{e.marca} {e.modelo}".strip().lower() for e in equipos_vendidos]
    if items_pn:
        cambio_modelo = not all(
            any(_coincide_modelo_item(it.modelo_ofrecido_actual, m) for m in modelos_norm)
            for it in items_pn
        )
    else:
        modelo_prenota_norm = (pn.modelo_ofrecido_actual or "").strip().lower()
        cambio_modelo = not any(
            _coincide_modelo_item(modelo_prenota_norm, m)
            for m in modelos_norm
        )
    cambio_precio = abs(precio_vendido - precio_prenota) > Decimal("0.01") or abs(precio_vendido - precio_original) > Decimal("0.01")
    tiene_diff = bool(cambio_modelo or cambio_precio)

    pn.estado = EstadoPreNota.COMPLETADA.value
    pn.venta_id = venta.id
    pn.asesor_tienda_id = asesor_tienda.id
    pn.motivo_cambio_tienda = (motivo_cambio_tienda or "").strip() or None
    pn.tiene_diferencia_vs_prenota = tiene_diff

    if cambio_modelo:
        registrar_historial_prenota(
            bd,
            pre_nota_id=pn.id,
            evento="COMPLETADA_EN_TIENDA",
            usuario=asesor_tienda,
            campo_modificado="modelo_final",
            valor_anterior=pn.modelo_ofrecido_actual,
            valor_nuevo=modelo_vendido_txt,
            motivo=pn.motivo_cambio_tienda or "Cambio de modelo en tienda",
        )
    if cambio_precio:
        registrar_historial_prenota(
            bd,
            pre_nota_id=pn.id,
            evento="COMPLETADA_EN_TIENDA",
            usuario=asesor_tienda,
            campo_modificado="precio_final_usd",
            valor_anterior=f"${precio_prenota:.2f}",
            valor_nuevo=f"${precio_vendido:.2f}",
            motivo=pn.motivo_cambio_tienda or "Diferencia de precio final en tienda",
        )
    if not cambio_modelo and not cambio_precio:
        registrar_historial_prenota(
            bd,
            pre_nota_id=pn.id,
            evento="COMPLETADA_EN_TIENDA",
            usuario=asesor_tienda,
            campo_modificado="venta_id",
            valor_anterior=EstadoPreNota.PENDIENTE.value,
            valor_nuevo=f"Venta {venta.numero_venta} ({modelo_vendido_txt}) - ${precio_vendido:.2f}",
            motivo="Pre-Nota completada en tienda sin diferencias.",
        )
    bd.flush()
