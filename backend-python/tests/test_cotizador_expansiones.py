from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def entorno(tmp_path: Path):
    db_file = tmp_path / "test_cotizador_v2.db"
    os.environ["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
    os.environ["SECRET_KEY"] = "test-secret-cotizador-v2"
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


def test_cotizador_sin_bloqueo_stock_y_permiso_delegable(entorno) -> None:
    cliente, SesionLocal = entorno
    from app.modelos import RolUsuario, Sucursal, TasaDiaria, Usuario
    from app.modelos_logistica import Equipo, EstadoEquipo, SubAlmacenGuaparo
    from app.rutas.tasas import obtener_fecha_hoy
    from app.seguridad import crear_token_acceso, generar_hash_clave

    bd = SesionLocal()
    try:
        sucs = bd.query(Sucursal).order_by(Sucursal.id.asc()).all()
        alm = next((s for s in sucs if "guaparo" in s.nombre.lower() or "almac" in s.nombre.lower()), sucs[0])
        t38 = next((s for s in sucs if "t38" in s.nombre.lower() or "alfa" in s.nombre.lower()), sucs[1])
        v30 = next((s for s in sucs if "v30" in s.nombre.lower() or "infot" in s.nombre.lower()), sucs[2])

        admin = bd.query(Usuario).filter(Usuario.rol == RolUsuario.DIRECCION.value).first()
        assert admin is not None

        asesor = Usuario(
            nombre="Asesora Cotizador",
            usuario="asesora.cot.v2",
            correo="asesora.cot.v2@alfa.test",
            clave_hash=generar_hash_clave("Clave1234!"),
            rol=RolUsuario.ASESORA.value,
            sucursal_id=t38.id,
            activo=True,
            tiene_acceso=True,
            permisos_personalizados=["pre_notas", "pre_notas:editar"],
        )
        lider_sin_perm = Usuario(
            nombre="Lider Sin Permiso Expansion",
            usuario="lider.sin.exp",
            correo="lider.sin.exp@alfa.test",
            clave_hash=generar_hash_clave("Clave1234!"),
            rol=RolUsuario.LIDER_VENTAS.value,
            sucursal_id=t38.id,
            activo=True,
            tiene_acceso=True,
            permisos_personalizados=["panel_lider", "pre_notas"],
        )
        bd.add_all([asesor, lider_sin_perm])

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

        # 3 equipos LISTO en 3 sedes (SIN stock de componentes en ALM-01 -> stock = 0!)
        for ser, sid in [("SN-V2-1", t38.id), ("SN-V2-2", v30.id), ("SN-V2-3", alm.id)]:
            bd.add(
                Equipo(
                    serial=ser,
                    marca="DELL",
                    modelo="LATITUDE 5401",
                    procesador="Core i5 9na",
                    ram_gb=8,
                    ssd_gb=256,
                    ubicacion_id=sid,
                    sub_almacen=SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
                    estado=EstadoEquipo.LISTO.value,
                    costo_compra_usd=Decimal("94.27"),
                    costo_final_usd=Decimal("94.27"),
                    precio_promo_usd=Decimal("260.00"),
                )
            )
        bd.commit()
        bd.refresh(asesor)
        bd.refresh(lider_sin_perm)
        lider_id = lider_sin_perm.id

        h_admin = {"Authorization": f"Bearer {crear_token_acceso(admin)}"}
        h_asesor = {"Authorization": f"Bearer {crear_token_acceso(asesor)}"}
        h_lider = {"Authorization": f"Bearer {crear_token_acceso(lider_sin_perm)}"}
    finally:
        bd.close()

    # 1. Al inicio, las filas base están en $0.00 inactivas -> el cotizador no expone precios quemados
    r_exp_init = cliente.get("/api/ventas/cotizador/expansiones", headers=h_asesor)
    assert r_exp_init.status_code == 200, r_exp_init.text
    assert r_exp_init.json() == {"ram": [], "disco": []}

    # 2. Usuario SIN rol ADMIN/DIRECTOR ni permiso gestionar_precios_expansion recibe 403 Forbidden
    assert cliente.get("/api/admin/precios-expansion", headers=h_asesor).status_code == 403
    assert cliente.get("/api/admin/precios-expansion", headers=h_lider).status_code == 403
    assert (
        cliente.post(
            "/api/admin/precios-expansion",
            headers=h_lider,
            json={
                "codigo": "TEST-DENIED",
                "tipo": "RAM",
                "modalidad": "ADICIONAL",
                "etiqueta": "+8GB",
                "precio_venta_usd": 35.0,
            },
        ).status_code
        == 403
    )

    # 3. Activar permiso delegable gestionar_precios_expansion al líder -> ahora recibe 200 OK y puede editar precios (sin ver costos)
    bd = SesionLocal()
    try:
        u_lid = bd.query(Usuario).filter(Usuario.id == lider_id).first()
        u_lid.permisos_personalizados = ["panel_lider", "pre_notas", "gestionar_precios_expansion"]
        bd.commit()
    finally:
        bd.close()

    r_lid_list = cliente.get("/api/admin/precios-expansion", headers=h_lider)
    assert r_lid_list.status_code == 200, r_lid_list.text
    # Delegado (no ADMIN/DIRECTOR) NO debe ver costos ni márgenes
    assert not _tiene_claves_costo(r_lid_list.json())

    ram_row = next(x for x in r_lid_list.json() if x["codigo"] == "RAM-DDR4-8G-ADD")
    ssd_row = next(x for x in r_lid_list.json() if x["codigo"] == "SSD-256-512-CHG")

    # El usuario delegado carga precios reales y los activa
    assert (
        cliente.patch(
            f"/api/admin/precios-expansion/{ram_row['id']}",
            headers=h_lider,
            json={"precio_venta_usd": 40.0, "activo": True},
        ).status_code
        == 200
    )
    assert (
        cliente.patch(
            f"/api/admin/precios-expansion/{ssd_row['id']}",
            headers=h_lider,
            json={"precio_venta_usd": 45.0, "activo": True},
        ).status_code
        == 200
    )

    # 4. Cotizador con stock=0 en ALM-01: CERO bloqueos, siempre disponible=True y sin costos
    r_exp = cliente.get("/api/ventas/cotizador/expansiones", headers=h_asesor)
    assert r_exp.status_code == 200, r_exp.text
    exp_data = r_exp.json()
    assert not _tiene_claves_costo(exp_data)
    assert len(exp_data["ram"]) == 1 and exp_data["ram"][0]["disponible"] is True
    assert len(exp_data["disco"]) == 1 and exp_data["disco"][0]["disponible"] is True

    # Cálculo exacto con stock=0: 260 + 40 + 45 = 345 USD contado -> 448.50 USD BCV -> 22,425.00 Bs
    r_calc = cliente.post(
        "/api/ventas/cotizador/calcular",
        headers=h_asesor,
        json={
            "precio_base_usd": 260.0,
            "expansion_ram_id": ram_row["id"],
            "expansion_ssd_id": ssd_row["id"],
            "incluir_cashea": True,
        },
    )
    assert r_calc.status_code == 200, r_calc.text
    calc = r_calc.json()
    assert not _tiene_claves_costo(calc)
    assert calc["precio_total_contado_usd"] == 345.0
    assert calc["precio_total_bs_ref"] == 22425.0

    # Modelos disponibles sin costos
    r_mod = cliente.get("/api/ventas/cotizador/modelos-disponibles?q=5401", headers=h_asesor)
    assert r_mod.status_code == 200
    assert not _tiene_claves_costo(r_mod.json())
    assert r_mod.json()["total_unidades"] == 3

    # ADMIN sí ve costos referenciales en /api/admin/precios-expansion
    r_adm = cliente.get("/api/admin/precios-expansion", headers=h_admin)
    assert r_adm.status_code == 200
    assert "costo_promedio_ponderado_usd" in r_adm.json()[0]
