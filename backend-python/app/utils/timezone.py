from __future__ import annotations

from datetime import date, datetime, time, timezone
from typing import Any
from zoneinfo import ZoneInfo

CARACAS_TZ = ZoneInfo("America/Caracas")


def now_caracas() -> datetime:
    """Retorna la fecha y hora actual aware en zona horaria America/Caracas (UTC-4)."""
    return datetime.now(CARACAS_TZ)


def today_caracas() -> date:
    """Retorna la fecha actual exacta en zona horaria America/Caracas (UTC-4)."""
    return datetime.now(CARACAS_TZ).date()


def to_caracas(dt: datetime | date | str | None) -> datetime | None:
    """
    Convierte cualquier datetime (UTC, con otra zona horaria o naive asumido UTC),
    date o cadena ISO-8601 a datetime aware en America/Caracas (UTC-4).
    """
    if dt is None:
        return None
    if isinstance(dt, str):
        s = dt.strip()
        if not s:
            return None
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(s)
        except ValueError:
            try:
                d_only = date.fromisoformat(s[:10])
                return datetime.combine(d_only, time.min, tzinfo=CARACAS_TZ)
            except ValueError:
                return None
        dt = parsed
    if isinstance(dt, date) and not isinstance(dt, datetime):
        return datetime.combine(dt, time.min, tzinfo=CARACAS_TZ)
    if dt.tzinfo is None:
        # Los timestamps naive en BD/servidor suelen provenir de UTC
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(CARACAS_TZ)


def rango_dia_caracas(
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
) -> tuple[datetime | None, datetime | None]:
    """
    Devuelve (inicio_00:00:00-04:00, fin_23:59:59.999999-04:00) en hora oficial de Caracas
    para consultas SQL sin saltos de día después de las 8:00 PM.
    """
    ini = (
        datetime.combine(fecha_desde, time.min, tzinfo=CARACAS_TZ)
        if fecha_desde is not None
        else None
    )
    fin = (
        datetime.combine(fecha_hasta, time.max, tzinfo=CARACAS_TZ)
        if fecha_hasta is not None
        else None
    )
    return ini, fin


def format_datetime_caracas(dt: Any, vacio: str = "") -> str:
    """Formatea un timestamp en America/Caracas como DD/MM/YYYY hh:mm AM/PM."""
    conv = to_caracas(dt)
    if conv is None:
        return vacio
    return conv.strftime("%d/%m/%Y %I:%M %p").lower().replace("am", "a.m.").replace("pm", "p.m.")


def format_date_caracas(dt: Any, vacio: str = "") -> str:
    """Formatea una fecha o timestamp en America/Caracas como DD/MM/YYYY."""
    if isinstance(dt, date) and not isinstance(dt, datetime):
        return dt.strftime("%d/%m/%Y")
    conv = to_caracas(dt)
    if conv is None:
        return vacio
    return conv.strftime("%d/%m/%Y")
