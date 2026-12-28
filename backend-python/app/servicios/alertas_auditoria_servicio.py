"""Servicio centralizado para emitir Alertas Críticas de Auditoría (inmutables)."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.modelos_alertas_auditoria import (
    AlertaAuditoria,
    SeveridadAlertaAuditoria,
    TipoAlertaAuditoria,
)


def registrar_alerta_auditoria(
    bd: Session,
    *,
    tipo_alerta: TipoAlertaAuditoria | str,
    severidad: SeveridadAlertaAuditoria | str = SeveridadAlertaAuditoria.CRITICA,
    usuario_actor_id: int | None = None,
    entidad_tipo: str = "",
    entidad_id: int | str = "",
    valor_anterior: dict[str, Any] | None = None,
    valor_nuevo: dict[str, Any] | None = None,
    motivo: str = "",
) -> AlertaAuditoria:
    tipo_val = tipo_alerta.value if isinstance(tipo_alerta, TipoAlertaAuditoria) else str(tipo_alerta)
    sev_val = severidad.value if isinstance(severidad, SeveridadAlertaAuditoria) else str(severidad)
    alerta = AlertaAuditoria(
        tipo_alerta=tipo_val,
        severidad=sev_val,
        usuario_actor_id=usuario_actor_id,
        entidad_tipo=str(entidad_tipo or "")[:60],
        entidad_id=str(entidad_id if entidad_id is not None else "")[:100],
        valor_anterior=valor_anterior,
        valor_nuevo=valor_nuevo,
        motivo=(motivo or "").strip(),
        leida=False,
    )
    bd.add(alerta)
    bd.flush()
    return alerta
