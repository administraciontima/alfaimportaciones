from __future__ import annotations

from datetime import date
from decimal import Decimal
import uuid

from fastapi.testclient import TestClient

from app.base_datos import SesionLocal
from app.main import app
from app.modelos import Sucursal
from app.modelos_taller import OrdenRecepcionTecnica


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


def test_flujo_completo_5_subalmacenes_tabulador_desarme_y_cementerio() -> None:
    suf = uuid.uuid4().hex[:6].upper()
    with TestClient(app) as client:
        headers = _login_admin(client)

        # 1. Seed de los 27 SKUs exactos y tope 70%
        rt = client.get("/api/subalmacenes/tabulador-componentes", headers=headers)
        assert rt.status_code == 200, rt.text
        data_tab = rt.json()
        assert data_tab["total"] >= 27
        assert abs(data_tab["tope_max_despiece_pct"] - 0.70) < 0.001
        skus_map = {x["sku"]: x["costo_usd"] for x in data_tab["items"]}
        assert skus_map["RAM-DDR4-8G"] == 24.30
        assert skus_map["SSD-256-ALL"] == 27.00
        assert skus_map["PANT-FHD"] == 58.50
        assert skus_map["TEC-USADO"] == 22.50

        # 2. Recepción de laptop $100.00 extrayendo RAM-DDR4-8G ($24.30) + SSD-256-ALL ($27.00)
        #    -> $51.30 en COMPONENTES (1.1.05) y $48.70 equipo base en PREPARACION (1.1.04)
        sn1 = f"SUB-100-{suf}"
        r1 = client.post(
            "/api/recepcion/desarmar",
            headers=headers,
            json={
                "serial": sn1,
                "marca": "Dell",
                "modelo": "Latitude 5400",
                "costo_inicial_usd": 100.00,
                "skus_extraidos": [
                    {"sku": "RAM-DDR4-8G", "cantidad": 1},
                    {"sku": "SSD-256-ALL", "cantidad": 1},
                ],
                "cuenta_origen_codigo": "3.1.01",
                "origen_referencia": f"LOTE-{suf}",
            },
        )
        assert r1.status_code == 201, r1.text
        d1 = r1.json()
        assert d1["sub_almacen"] == "PREPARACION"
        assert d1["total_extraido_usd"] == 51.30
        assert d1["costo_base_usd"] == 48.70
        assert d1["prorrateado_por_tope"] is False
        eq1_id = d1["equipo_id"]
        _verificar_balance_cuadrado(client, headers)

        # 3. Prueba de tope 70%: laptop de $40.00 con piezas de $51.30 -> prorratea a $28.00 y base $12.00
        sn2 = f"SUB-40-{suf}"
        r2 = client.post(
            "/api/recepcion/desarmar",
            headers=headers,
            json={
                "serial": sn2,
                "marca": "Lenovo",
                "modelo": "ThinkPad 11e",
                "costo_inicial_usd": 40.00,
                "skus_extraidos": [
                    {"sku": "RAM-DDR4-8G", "cantidad": 1},
                    {"sku": "SSD-256-ALL", "cantidad": 1},
                ],
                "cuenta_origen_codigo": "3.1.01",
                "origen_referencia": f"LOTE-TOPE-{suf}",
            },
        )
        assert r2.status_code == 201, r2.text
        d2 = r2.json()
        assert d2["prorrateado_por_tope"] is True
        assert d2["total_extraido_usd"] == 28.00
        assert d2["costo_base_usd"] == 12.00
        eq2_id = d2["equipo_id"]
        _verificar_balance_cuadrado(client, headers)

        # 4. Bloqueo 422 al intentar despachar a tienda un equipo en PREPARACION
        with SesionLocal() as bd:
            sucs = bd.query(Sucursal).order_by(Sucursal.id.asc()).all()
            almacen = next(s for s in sucs if "guaparo" in s.nombre.lower() or "almac" in s.nombre.lower())
            tienda = next(s for s in sucs if s.id != almacen.id)
            almacen_id, tienda_id = almacen.id, tienda.id

        r_bloq = client.post(
            "/api/logistica/traslados",
            headers=headers,
            json={
                "origen_id": almacen_id,
                "destino_id": tienda_id,
                "equipos_ids": [eq1_id],
                "componentes": [],
                "nota": "Intento de despacho desde PREPARACION",
            },
        )
        assert r_bloq.status_code == 422, r_bloq.text

        # Finalizar preparación de eq1 instalando RAM-DDR4-8G desde COMPONENTES -> PRODUCTO_TERMINADO (1.1.03)
        r_fin = client.post(
            f"/api/preparacion/{eq1_id}/finalizar",
            headers=headers,
            json={
                "skus_instalados": [{"sku": "RAM-DDR4-8G", "cantidad": 1}],
                "nota": "Probada OK 100%",
            },
        )
        assert r_fin.status_code == 200, r_fin.text
        dfin = r_fin.json()
        assert dfin["sub_almacen"] == "PRODUCTO_TERMINADO"
        assert dfin["estado"] == "LISTO"
        assert dfin["costo_final_usd"] > 48.70
        _verificar_balance_cuadrado(client, headers)

        # Ahora el traslado hacia tienda SÍ debe pasar (201)
        r_trs = client.post(
            "/api/logistica/traslados",
            headers=headers,
            json={
                "origen_id": almacen_id,
                "destino_id": tienda_id,
                "equipos_ids": [eq1_id],
                "componentes": [],
                "nota": "Despacho desde PRODUCTO_TERMINADO",
            },
        )
        assert r_trs.status_code in (200, 201), r_trs.text

        # 5. Incidencias -> Cementerio -> Extracción a PREPARACION y a SERVICIO_TECNICO + Baja Chatarra
        # Creamos un donante de $100 sin despiece para tener $100.00 de valor remanente en Cementerio
        sn_don = f"DON-{suf}"
        rdon = client.post(
            "/api/recepcion/desarmar",
            headers=headers,
            json={
                "serial": sn_don,
                "marca": "HP",
                "modelo": "ProBook 640",
                "costo_inicial_usd": 100.00,
                "skus_extraidos": [],
                "cuenta_origen_codigo": "3.1.01",
            },
        )
        assert rdon.status_code == 201, rdon.text
        don_id = rdon.json()["equipo_id"]

        # Mover donante a INCIDENCIAS y luego a CEMENTERIO
        assert client.post(
            f"/api/subalmacenes/equipos/{don_id}/mover",
            headers=headers,
            json={"destino_sub_almacen": "INCIDENCIAS", "motivo": "Tarjeta madre dañada"},
        ).status_code == 200
        assert client.post(
            f"/api/subalmacenes/equipos/{don_id}/mover",
            headers=headers,
            json={"destino_sub_almacen": "CEMENTERIO", "motivo": "Inviable reparar, usar como donante"},
        ).status_code == 200

        # Extraer TEC-USADO ($22.50) del donante hacia eq2 en PREPARACION
        rex_prep = client.post(
            f"/api/cementerio/{don_id}/extraer-componente",
            headers=headers,
            json={
                "sku": "TEC-USADO",
                "cantidad": 1,
                "destino_tipo": "PREPARACION",
                "equipo_destino_id": eq2_id,
                "nota": "Teclado donado a ThinkPad 11e",
            },
        )
        assert rex_prep.status_code == 200, rex_prep.text
        assert rex_prep.json()["costo_extraido_usd"] == 22.50
        assert rex_prep.json()["valor_remanente_nuevo_usd"] == 77.50
        _verificar_balance_cuadrado(client, headers)

        # Crear una orden ST rápida y extraer PANT-HD ($40.50) hacia SERVICIO_TECNICO
        with SesionLocal() as bd:
            from app.modelos import Usuario
            u_adm = bd.query(Usuario).first()
            orden_st = OrdenRecepcionTecnica(
                codigo=f"ST-CEM-{suf}",
                tipo_orden="SERVICIO_TECNICO",
                estado="RECIBIDO_EN_TIENDA",
                sucursal_id=almacen_id,
                recibido_por_id=u_adm.id,
                cliente_nombre="Cliente Prueba ST",
                cliente_telefono="04140000000",
                modelo="Dell Latitude 5400",
                falla_declarada_cliente="Pantalla rota",
            )
            bd.add(orden_st)
            bd.commit()
            bd.refresh(orden_st)
            orden_st_id = orden_st.id

        rex_st = client.post(
            f"/api/cementerio/{don_id}/extraer-componente",
            headers=headers,
            json={
                "sku": "PANT-HD",
                "cantidad": 1,
                "destino_tipo": "SERVICIO_TECNICO",
                "orden_st_id": orden_st_id,
                "nota": "Pantalla donada para ST",
            },
        )
        assert rex_st.status_code == 200, rex_st.text
        assert rex_st.json()["costo_extraido_usd"] == 40.50
        assert rex_st.json()["valor_remanente_nuevo_usd"] == 37.00
        _verificar_balance_cuadrado(client, headers)

        # Dar de baja el remanente ($37.00) por chatarra -> merma en 7.3.02 y Balance cuadrado $0.00
        rbaja = client.post(
            f"/api/cementerio/{don_id}/baja",
            headers=headers,
            json={"motivo": "Chasis roto sin más piezas aprovechables"},
        )
        assert rbaja.status_code == 200, rbaja.text
        assert rbaja.json()["merma_contabilizada_usd"] == 37.00
        _verificar_balance_cuadrado(client, headers)

        # Verificar Hoja de Vida Financiera
        rhv = client.get(f"/api/subalmacenes/equipos/{don_id}/hoja-vida", headers=headers)
        assert rhv.status_code == 200, rhv.text
        eventos_tipos = [e["evento"] for e in rhv.json()["eventos"]]
        assert "RECEPCION_INICIAL" in eventos_tipos
        assert "PASO_CEMENTERIO" in eventos_tipos
        assert "EXTRACCION_CEMENTERIO" in eventos_tipos
        assert "BAJA_CHATARRA" in eventos_tipos
