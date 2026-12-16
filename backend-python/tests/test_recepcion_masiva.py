from __future__ import annotations

from decimal import Decimal
import io
import uuid

from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app.base_datos import SesionLocal
from app.main import app
from app.modelos_logistica import Equipo


def _login_admin(client: TestClient) -> dict[str, str]:
    r = client.post(
        "/api/auth/login",
        json={"usuario": "direccion@alfaimportaciones.com", "clave": "Alfa2026!"},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    tok = data.get("access_token") or data.get("token_acceso")
    return {"Authorization": f"Bearer {tok}"}


def _verificar_balance_cuadrado(client: TestClient, headers: dict[str, str]) -> None:
    rb = client.get("/api/contabilidad/balance-general", headers=headers)
    assert rb.status_code == 200, rb.text
    bal = rb.json()
    act = Decimal(str(bal["activos"]["total_usd"]))
    pas = Decimal(str(bal["pasivos"]["total_usd"]))
    pat = Decimal(str(bal["patrimonio"]["total_usd"]))
    assert abs(act - (pas + pat)) <= Decimal("0.01"), f"Balance descuadrado: Act={act}, Pas+Pat={pas + pat}"


def _construir_excel_bytes(
    filas_equipos: list[list],
    filas_componentes: list[list] | None = None,
) -> bytes:
    wb = Workbook()
    ws_eq = wb.active
    ws_eq.title = "Recepcion_Equipos"
    ws_eq.append([
        "serial",
        "marca",
        "modelo",
        "costo_inicial_usd",
        "tipo_origen",
        "destino_sub_almacen",
        "enciende",
        "ram_extraida_sku",
        "disco_extraido_sku",
        "cargador_extraido_sku",
        "otros_skus_extraidos",
        "origen_referencia",
        "observaciones",
    ])
    for f in filas_equipos:
        ws_eq.append(f)

    ws_c = wb.create_sheet("Componentes_Directos")
    ws_c.append([
        "sku",
        "cantidad",
        "costo_unitario_usd",
        "tipo_origen",
        "origen_referencia",
        "observaciones",
    ])
    for fc in (filas_componentes or []):
        ws_c.append(fc)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_recepcion_masiva_dry_run_atomica_provisional_y_regularizacion() -> None:
    suf = uuid.uuid4().hex[:6].upper()
    with TestClient(app) as client:
        headers = _login_admin(client)

        # 1. Descargar plantilla dinámica con 3 pestañas
        rp = client.get("/api/recepcion/masiva/plantilla", headers=headers)
        assert rp.status_code == 200, rp.text
        wb_tpl = load_workbook(io.BytesIO(rp.content))
        assert set(wb_tpl.sheetnames) >= {"Recepcion_Equipos", "Componentes_Directos", "Catalogo_Tabulador"}

        # 2. Preparar Excel con 1 equipo real, 1 equipo apagado sin serial (PROV-...) y 1 componente directo
        sn_real = f"MAS-REAL-{suf}"
        xlsx_bytes = _construir_excel_bytes(
            filas_equipos=[
                [
                    sn_real,
                    "Lenovo",
                    "ThinkPad T495",
                    100.00,
                    "TRANSITO",
                    "PREPARACION",
                    "SI",
                    "RAM-DDR4-8G",
                    "SSD-256-ALL",
                    "",
                    "",
                    f"LOTE-{suf}",
                    "Llegó encendiendo",
                ],
                [
                    "",
                    "Dell",
                    "Latitude 5420",
                    90.00,
                    "COMPRA_HISTORICA",
                    "",
                    "NO",
                    "RAM-DDR4-8G",
                    "",
                    "",
                    "",
                    f"HIST-{suf}",
                    "No enciende en recepción",
                ],
            ],
            filas_componentes=[
                ["CHG-LTC", 3, 10.80, "TRANSITO", f"COMP-{suf}", "Cargadores nuevos"],
            ],
        )

        # 3. Simular (Dry-Run): no debe escribir en BD
        rs = client.post(
            "/api/recepcion/masiva/simular",
            headers=headers,
            files={"archivo": ("lote.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert rs.status_code == 200, rs.text
        sim = rs.json()
        assert sim["valido"] is True
        assert sim["errores"] == []
        assert sim["resumen"]["total_equipos"] == 2
        assert sim["resumen"]["equipos_serial_real"] == 1
        assert sim["resumen"]["equipos_serial_provisional"] == 1
        assert sim["resumen"]["equipos_por_destino"]["PREPARACION"] == 1
        assert sim["resumen"]["equipos_por_destino"]["INCIDENCIAS"] == 1
        assert sim["resumen"]["cuadrado"] is True
        assert sim["resumen"]["diferencia_cuadre_usd"] == 0.0
        # 100 + 90 + (3*10.80 = 32.40) = 222.40
        assert abs(sim["resumen"]["costo_inicial_total_usd"] - 222.40) < 0.01
        # Extraído: (24.30+27.00) + 24.30 + 32.40 = 108.00
        assert abs(sim["resumen"]["total_1105_componentes_usd"] - 108.00) < 0.01
        # Base equipos: 48.70 + 65.70 = 114.40
        assert abs(sim["resumen"]["total_1104_equipos_base_usd"] - 114.40) < 0.01

        bd = SesionLocal()
        try:
            assert bd.query(Equipo).filter(Equipo.serial == sn_real).first() is None
        finally:
            bd.close()

        # 4. Confirmar carga atómica
        rc = client.post(
            "/api/recepcion/masiva/confirmar",
            headers=headers,
            files={"archivo": ("lote.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert rc.status_code == 201, rc.text
        conf = rc.json()
        assert conf["ok"] is True
        assert conf["lote_codigo"].startswith("REC-")
        assert len(conf["equipos_creados"]) == 2
        assert len(conf["equipos_provisionales"]) == 1
        prov_eq = conf["equipos_provisionales"][0]
        assert prov_eq["serial"].startswith("PROV-")
        assert prov_eq["destino_sub_almacen"] == "INCIDENCIAS"
        assert prov_eq["enciende_recepcion"] is False

        _verificar_balance_cuadrado(client, headers)

        # 5. Bloqueo 422 al intentar pasar a PRODUCTO_TERMINADO un equipo con serial_provisional = True
        r_bloq = client.post(
            f"/api/preparacion/{prov_eq['id']}/finalizar",
            headers=headers,
            json={"skus_instalados": [], "nota": "Intento sin regularizar"},
        )
        assert r_bloq.status_code == 422, r_bloq.text
        assert "regularizar el serial real" in r_bloq.json()["detail"].lower()

        # 6. Regularizar a serial real definitivo
        sn_definitivo = f"REAL-DEF-{suf}"
        r_reg = client.patch(
            f"/api/equipos/{prov_eq['id']}/regularizar-serial",
            headers=headers,
            json={"serial_real": sn_definitivo, "motivo": "Leído desde BIOS tras reparar encendido"},
        )
        assert r_reg.status_code == 200, r_reg.text
        reg_data = r_reg.json()
        assert reg_data["serial_real"] == sn_definitivo
        assert reg_data["serial_provisional"] is False
        assert reg_data["serial_provisional_anterior"] == prov_eq["serial"]

        # 7. Ahora sí pasa exitosamente a PRODUCTO_TERMINADO
        r_fin = client.post(
            f"/api/preparacion/{prov_eq['id']}/finalizar",
            headers=headers,
            json={"skus_instalados": [], "nota": "Serial regularizado y equipo probado"},
        )
        assert r_fin.status_code == 200, r_fin.text
        assert r_fin.json()["sub_almacen"] == "PRODUCTO_TERMINADO"

        _verificar_balance_cuadrado(client, headers)

        # 8. Rechazo todo-o-nada si una fila trae un serial duplicado
        sn_unico_no_guardado = f"NO-DEBE-GUARDARSE-{suf}"
        xlsx_dup = _construir_excel_bytes(
            filas_equipos=[
                [sn_unico_no_guardado, "HP", "EliteBook 840", 110.00, "TRANSITO", "PREPARACION", "SI", "", "", "", "", "", ""],
                [sn_real, "Lenovo", "Duplicado", 100.00, "TRANSITO", "PREPARACION", "SI", "", "", "", "", "", ""],
            ]
        )
        r_dup = client.post(
            "/api/recepcion/masiva/confirmar",
            headers=headers,
            files={"archivo": ("dup.xlsx", xlsx_dup, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert r_dup.status_code == 422, r_dup.text

        bd = SesionLocal()
        try:
            assert bd.query(Equipo).filter(Equipo.serial == sn_unico_no_guardado).first() is None
        finally:
            bd.close()
