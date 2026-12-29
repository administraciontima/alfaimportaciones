from __future__ import annotations

from decimal import Decimal
import uuid

from fastapi.testclient import TestClient

from app.base_datos import SesionLocal
from app.main import app
from app.modelos_finanzas import InstrumentoFinanciero
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    HistorialCostoEquipo,
    StockComponentePonderado,
    SubAlmacenGuaparo,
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


def test_compra_mixta_3_secciones_bloqueo_pos_provisional_y_regularizacion() -> None:
    suf = uuid.uuid4().hex[:6].upper()
    sku_ram = f"RAM-DDR4-8G-{suf}"

    with TestClient(app) as client:
        hdr = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")

        # 1. Compra mixta: 2 equipos con serial + 3 equipos sin serial + 10 RAM DDR4 8GB + $100 flete
        # Mercancía = 2*200 (400) + 3*150 (450) + 10*15 (150) = $1,000.00
        # Flete $100.00 POR_VALOR_COSTO -> 10% exacto sobre cada línea!
        r_cmp = client.post(
            "/api/compras",
            json={
                "origen": "COMPRA_NACIONAL",
                "proveedor_nombre": f"Proveedor Mixto {suf}",
                "factura_orden": f"FAC-MIX-{suf}",
                "forma_pago": "CREDITO",
                "costo_flete_usd": 100.0,
                "costo_aduana_otros_usd": 0.0,
                "metodo_prorrateo": "POR_VALOR_COSTO",
                "equipos_con_serial": [
                    {
                        "marca": "Dell",
                        "modelo": "Latitude 5420",
                        "cpu": "Intel i5 11va",
                        "ram": "8GB",
                        "disco": "256GB SSD",
                        "costo_unitario_usd": 200.0,
                        "destino_sub_almacen": "PREPARACION",
                        "seriales": [f"MIX-SER-1-{suf}", f"MIX-SER-2-{suf}"],
                    }
                ],
                "equipos_sin_serial": [
                    {
                        "marca": "Lenovo",
                        "modelo": "ThinkPad Yoga 370",
                        "cpu": "Intel i5 7ma",
                        "ram": "8GB",
                        "disco": "128GB SSD",
                        "cantidad": 3,
                        "costo_unitario_usd": 150.0,
                        "observaciones": "Lote cerrado sin destapar",
                    }
                ],
                "componentes": [
                    {
                        "sku_componente": sku_ram,
                        "descripcion": "Memoria RAM DDR4 8GB",
                        "cantidad": 10,
                        "costo_unitario_usd": 15.0,
                    }
                ],
            },
            headers=hdr,
        )
        assert r_cmp.status_code == 201, r_cmp.text
        data = r_cmp.json()
        assert data["tipo_compra_detectado"] == "COMPRA_MIXTA"
        assert len(data["seriales_creados"]) == 2
        assert len(data["seriales_provisionales"]) == 3
        for sp in data["seriales_provisionales"]:
            assert sp.startswith(f"PROV-CMP-{data['compra_id']}-")
        assert abs(float(data["total_general_usd"]) - 1100.0) <= 0.01

        # Verificar en BD: 3 provisionales con costo final $165.00 ($150 + $15 flete)
        # y stock ponderado de RAM en ALM-01 con 10 unidades y costo promedio $16.50 ($15 + $1.50 flete)
        bd = SesionLocal()
        try:
            alm = obtener_almacen_guaparo(bd)
            assert alm is not None

            prov_eq = (
                bd.query(Equipo)
                .filter(Equipo.serial == data["seriales_provisionales"][0])
                .first()
            )
            assert prov_eq is not None
            assert prov_eq.serial_provisional is True
            assert prov_eq.sub_almacen == SubAlmacenGuaparo.PREPARACION.value
            assert Decimal(str(prov_eq.costo_final_usd)) == Decimal("165.00")

            stock_ram = (
                bd.query(StockComponentePonderado)
                .filter(
                    StockComponentePonderado.sucursal_id == alm.id,
                    StockComponentePonderado.sub_almacen == SubAlmacenGuaparo.COMPONENTES.value,
                    StockComponentePonderado.sku == sku_ram,
                )
                .first()
            )
            assert stock_ram is not None
            assert stock_ram.cantidad == 10
            assert abs(Decimal(str(stock_ram.costo_promedio_usd)) - Decimal("16.50")) <= Decimal("0.01")

            inst_usd = (
                bd.query(InstrumentoFinanciero)
                .filter(InstrumentoFinanciero.moneda == "USD", InstrumentoFinanciero.activo.is_(True))
                .order_by(InstrumentoFinanciero.id.asc())
                .first()
            )
            assert inst_usd is not None

            # Poner provisional temporalmente en LISTO para confirmar que el POS igual lo bloquea con 422
            prov_eq.estado = EstadoEquipo.LISTO.value
            prov_eq.precio_promo_usd = Decimal("250.00")
            bd.commit()

            prov_eq_id = prov_eq.id
            prov_serial = prov_eq.serial
            alm_id = alm.id
            inst_usd_id = inst_usd.id
        finally:
            bd.close()

        # Verificar Balance General $0.00 tras compra mixta
        _verificar_balance_cuadrado(client, hdr)

        # 2. Bloqueo 422 si se intenta vender en POS un equipo con serial_provisional = True
        r_vta_blk = client.post(
            "/api/ventas",
            json={
                "sucursal_id": alm_id,
                "sin_cargador": True,
                "motivo_sin_cargador": "Test bloqueo provisional",
                "items": [
                    {
                        "equipo_id": prov_eq_id,
                        "cantidad": 1,
                        "precio_pactado_usd": 250.0,
                    }
                ],
                "pagos": [
                    {
                        "instrumento_id": inst_usd_id,
                        "monto_moneda_origen": 250.0,
                        "referencia": f"BLK-{suf}",
                    }
                ],
            },
            headers=hdr,
        )
        assert r_vta_blk.status_code == 422, r_vta_blk.text

        # 3. Regularización exitosa de PROV-CMP-... a serial real manteniendo historial y Balance $0.00
        serial_real = f"REAL-Y370-{suf}"
        r_reg = client.patch(
            f"/api/equipos/{prov_eq_id}/asignar-serial-real",
            json={"serial_real": serial_real, "motivo": "Escaneado al abrir caja"},
            headers=hdr,
        )
        assert r_reg.status_code == 200, r_reg.text
        reg = r_reg.json()
        assert reg["serial_anterior"] == prov_serial
        assert reg["serial_real"] == serial_real

        bd = SesionLocal()
        try:
            eq_upd = bd.query(Equipo).filter(Equipo.id == prov_eq_id).first()
            assert eq_upd is not None
            assert eq_upd.serial == serial_real
            assert eq_upd.serial_provisional is False
            hv = (
                bd.query(HistorialCostoEquipo)
                .filter(HistorialCostoEquipo.equipo_id == prov_eq_id)
                .all()
            )
            assert len(hv) >= 2
        finally:
            bd.close()

        _verificar_balance_cuadrado(client, hdr)
