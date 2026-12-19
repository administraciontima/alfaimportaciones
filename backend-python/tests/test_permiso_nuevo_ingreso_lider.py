from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def cliente(tmp_path: Path):
    db_file = tmp_path / "test_nuevo_ingreso.db"
    os.environ["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
    os.environ["SECRET_KEY"] = "test-secret-nuevo-ingreso"
    import app.base_datos as bd_mod
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    bd_mod.motor = create_engine(
        os.environ["DATABASE_URL"], connect_args={"check_same_thread": False}
    )
    bd_mod.SesionLocal = sessionmaker(autocommit=False, autoflush=False, bind=bd_mod.motor)
    import app.main as main_mod

    with TestClient(main_mod.app) as c:
        yield c, bd_mod.SesionLocal


def test_lider_ventas_con_usuarios_permisos_puede_crear_nuevos_ingresos(cliente) -> None:
    c, SesionLocal = cliente
    from app.modelos import RolUsuario, Sucursal, Usuario
    from app.seguridad import crear_token_acceso, generar_hash_clave

    bd = SesionLocal()
    try:
        suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
        assert suc is not None
        lider = Usuario(
            nombre="Jonas Test Lider",
            usuario="jonas.test.lider",
            correo="jonas.test.lider@alfa.test",
            clave_hash=generar_hash_clave("Clave1234!"),
            rol=RolUsuario.LIDER_VENTAS.value,
            sucursal_id=suc.id,
            activo=True,
            tiene_acceso=True,
            permisos_personalizados=["usuarios_permisos", "usuarios_permisos:editar"],
        )
        bd.add(lider)
        bd.commit()
        bd.refresh(lider)
        headers = {"Authorization": f"Bearer {crear_token_acceso(lider)}"}
        suc_id = suc.id
    finally:
        bd.close()

    # 1. Puede listar personal y usuarios
    r_list = c.get("/api/usuarios", headers=headers)
    assert r_list.status_code == 200, r_list.text

    # 2. Puede registrar un Nuevo Ingreso Integral (ASESORA)
    r_ing = c.post(
        "/api/admin/nominas/nuevo-ingreso",
        headers=headers,
        json={
            "nombre": "Asesora Nueva Test",
            "cedula": "V-29888777",
            "telefono": "0414-5551234",
            "rol": "ASESORA",
            "sucursal_id": suc_id,
            "tiene_acceso": True,
            "usuario": "asesora.nueva.test",
            "correo": "asesora.nueva@alfa.test",
            "clave_temporal": "Alfa2026*",
            "fecha_ingreso": date.today().isoformat(),
            "salario_base_usd": 0,
            "frecuencia_pago": "QUINCENAL",
        },
    )
    assert r_ing.status_code == 201, r_ing.text

    # 3. No puede crear cuentas con rol DIRECCION (protección de privilegios)
    r_forb = c.post(
        "/api/admin/nominas/nuevo-ingreso",
        headers=headers,
        json={
            "nombre": "Intento Admin",
            "cedula": "V-29111222",
            "rol": "DIRECCION",
            "sucursal_id": suc_id,
            "tiene_acceso": True,
            "usuario": "intento.admin",
            "clave_temporal": "Alfa2026*",
            "fecha_ingreso": date.today().isoformat(),
            "salario_base_usd": 0,
        },
    )
    assert r_forb.status_code == 403, r_forb.text
