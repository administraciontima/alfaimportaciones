from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.base_datos import Base


class PagoComisionServicioTecnico(Base):
    """
    Registro auditable de liquidación/pago de comisiones de Servicio Técnico.
    El UniqueConstraint (origen_tipo, origen_id, empleado_id, rol_comision)
    impide pagar dos veces la misma orden al mismo empleado en quincenas distintas.
    """

    __tablename__ = "pagos_comisiones_servicio_tecnico"
    __table_args__ = (
        UniqueConstraint(
            "origen_tipo",
            "origen_id",
            "empleado_id",
            "rol_comision",
            name="uq_pago_comision_st_orden_emp_rol",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    codigo_lote: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    origen_tipo: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    origen_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    codigo_os: Mapped[str] = mapped_column(String(50), nullable=False, index=True)

    empleado_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"), nullable=False, index=True)
    rol_comision: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # TECNICO | ASESOR
    sucursal_id: Mapped[int | None] = mapped_column(ForeignKey("sucursales.id"), nullable=True, index=True)

    fecha_desde: Mapped[date] = mapped_column(Date, nullable=False)
    fecha_hasta: Mapped[date] = mapped_column(Date, nullable=False)
    fecha_pago: Mapped[date] = mapped_column(Date, nullable=False, index=True)

    base_neta_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    porcentaje_aplicado: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0.00"), nullable=False)
    comision_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)

    caja_origen_id: Mapped[int | None] = mapped_column(ForeignKey("instrumentos_financieros.id"), nullable=True)
    referencia: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    observaciones: Mapped[str] = mapped_column(Text, default="", nullable=False)
    movimiento_pago_id: Mapped[int | None] = mapped_column(ForeignKey("pagos.id"), nullable=True)
    pagado_por_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    empleado = relationship("Usuario", foreign_keys=[empleado_id])
    pagado_por = relationship("Usuario", foreign_keys=[pagado_por_id])
    sucursal = relationship("Sucursal")
    caja_origen = relationship("InstrumentoFinanciero")
