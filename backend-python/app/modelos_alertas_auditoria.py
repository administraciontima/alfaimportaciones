"""Modelo inmutable de Alertas Críticas de Auditoría para Dirección / Administración."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.base_datos import Base

JSON_COMPATIBLE = JSON().with_variant(JSONB(), "postgresql")


class TipoAlertaAuditoria(str, Enum):
    COSTO_COMPRA_MODIFICADO = "COSTO_COMPRA_MODIFICADO"
    VENTA_ANULADA_ELIMINADA = "VENTA_ANULADA_ELIMINADA"
    AJUSTE_MANUAL_INVENTARIO = "AJUSTE_MANUAL_INVENTARIO"
    EQUIPO_SALIDA_SIN_NOTA = "EQUIPO_SALIDA_SIN_NOTA"
    SERIAL_FALTANTE_CONTEO = "SERIAL_FALTANTE_CONTEO"
    CUENTA_BANCARIA_PROVEEDOR_MODIFICADA = "CUENTA_BANCARIA_PROVEEDOR_MODIFICADA"
    REPUESTO_SIN_EQUIPO = "REPUESTO_SIN_EQUIPO"
    PERMISO_USUARIO_MODIFICADO = "PERMISO_USUARIO_MODIFICADO"
    INTENTO_CAMBIO_FECHA_NOTA = "INTENTO_CAMBIO_FECHA_NOTA"


class SeveridadAlertaAuditoria(str, Enum):
    CRITICA = "CRITICA"
    ALTA = "ALTA"


class AlertaAuditoria(Base):
    """Registro inmutable de eventos críticos de seguridad y auditoría para Dirección/Administración."""

    __tablename__ = "alertas_auditoria"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    tipo_alerta: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    severidad: Mapped[str] = mapped_column(
        String(20), default=SeveridadAlertaAuditoria.CRITICA.value, index=True, nullable=False
    )
    usuario_actor_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), index=True, nullable=True)
    entidad_tipo: Mapped[str] = mapped_column(String(60), default="", index=True, nullable=False)
    entidad_id: Mapped[str] = mapped_column(String(100), default="", index=True, nullable=False)
    valor_anterior: Mapped[dict[str, Any] | None] = mapped_column(JSON_COMPATIBLE, nullable=True)
    valor_nuevo: Mapped[dict[str, Any] | None] = mapped_column(JSON_COMPATIBLE, nullable=True)
    motivo: Mapped[str] = mapped_column(Text, default="", nullable=False)
    leida: Mapped[bool] = mapped_column(Boolean, default=False, index=True, nullable=False)
    revisada_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    revisada_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True, nullable=False
    )

    usuario_actor = relationship("Usuario", foreign_keys=[usuario_actor_id])
    revisada_por = relationship("Usuario", foreign_keys=[revisada_por_id])
