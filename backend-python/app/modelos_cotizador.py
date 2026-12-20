from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.base_datos import Base


class PrecioExpansion(Base):
    """Tabulador configurable de precios de venta para expansiones de RAM y Disco (SSD)."""

    __tablename__ = "precios_expansion"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    codigo: Mapped[str] = mapped_column(String(60), unique=True, nullable=False, index=True)
    tipo: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # RAM | DISCO
    modalidad: Mapped[str] = mapped_column(String(20), nullable=False)  # ADICIONAL | CAMBIO
    etiqueta: Mapped[str] = mapped_column(String(160), nullable=False)
    descripcion: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    sku_componente_requerido: Mapped[str] = mapped_column(String(60), default="", nullable=False, index=True)
    sku_componente_referencia: Mapped[str | None] = mapped_column(String(60), nullable=True, index=True)
    precio_venta_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    activo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    orden_visual: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    updated_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("usuarios.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )
