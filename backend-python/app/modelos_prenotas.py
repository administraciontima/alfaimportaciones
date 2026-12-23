from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.base_datos import Base


class EstadoPreNota(str, Enum):
    PENDIENTE = "PENDIENTE"
    COMPLETADA = "COMPLETADA"
    VENCIDA = "VENCIDA"
    CANCELADA = "CANCELADA"


class PreNotaVenta(Base):
    """Pre-Nota creada por un Asesor Online (Lead) para ser cerrada en tienda física con Serial real."""

    __tablename__ = "pre_notas_venta"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    codigo: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    asesor_online_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"), index=True, nullable=False)
    sucursal_destino_id: Mapped[int] = mapped_column(ForeignKey("sucursales.id"), index=True, nullable=False)
    origen_venta: Mapped[str] = mapped_column(String(20), default="LEAD", nullable=False)

    # Datos del cliente + foto de cédula (bucket privado cedulas-clientes)
    cliente_nombre: Mapped[str] = mapped_column(String(160), nullable=False)
    cliente_cedula: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    cliente_telefono: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    foto_cedula_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    foto_comprobante_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Snapshot Inmutable (Oferta Original — congelada al crear)
    modelo_ofrecido_original: Mapped[str] = mapped_column(String(220), nullable=False)
    precio_ofrecido_original_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    observaciones_online_original: Mapped[str] = mapped_column(Text, default="", nullable=False)

    # Oferta Vigente (editable por el asesor online mientras esté PENDIENTE)
    modelo_ofrecido_actual: Mapped[str] = mapped_column(String(220), nullable=False)
    precio_ofrecido_actual_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    forma_pago_estimada: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    pagos_estimados_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    usa_cashea: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    numero_orden_cashea: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    metodo_entrega: Mapped[str] = mapped_column(String(30), default="Tienda", nullable=False)
    datos_entrega_json: Mapped[str] = mapped_column(Text, default="", nullable=False)
    observaciones_online: Mapped[str] = mapped_column(Text, default="", nullable=False)

    # Control de Vigencia (48h) y Cierre en Tienda
    estado: Mapped[str] = mapped_column(
        String(20), default=EstadoPreNota.PENDIENTE.value, index=True, nullable=False
    )
    vence_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    venta_id: Mapped[int | None] = mapped_column(ForeignKey("ventas.id"), index=True, nullable=True)
    asesor_tienda_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    motivo_cambio_tienda: Mapped[str | None] = mapped_column(Text, nullable=True)
    tiene_diferencia_vs_prenota: Mapped[bool] = mapped_column(Boolean, default=False, index=True, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    asesor_online = relationship("Usuario", foreign_keys=[asesor_online_id])
    asesor_tienda = relationship("Usuario", foreign_keys=[asesor_tienda_id])
    sucursal_destino = relationship("Sucursal")
    venta = relationship("Venta")
    historial = relationship(
        "PreNotaHistorial",
        back_populates="pre_nota",
        cascade="all, delete-orphan",
        order_by="PreNotaHistorial.id.asc()",
    )
    items = relationship(
        "PreNotaItem",
        back_populates="pre_nota",
        cascade="all, delete-orphan",
        order_by="PreNotaItem.orden.asc(), PreNotaItem.id.asc()",
    )


class PreNotaItem(Base):
    """Ítem/modelo individual dentro de una Pre-Nota de Venta (soporta múltiples equipos por Pre-Nota)."""

    __tablename__ = "pre_nota_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    pre_nota_id: Mapped[int] = mapped_column(
        ForeignKey("pre_notas_venta.id", ondelete="CASCADE"), index=True, nullable=False
    )
    orden: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    modelo_ofrecido_original: Mapped[str] = mapped_column(String(220), nullable=False)
    modelo_ofrecido_actual: Mapped[str] = mapped_column(String(220), nullable=False)
    cantidad: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    precio_unitario_original_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    precio_unitario_actual_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    subtotal_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    detalle_expansion: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    pre_nota = relationship("PreNotaVenta", back_populates="items")


class PreNotaHistorial(Base):
    """Bitácora inmutable de responsabilidad sobre cada cambio o evento de una Pre-Nota."""

    __tablename__ = "pre_nota_historial"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    pre_nota_id: Mapped[int] = mapped_column(
        ForeignKey("pre_notas_venta.id", ondelete="CASCADE"), index=True, nullable=False
    )
    evento: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    rol: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    campo_modificado: Mapped[str | None] = mapped_column(String(80), nullable=True)
    valor_anterior: Mapped[str | None] = mapped_column(Text, nullable=True)
    valor_nuevo: Mapped[str | None] = mapped_column(Text, nullable=True)
    motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    pre_nota = relationship("PreNotaVenta", back_populates="historial")
    usuario = relationship("Usuario")
