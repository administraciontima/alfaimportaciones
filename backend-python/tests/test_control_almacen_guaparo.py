from __future__ import annotations

from datetime import date
from decimal import Decimal
import uuid

from fastapi.testclient import TestClient

from app.base_datos import SesionLocal
from app.main import app
from app.modelos import ModalidadPersonal, RolUsuario, Usuario
from app.modelos_logistica import Equipo, EstadoEquipo, SubAlmacenGuaparo
from app.seguridad import generar_hash_clave
from app.servicios.subalmacenes_servicio import (
    ingresar_componente_ponderado,
    obtener_almacen_guaparo,
)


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
    assert abs(act - (pas + pat)) <= Decimal("0.01"), f"Balance descuadrado: Act={act}, Pas+Pat={pas + pat}"


def test_control_interno_almacen_guaparo_requisiciones_danados_reporte_y_consolidado() -> None:
    suf = uuid.uuid4().hex[:6].upper()
    hoy = date.today()

    with TestClient(app) as client:
        hdr_dir = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")

        bd = SesionLocal()
        try:
            alm = obtener_almacen_guaparo(bd)

            u_tec = Usuario(
                nombre=f"Tecnico ALM {suf}",
                usuario=f"tec_alm_{suf.lower()}",
                correo=f"tec_alm_{suf.lower()}@alfa.test",
                clave_hash=generar_hash_clave("Clave123!"),
                rol=RolUsuario.TECNICO.value,
                modalidad=ModalidadPersonal.PRESENCIAL.value,
                sucursal_id=alm.id,
                tiene_acceso=True,
                activo=True,
                debe_cambiar_clave=False,
            )
            u_enc = Usuario(
                nombre=f"Encargado ALM {suf}",
                usuario=f"enc_alm_{suf.lower()}",
                correo=f"enc_alm_{suf.lower()}@alfa.test",
                clave_hash=generar_hash_clave("Clave123!"),
                rol=RolUsuario.ENCARGADO_ALMACEN.value,
                modalidad=ModalidadPersonal.PRESENCIAL.value,
                sucursal_id=alm.id,
                tiene_acceso=True,
                activo=True,
                debe_cambiar_clave=False,
            )
            bd.add_all([u_tec, u_enc])
            bd.flush()

            # Equipo en PREPARACION dentro de ALM-01
            eq = Equipo(
                serial=f"SN-ALM-{suf}",
                marca="LENOVO",
                modelo="THINKPAD T495",
                categoria="Laptop",
                ubicacion_id=alm.id,
                sub_almacen=SubAlmacenGuaparo.PREPARACION.value,
                estado=EstadoEquipo.POR_PREPARAR.value,
                costo_compra_usd=Decimal("100.00"),
                costo_base_usd=Decimal("100.00"),
                primer_costo_usd=Decimal("100.00"),
                costo_final_usd=Decimal("100.00"),
                valor_remanente_usd=Decimal("100.00"),
                fecha_recepcion=hoy,
                recibido_por_id=u_tec.id,
            )
            bd.add(eq)
            bd.flush()

            # Stock sano en COMPONENTES (1.1.05.01): 5x RAM-DDR4-8G @ $24.00 = $120.00 + 3x SSD-256-ALL @ $27.00 = $81.00
            ingresar_componente_ponderado(
                bd,
                sku=f"RAM-ALM-{suf}",
                nombre="RAM 8GB DDR4 Test",
                categoria="RAM",
                cantidad=5,
                costo_total_entrada_usd=Decimal("120.00"),
                sucursal_id=alm.id,
                referencia=f"SEED-{suf}",
                motivo="Seed test control interno",
                usuario_id=u_enc.id,
            )
            ingresar_componente_ponderado(
                bd,
                sku=f"SSD-ALM-{suf}",
                nombre="SSD 256GB Test",
                categoria="DISCO",
                cantidad=3,
                costo_total_entrada_usd=Decimal("81.00"),
                sucursal_id=alm.id,
                referencia=f"SEED-{suf}",
                motivo="Seed test control interno",
                usuario_id=u_enc.id,
            )
            bd.commit()

            usr_tec = u_tec.usuario
            usr_enc = u_enc.usuario
            serial_eq = eq.serial
            sku_ram = f"RAM-ALM-{suf}"
            sku_ssd = f"SSD-ALM-{suf}"
        finally:
            bd.close()

        hdr_tec = _login(client, usr_tec, "Clave123!")
        hdr_enc = _login(client, usr_enc, "Clave123!")

        # 0. Verificar 6to sub-almacén COMPONENTES_DANADOS en /api/subalmacenes/resumen
        r_sub = client.get("/api/subalmacenes/resumen", headers=hdr_dir)
        assert r_sub.status_code == 200, r_sub.text
        claves_sub = [t["clave"] for t in r_sub.json()["tarjetas"]]
        assert "COMPONENTES_DANADOS" in claves_sub

        # 1. Técnico crea requisición casada al serial (1 RAM + 1 SSD)
        r_req = client.post(
            "/api/almacen/requisiciones",
            headers=hdr_tec,
            json={
                "observaciones": "Preparación estándar T495",
                "items": [
                    {"serial": serial_eq, "sku_componente": sku_ram, "cantidad": 1},
                    {"serial": serial_eq, "sku_componente": sku_ssd, "cantidad": 1},
                ],
            },
        )
        assert r_req.status_code == 201, r_req.text
        req_data = r_req.json()
        assert req_data["estado"] == "PENDIENTE_APROBACION"
        req_id = req_data["id"]
        item_ram_id = req_data["items"][0]["id"]
        item_ssd_id = req_data["items"][1]["id"]

        # 2. Doble control: el técnico NO puede aprobar su propia solicitud -> 403 Forbidden
        r_auto = client.post(f"/api/almacen/requisiciones/{req_id}/aprobar", headers=hdr_tec)
        assert r_auto.status_code == 403, r_auto.text

        # 3. ENCARGADO_ALMACEN aprueba y despacha -> 1.1.05.01 -> 1.1.04, Balance $0.00
        r_apr = client.post(f"/api/almacen/requisiciones/{req_id}/aprobar", headers=hdr_enc)
        assert r_apr.status_code == 200, r_apr.text
        apr_data = r_apr.json()
        assert apr_data["estado"] == "APROBADA_DESPACHADA"
        assert apr_data["total_costo_usd"] == 51.0  # $24 + $27
        _verificar_balance_cuadrado(client, hdr_dir)

        # 4. Devolución de componente sano (RAM): Técnico solicita -> Encargado confirma recepción física
        r_dev_sol = client.post(
            f"/api/almacen/requisiciones/{req_id}/devolver-items",
            headers=hdr_tec,
            json={"item_ids": [item_ram_id], "motivo": "Serial pasó a incidencias"},
        )
        assert r_dev_sol.status_code == 200, r_dev_sol.text
        assert r_dev_sol.json()["modo"] == "SOLICITUD_PENDIENTE_CONFIRMACION"

        r_dev_ok = client.post(
            f"/api/almacen/requisiciones/{req_id}/devolver-items",
            headers=hdr_enc,
            json={"item_ids": [item_ram_id], "motivo": "Recibida RAM sana", "confirmar_recepcion": True},
        )
        assert r_dev_ok.status_code == 200, r_dev_ok.text
        assert r_dev_ok.json()["modo"] == "DEVOLUCION_CONFIRMADA"
        assert r_dev_ok.json()["monto_revertido_usd"] == 24.0
        _verificar_balance_cuadrado(client, hdr_dir)

        # 5. Reportar componente dañado en MESA (el SSD del serial) -> 1.1.04 -> 1.1.05.02
        r_dan_mesa = client.post(
            "/api/almacen/componentes-danados/reportar",
            headers=hdr_tec,
            json={
                "origen": "MESA",
                "serial": serial_eq,
                "sku_componente": sku_ssd,
                "requisicion_item_id": item_ssd_id,
                "cantidad": 1,
                "motivo": "SSD no detectado en BIOS",
            },
        )
        assert r_dan_mesa.status_code == 201, r_dan_mesa.text
        dan_mesa_id = r_dan_mesa.json()["id"]
        assert r_dan_mesa.json()["costo_total_usd"] == 27.0
        _verificar_balance_cuadrado(client, hdr_dir)

        # 6. Reportar componente dañado en ESTANTE (1 RAM sana) -> 1.1.05.01 -> 1.1.05.02
        r_dan_est = client.post(
            "/api/almacen/componentes-danados/reportar",
            headers=hdr_enc,
            json={
                "origen": "ESTANTE",
                "sku_componente": sku_ram,
                "cantidad": 1,
                "motivo": "Pines quemados detectados en inventario",
            },
        )
        assert r_dan_est.status_code == 201, r_dan_est.text
        assert r_dan_est.json()["costo_total_usd"] == 24.0
        _verificar_balance_cuadrado(client, hdr_dir)

        # 7. Baja definitiva a Merma (7.3.02): ENCARGADO_ALMACEN -> 403; DIRECCION -> 200 OK
        r_baja_forb = client.post(
            f"/api/almacen/componentes-danados/{dan_mesa_id}/dar-de-baja",
            headers=hdr_enc,
            json={"motivo": "Desecho"},
        )
        assert r_baja_forb.status_code == 403, r_baja_forb.text

        r_baja_ok = client.post(
            f"/api/almacen/componentes-danados/{dan_mesa_id}/dar-de-baja",
            headers=hdr_dir,
            json={"motivo": "SSD irreparable — baja a merma"},
        )
        assert r_baja_ok.status_code == 200, r_baja_ok.text
        assert r_baja_ok.json()["monto_merma_usd"] == 27.0
        _verificar_balance_cuadrado(client, hdr_dir)

        # 8. Reporte Diario Automático (JSON, Excel, PDF)
        r_rep = client.get(f"/api/almacen/reporte-diario?fecha={hoy.isoformat()}", headers=hdr_tec)
        assert r_rep.status_code == 200, r_rep.text
        rep = r_rep.json()
        assert rep["recepciones_compras"]["total_laptops"] >= 1
        assert len(rep["movimientos_componentes"]["despachados"]) >= 2
        assert len(rep["movimientos_componentes"]["devueltos_sanos"]) >= 1
        assert len(rep["componentes_danados"]) >= 1
        assert "REPORTE DIARIO" in rep["texto_whatsapp"]

        r_xls = client.get(f"/api/almacen/reporte-diario/excel?fecha={hoy.isoformat()}", headers=hdr_enc)
        assert r_xls.status_code == 200 and r_xls.content[:2] == b"PK"
        r_pdf = client.get(f"/api/almacen/reporte-diario/pdf?fecha={hoy.isoformat()}", headers=hdr_enc)
        assert r_pdf.status_code == 200 and r_pdf.content[:4] == b"%PDF"

        # 9. Tablero Consolidado de Inventarios para Administración
        r_cons = client.get("/api/contabilidad/inventario-consolidado", headers=hdr_dir)
        assert r_cons.status_code == 200, r_cons.text
        cons = r_cons.json()
        assert cons["resumen_global"]["balance_cuadrado"] is True
        assert cons["resumen_global"]["diferencia_cuadre_usd"] == 0.0
        assert any(it["clave"] == "ALM_COMPONENTES_DANADOS" for it in cons["bloque_cuarentena"]["items"])
