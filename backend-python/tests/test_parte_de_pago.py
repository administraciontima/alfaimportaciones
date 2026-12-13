from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import OrigenTasa, Sucursal, TasaDiaria
from app.modelos_contabilidad import AsientoContable, AsientoDetalle, PlanCuenta
from app.modelos_finanzas import InstrumentoFinanciero
from app.modelos_logistica import Equipo, EstadoEquipo
from app.rutas.tasas import obtener_fecha_hoy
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

    hoy = obtener_fecha_hoy()
    bd.add(
        TasaDiaria(
            fecha=hoy,
            fecha_valor_bcv=hoy,
            tasa_bcv=Decimal("60.0000"),
            tasa_usdt=Decimal("60.0000"),
            recargo_porcentaje=Decimal("0.00"),
            recargo_confirmado=True,
            origen=OrigenTasa.MANUAL.value,
            fuente_tasa="MANUAL",
        )
    )

    suc = bd.query(Sucursal).filter(Sucursal.nombre == "Local T38").first()
    inst_efe = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.nombre == "CASH USD VALENCIA").first()
    inst_pp = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.nombre.ilike("%parte de pago%")).first()
    inst_cashea = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.nombre.ilike("%cashea%")).first()
    assert suc and inst_efe and inst_pp and inst_cashea

    eq_v1 = Equipo(
        serial="VTA-PP-001",
        marca="Lenovo",
        modelo="ThinkPad T14",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.LISTO.value,
        costo_compra_usd=Decimal("200.00"),
        primer_costo_usd=Decimal("200.00"),
        costo_final_usd=Decimal("200.00"),
        precio_promo_usd=Decimal("350.00"),
    )
    eq_v2 = Equipo(
        serial="VTA-PP-002",
        marca="Dell",
        modelo="Latitude 5420",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.LISTO.value,
        costo_compra_usd=Decimal("200.00"),
        primer_costo_usd=Decimal("200.00"),
        costo_final_usd=Decimal("200.00"),
        precio_promo_usd=Decimal("350.00"),
    )
    bd.add_all([eq_v1, eq_v2])
    bd.commit()

    ids = {
        "suc_id": suc.id,
        "efe_id": inst_efe.id,
        "pp_id": inst_pp.id,
        "cashea_id": inst_cashea.id,
        "eq1_id": eq_v1.id,
        "eq2_id": eq_v2.id,
    }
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


def _login(client: TestClient) -> dict[str, str]:
    r = client.post(
        "/api/auth/login",
        json={"usuario": "direccion@alfaimportaciones.com", "clave": "Alfa2026!"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _lineas_por_cuenta(bd, venta_num: str) -> dict[str, tuple[Decimal, Decimal]]:
    asiento = (
        bd.query(AsientoContable)
        .filter(AsientoContable.origen_tipo == "VENTA", AsientoContable.descripcion.ilike(f"%{venta_num}%"))
        .first()
    )
    assert asiento is not None
    dets = bd.query(AsientoDetalle).filter(AsientoDetalle.asiento_id == asiento.id).all()
    mapa: dict[str, tuple[Decimal, Decimal]] = {}
    for d in dets:
        cta = bd.get(PlanCuenta, d.cuenta_contable_id)
        assert cta is not None
        prev_d, prev_h = mapa.get(cta.codigo, (Decimal("0"), Decimal("0")))
        mapa[cta.codigo] = (prev_d + Decimal(d.debe_usd), prev_h + Decimal(d.haber_usd))
    tot_d = sum(v[0] for v in mapa.values())
    tot_h = sum(v[1] for v in mapa.values())
    assert tot_d == tot_h, f"Asiento descuadrado: debe={tot_d}, haber={tot_h}"
    return mapa


def test_parte_de_pago_partida_doble_sin_y_con_cashea_costos_y_cierre_comercial(entorno) -> None:
    client, Sesion, ids = entorno
    h = _login(client)
    hoy = obtener_fecha_hoy()

    # 1. Venta SIN Cashea ($350): $250 efectivo + $100 PARTE_DE_PAGO
    r1 = client.post(
        "/api/ventas",
        headers=h,
        json={
            "sucursal_id": ids["suc_id"],
            "fecha": hoy.isoformat(),
            "origen_venta": "PASILLO",
            "sin_cargador": True,
            "items": [{"equipo_id": ids["eq1_id"], "cantidad": 1}],
            "pagos": [
                {"instrumento_id": ids["efe_id"], "monto_moneda_origen": 250.0},
                {
                    "instrumento_id": ids["pp_id"],
                    "monto_moneda_origen": 100.0,
                    "parte_pago_marca": "HP",
                    "parte_pago_modelo": "EliteBook 840 G6",
                    "parte_pago_serial": "PP-HP-001",
                    "parte_pago_trae_cargador": False,
                    "parte_pago_observaciones": "Rayón leve en tapa",
                },
            ],
        },
    )
    assert r1.status_code == 201, r1.text
    v1_num = r1.json()["numero_venta"]

    # 2. Venta CON Cashea ($350): $150 Cashea + $100 efectivo + $100 PARTE_DE_PAGO
    r2 = client.post(
        "/api/ventas",
        headers=h,
        json={
            "sucursal_id": ids["suc_id"],
            "fecha": hoy.isoformat(),
            "origen_venta": "LEAD",
            "sin_cargador": True,
            "numero_orden_cashea": "CSH-PP-2026",
            "items": [{"equipo_id": ids["eq2_id"], "cantidad": 1}],
            "pagos": [
                {"instrumento_id": ids["cashea_id"], "monto_moneda_origen": 150.0},
                {"instrumento_id": ids["efe_id"], "monto_moneda_origen": 100.0},
                {
                    "instrumento_id": ids["pp_id"],
                    "monto_moneda_origen": 100.0,
                    "parte_pago_marca": "Dell",
                    "parte_pago_modelo": "Latitude 5400",
                    "parte_pago_serial": "PP-DELL-002",
                    "parte_pago_trae_cargador": True,
                    "parte_pago_observaciones": "Batería al 85%",
                },
            ],
        },
    )
    assert r2.status_code == 201, r2.text
    v2_num = r2.json()["numero_venta"]

    bd = Sesion()
    try:
        # Verificar asiento Venta SIN Cashea: 1.1.01=$250, 1.1.04=$100, 4.1.01=$350
        m1 = _lineas_por_cuenta(bd, v1_num)
        assert m1["1.1.01"][0] == Decimal("250.00")
        assert m1["1.1.04"][0] == Decimal("100.00")
        assert m1["4.1.01"][1] == Decimal("350.00")

        # Verificar asiento Venta CON Cashea: 1.1.07 (CxC Cashea)=$150, 1.1.01=$100, 1.1.04=$100, 4.1.01=$350
        m2 = _lineas_por_cuenta(bd, v2_num)
        assert m2["1.1.07"][0] == Decimal("150.00")
        assert m2["1.1.01"][0] == Decimal("100.00")
        assert m2["1.1.04"][0] == Decimal("100.00")
        assert m2["4.1.01"][1] == Decimal("350.00")

        # Verificar equipo creado en POR_PREPARAR con marca, cargador y los 3 costos inicializados
        eq_pp1 = bd.query(Equipo).filter(Equipo.serial == "PP-HP-001").first()
        assert eq_pp1 is not None
        assert eq_pp1.estado == EstadoEquipo.POR_PREPARAR.value
        assert eq_pp1.marca == "HP"
        assert eq_pp1.modelo == "EliteBook 840 G6"
        assert eq_pp1.incluye_cargador is False
        assert eq_pp1.costo_compra_usd == Decimal("100.00")
        assert eq_pp1.primer_costo_usd == Decimal("100.00")
        assert eq_pp1.costo_final_usd == Decimal("100.00")
        assert "Rayón leve" in eq_pp1.observaciones_tecnico
    finally:
        bd.close()

    # Verificar Balance General cuadrado en $0.00
    r_bal = client.get("/api/contabilidad/balance-general", headers=h)
    assert r_bal.status_code == 200
    assert r_bal.json()["ecuacion_cuadrada"] is True
    assert r_bal.json()["diferencia_cuadre_usd"] == 0.0

    # Verificar Cierre Diario Comercial separa PARTE_DE_PAGO de cobros líquidos
    r_cd = client.get(f"/api/ventas/lider/cierre-diario?fecha={hoy.isoformat()}", headers=h)
    assert r_cd.status_code == 200, r_cd.text
    cd = r_cd.json()
    metodos_liq = [m["metodo"].lower() for m in cd["totales"]["desglose_metodo_pago"]]
    assert not any("parte de pago" in m for m in metodos_liq)
    assert cd["totales"]["total_canjes_no_liquidos_usd"] == 200.0
    assert len(cd["totales"]["canjes_no_liquidos"]) == 1
    assert "Canjes / No Líquidos" in cd["texto_whatsapp"]
