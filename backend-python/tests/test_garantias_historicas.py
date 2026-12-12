from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
import zlib
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, TipoArticulo, Usuario
from app.modelos_admin import AuditLog
from app.modelos_contabilidad import AsientoContable, AsientoDetalle, PlanCuenta
from app.modelos_finanzas import Pago, Venta
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    MovimientoInventario,
    TipoMovimientoInventario,
)
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import generar_hash_clave
from app.semilla import ejecutar_semilla
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.semilla_finanzas import ejecutar_semilla_finanzas


def _extraer_texto_pdf(pdf_bytes: bytes) -> str:
    import base64

    texto = pdf_bytes.decode("latin-1", errors="ignore")
    for bloque in re.findall(rb"stream\r?\n(.*?)\s*endstream", pdf_bytes, flags=re.S):
        crudo = bloque.strip()
        if crudo.endswith(b"~>"):
            try:
                crudo = base64.a85decode(crudo, adobe=True)
            except Exception:
                continue
        try:
            texto += zlib.decompress(crudo).decode("latin-1", errors="ignore")
        except Exception:
            pass
    return texto.replace("\\(", "(").replace("\\)", ")")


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
        nombre="Asesora Garantia Hist",
        usuario="asesora_gh",
        correo="asesora.gh@alfaimportaciones.com",
        clave_hash=generar_hash_clave("Asesora2026!"),
        rol=RolUsuario.ASESORA.value,
        sucursal_id=suc.id,
        activo=True,
        tiene_acceso=True,
        debe_cambiar_clave=False,
    )
    bd.add(asesora)

    # Equipo sustituto disponible en stock (LISTO, costo $280)
    sustituto = Equipo(
        serial="SUST-GH-001",
        marca="Lenovo",
        modelo="ThinkPad T14 Gen 2",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.LISTO.value,
        costo_compra_usd=Decimal("250.00"),
        costo_flete_usd=Decimal("20.00"),
        costo_taller_usd=Decimal("10.00"),
        precio_promo_usd=Decimal("420.00"),
    )
    bd.add(sustituto)

    # Componente sustituto / repuesto en catálogo
    comp = CatalogoArticulo(
        sku="RAM-16GB-GH",
        descripcion="Memoria RAM 16GB DDR4",
        tipo=TipoArticulo.COMPONENTE.value,
        categoria="Memorias",
        activo=True,
    )
    bd.add(comp)
    bd.flush()
    bd.add(
        MovimientoInventario(
            tipo=TipoMovimientoInventario.COMPRA.value,
            articulo_id=comp.id,
            sucursal_id=suc.id,
            cantidad=5,
            costo_unitario_usd=Decimal("35.00"),
            documento_ref="INI-GH",
            motivo="Stock inicial test",
        )
    )
    bd.commit()
    ids = {"suc_id": suc.id, "sustituto_id": sustituto.id, "comp_id": comp.id}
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


def test_garantia_historica_equipo_y_componente_sin_impacto_ventas_ni_comisiones(entorno) -> None:
    client, Sesion, ids = entorno
    h_dir = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")
    hoy = obtener_fecha_hoy()
    hace_90 = hoy - timedelta(days=90)

    # 1. Garantía histórica de EQUIPO (90 días -> VIGENTE, sin venta_id)
    r_eq = client.post(
        "/api/garantias",
        headers=h_dir,
        json={
            "es_venta_historica": True,
            "tipo_item": "EQUIPO",
            "sucursal_id": ids["suc_id"],
            "cliente_nombre": "Carlos Cliente Histórico",
            "cliente_documento": "V-18123456",
            "cliente_telefono": "0414-5551122",
            "fecha_compra_original": hace_90.isoformat(),
            "nro_nota_historica": "NF-2025-881",
            "serial_historico": "  len-hist-991a  ",
            "marca": "Lenovo",
            "marca_modelo_historico": "Lenovo ThinkPad T14",
            "sucursal_venta_original": "Local T38",
            "trae_cargador": True,
            "falla_declarada_cliente": "No carga batería correctamente",
        },
    )
    assert r_eq.status_code == 201, r_eq.text
    g_eq = r_eq.json()
    assert g_eq["es_venta_historica"] is True
    assert g_eq["venta_id"] is None
    assert g_eq["tipo_item"] == "EQUIPO"
    assert g_eq["serial_historico"] == "LEN-HIST-991A"
    assert g_eq["dias_transcurridos_garantia"] == 90
    assert g_eq["estado_vigencia"] == "VIGENTE"
    assert g_eq["trae_cargador"] is True

    # 2. Garantía histórica de COMPONENTE (sin venta_id y sin serial obligatorio)
    r_comp = client.post(
        "/api/garantias",
        headers=h_dir,
        json={
            "es_venta_historica": True,
            "tipo_item": "COMPONENTE",
            "sucursal_id": ids["suc_id"],
            "cliente_nombre": "María Componente",
            "fecha_compra_original": (hoy - timedelta(days=45)).isoformat(),
            "nro_nota_historica": "NF-2025-902",
            "descripcion_componente_historico": "Memoria RAM 16GB DDR4 Crucial",
            "sucursal_venta_original": "Local V30-V31",
            "falla_declarada_cliente": "Módulo RAM da pantallazo azul",
        },
    )
    assert r_comp.status_code == 201, r_comp.text
    g_comp = r_comp.json()
    assert g_comp["es_venta_historica"] is True
    assert g_comp["tipo_item"] == "COMPONENTE"
    assert g_comp["venta_id"] is None
    assert g_comp["estado_vigencia"] == "VIGENTE"

    # 3. Cero impacto en ventas, caja y comisiones
    bd = Sesion()
    try:
        assert bd.query(Venta).count() == 0
        assert bd.query(Pago).count() == 0
    finally:
        bd.close()
    r_com = client.get(f"/api/finanzas/comisiones?mes={hoy.month}&anio={hoy.year}", headers=h_dir)
    assert r_com.status_code == 200
    assert sum(c["total_comision_usd"] for c in r_com.json()["comisiones"]) == 0.0

    # 4. Comprobante PDF con etiqueta GARANTÍA HISTÓRICA
    r_pdf = client.get(f"/api/garantias/{g_eq['id']}/comprobante-pdf", headers=h_dir)
    assert r_pdf.status_code == 200
    assert r_pdf.headers["content-type"] == "application/pdf"
    texto_pdf = _extraer_texto_pdf(r_pdf.content)
    assert "HIST\\323RICA" in texto_pdf.upper() or "HISTÓRICA" in texto_pdf.upper() or "HISTORICA" in texto_pdf.upper()
    assert "LEN-HIST-991A" in texto_pdf


def test_garantia_historica_fuera_de_plazo_requiere_excepcion_direccion(entorno) -> None:
    client, Sesion, ids = entorno
    h_dir = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")
    h_ase = _login(client, "asesora.gh@alfaimportaciones.com", "Asesora2026!")
    hoy = obtener_fecha_hoy()
    hace_220 = hoy - timedelta(days=220)

    payload_base = {
        "es_venta_historica": True,
        "tipo_item": "EQUIPO",
        "sucursal_id": ids["suc_id"],
        "cliente_nombre": "Cliente Fuera de Plazo",
        "fecha_compra_original": hace_220.isoformat(),
        "serial_historico": "OLD-SN-220D",
        "marca_modelo_historico": "Dell Latitude 5420",
        "falla_declarada_cliente": "Teclado no responde",
    }

    # 1. Sin excepcion_fuera_plazo -> 422
    r_bloq = client.post("/api/garantias", headers=h_dir, json=payload_base)
    assert r_bloq.status_code == 422, r_bloq.text
    assert "180" in r_bloq.json()["detail"] or "6 meses" in r_bloq.json()["detail"]

    # 2. ASESORA intentando aprobar excepcion_fuera_plazo -> 403
    r_forb = client.post(
        "/api/garantias",
        headers=h_ase,
        json={**payload_base, "excepcion_fuera_plazo": True},
    )
    assert r_forb.status_code == 403, r_forb.text

    # 3. DIRECCION aprueba excepcion_fuera_plazo -> 201 + auditoría
    r_ok = client.post(
        "/api/garantias",
        headers=h_dir,
        json={**payload_base, "excepcion_fuera_plazo": True},
    )
    assert r_ok.status_code == 201, r_ok.text
    g = r_ok.json()
    assert g["excepcion_fuera_plazo"] is True
    assert g["estado_vigencia"] == "FUERA_PLAZO_EXCEPCION"

    bd = Sesion()
    try:
        log = (
            bd.query(AuditLog)
            .filter(AuditLog.accion == "EXCEPCION_GARANTIA_FUERA_PLAZO", AuditLog.entidad_id == str(g["id"]))
            .first()
        )
        assert log is not None
    finally:
        bd.close()


def test_resolver_garantia_historica_cambio_equipo_hospital_stock_y_contabilidad(entorno) -> None:
    client, Sesion, ids = entorno
    h_dir = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")
    hoy = obtener_fecha_hoy()

    r_eq = client.post(
        "/api/garantias",
        headers=h_dir,
        json={
            "es_venta_historica": True,
            "tipo_item": "EQUIPO",
            "sucursal_id": ids["suc_id"],
            "cliente_nombre": "Cliente Cambio Equipo",
            "fecha_compra_original": (hoy - timedelta(days=60)).isoformat(),
            "nro_nota_historica": "NF-HIST-77",
            "serial_historico": "DAMAGED-HIST-77",
            "marca": "Lenovo",
            "marca_modelo_historico": "Lenovo ThinkPad T14 Gen 1",
            "sucursal_venta_original": "Local T38",
            "falla_declarada_cliente": "Tarjeta madre en corto",
        },
    )
    assert r_eq.status_code == 201, r_eq.text
    gid = r_eq.json()["id"]

    # Resolver por CAMBIO_EQUIPO entregando SUST-GH-001 (costo $280)
    r_res = client.patch(
        f"/api/garantias/{gid}/resolver",
        headers=h_dir,
        json={
            "tipo_resolucion": "CAMBIO_EQUIPO",
            "equipo_sustituto_id": ids["sustituto_id"],
            "diagnostico_tecnico": "Placa base dañada irreparable en corto",
            "solucion_aplicada": "Se entrega equipo sustituto SUST-GH-001",
        },
    )
    assert r_res.status_code == 200, r_res.text
    res = r_res.json()
    assert res["estado"] == "RESUELTO_ENTREGADO"
    assert res["tipo_resolucion"] == "CAMBIO_EQUIPO"
    assert res["costo_garantia_usd"] == 280.0

    bd = Sesion()
    try:
        # 1. Equipo dañado ingresó al inventario en estado HOSPITAL
        eq_danado = bd.query(Equipo).filter(Equipo.serial == "DAMAGED-HIST-77").first()
        assert eq_danado is not None
        assert eq_danado.estado == EstadoEquipo.HOSPITAL.value
        assert "garantía histórica" in eq_danado.nota.lower()

        # 2. Equipo sustituto descontado del stock disponible
        eq_sust = bd.query(Equipo).filter(Equipo.id == ids["sustituto_id"]).first()
        assert eq_sust is not None
        assert eq_sust.estado == EstadoEquipo.VENDIDO.value

        # 3. Asiento contable en 6.1.03 vs 1.1.03 por $280.00 sin tocar ventas
        asiento = bd.query(AsientoContable).filter(AsientoContable.origen_tipo == "GARANTIA").first()
        assert asiento is not None
        detalles = bd.query(AsientoDetalle).filter(AsientoDetalle.asiento_id == asiento.id).all()
        debe_tot = sum(Decimal(d.debe_usd) for d in detalles)
        haber_tot = sum(Decimal(d.haber_usd) for d in detalles)
        assert debe_tot == Decimal("280.00")
        assert haber_tot == Decimal("280.00")
        cods = {bd.get(PlanCuenta, d.cuenta_contable_id).codigo for d in detalles}
        assert cods == {"6.1.03", "1.1.03"}
        assert bd.query(Venta).count() == 0
    finally:
        bd.close()
