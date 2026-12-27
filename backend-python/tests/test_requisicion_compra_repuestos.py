from __future__ import annotations

from decimal import Decimal
import uuid

from fastapi.testclient import TestClient

from app.base_datos import SesionLocal
from app.main import app
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    StockComponentePonderado,
    SubAlmacenGuaparo,
)
from app.modelos_repuestos_compra import (
    EquipoRepuestoRequerido,
    EstadoRepuestoRequerido,
    RequisicionCompraRepuesto,
)
from app.servicios.subalmacenes_servicio import obtener_almacen_guaparo


def _login(client: TestClient, usuario: str, clave: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"usuario": usuario, "clave": clave})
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
    assert abs(act - (pas + pat)) <= Decimal("0.01"), (
        f"Balance descuadrado: Act={act}, Pas+Pat={pas + pat}"
    )


def test_lote_consolidado_cruce_stock_rqc_y_balance_cero() -> None:
    suf = uuid.uuid4().hex[:6].upper()
    modelo_prueba = f"Latitude 5490-{suf}"
    sku_bateria = f"BAT-DELL-GJKNX-{suf}"

    with TestClient(app) as client:
        headers = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")
        _verificar_balance_cuadrado(client, headers)

        # 1. Crear 5 laptops del mismo modelo en Almacén Guaparo (INCIDENCIAS)
        #    y exactamente 2 baterías sanas en ALM-01 COMPONENTES (+ 3 dañadas que NO deben contar)
        bd = SesionLocal()
        try:
            alm = obtener_almacen_guaparo(bd)
            assert alm is not None

            equipo_ids: list[int] = []
            for i in range(1, 6):
                eq = Equipo(
                    serial=f"RQC-SN-{suf}-{i}",
                    marca="Dell",
                    modelo=modelo_prueba,
                    procesador="Intel Core i5-8350U",
                    configuracion="8GB RAM / 256GB SSD",
                    ubicacion_id=alm.id,
                    sub_almacen=SubAlmacenGuaparo.INCIDENCIAS.value,
                    estado=EstadoEquipo.POR_INCIDENCIA.value,
                    costo_compra_usd=Decimal("120.00"),
                    costo_base_usd=Decimal("120.00"),
                    costo_final_usd=Decimal("120.00"),
                )
                bd.add(eq)
                bd.flush()
                equipo_ids.append(eq.id)

            # 2 sanas en COMPONENTES
            bd.add(
                StockComponentePonderado(
                    sku=sku_bateria,
                    sucursal_id=alm.id,
                    sub_almacen=SubAlmacenGuaparo.COMPONENTES.value,
                    cantidad=2,
                    costo_promedio_usd=Decimal("24.50"),
                    valor_total_usd=Decimal("49.00"),
                )
            )
            # 3 dañadas en COMPONENTES_DANADOS (no deben descontar del déficit)
            bd.add(
                StockComponentePonderado(
                    sku=sku_bateria,
                    sucursal_id=alm.id,
                    sub_almacen=SubAlmacenGuaparo.COMPONENTES_DANADOS.value,
                    cantidad=3,
                    costo_promedio_usd=Decimal("24.50"),
                    valor_total_usd=Decimal("73.50"),
                )
            )
            bd.commit()
        finally:
            bd.close()

        # 2. Asignación masiva de 1 batería a las 5 laptops en 1 sola llamada
        payload_lote = {
            "equipo_ids": equipo_ids,
            "origen": "LOGISTICA",
            "repuestos": [
                {
                    "categoria": "BATERIA",
                    "sku_componente": sku_bateria,
                    "descripcion_repuesto": "Batería Dell GJKNX 68Wh",
                    "cantidad": 1,
                    "prioridad": "ALTA",
                    "observaciones": "Lote prueba baterías",
                }
            ],
        }
        r_lote = client.post(
            "/api/almacen/repuestos-requeridos/lote",
            json=payload_lote,
            headers=headers,
        )
        assert r_lote.status_code == 201, r_lote.text
        data_lote = r_lote.json()
        assert data_lote["creados"] == 5
        assert data_lote["duplicados_omitidos"] == 0
        assert data_lote["equipos_procesados"] == 5
        ids_req_creados = data_lote["ids_creados"]
        assert len(ids_req_creados) == 5

        # 3. Repetir la misma llamada -> 0 creados, 5 duplicados omitidos
        r_lote_dup = client.post(
            "/api/almacen/repuestos-requeridos/lote",
            json=payload_lote,
            headers=headers,
        )
        assert r_lote_dup.status_code == 201, r_lote_dup.text
        data_dup = r_lote_dup.json()
        assert data_dup["creados"] == 0
        assert data_dup["duplicados_omitidos"] == 5

        # 4. Consolidado con cruce de stock vivo: 5 requeridas - 2 sanas = 3 a comprar
        r_cons = client.get(
            "/api/almacen/repuestos-requeridos/consolidado",
            params={"modelo": modelo_prueba, "solo_con_deficit": True},
            headers=headers,
        )
        assert r_cons.status_code == 200, r_cons.text
        cons = r_cons.json()
        assert len(cons["items"]) == 1
        grupo = cons["items"][0]
        assert grupo["sku_componente"] == sku_bateria
        assert grupo["cantidad_requerida"] == 5
        assert grupo["stock_disponible_guaparo"] == 2
        assert grupo["cantidad_a_comprar"] == 3
        assert len(grupo["seriales_afectados"]) == 5
        assert grupo["costo_unitario_ref_usd"] == 24.5

        # 5. Generar Requisición de Compra (RQC-YYYYMMDD-NNN)
        r_rqc = client.post(
            "/api/almacen/requisiciones-compra",
            json={
                "requerimiento_ids": ids_req_creados,
                "notas": "Compra urgente baterías Dell 5490",
                "estado": "ENVIADA_COMPRAS",
            },
            headers=headers,
        )
        assert r_rqc.status_code == 201, r_rqc.text
        rqc = r_rqc.json()
        assert rqc["codigo"].startswith("RQC-")
        assert rqc["total_items"] == 1
        assert rqc["total_unidades_requeridas"] == 5
        assert rqc["total_unidades_a_comprar"] == 3
        assert abs(float(rqc["costo_estimado_usd"]) - 73.50) <= 0.01
        assert rqc["requerimientos_vinculados"] == 5

        # Verificar en BD que todos los ítems pasaron a EN_REQUISICION_COMPRA
        bd = SesionLocal()
        try:
            reqs_db = (
                bd.query(EquipoRepuestoRequerido)
                .filter(EquipoRepuestoRequerido.id.in_(ids_req_creados))
                .all()
            )
            assert len(reqs_db) == 5
            for item in reqs_db:
                assert item.estado == EstadoRepuestoRequerido.EN_REQUISICION_COMPRA.value
                assert item.requisicion_compra_id == rqc["id"]

            rqc_db = (
                bd.query(RequisicionCompraRepuesto)
                .filter(RequisicionCompraRepuesto.id == rqc["id"])
                .first()
            )
            assert rqc_db is not None
        finally:
            bd.close()

        # 6. Exportación Excel y PDF limpia
        r_xlsx = client.get(
            f"/api/almacen/requisiciones-compra/{rqc['id']}/exportar?formato=excel",
            headers=headers,
        )
        assert r_xlsx.status_code == 200
        assert "spreadsheetml" in r_xlsx.headers.get("content-type", "")
        assert len(r_xlsx.content) > 500

        r_pdf = client.get(
            f"/api/almacen/requisiciones-compra/{rqc['id']}/exportar?formato=pdf",
            headers=headers,
        )
        assert r_pdf.status_code == 200
        assert "application/pdf" in r_pdf.headers.get("content-type", "")
        assert r_pdf.content.startswith(b"%PDF")

        # 7. Confirmar Balance General cuadrado en $0.00
        _verificar_balance_cuadrado(client, headers)
