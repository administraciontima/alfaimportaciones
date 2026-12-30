from __future__ import annotations

from io import BytesIO

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.main import app


def _login(client: TestClient, usuario: str, clave: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"usuario": usuario, "clave": clave})
    assert r.status_code == 200, r.text
    data = r.json()
    tok = data.get("access_token") or data.get("token_acceso")
    return {"Authorization": f"Bearer {tok}"}


def test_excel_comisiones_tecnicos_y_despachos() -> None:
    with TestClient(app) as client:
        headers = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")

        # 1. Excel de Comisiones de Ventas
        r_com = client.get(
            "/api/comisiones/reporte/excel?estado_comision=TODOS",
            headers=headers,
        )
        assert r_com.status_code == 200, r_com.text
        assert "spreadsheetml" in r_com.headers.get("content-type", "")
        wb_com = load_workbook(BytesIO(r_com.content))
        assert wb_com.sheetnames == ["Resumen Comisiones", "Detalle Ventas"]

        # 2. Excel de Comisiones de Técnicos (Preparaciones y Servicios) — por mes/año y por rango
        r_tec = client.get(
            "/api/taller/resumen-tecnico/excel?mes=12&anio=2026",
            headers=headers,
        )
        assert r_tec.status_code == 200, r_tec.text
        assert "spreadsheetml" in r_tec.headers.get("content-type", "")
        wb_tec = load_workbook(BytesIO(r_tec.content))
        assert wb_tec.sheetnames == [
            "Resumen Técnicos",
            "Detalle Preparaciones",
            "Detalle Servicios 50%",
        ]

        r_tec_rango = client.get(
            "/api/taller/resumen-tecnico/excel?fecha_inicio=2026-12-01&fecha_fin=2026-12-31",
            headers=headers,
        )
        assert r_tec_rango.status_code == 200, r_tec_rango.text
        wb_tec_r = load_workbook(BytesIO(r_tec_rango.content))
        assert "Resumen Técnicos" in wb_tec_r.sheetnames

        # 3. Excel Consolidado de Despachos a Tiendas
        r_trs = client.get("/api/logistica/traslados/excel", headers=headers)
        assert r_trs.status_code == 200, r_trs.text
        assert "spreadsheetml" in r_trs.headers.get("content-type", "")
        wb_trs = load_workbook(BytesIO(r_trs.content))
        assert wb_trs.sheetnames == ["Resumen Despachos", "Detalle Ítems"]

        # 4. Si existe al menos un traslado, probar Excel individual
        lista_trs = client.get("/api/logistica/traslados", headers=headers).json()
        if lista_trs:
            tid = lista_trs[0]["id"]
            r_ind = client.get(f"/api/logistica/traslados/{tid}/excel", headers=headers)
            assert r_ind.status_code == 200, r_ind.text
            wb_ind = load_workbook(BytesIO(r_ind.content))
            assert wb_ind.sheetnames == ["Resumen Despachos", "Detalle Ítems"]
