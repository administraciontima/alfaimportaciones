from __future__ import annotations

import json
import os
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def entorno(tmp_path: Path):
    db_file = tmp_path / "test_cotizador.db"
    os.environ["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
    os.environ["SECRET_KEY"] = "test-secret-cotizador"
    import app.base_datos as bd_mod
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    bd_mod.motor = create_engine(
        os.environ["DATABASE_URL"], connect_args={"check_same_thread": False}
    )
    bd_mod.SesionLocal = sessionmaker(autocommit=False, autoflush=False, bind=bd_mod.motor)
    import app.main as main_mod

    with TestClient(main_mod.app) as cliente:
        yield cliente, bd_mod.SesionLocal


def _tiene_claves_costo(obj) -> bool:
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).lower()
            if "costo" in kl or "margen" in kl:
                return True
            if _tiene_claves_costo(v):
                return True
    elif isinstance(obj, list):
        return any(_tiene_claves_costo(x) for x in obj)
    return False


def test_cotizador_agrupacion_calculo_stock_y_blindaje_rbac(entorno) -> None:
    cliente, SesionLocal = entorno
    from app.modelos import RolUsuario, Sucursal, TasaDiaria, Usuario
    from app.modelos_logistica import (
        Equipo,
        EstadoEquipo,
        StockComponentePonderado,
        SubAlmacenGuaparo,
    )
    from app.rutas.tasas import obtener_fecha_hoy
    from app.seguridad import crear_token_acceso, generar_hash_clave

    bd = SesionLocal()
    try:
        sucs = bd.query(Sucursal).order_by(Sucursal.id.asc()).all()
        assert len(sucs) >= 3
        alm = next((s for s in sucs if "guaparo" in s.nombre.lower() or "almac" in s.nombre.lower()), sucs[0])
        t38 = next((s for s in sucs if "t38" in s.nombre.lower() or "alfa" in s.nombre.lower()), sucs[1])
        v30 = next((s for s in sucs if "v30" in s.nombre.lower() or "infot" in s.nombre.lower()), sucs[2])

        admin = bd.query(Usuario).filter(Usuario.rol == RolUsuario.DIRECCION.value).first()
        assert admin is not None
        asesor = Usuario(
            nombre="Asesora Cotizador Test",
            usuario="asesora.cot.test",
            correo="asesora.cot@alfa.test",
            clave_hash=generar_hash_clave("Clave1234!"),
            rol=RolUsuario.ASESORA.value,
            sucursal_id=t38.id,
            activo=True,
            tiene_acceso=True,
            permisos_personalizados=["pre_notas", "pre_notas:editar"],
        )
        bd.add(asesor)

        hoy = obtener_fecha_hoy()
        tasa = bd.query(TasaDiaria).filter(TasaDiaria.fecha == hoy).first()
        if tasa is None:
            tasa = TasaDiaria(
                fecha=hoy,
                tasa_bcv=Decimal("50.00"),
                tasa_usdt=Decimal("60.00"),
                recargo_porcentaje=Decimal("30.00"),
                publicado_por_id=admin.id,
            )
            bd.add(tasa)
        else:
            tasa.tasa_bcv = Decimal("50.00")
            tasa.recargo_porcentaje = Decimal("30.00")

        # Crear 4 equipos idénticos LISTO repartidos en 3 sedes + 1 en INCIDENCIAS (no debe contar)
        for idx, (ser, sid, sub, est) in enumerate(
            [
                ("COT-SN-01", t38.id, SubAlmacenGuaparo.PRODUCTO_TERMINADO.value, EstadoEquipo.LISTO.value),
                ("COT-SN-02", t38.id, SubAlmacenGuaparo.PRODUCTO_TERMINADO.value, EstadoEquipo.LISTO.value),
                ("COT-SN-03", v30.id, SubAlmacenGuaparo.PRODUCTO_TERMINADO.value, EstadoEquipo.LISTO.value),
                ("COT-SN-04", alm.id, SubAlmacenGuaparo.PRODUCTO_TERMINADO.value, EstadoEquipo.LISTO.value),
                ("COT-SN-INC", alm.id, SubAlmacenGuaparo.INCIDENCIAS.value, EstadoEquipo.HOSPITAL.value),
            ]
        ):
            bd.add(
                Equipo(
                    serial=ser,
                    marca="DELL",
                    modelo="LATITUDE 5401",
                    procesador="Core i5 9na",
                    ram_gb=8,
                    ssd_gb=256,
                    ubicacion_id=sid,
                    sub_almacen=sub,
                    estado=est,
                    costo_compra_usd=Decimal("94.27"),
                    costo_final_usd=Decimal("94.27"),
                    precio_promo_usd=Decimal("260.00"),
                )
            )

        # Stock ALM-01: RAM-DDR4-8G = 10 (EN_STOCK), SSD-512-ALL = 2 (STOCK_BAJO), RAM-DDR4-16G = 0 (SIN_STOCK)
        bd.add(
            StockComponentePonderado(
                sucursal_id=alm.id,
                sku="RAM-DDR4-8G",
                cantidad=10,
                costo_promedio_usd=Decimal("22.50"),
            )
        )
        bd.add(
            StockComponentePonderado(
                sucursal_id=alm.id,
                sku="SSD-512-ALL",
                cantidad=2,
                costo_promedio_usd=Decimal("43.16"),
            )
        )
        bd.commit()
        bd.refresh(asesor)

        h_asesor = {"Authorization": f"Bearer {crear_token_acceso(asesor)}"}
        h_admin = {"Authorization": f"Bearer {crear_token_acceso(admin)}"}
    finally:
        bd.close()

    # 1. Modelos disponibles agrupados y conteo exacto por sede + blindaje sin costos
    r_mod = cliente.get("/api/ventas/cotizador/modelos-disponibles?q=5401", headers=h_asesor)
    assert r_mod.status_code == 200, r_mod.text
    data_mod = r_mod.json()
    assert not _tiene_claves_costo(data_mod)
    assert data_mod["total_modelos"] == 1
    assert data_mod["total_unidades"] == 4
    m = data_mod["modelos"][0]
    assert m["marca"] == "DELL"
    assert m["modelo"] == "LATITUDE 5401"
    assert m["precio_contado_usd"] == 260.0
    assert m["stock_total"] == 4
    sedes = {s["nombre_corto"]: s["cantidad"] for s in m["stock_por_sede"]}
    assert sedes.get("Local T38") == 2
    assert sedes.get("Local V30-V31") == 1
    assert sedes.get("Guaparo Listo") == 1

    # 2. Expansiones con semáforo real y sin costos
    r_exp = cliente.get("/api/ventas/cotizador/expansiones", headers=h_asesor)
    assert r_exp.status_code == 200, r_exp.text
    data_exp = r_exp.json()
    assert not _tiene_claves_costo(data_exp)
    ram_8 = next(x for x in data_exp["ram"] if x["codigo"] == "RAM-DDR4-8G-ADD")
    ram_16 = next(x for x in data_exp["ram"] if x["codigo"] == "RAM-DDR4-16G-CHG")
    ssd_512 = next(x for x in data_exp["disco"] if x["codigo"] == "SSD-256-512-CHG")
    assert ram_8["estado_stock"] == "EN_STOCK" and ram_8["disponible"] is True
    assert ram_16["estado_stock"] == "SIN_STOCK" and ram_16["disponible"] is False
    assert ssd_512["estado_stock"] == "STOCK_BAJO" and ssd_512["disponible"] is True

    # 3. Cálculo exacto: 260 + 40 (RAM 8G) + 45 (SSD 512G) = 345 USD contado
    # Con recargo 30% -> 448.50 USD BCV -> * 50 Bs = 22,425.00 Bs
    r_calc = cliente.post(
        "/api/ventas/cotizador/calcular",
        headers=h_asesor,
        json={
            "precio_base_usd": 260.0,
            "expansion_ram_id": ram_8["id"],
            "expansion_ssd_id": ssd_512["id"],
            "incluir_cashea": True,
        },
    )
    assert r_calc.status_code == 200, r_calc.text
    calc = r_calc.json()
    assert not _tiene_claves_costo(calc)
    assert calc["precio_base_usd"] == 260.0
    assert calc["precio_expansion_ram_usd"] == 40.0
    assert calc["precio_expansion_ssd_usd"] == 45.0
    assert calc["precio_total_contado_usd"] == 345.0
    assert calc["tasa_bcv"] == 50.0
    assert calc["porcentaje_recargo"] == 30.0
    assert calc["precio_total_usd_bcv"] == 448.5
    assert calc["precio_total_bs_ref"] == 22425.0
    assert calc["cashea"] is not None
    assert calc["cashea"]["cuotas"] == 3

    # 4. Blindaje RBAC: asesor recibe 403 en /api/admin/precios-expansion, admin recibe 200 con costos y margen
    assert cliente.get("/api/admin/precios-expansion", headers=h_asesor).status_code == 403
    assert (
        cliente.put(
            f"/api/admin/precios-expansion/{ram_8['id']}",
            headers=h_asesor,
            json={"precio_venta_usd": 10.0},
        ).status_code
        == 403
    )

    r_adm = cliente.get("/api/admin/precios-expansion", headers=h_admin)
    assert r_adm.status_code == 200, r_adm.text
    ram_8_adm = next(x for x in r_adm.json() if x["codigo"] == "RAM-DDR4-8G-ADD")
    assert ram_8_adm["costo_promedio_ponderado_usd"] == 22.5
    assert ram_8_adm["stock_alm01"] == 10
    assert ram_8_adm["margen_usd"] == 17.5
