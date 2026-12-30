from __future__ import annotations

from datetime import date
from decimal import Decimal
from io import BytesIO
import uuid

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.base_datos import SesionLocal
from app.main import app
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, TipoArticulo, Usuario
from app.modelos_finanzas import (
    EstadoVenta,
    InstrumentoFinanciero,
    OrigenVenta,
    Venta,
    VentaDetalle,
)
from app.modelos_taller import (
    CasoPostventa,
    CasoPresupuesto,
    EstadoCasoPostventa,
    TipoCasoPostventa,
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
    assert abs(act - (pas + pat)) <= Decimal("0.01"), (
        f"Balance descuadrado: Act={act}, Pas+Pat={pas + pat}"
    )


def test_comisiones_servicio_tecnico_quincenal_completo() -> None:
    suf = uuid.uuid4().hex[:6].upper()
    f_inicio = date(2026, 11, 1)
    f_fin = date(2026, 11, 15)
    f_orden = date(2026, 11, 10)

    with TestClient(app) as client:
        hdr = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")

        bd = SesionLocal()
        try:
            suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
            assert suc is not None

            tecnico = Usuario(
                nombre=f"Tecnico ST {suf}",
                correo=f"tec_{suf.lower()}@alfa.test",
                clave_hash="hash_test_dummy",
                rol=RolUsuario.TECNICO.value,
                sucursal_id=suc.id,
                activo=True,
            )
            asesor = Usuario(
                nombre=f"Asesor ST {suf}",
                correo=f"ase_{suf.lower()}@alfa.test",
                clave_hash="hash_test_dummy",
                rol=RolUsuario.ASESORA.value,
                sucursal_id=suc.id,
                activo=True,
                comision_pasillo_pct=Decimal("5.00"),
                comision_leads_pct=Decimal("8.00"),
            )
            bd.add_all([tecnico, asesor])
            bd.flush()

            art_serv = (
                bd.query(CatalogoArticulo)
                .filter(CatalogoArticulo.tipo == TipoArticulo.SERVICIO.value)
                .first()
            )
            if art_serv is None:
                art_serv = CatalogoArticulo(
                    sku=f"SERV-MANT-{suf}",
                    descripcion="Servicio Técnico Mantenimiento",
                    tipo=TipoArticulo.SERVICIO.value,
                    categoria="SERVICIO",
                    activo=True,
                )
                bd.add(art_serv)
                bd.flush()

            # 1. Venta POS CUADRADA (pagada) con servicio técnico de $100.00 (Técnico $50.00 + Asesor 5% = $5.00)
            v_ok = Venta(
                numero_venta=f"STPOS-OK-{suf}",
                fecha=f_orden,
                sucursal_id=suc.id,
                asesor_id=asesor.id,
                tecnico_id=tecnico.id,
                origen_venta=OrigenVenta.PASILLO.value,
                estado=EstadoVenta.CUADRADA.value,
                total_promo_usd=Decimal("100.00"),
                total_regular_usd=Decimal("100.00"),
                creado_por_id=asesor.id,
            )
            bd.add(v_ok)
            bd.flush()
            bd.add(
                VentaDetalle(
                    venta_id=v_ok.id,
                    articulo_id=art_serv.id,
                    descripcion="Cambio de pantalla y mantenimiento",
                    descripcion_servicio="Cambio de pantalla y mantenimiento",
                    cantidad=1,
                    precio_promo_usd=Decimal("100.00"),
                    precio_regular_usd=Decimal("100.00"),
                    costo_total_snapshot_usd=Decimal("0.00"),
                )
            )

            # 2. Venta POS ANULADA (DEBE EXCLUIRSE)
            v_anulada = Venta(
                numero_venta=f"STPOS-ANU-{suf}",
                fecha=f_orden,
                sucursal_id=suc.id,
                asesor_id=asesor.id,
                tecnico_id=tecnico.id,
                origen_venta=OrigenVenta.PASILLO.value,
                estado=EstadoVenta.ANULADA.value,
                total_promo_usd=Decimal("200.00"),
                total_regular_usd=Decimal("200.00"),
                creado_por_id=asesor.id,
            )
            bd.add(v_anulada)
            bd.flush()
            bd.add(
                VentaDetalle(
                    venta_id=v_anulada.id,
                    articulo_id=art_serv.id,
                    descripcion="Servicio anulado",
                    descripcion_servicio="Servicio anulado",
                    cantidad=1,
                    precio_promo_usd=Decimal("200.00"),
                    precio_regular_usd=Decimal("200.00"),
                    costo_total_snapshot_usd=Decimal("0.00"),
                )
            )

            # 3. CasoPostventa EN_DIAGNOSTICO (DEBE EXCLUIRSE)
            caso_proc = CasoPostventa(
                numero_caso=f"ST-PROC-{suf}",
                tipo=TipoCasoPostventa.SERVICIO.value,
                sucursal_id=suc.id,
                descripcion_equipo="Dell Latitude 5490",
                falla_reportada="No enciende",
                tecnico_id=tecnico.id,
                estado=EstadoCasoPostventa.EN_DIAGNOSTICO.value,
            )
            bd.add(caso_proc)
            bd.flush()
            bd.add(
                CasoPresupuesto(
                    caso_id=caso_proc.id,
                    mano_obra_usd=Decimal("80.00"),
                    total_promo_usd=Decimal("80.00"),
                    aprobado_cliente=True,
                )
            )

            caja = (
                bd.query(InstrumentoFinanciero)
                .filter(InstrumentoFinanciero.activo.is_(True))
                .order_by(InstrumentoFinanciero.id.asc())
                .first()
            )
            assert caja is not None

            tecnico_id = tecnico.id
            asesor_id = asesor.id
            caja_id = caja.id
            bd.commit()
        finally:
            bd.close()

        # Consultar quincena completa (TODOS)
        r_all = client.get(
            f"/api/comisiones/servicio-tecnico/quincenal?fecha_desde={f_inicio}&fecha_hasta={f_fin}&rol=TODOS&estado_pago=PENDIENTE_PAGO",
            headers=hdr,
        )
        assert r_all.status_code == 200, r_all.text
        d_all = r_all.json()
        codigos = {ln["codigo_os"] for ln in d_all["detalle_ordenes"]}
        assert f"STPOS-OK-{suf}" in codigos
        assert f"STPOS-ANU-{suf}" not in codigos
        assert f"ST-PROC-{suf}" not in codigos

        # Filtro por rol TECNICO + empleado_id específico
        r_tec = client.get(
            f"/api/comisiones/servicio-tecnico/quincenal?fecha_desde={f_inicio}&fecha_hasta={f_fin}&rol=TECNICO&empleado_id={tecnico_id}",
            headers=hdr,
        )
        assert r_tec.status_code == 200, r_tec.text
        d_tec = r_tec.json()
        assert d_tec["resumen_quincena"]["total_tecnicos_usd"] == 50.0
        assert d_tec["resumen_quincena"]["total_asesores_usd"] == 0.0
        assert len(d_tec["por_empleado"]) == 1
        assert d_tec["por_empleado"][0]["rol"] == "TECNICO"
        assert d_tec["por_empleado"][0]["total_comision_usd"] == 50.0

        # Filtro por rol ASESOR + empleado_id específico
        r_ase = client.get(
            f"/api/comisiones/servicio-tecnico/quincenal?fecha_desde={f_inicio}&fecha_hasta={f_fin}&rol=ASESOR&empleado_id={asesor_id}",
            headers=hdr,
        )
        assert r_ase.status_code == 200, r_ase.text
        d_ase = r_ase.json()
        assert d_ase["resumen_quincena"]["total_asesores_usd"] == 5.0
        assert d_ase["resumen_quincena"]["total_tecnicos_usd"] == 0.0
        assert d_ase["por_empleado"][0]["rol"] == "ASESOR"

        # Exportación Excel (2 pestañas) y PDF
        r_xlsx = client.get(
            f"/api/comisiones/servicio-tecnico/quincenal/exportar?formato=excel&fecha_desde={f_inicio}&fecha_hasta={f_fin}",
            headers=hdr,
        )
        assert r_xlsx.status_code == 200, r_xlsx.text
        wb = load_workbook(BytesIO(r_xlsx.content))
        assert wb.sheetnames == ["Resumen_Por_Empleado", "Detalle_Ordenes"]

        r_pdf = client.get(
            f"/api/comisiones/servicio-tecnico/quincenal/exportar?formato=pdf&fecha_desde={f_inicio}&fecha_hasta={f_fin}",
            headers=hdr,
        )
        assert r_pdf.status_code == 200, r_pdf.text
        assert r_pdf.content[:4] == b"%PDF"

        # Marcar pagada la comisión del técnico -> éxito + Balance cuadrado en $0.00
        r_pay = client.post(
            "/api/comisiones/servicio-tecnico/marcar-pagadas",
            json={
                "fecha_desde": f_inicio.isoformat(),
                "fecha_hasta": f_fin.isoformat(),
                "empleado_id": tecnico_id,
                "rol": "TECNICO",
                "caja_origen_id": caja_id,
                "referencia": f"REF-ST-{suf}",
            },
            headers=hdr,
        )
        assert r_pay.status_code == 201, r_pay.text
        assert r_pay.json()["monto_total_usd"] == 50.0
        _verificar_balance_cuadrado(client, hdr)

        # Intentar pagar nuevamente la misma quincena al mismo técnico -> 409 Conflict (doble pago bloqueado)
        r_dup = client.post(
            "/api/comisiones/servicio-tecnico/marcar-pagadas",
            json={
                "fecha_desde": f_inicio.isoformat(),
                "fecha_hasta": f_fin.isoformat(),
                "empleado_id": tecnico_id,
                "rol": "TECNICO",
                "caja_origen_id": caja_id,
                "referencia": f"REF-ST-DUP-{suf}",
            },
            headers=hdr,
        )
        assert r_dup.status_code == 409, r_dup.text


def test_regla_global_base_precio_promo_en_ventas_y_servicio_tecnico() -> None:
    """
    Verifica la regla global de Base Comisionable a Precio Promo:
    - Venta con precio_promo_usd = $200.00 cobrada a Precio Regular $230.00 -> comisión sobre $200.00 ($10.00 al 5%).
    - Orden ST con precio_promo_usd = $50.00 cobrada a Precio Regular $58.00 -> comisión técnico $25.00 (50%) y asesor $2.50 (5%).
    - Balance General cuadrado en $0.00.
    """
    suf = uuid.uuid4().hex[:6].upper()
    f_ini = date(2026, 10, 1)
    f_fin = date(2026, 10, 15)
    f_op = date(2026, 10, 8)

    with TestClient(app) as client:
        hdr = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")

        bd = SesionLocal()
        try:
            suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
            assert suc is not None

            tec = Usuario(
                nombre=f"Tec Promo {suf}",
                correo=f"tecp_{suf.lower()}@alfa.test",
                clave_hash="hash_test_dummy",
                rol=RolUsuario.TECNICO.value,
                sucursal_id=suc.id,
                activo=True,
            )
            ase = Usuario(
                nombre=f"Ase Promo {suf}",
                correo=f"asep_{suf.lower()}@alfa.test",
                clave_hash="hash_test_dummy",
                rol=RolUsuario.ASESORA.value,
                sucursal_id=suc.id,
                activo=True,
                comision_pasillo_pct=Decimal("5.00"),
                comision_leads_pct=Decimal("8.00"),
            )
            bd.add_all([tec, ase])
            bd.flush()

            art_serv = (
                bd.query(CatalogoArticulo)
                .filter(CatalogoArticulo.tipo == TipoArticulo.SERVICIO.value)
                .first()
            )
            if art_serv is None:
                art_serv = CatalogoArticulo(
                    sku=f"SERV-PR-{suf}",
                    descripcion="Servicio Técnico General",
                    tipo=TipoArticulo.SERVICIO.value,
                    categoria="SERVICIO",
                    activo=True,
                )
                bd.add(art_serv)
                bd.flush()

            art_acc = (
                bd.query(CatalogoArticulo)
                .filter(CatalogoArticulo.tipo != TipoArticulo.SERVICIO.value)
                .first()
            )
            if art_acc is None:
                art_acc = CatalogoArticulo(
                    sku=f"ACC-PR-{suf}",
                    descripcion="Laptop Promo Test",
                    tipo=TipoArticulo.COMPONENTE.value,
                    categoria="EQUIPO",
                    activo=True,
                )
                bd.add(art_acc)
                bd.flush()

            # 1. Venta de equipo: Promo $200.00, Regular cobrado $230.00
            v_eq = Venta(
                numero_venta=f"VTA-PR-{suf}",
                fecha=f_op,
                sucursal_id=suc.id,
                asesor_id=ase.id,
                origen_venta=OrigenVenta.PASILLO.value,
                estado=EstadoVenta.CUADRADA.value,
                total_promo_usd=Decimal("200.00"),
                total_regular_usd=Decimal("230.00"),
                creado_por_id=ase.id,
            )
            bd.add(v_eq)
            bd.flush()
            bd.add(
                VentaDetalle(
                    venta_id=v_eq.id,
                    articulo_id=art_acc.id,
                    descripcion="Equipo Promo 200 / Regular 230",
                    cantidad=1,
                    precio_promo_usd=Decimal("200.00"),
                    precio_regular_usd=Decimal("230.00"),
                    costo_total_snapshot_usd=Decimal("120.00"),
                )
            )

            # 2. Orden de Servicio Técnico: Promo $50.00, Regular cobrado $58.00
            v_st = Venta(
                numero_venta=f"ST-PR-{suf}",
                fecha=f_op,
                sucursal_id=suc.id,
                asesor_id=ase.id,
                tecnico_id=tec.id,
                origen_venta=OrigenVenta.PASILLO.value,
                estado=EstadoVenta.CUADRADA.value,
                total_promo_usd=Decimal("50.00"),
                total_regular_usd=Decimal("58.00"),
                creado_por_id=ase.id,
            )
            bd.add(v_st)
            bd.flush()
            bd.add(
                VentaDetalle(
                    venta_id=v_st.id,
                    articulo_id=art_serv.id,
                    descripcion="Mantenimiento preventivo completo",
                    descripcion_servicio="Mantenimiento preventivo completo",
                    cantidad=1,
                    precio_promo_usd=Decimal("50.00"),
                    precio_regular_usd=Decimal("58.00"),
                    costo_total_snapshot_usd=Decimal("0.00"),
                )
            )

            ase_id = ase.id
            tec_id = tec.id
            bd.commit()
        finally:
            bd.close()

        # Verificar Comisión de Ventas sobre $200.00 (5% = $10.00, NO sobre $230.00 = $11.50)
        r_vta = client.get(
            f"/api/comisiones/reporte?fecha_inicio={f_ini}&fecha_fin={f_fin}&personal_id={ase_id}&estado_comision=TODOS",
            headers=hdr,
        )
        assert r_vta.status_code == 200, r_vta.text
        d_vta = r_vta.json()
        assert "Precio Promo" in d_vta.get("nota_regla_promo", "")
        assert len(d_vta["detalle_ventas"]) == 1
        det_v = d_vta["detalle_ventas"][0]
        assert det_v["monto_cobrado_usd"] == 230.0
        assert det_v["base_promo_usd"] == 200.0
        assert det_v["comision_usd"] == 10.0

        # Verificar Comisión de Servicio Técnico sobre $50.00 (NO sobre $58.00)
        r_st = client.get(
            f"/api/comisiones/servicio-tecnico/quincenal?fecha_desde={f_ini}&fecha_hasta={f_fin}&rol=TODOS&estado_pago=PENDIENTE_PAGO",
            headers=hdr,
        )
        assert r_st.status_code == 200, r_st.text
        d_st = r_st.json()
        assert "Precio Promo" in d_st.get("nota_regla_promo", "")

        ln_tec = next(
            x for x in d_st["detalle_ordenes"]
            if x["codigo_os"] == f"ST-PR-{suf}" and x["empleado_id"] == tec_id and x["rol"] == "TECNICO"
        )
        ln_ase = next(
            x for x in d_st["detalle_ordenes"]
            if x["codigo_os"] == f"ST-PR-{suf}" and x["empleado_id"] == ase_id and x["rol"] == "ASESOR"
        )
        assert ln_tec["monto_cobrado_cliente_usd"] == 58.0
        assert ln_tec["base_precio_promo_usd"] == 50.0
        assert ln_tec["comision_usd"] == 25.0  # 50% de $50 (no $29 de $58)

        assert ln_ase["monto_cobrado_cliente_usd"] == 58.0
        assert ln_ase["base_precio_promo_usd"] == 50.0
        assert ln_ase["comision_usd"] == 2.5  # 5% de $50 (no $2.90 de $58)

        _verificar_balance_cuadrado(client, hdr)
