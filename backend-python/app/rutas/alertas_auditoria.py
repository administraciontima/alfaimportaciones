"""
Centro de Alertas Críticas de Auditoría (Inmutable) + Conciliador de Conteo Físico.

- Acceso exclusivo a lectura/revisión de alertas: DIRECCION, ADMINISTRACION, DIRECTOR.
- Sin endpoints DELETE ni PUT sobre alertas_auditoria (inmutabilidad garantizada).
- POST /api/almacen/conteo-fisico/conciliar compara seriales escaneados vs equipos LISTO/PREPARACION
  en la sucursal y dispara SERIAL_FALTANTE_CONTEO por cada faltante.
"""
from __future__ import annotations

from datetime import date, datetime, time, timezone
import io
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_alertas_auditoria import (
    AlertaAuditoria,
    SeveridadAlertaAuditoria,
    TipoAlertaAuditoria,
)
from app.modelos_logistica import Equipo, EstadoEquipo, SubAlmacenGuaparo
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import requerir_roles
from app.servicios.alertas_auditoria_servicio import registrar_alerta_auditoria

enrutador = APIRouter(tags=["Centro de Alertas Críticas de Auditoría"])

ROLES_ALERTAS_AUDITORIA: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.DIRECTOR.value,
)

ROLES_CONTEO_FISICO: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.DIRECTOR.value,
    RolUsuario.LOGISTICA.value,
    RolUsuario.ENCARGADO_ALMACEN.value,
    RolUsuario.ENCARGADO_TIENDA.value,
    RolUsuario.LIDER.value,
    RolUsuario.LIDER_VENTAS.value,
)


def _serializar_alerta(a: AlertaAuditoria) -> dict[str, Any]:
    return {
        "id": a.id,
        "tipo_alerta": a.tipo_alerta,
        "severidad": a.severidad,
        "usuario_actor_id": a.usuario_actor_id,
        "usuario_actor_nombre": a.usuario_actor.nombre if a.usuario_actor else "Sistema",
        "usuario_actor_rol": a.usuario_actor.rol if a.usuario_actor else None,
        "entidad_tipo": a.entidad_tipo,
        "entidad_id": a.entidad_id,
        "valor_anterior": a.valor_anterior,
        "valor_nuevo": a.valor_nuevo,
        "motivo": a.motivo or "",
        "leida": bool(a.leida),
        "revisada_por_id": a.revisada_por_id,
        "revisada_por_nombre": a.revisada_por.nombre if a.revisada_por else None,
        "revisada_en": a.revisada_en.isoformat() if a.revisada_en else None,
        "created_at": a.created_at.isoformat() if a.created_at else None,
    }


def _filtrar_alertas_query(
    bd: Session,
    *,
    tipo_alerta: str | None = None,
    severidad: str | None = None,
    estado: str | None = None,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
):
    q = bd.query(AlertaAuditoria).options(
        joinedload(AlertaAuditoria.usuario_actor),
        joinedload(AlertaAuditoria.revisada_por),
    )
    if tipo_alerta and tipo_alerta.strip() and tipo_alerta.strip().upper() != "TODOS":
        q = q.filter(AlertaAuditoria.tipo_alerta == tipo_alerta.strip().upper())
    if severidad and severidad.strip() and severidad.strip().upper() != "TODAS":
        q = q.filter(AlertaAuditoria.severidad == severidad.strip().upper())
    if estado and estado.strip():
        est = estado.strip().upper()
        if est == "PENDIENTES":
            q = q.filter(AlertaAuditoria.leida.is_(False))
        elif est == "REVISADAS":
            q = q.filter(AlertaAuditoria.leida.is_(True))
    if fecha_desde or fecha_hasta:
        from app.utils.timezone import rango_dia_caracas

        dt_ini, dt_fin = rango_dia_caracas(fecha_desde, fecha_hasta)
        if dt_ini is not None:
            q = q.filter(AlertaAuditoria.created_at >= dt_ini)
        if dt_fin is not None:
            q = q.filter(AlertaAuditoria.created_at <= dt_fin)
    return q


@enrutador.get("/api/auditoria/alertas/contador")
def contador_alertas_auditoria(
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ALERTAS_AUDITORIA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, int]:
    pendientes = (
        bd.query(func.count(AlertaAuditoria.id))
        .filter(AlertaAuditoria.leida.is_(False))
        .scalar()
        or 0
    )
    criticas = (
        bd.query(func.count(AlertaAuditoria.id))
        .filter(
            AlertaAuditoria.leida.is_(False),
            AlertaAuditoria.severidad == SeveridadAlertaAuditoria.CRITICA.value,
        )
        .scalar()
        or 0
    )
    return {"pendientes": int(pendientes), "criticas_pendientes": int(criticas)}


@enrutador.get("/api/auditoria/alertas")
def listar_alertas_auditoria(
    tipo_alerta: str | None = Query(default=None),
    severidad: str | None = Query(default=None),
    estado: str | None = Query(default="TODAS", description="PENDIENTES | REVISADAS | TODAS"),
    fecha_desde: date | None = Query(default=None),
    fecha_hasta: date | None = Query(default=None),
    limite: int = Query(default=200, ge=1, le=1000),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ALERTAS_AUDITORIA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    q = _filtrar_alertas_query(
        bd,
        tipo_alerta=tipo_alerta,
        severidad=severidad,
        estado=estado,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
    )
    filas = q.order_by(AlertaAuditoria.id.desc()).limit(limite).all()
    total_pendientes = (
        bd.query(func.count(AlertaAuditoria.id))
        .filter(AlertaAuditoria.leida.is_(False))
        .scalar()
        or 0
    )
    return {
        "total_pendientes": int(total_pendientes),
        "total": len(filas),
        "items": [_serializar_alerta(a) for a in filas],
    }


@enrutador.patch("/api/auditoria/alertas/{alerta_id}/marcar-revisada")
def marcar_alerta_revisada(
    alerta_id: int,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ALERTAS_AUDITORIA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    alerta = (
        bd.query(AlertaAuditoria)
        .options(
            joinedload(AlertaAuditoria.usuario_actor),
            joinedload(AlertaAuditoria.revisada_por),
        )
        .filter(AlertaAuditoria.id == alerta_id)
        .first()
    )
    if alerta is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alerta de auditoría no encontrada.")

    if not alerta.leida:
        from app.utils.timezone import now_caracas

        alerta.leida = True
        alerta.revisada_por_id = usuario_actual.id
        alerta.revisada_en = now_caracas()
        bd.commit()
        bd.refresh(alerta)

    return _serializar_alerta(alerta)


@enrutador.get("/api/auditoria/alertas/exportar")
def exportar_alertas_auditoria_excel(
    tipo_alerta: str | None = Query(default=None),
    severidad: str | None = Query(default=None),
    estado: str | None = Query(default="TODAS"),
    fecha_desde: date | None = Query(default=None),
    fecha_hasta: date | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ALERTAS_AUDITORIA)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    filas = (
        _filtrar_alertas_query(
            bd,
            tipo_alerta=tipo_alerta,
            severidad=severidad,
            estado=estado,
            fecha_desde=fecha_desde,
            fecha_hasta=fecha_hasta,
        )
        .order_by(AlertaAuditoria.id.desc())
        .limit(2000)
        .all()
    )

    wb = Workbook()
    ws = wb.active
    ws.title = "Alertas Auditoria"
    navy_fill = PatternFill(start_color="003566", end_color="003566", fill_type="solid")
    white_font = Font(color="FFFFFF", bold=True, size=10)

    ws["A1"] = "CENTRO DE ALERTAS CRÍTICAS DE AUDITORÍA — ALFA IMPORTACIONES"
    ws["A1"].font = Font(bold=True, size=12, color="003566")
    ws["A2"] = f"Generado: {obtener_fecha_hoy().isoformat()} | Total registros: {len(filas)}"

    headers = [
        "ID",
        "Fecha/Hora",
        "Tipo Alerta",
        "Severidad",
        "Estado",
        "Usuario Actor",
        "Entidad",
        "ID Entidad",
        "Motivo",
        "Valor Anterior",
        "Valor Nuevo",
        "Revisada Por",
        "Revisada En",
    ]
    for c_idx, h in enumerate(headers, start=1):
        cel = ws.cell(row=4, column=c_idx, value=h)
        cel.fill = navy_fill
        cel.font = white_font
        cel.alignment = Alignment(horizontal="center")

    from app.utils.timezone import format_datetime_caracas

    for r_idx, a in enumerate(filas, start=5):
        vals = [
            a.id,
            format_datetime_caracas(a.created_at),
            a.tipo_alerta,
            a.severidad,
            "REVISADA" if a.leida else "PENDIENTE",
            a.usuario_actor.nombre if a.usuario_actor else "Sistema",
            a.entidad_tipo,
            a.entidad_id,
            a.motivo or "",
            json.dumps(a.valor_anterior, ensure_ascii=False) if a.valor_anterior is not None else "",
            json.dumps(a.valor_nuevo, ensure_ascii=False) if a.valor_nuevo is not None else "",
            a.revisada_por.nombre if a.revisada_por else "",
            a.revisada_en.strftime("%Y-%m-%d %H:%M:%S") if a.revisada_en else "",
        ]
        for c_idx, v in enumerate(vals, start=1):
            ws.cell(row=r_idx, column=c_idx, value=v)

    for c_idx in range(1, len(headers) + 1):
        ws.column_dimensions[get_column_letter(c_idx)].width = 20 if c_idx not in (9, 10, 11) else 34

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="Alertas_Auditoria_{obtener_fecha_hoy().strftime("%Y%m%d")}.xlsx"'
        },
    )


# ------------------------------------------------------------------------------
# CONTEO FÍSICO DE INVENTARIO (CONCILIACIÓN + ALERTAS SERIAL_FALTANTE_CONTEO)
# ------------------------------------------------------------------------------


class ConteoFisicoConciliarEntrada(BaseModel):
    sucursal_id: int
    seriales_escaneados: list[str] = Field(default_factory=list)
    notas: str = Field(default="", max_length=500)


@enrutador.post("/api/almacen/conteo-fisico/conciliar")
def conciliar_conteo_fisico(
    datos: ConteoFisicoConciliarEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_CONTEO_FISICO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    suc = bd.query(Sucursal).filter(Sucursal.id == datos.sucursal_id).first()
    if suc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sucursal no encontrada.")

    estados_esperados = {
        EstadoEquipo.LISTO.value,
        EstadoEquipo.POR_PREPARAR.value,
        EstadoEquipo.EN_PREPARACION.value,
        EstadoEquipo.PENDIENTE_REVISION.value,
    }
    sub_esperados = {
        SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
        SubAlmacenGuaparo.PREPARACION.value,
    }

    equipos_bd = (
        bd.query(Equipo)
        .filter(
            Equipo.ubicacion_id == datos.sucursal_id,
            Equipo.estado.notin_(
                [
                    EstadoEquipo.VENDIDO.value,
                    EstadoEquipo.CEMENTERIO.value,
                    EstadoEquipo.EN_TRANSITO.value,
                ]
            ),
            or_(
                Equipo.estado.in_(list(estados_esperados)),
                Equipo.sub_almacen.in_(list(sub_esperados)),
            ),
        )
        .order_by(Equipo.id.asc())
        .all()
    )

    escaneados_set = {
        str(s or "").strip().upper()
        for s in datos.seriales_escaneados
        if str(s or "").strip()
    }
    esperados_map = {eq.serial.strip().upper(): eq for eq in equipos_bd}

    coincidentes = sorted(set(esperados_map.keys()) & escaneados_set)
    faltantes_keys = sorted(set(esperados_map.keys()) - escaneados_set)
    sobrantes = sorted(escaneados_set - set(esperados_map.keys()))

    faltantes_detalle: list[dict[str, Any]] = []
    alertas_ids: list[int] = []
    for sn in faltantes_keys:
        eq = esperados_map[sn]
        faltantes_detalle.append(
            {
                "equipo_id": eq.id,
                "serial": eq.serial,
                "marca": eq.marca,
                "modelo": eq.modelo,
                "estado": eq.estado,
                "sub_almacen": eq.sub_almacen,
            }
        )
        alerta = registrar_alerta_auditoria(
            bd,
            tipo_alerta=TipoAlertaAuditoria.SERIAL_FALTANTE_CONTEO,
            severidad=SeveridadAlertaAuditoria.CRITICA,
            usuario_actor_id=usuario_actual.id,
            entidad_tipo="EQUIPO",
            entidad_id=eq.serial,
            valor_anterior={
                "sucursal_id": suc.id,
                "sucursal_nombre": suc.nombre,
                "equipo_id": eq.id,
                "serial": eq.serial,
                "modelo": f"{eq.marca} {eq.modelo}".strip(),
                "estado": eq.estado,
                "sub_almacen": eq.sub_almacen,
            },
            valor_nuevo={
                "encontrado_en_conteo": False,
                "sucursal_id": suc.id,
            },
            motivo=datos.notas.strip()
            or f"Serial faltante en conteo físico de {suc.nombre}",
        )
        alertas_ids.append(alerta.id)

    bd.commit()
    return {
        "sucursal_id": suc.id,
        "sucursal_nombre": suc.nombre,
        "total_esperados": len(esperados_map),
        "total_escaneados": len(escaneados_set),
        "coincidentes": coincidentes,
        "faltantes": faltantes_detalle,
        "sobrantes": sobrantes,
        "alertas_generadas": len(alertas_ids),
        "alertas_ids": alertas_ids,
    }
