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
from app.modelos_logistica import Equipo, EstadoEquipo
from app.modelos_taller import Preparacion, ResultadoPreparacion, TipoPreparacion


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


def test_comisiones_quincenales_unificadas_asesores_y_tecnicos() -> None:
    suf = uuid.uuid4().hex[:6].upper()
    f_ini = date(2026, 9, 1)
    f_fin = date(2026, 9, 15)
    f_op = date(2026, 9, 10)

    with TestClient(app) as client:
        hdr = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")

        bd = SesionLocal()
        try:
            suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
            assert suc is not None

            tecnico = Usuario(
                nombre=f"Tecnico Unif {suf}",
                correo=f"tecu_{suf.lower()}@alfa.test",
                clave_hash="hash_test_dummy",
                rol=RolUsuario.TECNICO.value,
                sucursal_id=suc.id,
                activo=True,
                comision_pasillo_pct=Decimal("2.00"),
                comision_leads_pct=Decimal("2.00"),
            )
            asesor = Usuario(
                nombre=f"Asesor Unif {suf}",
                correo=f"aseu_{suf.lower()}@alfa.test",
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
                    sku=f"SRV-UNIF-{suf}",
                    descripcion="Servicio Técnico Unificado",
                    tipo=TipoArticulo.SERVICIO.value,
                    categoria="SERVICIO",
                    activo=True,
                )
                bd.add(art_serv)
                bd.flush()

            art_prod = (
                bd.query(CatalogoArticulo)
                .filter(CatalogoArticulo.tipo != TipoArticulo.SERVICIO.value)
                .first()
            )
            if art_prod is None:
                art_prod = CatalogoArticulo(
                    sku=f"PRD-UNIF-{suf}",
                    descripcion="Laptop Unificada",
                    tipo=TipoArticulo.COMPONENTE.value,
                    categoria="EQUIPO",
                    activo=True,
                )
                bd.add(art_prod)
                bd.flush()

            # 2 órdenes de servicio técnico (Promo $50 / Reg $58 y Promo $40 / Reg $46) -> Técnico 50% = $25 + $20 = $45
            # Asesor 5% Pasillo = $2.50 + $2.00 = $4.50
            for idx, (promo, reg) in enumerate([(Decimal("50.00"), Decimal("58.00")), (Decimal("40.00"), Decimal("46.00"))], start=1):
                vst = Venta(
                    numero_venta=f"ST-U{idx}-{suf}",
                    fecha=f_op,
                    sucursal_id=suc.id,
                    asesor_id=asesor.id,
                    tecnico_id=tecnico.id,
                    origen_venta=OrigenVenta.PASILLO.value,
                    estado=EstadoVenta.CUADRADA.value,
                    total_promo_usd=promo,
                    total_regular_usd=reg,
                    creado_por_id=asesor.id,
                )
                bd.add(vst)
                bd.flush()
                bd.add(
                    VentaDetalle(
                        venta_id=vst.id,
                        articulo_id=art_serv.id,
                        descripcion=f"Servicio {idx}",
                        descripcion_servicio=f"Servicio {idx}",
                        cantidad=1,
                        precio_promo_usd=promo,
                        precio_regular_usd=reg,
                        costo_total_snapshot_usd=Decimal("0.00"),
                    )
                )

            # 5 equipos preparados a LISTO / PRODUCTO_TERMINADO ($1.00 c/u = $5.00)
            for i in range(5):
                eq = Equipo(
                    serial=f"SN-U{i}-{suf}",
                    marca="Dell",
                    modelo="Latitude 5490",
                    ubicacion_id=suc.id,
                    estado=EstadoEquipo.LISTO.value,
                    sub_almacen="PRODUCTO_TERMINADO",
                    costo_compra_usd=Decimal("120.00"),
                )
                bd.add(eq)
                bd.flush()
                bd.add(
                    Preparacion(
                        equipo_id=eq.id,
                        tecnico_id=tecnico.id,
                        fecha=f_op,
                        tipo=TipoPreparacion.ESTANDAR.value,
                        pago_tecnico_usd=Decimal("1.00"),
                        resultado=ResultadoPreparacion.LISTO.value,
                    )
                )

            # 1 equipo devuelto a INCIDENCIAS (DEBE EXCLUIRSE)
            eq_inc = Equipo(
                serial=f"SN-INC-{suf}",
                marca="Dell",
                modelo="Latitude 5490",
                ubicacion_id=suc.id,
                estado=EstadoEquipo.POR_INCIDENCIA.value,
                sub_almacen="INCIDENCIAS",
                costo_compra_usd=Decimal("120.00"),
            )
            bd.add(eq_inc)
            bd.flush()
            bd.add(
                Preparacion(
                    equipo_id=eq_inc.id,
                    tecnico_id=tecnico.id,
                    fecha=f_op,
                    tipo=TipoPreparacion.ESTANDAR.value,
                    pago_tecnico_usd=Decimal("1.00"),
                    resultado=ResultadoPreparacion.LISTO.value,
                )
            )

            # 1 venta cerrada por el técnico ($200 Promo / $230 Regular -> 2% = $4.00)
            v_tec = Venta(
                numero_venta=f"VT-TEC-{suf}",
                fecha=f_op,
                sucursal_id=suc.id,
                asesor_id=tecnico.id,
                origen_venta=OrigenVenta.PASILLO.value,
                estado=EstadoVenta.CUADRADA.value,
                total_promo_usd=Decimal("200.00"),
                total_regular_usd=Decimal("230.00"),
                creado_por_id=tecnico.id,
            )
            bd.add(v_tec)
            bd.flush()
            bd.add(
                VentaDetalle(
                    venta_id=v_tec.id,
                    articulo_id=art_prod.id,
                    descripcion="Laptop vendida por técnico",
                    cantidad=1,
                    precio_promo_usd=Decimal("200.00"),
                    precio_regular_usd=Decimal("230.00"),
                    costo_total_snapshot_usd=Decimal("120.00"),
                )
            )

            # 1 venta cerrada por el asesor ($300 Promo / $345 Regular -> 5% = $15.00)
            v_ase = Venta(
                numero_venta=f"VT-ASE-{suf}",
                fecha=f_op,
                sucursal_id=suc.id,
                asesor_id=asesor.id,
                origen_venta=OrigenVenta.PASILLO.value,
                estado=EstadoVenta.CUADRADA.value,
                total_promo_usd=Decimal("300.00"),
                total_regular_usd=Decimal("345.00"),
                creado_por_id=asesor.id,
            )
            bd.add(v_ase)
            bd.flush()
            bd.add(
                VentaDetalle(
                    venta_id=v_ase.id,
                    articulo_id=art_prod.id,
                    descripcion="Laptop vendida por asesor",
                    cantidad=1,
                    precio_promo_usd=Decimal("300.00"),
                    precio_regular_usd=Decimal("345.00"),
                    costo_total_snapshot_usd=Decimal("150.00"),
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

        # 1. Consultar Pestaña Técnicos filtrada por tecnico_id: ST $45 + Prep $5 + Ventas $4 = $54.00
        r_tec = client.get(
            f"/api/comisiones/quincenal/tecnicos?fecha_desde={f_ini}&fecha_hasta={f_fin}&tecnico_id={tecnico_id}&estado_pago=PENDIENTE_PAGO",
            headers=hdr,
        )
        assert r_tec.status_code == 200, r_tec.text
        dt = r_tec.json()
        assert len(dt["por_tecnico"]) == 1
        fila_t = dt["por_tecnico"][0]
        assert fila_t["tecnico_id"] == tecnico_id
        assert fila_t["comision_servicio_tecnico_usd"] == 45.0
        assert fila_t["comision_preparacion_usd"] == 5.0
        assert fila_t["comision_ventas_usd"] == 4.0
        assert fila_t["total_a_pagar_usd"] == 54.0

        # 2. Consultar Pestaña Asesores filtrada por asesor_id: Ventas $15 + ST $4.50 = $19.50
        r_ase = client.get(
            f"/api/comisiones/quincenal/asesores?fecha_desde={f_ini}&fecha_hasta={f_fin}&asesor_id={asesor_id}&estado_pago=PENDIENTE_PAGO",
            headers=hdr,
        )
        assert r_ase.status_code == 200, r_ase.text
        da = r_ase.json()
        assert len(da["por_asesor"]) == 1
        fila_a = da["por_asesor"][0]
        assert fila_a["asesor_id"] == asesor_id
        assert fila_a["comision_ventas_usd"] == 15.0
        assert fila_a["comision_servicio_tecnico_usd"] == 4.5
        assert fila_a["total_a_pagar_usd"] == 19.5

        # 3. Exportar Excel (ASESORES y TECNICOS) -> 200 OK y 2 pestañas válidas
        for tipo_exp, emp_f in [("ASESORES", asesor_id), ("TECNICOS", tecnico_id)]:
            r_xl = client.get(
                f"/api/comisiones/quincenal/exportar-excel?tipo={tipo_exp}&fecha_desde={f_ini}&fecha_hasta={f_fin}&empleado_id={emp_f}",
                headers=hdr,
            )
            assert r_xl.status_code == 200, r_xl.text
            wb = load_workbook(BytesIO(r_xl.content))
            assert wb.sheetnames == ["Resumen_Pago", "Detalle_Quincena"]

        # 4. Marcar pagada la quincena del técnico -> Balance $0.00 y ya no sale pendiente
        r_pag = client.post(
            "/api/comisiones/quincenal/marcar-pagadas",
            json={
                "tipo": "TECNICOS",
                "fecha_desde": f_ini.isoformat(),
                "fecha_hasta": f_fin.isoformat(),
                "empleado_id": tecnico_id,
                "caja_origen_id": caja_id,
                "referencia": f"REF-UNIF-{suf}",
            },
            headers=hdr,
        )
        assert r_pag.status_code == 201, r_pag.text
        assert r_pag.json()["monto_total_usd"] == 54.0
        _verificar_balance_cuadrado(client, hdr)

        # Ya no sale en PENDIENTE_PAGO
        r_tec_post = client.get(
            f"/api/comisiones/quincenal/tecnicos?fecha_desde={f_ini}&fecha_hasta={f_fin}&tecnico_id={tecnico_id}&estado_pago=PENDIENTE_PAGO",
            headers=hdr,
        )
        assert r_tec_post.status_code == 200
        assert r_tec_post.json()["por_tecnico"] == []

        # Reintentar pago -> 409 Conflict
        r_dup = client.post(
            "/api/comisiones/quincenal/marcar-pagadas",
            json={
                "tipo": "TECNICOS",
                "fecha_desde": f_ini.isoformat(),
                "fecha_hasta": f_fin.isoformat(),
                "empleado_id": tecnico_id,
                "caja_origen_id": caja_id,
                "referencia": f"REF-DUP-{suf}",
            },
            headers=hdr,
        )
        assert r_dup.status_code == 409, r_dup.text


def test_respaldo_historial_estados_y_advertencia_tarifa_cero() -> None:
    """
    Verifica que:
    1. Preparaciones registradas solo en historial_estados_equipo (carga masiva) se capturan por nombre en nota_tecnica
       incluso si el equipo ya fue VENDIDO.
    2. Si la tarifa por preparación está en $0.00, NO se ocultan silenciosamente y se devuelve advertencia visible.
    """
    from datetime import datetime, timezone
    from app.modelos_logistica import HistorialEstadoEquipo

    suf = uuid.uuid4().hex[:6].upper()
    f_ini = date(2026, 8, 1)
    f_fin = date(2026, 8, 15)

    with TestClient(app) as client:
        hdr = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")

        bd = SesionLocal()
        try:
            suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
            assert suc is not None
            dir_u = bd.query(Usuario).filter(Usuario.rol == RolUsuario.DIRECCION.value).first()
            assert dir_u is not None

            andrew = Usuario(
                nombre=f"Andrew {suf}",
                correo=None,
                clave_hash="",
                rol=RolUsuario.TECNICO.value,
                sucursal_id=suc.id,
                activo=True,
            )
            bd.add(andrew)
            bd.flush()

            eq_vendido = Equipo(
                serial=f"SN-HIST-{suf}",
                marca="Lenovo",
                modelo="ThinkPad Yoga 370",
                ubicacion_id=suc.id,
                estado=EstadoEquipo.VENDIDO.value,
                sub_almacen="PRODUCTO_TERMINADO",
                costo_compra_usd=Decimal("100.00"),
            )
            bd.add(eq_vendido)
            bd.flush()

            bd.add(
                HistorialEstadoEquipo(
                    equipo_id=eq_vendido.id,
                    usuario_id=dir_u.id,
                    estado_anterior="POR_PREPARAR",
                    estado_nuevo="LISTO",
                    nota_tecnica=f"Carga masiva (lote.xlsx) · Técnico: Andrew {suf}",
                    fecha=datetime(2026, 8, 10, 15, 0, tzinfo=timezone.utc),
                )
            )
            andrew_id = andrew.id
            bd.commit()
        finally:
            bd.close()

        # Configurar tarifa en $0.00 -> debe mostrar el equipo Y advertencia visible (no ocultar)
        r_t0 = client.put(
            "/api/comisiones/quincenal/tarifa-preparacion",
            json={"tarifa_preparacion_usd": 0.0},
            headers=hdr,
        )
        assert r_t0.status_code == 200, r_t0.text

        r_rep0 = client.get(
            f"/api/comisiones/quincenal/tecnicos?fecha_desde={f_ini}&fecha_hasta={f_fin}&tecnico_id={andrew_id}",
            headers=hdr,
        )
        assert r_rep0.status_code == 200, r_rep0.text
        d0 = r_rep0.json()
        assert len(d0["por_tecnico"]) == 1
        assert d0["equipos_con_tarifa_cero"] == 1
        assert len(d0["advertencias"]) >= 1

        # Restaurar tarifa en $1.00 -> suma $1.00 correctamente y sin advertencias
        r_t1 = client.put(
            "/api/comisiones/quincenal/tarifa-preparacion",
            json={"tarifa_preparacion_usd": 1.0},
            headers=hdr,
        )
        assert r_t1.status_code == 200, r_t1.text

        r_rep1 = client.get(
            f"/api/comisiones/quincenal/tecnicos?fecha_desde={f_ini}&fecha_hasta={f_fin}&tecnico_id={andrew_id}",
            headers=hdr,
        )
        assert r_rep1.status_code == 200, r_rep1.text
        d1 = r_rep1.json()
        assert d1["por_tecnico"][0]["comision_preparacion_usd"] == 1.0
        assert d1["equipos_con_tarifa_cero"] == 0
