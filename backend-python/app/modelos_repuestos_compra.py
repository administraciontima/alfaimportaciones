"""Modelos de Requerimientos de Repuestos por Equipo y Requisiciones de Compra Consolidadas."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.base_datos import Base


class OrigenRepuestoRequerido(str, Enum):
    LOGISTICA = "LOGISTICA"
    TALLER = "TALLER"


class CategoriaRepuestoRequerido(str, Enum):
    BATERIA = "BATERIA"
    RAM = "RAM"
    DISCO = "DISCO"
    PANTALLA = "PANTALLA"
    CARGADOR = "CARGADOR"
    TECLADO = "TECLADO"
    FLEX = "FLEX"
    OTRO = "OTRO"


class PrioridadRepuesto(str, Enum):
    ALTA = "ALTA"
    MEDIA = "MEDIA"
    BAJA = "BAJA"


class EstadoRepuestoRequerido(str, Enum):
    PENDIENTE = "PENDIENTE"
    EN_REQUISICION_COMPRA = "EN_REQUISICION_COMPRA"
    CUBIERTO_CON_STOCK = "CUBIERTO_CON_STOCK"
    RECIBIDO = "RECIBIDO"
    CANCELADO = "CANCELADO"


class EstadoRequisicionCompra(str, Enum):
    BORRADOR = "BORRADOR"
    ENVIADA_COMPRAS = "ENVIADA_COMPRAS"
    APROBADA = "APROBADA"
    RECIBIDA_PARCIAL = "RECIBIDA_PARCIAL"
    CERRADA = "CERRADA"
    ANULADA = "ANULADA"


class RequisicionCompraRepuesto(Base):
    """Documento consolidado de Requisición de Compra de Repuestos (solo informativo/planificación, no altera Balance)."""

    __tablename__ = "requisiciones_compra_repuestos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    codigo: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    estado: Mapped[str] = mapped_column(
        String(30), default=EstadoRequisicionCompra.BORRADOR.value, nullable=False, index=True
    )
    total_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_unidades_requeridas: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_unidades_a_comprar: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    costo_estimado_usd: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    notas: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)

    creador = relationship("Usuario", foreign_keys=[created_by])
    requerimientos = relationship("EquipoRepuestoRequerido", back_populates="requisicion_compra")


class EquipoRepuestoRequerido(Base):
    """Requerimiento individual de repuesto vinculado a un equipo/serial específico (desde Logística o Taller)."""

    __tablename__ = "equipo_repuestos_requeridos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    equipo_id: Mapped[int] = mapped_column(ForeignKey("equipos.id"), index=True, nullable=False)
    serial: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    origen: Mapped[str] = mapped_column(
        String(20), default=OrigenRepuestoRequerido.LOGISTICA.value, nullable=False, index=True
    )
    sku_componente: Mapped[str | None] = mapped_column(String(80), index=True, nullable=True)
    categoria: Mapped[str] = mapped_column(
        String(30), default=CategoriaRepuestoRequerido.OTRO.value, nullable=False, index=True
    )
    descripcion_repuesto: Mapped[str] = mapped_column(String(255), nullable=False)
    cantidad: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    prioridad: Mapped[str] = mapped_column(
        String(20), default=PrioridadRepuesto.MEDIA.value, nullable=False
    )
    estado: Mapped[str] = mapped_column(
        String(30), default=EstadoRepuestoRequerido.PENDIENTE.value, nullable=False, index=True
    )
    requisicion_compra_id: Mapped[int | None] = mapped_column(
        ForeignKey("requisiciones_compra_repuestos.id"), index=True, nullable=True
    )
    observaciones: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)

    equipo = relationship("Equipo")
    requisicion_compra = relationship("RequisicionCompraRepuesto", back_populates="requerimientos")
    creador = relationship("Usuario", foreign_keys=[created_by])
