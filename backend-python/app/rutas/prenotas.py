from __future__ import annotations

import base64
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_finanzas import Venta, VentaDetalle
from app.modelos_logistica import Equipo, EstadoEquipo
from app.modelos_prenotas import EstadoPreNota, PreNotaItem, PreNotaVenta
from app.seguridad import obtener_usuario_actual, requerir_roles
from app.servicios.prenotas_servicio import (
    HORAS_VIGENCIA_PRENOTA,
    ROLES_AUDITORIA_PRENOTAS,
    ROLES_OPERATIVOS_PRENOTAS,
    _ahora_utc,
    generar_codigo_prenota,
    registrar_historial_prenota,
    resumen_modelos_prenota,
    serializar_prenota,
    vencer_prenotas_expiradas_en_lote,
    verificar_y_vencer_prenota,
)
from app.servicios.supabase_storage import subir_foto_cedula

enrutador = APIRouter(prefix="/api/pre-notas", tags=["Pre-Notas de Venta (Online -> Tienda)"])


def _q2(val: Decimal | float | int | str | None) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class PagoEstimadoEntrada(BaseModel):
    instrumento_id: int | None = None
    metodo: str = Field(min_length=1, max_length=100)
    monto_usd: Decimal = Field(gt=0)
    referencia: str = Field(default="", max_length=120)


def _normalizar_pagos_estimados(
    pagos: list[PagoEstimadoEntrada] | None,
) -> tuple[list[dict[str, Any]], str]:
    if not pagos:
        return [], ""
    lista: list[dict[str, Any]] = []
    partes: list[str] = []
    for p in pagos:
        met = p.metodo.strip()
        mto = _q2(p.monto_usd)
        ref = (p.referencia or "").strip()
        if not met or mto <= Decimal("0"):
            continue
        lista.append(
            {
                "instrumento_id": p.instrumento_id,
                "metodo": met,
                "monto_usd": float(mto),
                "referencia": ref,
            }
        )
        partes.append(f"{met} (${mto:.2f})")
    resumen = " + ".join(partes)[:255]
    return lista, resumen


class PreNotaItemEntrada(BaseModel):
    modelo_ofrecido: str = Field(min_length=2, max_length=220)
    cantidad: int = Field(default=1, ge=1)
    precio_unitario_usd: Decimal = Field(gt=0)
    detalle_expansion: str = Field(default="", max_length=300)


class PreNotaCrearEntrada(BaseModel):
    sucursal_destino_id: int
    fecha: date | None = None
    origen_venta: Literal["LEAD", "PASILLO"] = "LEAD"
    cliente_nombre: str = Field(min_length=2, max_length=160)
    cliente_cedula: str = Field(min_length=4, max_length=40)
    cliente_telefono: str = Field(default="", max_length=40)
    modelo_ofrecido: str | None = Field(default=None, min_length=2, max_length=220)
    precio_ofrecido_usd: Decimal | None = Field(default=None, gt=0)
    items: list[PreNotaItemEntrada] = Field(default_factory=list)
    forma_pago_estimada: str = Field(default="", max_length=255)
    pagos_estimados: list[PagoEstimadoEntrada] = Field(default_factory=list)
    usa_cashea: bool = False
    numero_orden_cashea: str = Field(default="", max_length=80)
    metodo_entrega: str = Field(default="Tienda", max_length=30)
    datos_entrega: dict[str, Any] | None = None
    observaciones_online: str = Field(default="", max_length=1000)
    foto_cedula_base64: str | None = None
    foto_cedula_filename: str | None = Field(default="cedula.jpg", max_length=120)
    foto_cedula_content_type: str | None = Field(default="image/jpeg", max_length=60)


class PreNotaEditarEntrada(BaseModel):
    sucursal_destino_id: int | None = None
    origen_venta: Literal["LEAD", "PASILLO"] | None = None
    cliente_nombre: str | None = Field(default=None, min_length=2, max_length=160)
    cliente_telefono: str | None = Field(default=None, max_length=40)
    modelo_ofrecido_actual: str | None = Field(default=None, min_length=2, max_length=220)
    precio_ofrecido_actual_usd: Decimal | None = Field(default=None, gt=0)
    items: list[PreNotaItemEntrada] | None = None
    forma_pago_estimada: str | None = Field(default=None, max_length=255)
    pagos_estimados: list[PagoEstimadoEntrada] | None = None
    usa_cashea: bool | None = None
    numero_orden_cashea: str | None = Field(default=None, max_length=80)
    metodo_entrega: str | None = Field(default=None, max_length=30)
    datos_entrega: dict[str, Any] | None = None
    observaciones_online: str | None = Field(default=None, max_length=1000)
    motivo: str = Field(default="", max_length=400)


class PreNotaVigenciaEntrada(BaseModel):
    accion: Literal["VENCER", "CANCELAR", "REACTIVAR"]
    motivo: str = Field(min_length=3, max_length=500)


@enrutador.get("/catalogo-disponible")
def obtener_catalogo_disponible_online(
    buscar: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_PRENOTAS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Catálogo disponible para Asesores Online:
    SOLO Marca, Modelo, Specs y Precio de Lista/Promo (NUNCA costos ni márgenes).
    """
    q = bd.query(Equipo).filter(
        Equipo.estado.in_([EstadoEquipo.LISTO.value, "DISPONIBLE"]),
    )
    if buscar and buscar.strip():
        term = f"%{buscar.strip()}%"
        q = q.filter(
            or_(
                Equipo.marca.ilike(term),
                Equipo.modelo.ilike(term),
                Equipo.procesador.ilike(term),
                Equipo.configuracion.ilike(term),
            )
        )
    equipos = q.order_by(Equipo.marca.asc(), Equipo.modelo.asc()).all()

    agrupado: dict[tuple[str, str, str, str, float], dict[str, Any]] = {}
    for eq in equipos:
        precio = float(_q2(eq.precio_promo_usd or eq.precio_tabulador_usd or 0))
        clave = (
            (eq.marca or "").strip(),
            (eq.modelo or "").strip(),
            (eq.procesador or "").strip(),
            (eq.configuracion or "").strip(),
            precio,
        )
        if clave not in agrupado:
            agrupado[clave] = {
                "marca": clave[0],
                "modelo": clave[1],
                "etiqueta": f"{clave[0]} {clave[1]}".strip(),
                "procesador": clave[2],
                "configuracion": clave[3],
                "precio_lista_usd": precio,
                "stock_disponible": 0,
            }
        agrupado[clave]["stock_disponible"] += 1

    items = sorted(agrupado.values(), key=lambda x: (-x["stock_disponible"], x["etiqueta"]))
    return {"total_modelos": len(items), "items": items}


@enrutador.post("", status_code=status.HTTP_201_CREATED)
def crear_pre_nota(
    datos: PreNotaCrearEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_PRENOTAS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Crea una Pre-Nota congelando la oferta original (snapshot inmutable) con vigencia de 48 horas."""
    suc = bd.query(Sucursal).filter(Sucursal.id == datos.sucursal_destino_id).first()
    if suc is None:
        raise HTTPException(status_code=404, detail="Sucursal destino no encontrada.")

    from app.rutas.tasas import obtener_fecha_hoy as _hoy_ve_pn

    hoy_pn = _hoy_ve_pn()
    if datos.fecha is not None and datos.fecha != hoy_pn and usuario.rol not in (
        RolUsuario.DIRECCION.value,
        RolUsuario.ADMINISTRACION.value,
        RolUsuario.DIRECTOR.value,
    ):
        from app.modelos_alertas_auditoria import SeveridadAlertaAuditoria, TipoAlertaAuditoria
        from app.servicios.alertas_auditoria_servicio import registrar_alerta_auditoria

        registrar_alerta_auditoria(
            bd,
            tipo_alerta=TipoAlertaAuditoria.INTENTO_CAMBIO_FECHA_NOTA,
            severidad=SeveridadAlertaAuditoria.ALTA,
            usuario_actor_id=usuario.id,
            entidad_tipo="PRE_NOTA",
            entidad_id=f"SUC-{datos.sucursal_destino_id}",
            valor_anterior={"fecha_enviada_cliente": datos.fecha.isoformat()},
            valor_nuevo={"fecha_forzada_servidor": hoy_pn.isoformat()},
            motivo=f"Intento de crear Pre-Nota con fecha {datos.fecha.isoformat()} por rol {usuario.rol}; forzada a fecha del servidor.",
        )

    codigo = generar_codigo_prenota(bd)
    foto_ref: str | None = None
    if datos.foto_cedula_base64 and datos.foto_cedula_base64.strip():
        raw_b64 = datos.foto_cedula_base64.strip()
        ct = datos.foto_cedula_content_type or "image/jpeg"
        if raw_b64.startswith("data:") and "," in raw_b64:
            header_p, raw_b64 = raw_b64.split(",", 1)
            if ":" in header_p and ";" in header_p:
                ct = header_p.split(":", 1)[1].split(";", 1)[0]
        try:
            contenido = base64.b64decode(raw_b64)
            foto_ref = subir_foto_cedula(
                contenido,
                filename=datos.foto_cedula_filename or "cedula.jpg",
                content_type=ct,
                codigo_prenota=codigo,
            )
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Foto de cédula inválida: {exc}")

    # Construir ítems normalizados (soporta arreglo `items` multi-equipo o payload legado de 1 equipo)
    items_entrada: list[dict[str, Any]] = []
    if datos.items:
        for idx, it in enumerate(datos.items, start=1):
            mod = it.modelo_ofrecido.strip()
            cant = int(it.cantidad)
            p_unit = _q2(it.precio_unitario_usd)
            sub = _q2(p_unit * Decimal(cant))
            items_entrada.append(
                {
                    "orden": idx,
                    "modelo_ofrecido": mod,
                    "cantidad": cant,
                    "precio_unitario_usd": p_unit,
                    "subtotal_usd": sub,
                    "detalle_expansion": (it.detalle_expansion or "").strip(),
                }
            )
    elif datos.modelo_ofrecido and datos.precio_ofrecido_usd is not None:
        mod = datos.modelo_ofrecido.strip()
        p_unit = _q2(datos.precio_ofrecido_usd)
        items_entrada.append(
            {
                "orden": 1,
                "modelo_ofrecido": mod,
                "cantidad": 1,
                "precio_unitario_usd": p_unit,
                "subtotal_usd": p_unit,
                "detalle_expansion": "",
            }
        )
    else:
        raise HTTPException(
            status_code=422,
            detail="Debes incluir al menos 1 equipo en 'items' (o indicar modelo_ofrecido y precio_ofrecido_usd).",
        )

    modelo_limpio = resumen_modelos_prenota(items_entrada)
    precio_q2 = _q2(sum((it["subtotal_usd"] for it in items_entrada), Decimal("0.00")))
    obs_limpia = (datos.observaciones_online or "").strip()
    pagos_norm, resumen_pagos = _normalizar_pagos_estimados(datos.pagos_estimados)
    forma_pago_final = resumen_pagos or (datos.forma_pago_estimada or "").strip()
    usa_cashea_final = bool(datos.usa_cashea) or any(
        "cashea" in (p.get("metodo") or "").lower() for p in pagos_norm
    )
    nro_cashea_final = (datos.numero_orden_cashea or "").strip().upper()
    ahora = _ahora_utc()

    pn = PreNotaVenta(
        codigo=codigo,
        asesor_online_id=usuario.id,
        sucursal_destino_id=suc.id,
        origen_venta=(datos.origen_venta or "LEAD").strip().upper(),
        cliente_nombre=datos.cliente_nombre.strip(),
        cliente_cedula=datos.cliente_cedula.strip().upper(),
        cliente_telefono=(datos.cliente_telefono or "").strip(),
        foto_cedula_url=foto_ref,
        # Snapshot Inmutable
        modelo_ofrecido_original=modelo_limpio,
        precio_ofrecido_original_usd=precio_q2,
        observaciones_online_original=obs_limpia,
        # Oferta Vigente
        modelo_ofrecido_actual=modelo_limpio,
        precio_ofrecido_actual_usd=precio_q2,
        forma_pago_estimada=forma_pago_final,
        pagos_estimados_json=json.dumps(pagos_norm, ensure_ascii=False),
        usa_cashea=usa_cashea_final,
        numero_orden_cashea=nro_cashea_final,
        metodo_entrega=(datos.metodo_entrega or "Tienda").strip()[:30],
        datos_entrega_json=json.dumps(datos.datos_entrega, ensure_ascii=False) if datos.datos_entrega else "",
        observaciones_online=obs_limpia,
        estado=EstadoPreNota.PENDIENTE.value,
        vence_en=ahora + timedelta(hours=HORAS_VIGENCIA_PRENOTA),
    )
    bd.add(pn)
    bd.flush()

    for it in items_entrada:
        bd.add(
            PreNotaItem(
                pre_nota_id=pn.id,
                orden=it["orden"],
                modelo_ofrecido_original=it["modelo_ofrecido"],
                modelo_ofrecido_actual=it["modelo_ofrecido"],
                cantidad=it["cantidad"],
                precio_unitario_original_usd=it["precio_unitario_usd"],
                precio_unitario_actual_usd=it["precio_unitario_usd"],
                subtotal_usd=it["subtotal_usd"],
                detalle_expansion=it["detalle_expansion"],
            )
        )
    bd.flush()

    total_uds = sum(it["cantidad"] for it in items_entrada)
    registrar_historial_prenota(
        bd,
        pre_nota_id=pn.id,
        evento="CREACION",
        usuario=usuario,
        campo_modificado="oferta_original",
        valor_anterior=None,
        valor_nuevo=f"{modelo_limpio} ({total_uds} equipo(s)) · ${precio_q2:.2f} · Tienda {suc.nombre}",
        motivo=obs_limpia or "Pre-Nota creada por asesor online",
    )
    bd.commit()
    pn_full = (
        bd.query(PreNotaVenta)
        .options(
            joinedload(PreNotaVenta.asesor_online),
            joinedload(PreNotaVenta.sucursal_destino),
            joinedload(PreNotaVenta.historial),
            joinedload(PreNotaVenta.items),
            joinedload(PreNotaVenta.items),
        )
        .filter(PreNotaVenta.id == pn.id)
        .first()
    )
    return serializar_prenota(pn_full, incluir_historial=True)


@enrutador.post("/{pre_nota_id}/foto-cedula")
async def subir_foto_cedula_endpoint(
    pre_nota_id: int,
    archivo: UploadFile = File(...),
    usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_PRENOTAS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Sube o actualiza la foto de cédula del cliente al bucket privado cedulas-clientes."""
    pn = bd.query(PreNotaVenta).filter(PreNotaVenta.id == pre_nota_id).first()
    if pn is None:
        raise HTTPException(status_code=404, detail="Pre-Nota no encontrada.")
    if pn.asesor_online_id != usuario.id and usuario.rol not in ROLES_AUDITORIA_PRENOTAS:
        raise HTTPException(status_code=403, detail="Solo el asesor creador o supervisión pueden adjuntar la foto.")
    if pn.estado != EstadoPreNota.PENDIENTE.value:
        raise HTTPException(status_code=422, detail="Solo se puede subir foto mientras la Pre-Nota está PENDIENTE.")

    contenido = await archivo.read()
    try:
        ref = subir_foto_cedula(
            contenido,
            filename=archivo.filename or "cedula.jpg",
            content_type=archivo.content_type or "image/jpeg",
            codigo_prenota=pn.codigo,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    pn.foto_cedula_url = ref
    registrar_historial_prenota(
        bd,
        pre_nota_id=pn.id,
        evento="EDICION_ONLINE",
        usuario=usuario,
        campo_modificado="foto_cedula_url",
        valor_anterior="sin_foto" if not pn.foto_cedula_url else "foto_previa",
        valor_nuevo="foto_cargada",
        motivo="Foto de cédula cargada en bucket privado",
    )
    bd.commit()
    bd.refresh(pn)
    return serializar_prenota(pn)


@enrutador.post("/{pre_nota_id}/foto-comprobante")
async def subir_foto_comprobante_endpoint(
    pre_nota_id: int,
    archivo: UploadFile = File(...),
    usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_PRENOTAS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Sube o actualiza la foto del comprobante de pago del cliente al bucket privado."""
    pn = bd.query(PreNotaVenta).filter(PreNotaVenta.id == pre_nota_id).first()
    if pn is None:
        raise HTTPException(status_code=404, detail="Pre-Nota no encontrada.")
    if pn.asesor_online_id != usuario.id and usuario.rol not in ROLES_AUDITORIA_PRENOTAS:
        raise HTTPException(status_code=403, detail="Solo el asesor creador o supervisión pueden adjuntar el comprobante.")
    if pn.estado != EstadoPreNota.PENDIENTE.value:
        raise HTTPException(status_code=422, detail="Solo se puede subir comprobante mientras la Pre-Nota está PENDIENTE.")

    contenido = await archivo.read()
    try:
        ref = subir_foto_cedula(
            contenido,
            filename=archivo.filename or "comprobante.jpg",
            content_type=archivo.content_type or "image/jpeg",
            codigo_prenota=f"{pn.codigo}-PAGO",
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    prev_comp = getattr(pn, "foto_comprobante_url", None)
    pn.foto_comprobante_url = ref
    registrar_historial_prenota(
        bd,
        pre_nota_id=pn.id,
        evento="EDICION_ONLINE",
        usuario=usuario,
        campo_modificado="foto_comprobante_url",
        valor_anterior="sin_comprobante" if not prev_comp else "comprobante_previo",
        valor_nuevo="comprobante_cargado",
        motivo="Foto de comprobante de pago cargada en bucket privado",
    )
    bd.commit()
    bd.refresh(pn)
    return serializar_prenota(pn)


@enrutador.get("/mias")
def listar_mis_prenotas(
    estado: str | None = Query(default=None),
    usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_PRENOTAS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Devuelve únicamente las Pre-Notas creadas por el asesor autenticado."""
    vencer_prenotas_expiradas_en_lote(bd)
    q = (
        bd.query(PreNotaVenta)
        .options(
            joinedload(PreNotaVenta.asesor_online),
            joinedload(PreNotaVenta.asesor_tienda),
            joinedload(PreNotaVenta.sucursal_destino),
            joinedload(PreNotaVenta.historial),
            joinedload(PreNotaVenta.items),
        )
        .filter(PreNotaVenta.asesor_online_id == usuario.id)
    )
    if estado and estado.strip():
        q = q.filter(PreNotaVenta.estado == estado.strip().upper())
    lista = q.order_by(PreNotaVenta.id.desc()).limit(200).all()
    return {
        "total": len(lista),
        "items": [serializar_prenota(pn) for pn in lista],
    }


@enrutador.get("/activas-pos")
def listar_prenotas_activas_pos(
    buscar: str | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_PRENOTAS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Devuelve Pre-Notas PENDIENTE (no vencidas) para cargar en Nueva Venta (POS)."""
    vencer_prenotas_expiradas_en_lote(bd)
    q = (
        bd.query(PreNotaVenta)
        .options(
            joinedload(PreNotaVenta.asesor_online),
            joinedload(PreNotaVenta.sucursal_destino),
            joinedload(PreNotaVenta.historial),
            joinedload(PreNotaVenta.items),
        )
        .filter(PreNotaVenta.estado == EstadoPreNota.PENDIENTE.value)
    )
    if sucursal_id is not None:
        q = q.filter(PreNotaVenta.sucursal_destino_id == sucursal_id)
    if buscar and buscar.strip():
        term = f"%{buscar.strip()}%"
        q = q.filter(
            or_(
                PreNotaVenta.codigo.ilike(term),
                PreNotaVenta.cliente_nombre.ilike(term),
                PreNotaVenta.cliente_cedula.ilike(term),
                PreNotaVenta.modelo_ofrecido_actual.ilike(term),
            )
        )
    lista = q.order_by(PreNotaVenta.id.desc()).limit(100).all()
    return {
        "total": len(lista),
        "items": [serializar_prenota(pn) for pn in lista],
    }


@enrutador.get("/auditoria")
def auditoria_global_prenotas(
    estado: str | None = Query(default=None),
    solo_con_diferencias: bool = Query(default=False),
    asesor_online_id: int | None = Query(default=None),
    buscar: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_AUDITORIA_PRENOTAS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Panel de Auditoría Global (SOLO LIDER_VENTAS / LIDER / ADMINISTRACION / DIRECCION / DIRECTOR).
    Asesores y Encargados reciben 403 Forbidden.
    """
    vencer_prenotas_expiradas_en_lote(bd)
    q = bd.query(PreNotaVenta).options(
        joinedload(PreNotaVenta.asesor_online),
        joinedload(PreNotaVenta.asesor_tienda),
        joinedload(PreNotaVenta.sucursal_destino),
        joinedload(PreNotaVenta.venta).joinedload(Venta.detalles).joinedload(VentaDetalle.equipo),
        joinedload(PreNotaVenta.historial),
        joinedload(PreNotaVenta.items),
    )
    if estado and estado.strip():
        q = q.filter(PreNotaVenta.estado == estado.strip().upper())
    if solo_con_diferencias:
        q = q.filter(PreNotaVenta.tiene_diferencia_vs_prenota.is_(True))
    if asesor_online_id is not None:
        q = q.filter(PreNotaVenta.asesor_online_id == asesor_online_id)
    if buscar and buscar.strip():
        term = f"%{buscar.strip()}%"
        q = q.filter(
            or_(
                PreNotaVenta.codigo.ilike(term),
                PreNotaVenta.cliente_nombre.ilike(term),
                PreNotaVenta.cliente_cedula.ilike(term),
                PreNotaVenta.modelo_ofrecido_actual.ilike(term),
            )
        )
    lista = q.order_by(PreNotaVenta.id.desc()).limit(300).all()
    items = [serializar_prenota(pn, incluir_historial=True, incluir_comparativa_venta=True) for pn in lista]
    return {
        "total": len(items),
        "kpis": {
            "pendientes": sum(1 for x in items if x["estado"] == EstadoPreNota.PENDIENTE.value),
            "completadas": sum(1 for x in items if x["estado"] == EstadoPreNota.COMPLETADA.value),
            "vencidas": sum(1 for x in items if x["estado"] == EstadoPreNota.VENCIDA.value),
            "con_diferencias": sum(1 for x in items if x["tiene_diferencia_vs_prenota"]),
        },
        "items": items,
    }


@enrutador.put("/{pre_nota_id}")
@enrutador.patch("/{pre_nota_id}")
def editar_pre_nota_online(
    pre_nota_id: int,
    datos: PreNotaEditarEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_PRENOTAS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Edita la oferta vigente de una Pre-Nota PENDIENTE sin alterar jamás el snapshot original.
    Registra cada campo modificado en pre_nota_historial.
    """
    pn = (
        bd.query(PreNotaVenta)
        .options(
            joinedload(PreNotaVenta.asesor_online),
            joinedload(PreNotaVenta.sucursal_destino),
            joinedload(PreNotaVenta.historial),
            joinedload(PreNotaVenta.items),
        )
        .filter(PreNotaVenta.id == pre_nota_id)
        .first()
    )
    if pn is None:
        raise HTTPException(status_code=404, detail="Pre-Nota no encontrada.")

    if pn.asesor_online_id != usuario.id and usuario.rol not in ROLES_AUDITORIA_PRENOTAS:
        raise HTTPException(status_code=403, detail="Solo puedes editar tus propias Pre-Notas.")

    if verificar_y_vencer_prenota(bd, pn):
        bd.commit()
        raise HTTPException(status_code=422, detail="La Pre-Nota ya venció (48h) y no puede editarse.")

    if pn.estado != EstadoPreNota.PENDIENTE.value:
        raise HTTPException(status_code=422, detail=f"La Pre-Nota está en estado '{pn.estado}' y no puede editarse.")

    cambios: list[tuple[str, str, str]] = []
    if datos.items is not None:
        if len(datos.items) == 0:
            raise HTTPException(status_code=422, detail="La Pre-Nota debe tener al menos 1 equipo en 'items'.")
        prev_resumen = pn.modelo_ofrecido_actual
        prev_total = _q2(pn.precio_ofrecido_actual_usd)
        prev_items_by_orden = {int(it.orden or idx + 1): it for idx, it in enumerate(pn.items or [])}

        # Reemplazar ítems manteniendo snapshot original donde aplique
        pn.items.clear()
        bd.flush()

        nuevos_dicts: list[dict[str, Any]] = []
        for idx, it_in in enumerate(datos.items, start=1):
            mod = it_in.modelo_ofrecido.strip()
            cant = int(it_in.cantidad)
            p_unit = _q2(it_in.precio_unitario_usd)
            sub = _q2(p_unit * Decimal(cant))
            exp = (it_in.detalle_expansion or "").strip()
            prev_it = prev_items_by_orden.get(idx)
            pn.items.append(
                PreNotaItem(
                    pre_nota_id=pn.id,
                    orden=idx,
                    modelo_ofrecido_original=prev_it.modelo_ofrecido_original if prev_it else mod,
                    modelo_ofrecido_actual=mod,
                    cantidad=cant,
                    precio_unitario_original_usd=prev_it.precio_unitario_original_usd if prev_it else p_unit,
                    precio_unitario_actual_usd=p_unit,
                    subtotal_usd=sub,
                    detalle_expansion=exp,
                )
            )
            nuevos_dicts.append(
                {
                    "orden": idx,
                    "modelo_ofrecido": mod,
                    "cantidad": cant,
                    "precio_unitario_usd": p_unit,
                    "subtotal_usd": sub,
                    "detalle_expansion": exp,
                }
            )
        nuevo_resumen = resumen_modelos_prenota(nuevos_dicts)
        nuevo_total = _q2(sum((d["subtotal_usd"] for d in nuevos_dicts), Decimal("0.00")))
        if nuevo_resumen != prev_resumen:
            cambios.append(("items", prev_resumen, nuevo_resumen))
            pn.modelo_ofrecido_actual = nuevo_resumen
        if nuevo_total != prev_total:
            cambios.append(("precio_ofrecido_actual_usd", f"${prev_total:.2f}", f"${nuevo_total:.2f}"))
            pn.precio_ofrecido_actual_usd = nuevo_total
    else:
        if datos.modelo_ofrecido_actual is not None:
            nuevo_mod = datos.modelo_ofrecido_actual.strip()
            if nuevo_mod != pn.modelo_ofrecido_actual:
                cambios.append(("modelo_ofrecido_actual", pn.modelo_ofrecido_actual, nuevo_mod))
                pn.modelo_ofrecido_actual = nuevo_mod
                if pn.items and len(pn.items) == 1:
                    pn.items[0].modelo_ofrecido_actual = nuevo_mod

        if datos.precio_ofrecido_actual_usd is not None:
            nuevo_prec = _q2(datos.precio_ofrecido_actual_usd)
            if nuevo_prec != _q2(pn.precio_ofrecido_actual_usd):
                cambios.append(("precio_ofrecido_actual_usd", f"${_q2(pn.precio_ofrecido_actual_usd):.2f}", f"${nuevo_prec:.2f}"))
                pn.precio_ofrecido_actual_usd = nuevo_prec
                if pn.items and len(pn.items) == 1:
                    pn.items[0].precio_unitario_actual_usd = nuevo_prec
                    pn.items[0].subtotal_usd = _q2(nuevo_prec * Decimal(int(pn.items[0].cantidad or 1)))

    if datos.pagos_estimados is not None:
        pagos_norm, resumen_pagos = _normalizar_pagos_estimados(datos.pagos_estimados)
        nuevo_json = json.dumps(pagos_norm, ensure_ascii=False)
        if nuevo_json != (pn.pagos_estimados_json or "[]"):
            cambios.append(("pagos_estimados", pn.forma_pago_estimada or "[]", resumen_pagos or "[]"))
            pn.pagos_estimados_json = nuevo_json
            if resumen_pagos:
                pn.forma_pago_estimada = resumen_pagos
        pn.usa_cashea = bool(datos.usa_cashea) if datos.usa_cashea is not None else any(
            "cashea" in (p.get("metodo") or "").lower() for p in pagos_norm
        )
    elif datos.usa_cashea is not None:
        pn.usa_cashea = bool(datos.usa_cashea)

    if datos.numero_orden_cashea is not None:
        nuevo_nro = datos.numero_orden_cashea.strip().upper()
        ant_nro = (getattr(pn, "numero_orden_cashea", "") or "").strip()
        if nuevo_nro != ant_nro:
            cambios.append(("numero_orden_cashea", ant_nro or "Sin orden", nuevo_nro or "Sin orden"))
            pn.numero_orden_cashea = nuevo_nro

    if datos.metodo_entrega is not None:
        nuevo_me = datos.metodo_entrega.strip()[:30] or "Tienda"
        ant_me = (getattr(pn, "metodo_entrega", None) or "Tienda").strip()
        if nuevo_me != ant_me:
            cambios.append(("metodo_entrega", ant_me, nuevo_me))
            pn.metodo_entrega = nuevo_me

    if datos.datos_entrega is not None:
        pn.datos_entrega_json = json.dumps(datos.datos_entrega, ensure_ascii=False) if datos.datos_entrega else ""

    if datos.forma_pago_estimada is not None and datos.pagos_estimados is None:
        nueva_fp = datos.forma_pago_estimada.strip()
        if nueva_fp != (pn.forma_pago_estimada or ""):
            cambios.append(("forma_pago_estimada", pn.forma_pago_estimada or "", nueva_fp))
            pn.forma_pago_estimada = nueva_fp

    if datos.observaciones_online is not None:
        nueva_obs = datos.observaciones_online.strip()
        if nueva_obs != (pn.observaciones_online or ""):
            cambios.append(("observaciones_online", pn.observaciones_online or "", nueva_obs))
            pn.observaciones_online = nueva_obs

    if datos.sucursal_destino_id is not None and datos.sucursal_destino_id != pn.sucursal_destino_id:
        suc = bd.query(Sucursal).filter(Sucursal.id == datos.sucursal_destino_id).first()
        if suc is None:
            raise HTTPException(status_code=404, detail="Sucursal destino no encontrada.")
        cambios.append(("sucursal_destino_id", str(pn.sucursal_destino_id), str(suc.id)))
        pn.sucursal_destino_id = suc.id

    if datos.origen_venta is not None:
        nuevo_orig = datos.origen_venta.strip().upper()
        ant_orig = (getattr(pn, "origen_venta", None) or "LEAD").strip().upper()
        if nuevo_orig != ant_orig:
            cambios.append(("origen_venta", ant_orig, nuevo_orig))
            pn.origen_venta = nuevo_orig

    if datos.cliente_nombre is not None and datos.cliente_nombre.strip() != pn.cliente_nombre:
        cambios.append(("cliente_nombre", pn.cliente_nombre, datos.cliente_nombre.strip()))
        pn.cliente_nombre = datos.cliente_nombre.strip()

    if datos.cliente_telefono is not None and datos.cliente_telefono.strip() != pn.cliente_telefono:
        cambios.append(("cliente_telefono", pn.cliente_telefono, datos.cliente_telefono.strip()))
        pn.cliente_telefono = datos.cliente_telefono.strip()

    for campo, v_ant, v_new in cambios:
        registrar_historial_prenota(
            bd,
            pre_nota_id=pn.id,
            evento="EDICION_ONLINE",
            usuario=usuario,
            campo_modificado=campo,
            valor_anterior=v_ant,
            valor_nuevo=v_new,
            motivo=datos.motivo.strip() or "Actualización de oferta por asesor online",
        )

    bd.commit()
    bd.refresh(pn)
    return serializar_prenota(pn, incluir_historial=True)


@enrutador.patch("/{pre_nota_id}/vigencia")
def controlar_vigencia_manual(
    pre_nota_id: int,
    datos: PreNotaVigenciaEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_AUDITORIA_PRENOTAS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Control Manual de Vigencia (SOLO LIDER_VENTAS / LIDER / ADMINISTRACION / DIRECCION / DIRECTOR):
    - VENCER / CANCELAR antes de las 48h
    - REACTIVAR (+48h desde ahora)
    """
    pn = (
        bd.query(PreNotaVenta)
        .options(
            joinedload(PreNotaVenta.asesor_online),
            joinedload(PreNotaVenta.sucursal_destino),
            joinedload(PreNotaVenta.historial),
            joinedload(PreNotaVenta.items),
        )
        .filter(PreNotaVenta.id == pre_nota_id)
        .first()
    )
    if pn is None:
        raise HTTPException(status_code=404, detail="Pre-Nota no encontrada.")
    if pn.estado == EstadoPreNota.COMPLETADA.value:
        raise HTTPException(status_code=422, detail="No se puede modificar la vigencia de una Pre-Nota ya COMPLETADA.")

    estado_ant = pn.estado
    if datos.accion == "VENCER":
        pn.estado = EstadoPreNota.VENCIDA.value
        evento = "VENCIMIENTO_MANUAL"
    elif datos.accion == "CANCELAR":
        pn.estado = EstadoPreNota.CANCELADA.value
        evento = "VENCIMIENTO_MANUAL"
    else:  # REACTIVAR
        pn.estado = EstadoPreNota.PENDIENTE.value
        pn.vence_en = _ahora_utc() + timedelta(hours=HORAS_VIGENCIA_PRENOTA)
        evento = "REACTIVACION_MANUAL"

    registrar_historial_prenota(
        bd,
        pre_nota_id=pn.id,
        evento=evento,
        usuario=usuario,
        campo_modificado="estado",
        valor_anterior=estado_ant,
        valor_nuevo=pn.estado,
        motivo=datos.motivo.strip(),
    )
    bd.commit()
    bd.refresh(pn)
    return serializar_prenota(pn, incluir_historial=True)


class PreNotaCancelarEntrada(BaseModel):
    motivo: str = Field(default="Cerrada manualmente", max_length=500)


@enrutador.patch("/{pre_nota_id}/cancelar")
def cancelar_prenota(
    pre_nota_id: int,
    datos: PreNotaCancelarEntrada | None = None,
    usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_PRENOTAS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Permite al asesor creador o a supervisión cerrar/cancelar una Pre-Nota PENDIENTE."""
    pn = (
        bd.query(PreNotaVenta)
        .options(
            joinedload(PreNotaVenta.asesor_online),
            joinedload(PreNotaVenta.sucursal_destino),
            joinedload(PreNotaVenta.historial),
            joinedload(PreNotaVenta.items),
        )
        .filter(PreNotaVenta.id == pre_nota_id)
        .first()
    )
    if pn is None:
        raise HTTPException(status_code=404, detail="Pre-Nota no encontrada.")
    if pn.asesor_online_id != usuario.id and usuario.rol not in ROLES_AUDITORIA_PRENOTAS:
        raise HTTPException(status_code=403, detail="Solo puedes cerrar tus propias Pre-Notas.")
    if pn.estado == EstadoPreNota.COMPLETADA.value or pn.venta_id is not None:
        raise HTTPException(status_code=422, detail="No se puede cerrar una Pre-Nota ya facturada.")

    estado_ant = pn.estado
    pn.estado = EstadoPreNota.CANCELADA.value
    motivo_txt = ((datos.motivo if datos else "") or "Cerrada manualmente").strip()
    registrar_historial_prenota(
        bd,
        pre_nota_id=pn.id,
        evento="CANCELACION_MANUAL",
        usuario=usuario,
        campo_modificado="estado",
        valor_anterior=estado_ant,
        valor_nuevo=pn.estado,
        motivo=motivo_txt,
    )
    bd.commit()
    bd.refresh(pn)
    return serializar_prenota(pn, incluir_historial=True)


@enrutador.delete("/{pre_nota_id}")
def eliminar_prenota(
    pre_nota_id: int,
    usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_PRENOTAS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Elimina permanentemente una Pre-Nota que NO haya sido facturada (venta_id is None)."""
    pn = bd.query(PreNotaVenta).filter(PreNotaVenta.id == pre_nota_id).first()
    if pn is None:
        raise HTTPException(status_code=404, detail="Pre-Nota no encontrada.")
    if pn.asesor_online_id != usuario.id and usuario.rol not in ROLES_AUDITORIA_PRENOTAS:
        raise HTTPException(status_code=403, detail="Solo puedes eliminar tus propias Pre-Notas.")
    if pn.venta_id is not None or pn.estado == EstadoPreNota.COMPLETADA.value:
        raise HTTPException(
            status_code=422,
            detail="No se puede eliminar una Pre-Nota ya facturada en tienda.",
        )

    codigo = pn.codigo
    bd.delete(pn)
    bd.commit()
    return {"ok": True, "codigo": codigo, "mensaje": f"Pre-Nota {codigo} eliminada."}


@enrutador.get("/{pre_nota_id}/historial")
def obtener_historial_prenota(
    pre_nota_id: int,
    usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_PRENOTAS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Devuelve el detalle completo + historial inmutable de responsabilidad de una Pre-Nota."""
    pn = (
        bd.query(PreNotaVenta)
        .options(
            joinedload(PreNotaVenta.asesor_online),
            joinedload(PreNotaVenta.asesor_tienda),
            joinedload(PreNotaVenta.sucursal_destino),
            joinedload(PreNotaVenta.venta).joinedload(Venta.detalles).joinedload(VentaDetalle.equipo),
            joinedload(PreNotaVenta.historial),
        )
        .filter(PreNotaVenta.id == pre_nota_id)
        .first()
    )
    if pn is None:
        raise HTTPException(status_code=404, detail="Pre-Nota no encontrada.")
    if pn.asesor_online_id != usuario.id and usuario.rol not in ROLES_AUDITORIA_PRENOTAS:
        raise HTTPException(status_code=403, detail="No tienes permiso para ver el historial de esta Pre-Nota.")
    verificar_y_vencer_prenota(bd, pn)
    bd.commit()
    return serializar_prenota(pn, incluir_historial=True, incluir_comparativa_venta=True)


@enrutador.get("/{pre_nota_id}/etiqueta-envio")
def descargar_etiqueta_envio_prenota_pdf(
    pre_nota_id: int,
    bultos: int | None = Query(default=None, ge=1, le=99),
    usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_PRENOTAS)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """Genera Hoja Carta PDF 'FRÁGIL' desde una Pre-Nota con Envío Nacional o Delivery (branding INFOT o ALFA)."""
    from fastapi import Response as FastApiResponse
    from app.servicios.pdf_etiqueta_envio import (
        generar_pdf_etiqueta_envio_prenota,
        normalizar_tipo_entrega,
    )

    pn = (
        bd.query(PreNotaVenta)
        .options(joinedload(PreNotaVenta.sucursal_destino))
        .filter(PreNotaVenta.id == pre_nota_id)
        .first()
    )
    if pn is None:
        raise HTTPException(status_code=404, detail="Pre-Nota no encontrada.")
    if pn.asesor_online_id != usuario.id and usuario.rol not in ROLES_AUDITORIA_PRENOTAS:
        raise HTTPException(status_code=403, detail="No tienes permiso para ver esta Pre-Nota.")
    if normalizar_tipo_entrega(getattr(pn, "metodo_entrega", None)) == "RETIRO_TIENDA":
        raise HTTPException(
            status_code=400,
            detail="La etiqueta de envío FRÁGIL solo aplica para Pre-Notas con Delivery o Envío Nacional.",
        )

    pdf_bytes = generar_pdf_etiqueta_envio_prenota(pn, bultos=bultos)
    return FastApiResponse(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="Etiqueta_Envio_{pn.codigo}.pdf"'},
    )


MOTIVOS_REASIGNACION_LABELS: dict[str, str] = {
    "SIN_STOCK_EN_TIENDA": "Sin stock en tienda",
    "EQUIPO_MALAS_CONDICIONES": "Equipo en malas condiciones",
    "SOLICITUD_CLIENTE": "Solicitud del cliente",
    "OTRO": "Otro",
}


class PreNotaReasignarTiendaEntrada(BaseModel):
    nueva_sucursal_id: int = Field(gt=0)
    motivo_reasignacion: Literal[
        "SIN_STOCK_EN_TIENDA",
        "EQUIPO_MALAS_CONDICIONES",
        "SOLICITUD_CLIENTE",
        "OTRO",
    ]
    observacion: str = Field(default="", max_length=500)


@enrutador.patch("/{pre_nota_id}/reasignar-tienda")
def reasignar_tienda_prenota(
    pre_nota_id: int,
    datos: PreNotaReasignarTiendaEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_PRENOTAS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Reasigna una Pre-Nota PENDIENTE (no vencida) a otra sucursal activa, conservando intactos
    asesor_online_id (comisión Lead 8%), foto de cédula, pagos reportados, entrega, vigencia 48h y snapshot original.
    """
    from app.modelos import EstadoSucursal

    pn = (
        bd.query(PreNotaVenta)
        .options(
            joinedload(PreNotaVenta.asesor_online),
            joinedload(PreNotaVenta.sucursal_destino),
            joinedload(PreNotaVenta.historial),
            joinedload(PreNotaVenta.items),
        )
        .filter(PreNotaVenta.id == pre_nota_id)
        .first()
    )
    if pn is None:
        raise HTTPException(status_code=404, detail="Pre-Nota no encontrada.")

    # Validar permisos: dueño online, personal de la tienda actual, o supervisión (LIDER_VENTAS/ADMIN/DIRECTOR)
    es_dueno = pn.asesor_online_id == usuario.id
    es_tienda_actual = usuario.sucursal_id is not None and usuario.sucursal_id == pn.sucursal_destino_id
    es_supervision = usuario.rol in ROLES_AUDITORIA_PRENOTAS
    if not (es_dueno or es_tienda_actual or es_supervision):
        raise HTTPException(
            status_code=403,
            detail="No tienes permiso para reasignar esta Pre-Nota.",
        )

    # Verificar vigencia 48h antes de reasignar
    if verificar_y_vencer_prenota(bd, pn):
        bd.commit()
        raise HTTPException(
            status_code=422,
            detail="La Pre-Nota superó las 48h de vigencia y se marcó como VENCIDA. Reactívala antes de reasignar.",
        )

    if pn.estado != EstadoPreNota.PENDIENTE.value:
        raise HTTPException(
            status_code=422,
            detail=f"Solo se pueden reasignar Pre-Notas en estado PENDIENTE (estado actual: {pn.estado}).",
        )

    if datos.nueva_sucursal_id == pn.sucursal_destino_id:
        raise HTTPException(
            status_code=422,
            detail="La nueva tienda destino debe ser distinta a la tienda asignada actualmente.",
        )

    nueva_suc = bd.query(Sucursal).filter(Sucursal.id == datos.nueva_sucursal_id).first()
    if nueva_suc is None:
        raise HTTPException(status_code=404, detail="Sucursal destino no encontrada.")
    if nueva_suc.estado != EstadoSucursal.ACTIVA.value:
        raise HTTPException(status_code=422, detail=f"La sucursal '{nueva_suc.nombre}' no está activa.")

    obs = (datos.observacion or "").strip()
    if datos.motivo_reasignacion == "OTRO" and len(obs) < 3:
        raise HTTPException(
            status_code=422,
            detail="Cuando el motivo es OTRO debes indicar una observación (mínimo 3 caracteres).",
        )

    suc_anterior_nombre = pn.sucursal_destino.nombre if pn.sucursal_destino else f"Sucursal #{pn.sucursal_destino_id}"
    motivo_legible = MOTIVOS_REASIGNACION_LABELS.get(datos.motivo_reasignacion, datos.motivo_reasignacion)
    motivo_completo = f"{motivo_legible} — {obs}" if obs else motivo_legible

    pn.sucursal_destino_id = nueva_suc.id
    registrar_historial_prenota(
        bd,
        pre_nota_id=pn.id,
        evento="REASIGNACION_TIENDA",
        usuario=usuario,
        campo_modificado="sucursal_destino_id",
        valor_anterior=suc_anterior_nombre,
        valor_nuevo=nueva_suc.nombre,
        motivo=motivo_completo,
    )
    bd.commit()

    pn_ref = (
        bd.query(PreNotaVenta)
        .options(
            joinedload(PreNotaVenta.asesor_online),
            joinedload(PreNotaVenta.sucursal_destino),
            joinedload(PreNotaVenta.historial),
            joinedload(PreNotaVenta.items),
        )
        .filter(PreNotaVenta.id == pn.id)
        .first()
    )
    resp = serializar_prenota(pn_ref, incluir_historial=True)
    resp["sucursal_anterior_nombre"] = suc_anterior_nombre
    resp["motivo_reasignacion_texto"] = motivo_completo
    return resp
