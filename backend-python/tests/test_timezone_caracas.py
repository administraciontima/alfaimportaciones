from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import uuid

from fastapi.testclient import TestClient

from app.base_datos import SesionLocal
from app.main import app
from app.modelos_alertas_auditoria import AlertaAuditoria
from app.utils.timezone import (
    CARACAS_TZ,
    format_date_caracas,
    format_datetime_caracas,
    now_caracas,
    rango_dia_caracas,
    to_caracas,
    today_caracas,
)


def _login(client: TestClient, usuario: str, clave: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"usuario": usuario, "clave": clave})
    assert r.status_code == 200, r.text
    data = r.json()
    tok = data.get("access_token") or data.get("token_acceso")
    return {"Authorization": f"Bearer {tok}"}


def test_offset_y_conversion_caracas_utc_menos_4() -> None:
    ahora = now_caracas()
    assert ahora.tzinfo is not None
    assert ahora.utcoffset() == timedelta(hours=-4)
    assert today_caracas() == ahora.date()

    # 2026-12-31 21:30:00-04:00 == 2027-01-01 01:30:00Z
    dt_utc = datetime(2027, 1, 1, 1, 30, 0, tzinfo=timezone.utc)
    dt_ve = to_caracas(dt_utc)
    assert dt_ve is not None
    assert dt_ve.date() == date(2026, 12, 31)
    assert dt_ve.hour == 21 and dt_ve.minute == 30
    assert format_date_caracas(dt_utc) == "31/12/2026"
    assert "31/12/2026 09:30 p.m." == format_datetime_caracas(dt_utc)

    # Rango del día 2026-12-31 en Caracas incluye 2027-01-01 01:30:00Z y excluye 2027-01-01 00:00:01-04:00
    ini_31, fin_31 = rango_dia_caracas(date(2026, 12, 31), date(2026, 12, 31))
    assert ini_31 is not None and fin_31 is not None
    assert ini_31 <= dt_utc <= fin_31

    ini_01, fin_01 = rango_dia_caracas(date(2027, 1, 1), date(2027, 1, 1))
    assert ini_01 is not None and fin_01 is not None
    assert not (ini_01 <= dt_utc <= fin_01)


def test_operacion_nocturna_2130_caracas_queda_en_dia_correcto() -> None:
    suf = uuid.uuid4().hex[:6].upper()
    dt_nocturno_ve = datetime(2026, 12, 31, 21, 30, 0, tzinfo=CARACAS_TZ)

    with TestClient(app) as client:
        hdr = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")

        bd = SesionLocal()
        try:
            al = AlertaAuditoria(
                tipo_alerta="AJUSTE_MANUAL_INVENTARIO",
                severidad="ALTA",
                entidad_tipo="TEST_TZ",
                entidad_id=f"TZ-{suf}",
                motivo=f"Prueba nocturna 9:30 PM Caracas {suf}",
                leida=False,
                created_at=dt_nocturno_ve,
            )
            bd.add(al)
            bd.commit()
        finally:
            bd.close()

        # Debe aparecer en el cierre/consulta del 2026-12-31
        r_31 = client.get(
            "/api/auditoria/alertas?fecha_desde=2026-12-31&fecha_hasta=2026-12-31&estado=TODAS",
            headers=hdr,
        )
        assert r_31.status_code == 200, r_31.text
        items_31 = r_31.json()["items"]
        ids_31 = {x["entidad_id"] for x in items_31}
        assert f"TZ-{suf}" in ids_31

        # NO debe saltar al 2027-01-01
        r_01 = client.get(
            "/api/auditoria/alertas?fecha_desde=2027-01-01&fecha_hasta=2027-01-01&estado=TODAS",
            headers=hdr,
        )
        assert r_01.status_code == 200, r_01.text
        items_01 = r_01.json()["items"]
        ids_01 = {x["entidad_id"] for x in items_01}
        assert f"TZ-{suf}" not in ids_01
