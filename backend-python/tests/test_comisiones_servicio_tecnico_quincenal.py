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
