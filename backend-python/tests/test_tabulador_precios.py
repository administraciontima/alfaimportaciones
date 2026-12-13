from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_admin import AuditLog
from app.modelos_logistica import Compra, Equipo, EstadoEquipo, OrigenCompra
from app.seguridad import generar_hash_clave
from app.semilla import ejecutar_semilla
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.semilla_finanzas import ejecutar_semilla_finanzas


@pytest.fixture()
def entorno():
    motor = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=motor)
    Sesion = sessionmaker(autocommit=False, autoflush=False, bind=motor)

    bd = Sesion()
    ejecutar_semilla(bd)
    ejecutar_semilla_finanzas(bd)
    ejecutar_semilla_contabilidad(bd)

    suc = bd.query(Sucursal).filter(Sucursal.nombre == "Local T38").first()
    assert suc is not None

    asesora = Usuario(
        nombre="Asesora Tabulador",
        usuario="asesora_tab",
        correo="asesora.tab@alfaimportaciones.com",
        clave_hash=generar_hash_clave("Asesora2026!"),
        rol=RolUsuario.ASESORA.value,
        sucursal_id=suc.id,
        activo=True,
        tiene_acceso=True,
        debe_cambiar_clave=False,
    )
    bd.add(asesora)

    compra = Compra(
        numero_compra="CMP-TAB-001",
        origen=OrigenCompra.NACIONAL.value,
        fecha=date(2026, 12, 10),
        proveedor_nombre="eBay Lote Test",
    )
    bd.add(compra)
    bd.flush()

    eq1 = Equipo(
        serial="T495-SN-001",
        compra_id=compra.id,
        marca="Lenovo",
        modelo="Lenovo ThinkPad T495",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.LISTO.value,
        costo_compra_usd=Decimal("220.00"),
        costo_flete_usd=Decimal("20.00"),
        costo_taller_usd=Decimal("10.00"),
        precio_promo_usd=Decimal("0.00"),
    )
    eq2 = Equipo(
        serial="T495-SN-002",
        compra_id=compra.id,
        marca="Lenovo",
        modelo="Lenovo ThinkPad T495",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.LISTO.value,
        costo_compra_usd=Decimal("310.00"),
        costo_flete_usd=Decimal("20.00"),
        costo_taller_usd=Decimal("10.00"),
        precio_promo_usd=Decimal("0.00"),
    )
    eq3_otro = Equipo(
        serial="DELL-SN-003",
        compra_id=compra.id,
        marca="Dell",
        modelo="Dell Latitude 5420",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.LISTO.value,
        costo_compra_usd=Decimal("200.00"),
        precio_promo_usd=Decimal("0.00"),
    )
    bd.add_all([eq1, eq2, eq3_otro])
    bd.commit()
    ids = {"suc_id": suc.id, "eq1_id": eq1.id, "eq2_id": eq2.id, "eq3_id": eq3_otro.id}
    bd.close()

    def _override_bd():
        s = Sesion()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[obtener_bd] = _override_bd
    try:
        with TestClient(app) as client:
            yield client, Sesion, ids
    finally:
        app.dependency_overrides.clear()


def _login(client: TestClient, usuario: str, clave: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"usuario": usuario, "clave": clave})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_semilla_57_filas_y_formulas_exactas_2026(entorno) -> None:
    client, _Sesion, ids = entorno
    h_dir = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")

    r_tab = client.get("/api/tabulador-precios", headers=h_dir)
    assert r_tab.status_code == 200, r_tab.text
    tab = r_tab.json()
    assert len(tab["cpus"]) == 57

    # 1. Lenovo ThinkPad T495 (Ryzen 5 Serie 3000, 16GB DDR4, 256GB SSD, 14") = $325 y conserva modelo intacto
    r_ficha = client.patch(
        f"/api/inventario/equipos/{ids['eq1_id']}/ficha-tecnica",
        headers=h_dir,
        json={
            "modelo": "OTRO MODELO NO AUTORIZADO",
            "procesador": "AMD Ryzen 5 PRO 3500U",
            "almacenamiento": "Samsung PM991a NVMe PCIe Gen3 x4 256GB M.2 2280 Solid State Drive — Largo",
            "marca_cpu": "AMD",
            "familia_cpu": "RYZEN_5",
            "generacion_cpu": "Serie 3000",
            "ram_gb": 16,
            "tipo_ram": "DDR4",
            "ssd_gb": 256,
            "pantalla_pulgadas": '14"',
        },
    )
    assert r_ficha.status_code == 200, r_ficha.text
    d1 = r_ficha.json()
    assert d1["modelo"] == "Lenovo ThinkPad T495"  # Blindaje anti-cambio de modelo intacto
    assert d1["precio_tabulador_usd"] == 325.0
    assert d1["precio_promo_usd"] == 325.0

    # 2. Ryzen 5 5600H (Serie 5000, H autodetectado, 16GB DDR4, 512GB SSD, 15.6", Gráfica Dedicada) = $455
    r2 = client.post(
        "/api/tabulador-precios/calcular",
        headers=h_dir,
        json={
            "marca_cpu": "AMD",
            "familia_cpu": "RYZEN_5",
            "generacion_cpu": "Serie 5000",
            "ram_gb": 16,
            "tipo_ram": "DDR4",
            "ssd_gb": 512,
            "pantalla_pulgadas": '15.6"',
            "es_serie_h": False,
            "texto_procesador": "AMD Ryzen 5 5600H",
            "tiene_grafica_dedicada": True,
        },
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["es_serie_h"] is True
    assert r2.json()["precio_tabulador_usd"] == 455.0

    # 3. Ryzen 7 5700U (Serie 5000, 32GB DDR4, 1TB SSD, 15.6") = $590
    r3 = client.post(
        "/api/tabulador-precios/calcular",
        headers=h_dir,
        json={
            "marca_cpu": "AMD",
            "familia_cpu": "RYZEN_7",
            "generacion_cpu": "Serie 5000",
            "ram_gb": 32,
            "tipo_ram": "DDR4",
            "ssd_gb": 1000,
            "pantalla_pulgadas": '15.6"',
            "texto_procesador": "AMD Ryzen 7 5700U",
        },
    )
    assert r3.status_code == 200
    assert r3.json()["precio_tabulador_usd"] == 590.0

    # 4. Ryzen 7 5800H (Serie 5000, H, 24GB DDR4, 1TB SSD, 15.6", Gráfica Dedicada) = $585
    r4 = client.post(
        "/api/tabulador-precios/calcular",
        headers=h_dir,
        json={
            "marca_cpu": "AMD",
            "familia_cpu": "RYZEN_7",
            "generacion_cpu": "Serie 5000",
            "ram_gb": 24,
            "tipo_ram": "DDR4",
            "ssd_gb": 1000,
            "pantalla_pulgadas": '15.6"',
            "es_serie_h": True,
            "tiene_grafica_dedicada": True,
        },
    )
    assert r4.status_code == 200
    assert r4.json()["precio_tabulador_usd"] == 585.0

    # 5. Pantalla 12.5" = $0 y Celeron 15.6" sin doble cobro (+$15)
    r5 = client.post(
        "/api/tabulador-precios/calcular",
        headers=h_dir,
        json={
            "marca_cpu": "INTEL",
            "familia_cpu": "CORE_I5",
            "generacion_cpu": "8va Gen",
            "ram_gb": 8,
            "ssd_gb": 128,
            "pantalla_pulgadas": '12.5"',
        },
    )
    assert r5.status_code == 200
    assert r5.json()["desglose"]["adicional_pantalla"] == 0.0
    assert r5.json()["precio_tabulador_usd"] == 220.0

    r_cel = client.post(
        "/api/tabulador-precios/calcular",
        headers=h_dir,
        json={
            "marca_cpu": "INTEL",
            "familia_cpu": "CELERON_PENTIUM",
            "generacion_cpu": '15.6"',
            "ram_gb": 8,
            "ssd_gb": 128,
            "pantalla_pulgadas": '15.6"',
        },
    )
    assert r_cel.status_code == 200
    assert r_cel.json()["desglose"]["adicional_pantalla"] == 0.0
    assert r_cel.json()["precio_tabulador_usd"] == 160.0


def test_precio_manual_lote_ajuste_masivo_restauracion_alerta_pasiva_y_rbac(entorno) -> None:
    client, Sesion, ids = entorno
    h_dir = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")
    h_ase = _login(client, "asesora.tab@alfaimportaciones.com", "Asesora2026!")

    # Configurar ficha en eq1, eq2 (T495 -> $325; eq2 tiene costo $340 -> BAJO_COSTO pasivo sin bloquear!) y eq3 (Dell i5 11va -> $320)
    for eid in (ids["eq1_id"], ids["eq2_id"]):
        r = client.patch(
            f"/api/inventario/equipos/{eid}/ficha-tecnica",
            headers=h_dir,
            json={
                "marca_cpu": "AMD",
                "familia_cpu": "RYZEN_5",
                "generacion_cpu": "Serie 3000",
                "ram_gb": 16,
                "tipo_ram": "DDR4",
                "ssd_gb": 256,
                "pantalla_pulgadas": '14"',
            },
        )
        assert r.status_code == 200, r.text
    # Verificar alerta pasiva no bloqueante en eq2 (costo $340 vs precio $325 -> BAJO_COSTO)
    eqs_dir = {e["id"]: e for e in client.get("/api/logistica/inventario/equipos", headers=h_dir).json()}
    assert eqs_dir[ids["eq2_id"]]["alerta_margen_bajo"] is True
    assert eqs_dir[ids["eq2_id"]]["nivel_alerta_costo"] == "BAJO_COSTO"

    # RBAC: ASESORA NO ve costos ni alertas
    eqs_ase = {e["id"]: e for e in client.get("/api/logistica/inventario/equipos", headers=h_ase).json()}
    assert "costo_total_usd" not in eqs_ase[ids["eq2_id"]]
    assert "alerta_margen_bajo" not in eqs_ase[ids["eq2_id"]]
    assert "nivel_alerta_costo" not in eqs_ase[ids["eq2_id"]]
    assert (
        client.patch(
            f"/api/inventario/equipos/{ids['eq1_id']}/precio-manual",
            headers=h_ase,
            json={"precio_venta_usd": 399.0, "motivo": "Intento asesora", "alcance": "SOLO_SERIAL"},
        ).status_code
        == 403
    )

    # Configurar eq3 (Dell i5 11va, 8GB, 128GB, 14" -> $320 sin candado)
    r3 = client.patch(
        f"/api/inventario/equipos/{ids['eq3_id']}/ficha-tecnica",
        headers=h_dir,
        json={
            "marca_cpu": "INTEL",
            "familia_cpu": "CORE_I5",
            "generacion_cpu": "11va Gen",
            "ram_gb": 8,
            "tipo_ram": "DDR4",
            "ssd_gb": 128,
            "pantalla_pulgadas": '14"',
        },
    )
    assert r3.status_code == 200
    assert r3.json()["precio_promo_usd"] == 320.0

    # Fijar precio manual LOTE_MISMO_MODELO en T495 ($390) -> afecta eq1 y eq2, NO eq3
    r_man = client.patch(
        f"/api/inventario/equipos/{ids['eq1_id']}/precio-manual",
        headers=h_dir,
        json={
            "precio_venta_usd": 390.0,
            "motivo": "Precio especial lote T495 grado A+",
            "alcance": "LOTE_MISMO_MODELO",
        },
    )
    assert r_man.status_code == 200, r_man.text
    assert r_man.json()["total_afectados"] == 2

    bd = Sesion()
    try:
        logs = bd.query(AuditLog).filter(AuditLog.accion == "CAMBIO_PRECIO_MANUAL").all()
        assert len(logs) == 2
    finally:
        bd.close()

    # Ajuste masivo fijo +$10 USD en TODAS -> eq3 sube de $320 a $330; eq1 y eq2 conservan $390 (candado)
    r_usd = client.post(
        "/api/tabulador-precios/ajuste-porcentual",
        headers=h_dir,
        json={"tipo_ajuste": "MONTO_USD", "valor": 10, "marca_cpu": "TODAS", "motivo": "Flete +$10"},
    )
    assert r_usd.status_code == 200, r_usd.text
    assert r_usd.json()["equipos_manuales_preservados"] == 2

    eqs_post_usd = {e["id"]: e for e in client.get("/api/logistica/inventario/equipos", headers=h_dir).json()}
    assert eqs_post_usd[ids["eq3_id"]]["precio_promo_usd"] == 330.0
    assert eqs_post_usd[ids["eq1_id"]]["precio_promo_usd"] == 390.0
    assert eqs_post_usd[ids["eq2_id"]]["precio_promo_usd"] == 390.0

    # Ajuste masivo porcentual +10% en INTEL -> eq3 sube de $330 a $363; eq1/eq2 siguen en $390
    r_pct = client.post(
        "/api/tabulador-precios/ajuste-porcentual",
        headers=h_dir,
        json={"tipo_ajuste": "PORCENTAJE", "valor": 10, "marca_cpu": "INTEL", "motivo": "Ajuste +10% Intel"},
    )
    assert r_pct.status_code == 200, r_pct.text
    eqs_post_pct = {e["id"]: e for e in client.get("/api/logistica/inventario/equipos", headers=h_dir).json()}
    assert eqs_post_pct[ids["eq3_id"]]["precio_promo_usd"] == 363.0
    assert eqs_post_pct[ids["eq1_id"]]["precio_promo_usd"] == 390.0

    # Restaurar eq1 al Tabulador -> quita candado y toma $335 ($325 original + $10 del ajuste masivo)
    r_rest = client.post(
        f"/api/inventario/equipos/{ids['eq1_id']}/restaurar-precio-tabulador",
        headers=h_dir,
    )
    assert r_rest.status_code == 200, r_rest.text
    assert r_rest.json()["precio_personalizado"] is False
    assert r_rest.json()["precio_promo_usd"] == 335.0
