from __future__ import annotations

from datetime import date
from decimal import Decimal
import uuid

from fastapi.testclient import TestClient

from app.base_datos import SesionLocal
from app.main import app
from app.modelos import (
    CatalogoArticulo,
    ModalidadPersonal,
    RolUsuario,
    Sucursal,
    TipoArticulo,
    Usuario,
)
from app.modelos_finanzas import (
    EstadoVenta,
    InstrumentoFinanciero,
    OrigenVenta,
    Venta,
    VentaDetalle,
)
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    MovimientoInventario,
    SubAlmacenGuaparo,
    TipoMovimientoInventario,
)
from app.seguridad import generar_hash_clave


def _login(client: TestClient, usuario: str, clave: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"usuario": usuario, "clave": clave})
    assert r.status_code == 200, r.text
    data = r.json()
    tok = data.get("access_token") or data.get("token_acceso")
    return {"Authorization": f"Bearer {tok}"}


def test_records_equipos_exclusivos_sin_componentes_y_rbac() -> None:
    suf = uuid.uuid4().hex[:6].upper()
    hoy = date.today()

    with TestClient(app) as client:
        hdr_dir = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")

        bd = SesionLocal()
        try:
            tienda = (
                bd.query(Sucursal)
                .filter(Sucursal.nombre.ilike("%Local%"))
                .order_by(Sucursal.id.asc())
                .first()
            ) or bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
            assert tienda is not None

            # Usuarios de prueba
            u_mix = Usuario(
                nombre=f"Asesor Mixto {suf}",
                usuario=f"as_mix_{suf.lower()}",
                correo=f"as_mix_{suf.lower()}@alfa.test",
                clave_hash=generar_hash_clave("Clave123!"),
                rol=RolUsuario.ASESORA.value,
                modalidad=ModalidadPersonal.PRESENCIAL.value,
                sucursal_id=tienda.id,
                tiene_acceso=True,
                activo=True,
                debe_cambiar_clave=False,
            )
            u_comp = Usuario(
                nombre=f"Asesor SoloComp {suf}",
                usuario=f"as_comp_{suf.lower()}",
                correo=f"as_comp_{suf.lower()}@alfa.test",
                clave_hash=generar_hash_clave("Clave123!"),
                rol=RolUsuario.ASESORA.value,
                modalidad=ModalidadPersonal.PRESENCIAL.value,
                sucursal_id=tienda.id,
                tiene_acceso=True,
                activo=True,
                debe_cambiar_clave=False,
            )
            u_online = Usuario(
                nombre=f"Asesor Online {suf}",
                usuario=f"as_onl_{suf.lower()}",
                correo=f"as_onl_{suf.lower()}@alfa.test",
                clave_hash=generar_hash_clave("Clave123!"),
                rol=RolUsuario.ASESORA.value,
                modalidad=ModalidadPersonal.ONLINE.value,
                sucursal_id=tienda.id,
                tiene_acceso=True,
                activo=True,
                debe_cambiar_clave=False,
            )
            u_lider = Usuario(
                nombre=f"Lider Rec {suf}",
                usuario=f"lid_rec_{suf.lower()}",
                correo=f"lid_rec_{suf.lower()}@alfa.test",
                clave_hash=generar_hash_clave("Clave123!"),
                rol=RolUsuario.LIDER_VENTAS.value,
                modalidad=ModalidadPersonal.PRESENCIAL.value,
                sucursal_id=tienda.id,
                tiene_acceso=True,
                activo=True,
                debe_cambiar_clave=False,
            )
            u_admin = Usuario(
                nombre=f"Admin Rec {suf}",
                usuario=f"adm_rec_{suf.lower()}",
                correo=f"adm_rec_{suf.lower()}@alfa.test",
                clave_hash=generar_hash_clave("Clave123!"),
                rol=RolUsuario.ADMINISTRACION.value,
                modalidad=ModalidadPersonal.PRESENCIAL.value,
                sucursal_id=tienda.id,
                tiene_acceso=True,
                activo=True,
                debe_cambiar_clave=False,
            )
            u_director = Usuario(
                nombre=f"Director Rec {suf}",
                usuario=f"dir_rec_{suf.lower()}",
                correo=f"dir_rec_{suf.lower()}@alfa.test",
                clave_hash=generar_hash_clave("Clave123!"),
                rol=RolUsuario.DIRECTOR.value,
                modalidad=ModalidadPersonal.PRESENCIAL.value,
                sucursal_id=tienda.id,
                tiene_acceso=True,
                activo=True,
                debe_cambiar_clave=False,
            )
            bd.add_all([u_mix, u_comp, u_online, u_lider, u_admin, u_director])
            bd.flush()

            # Artículos de componentes (RAM, Cargador, Disco)
            art_ram = CatalogoArticulo(
                sku=f"RAM-TEST-{suf}",
                descripcion="Memoria RAM 8GB DDR4",
                tipo=TipoArticulo.COMPONENTE.value,
                categoria="RAM",
                activo=True,
            )
            art_chg = CatalogoArticulo(
                sku=f"CHG-TEST-{suf}",
                descripcion="Cargador Dell Punta Gruesa",
                tipo=TipoArticulo.COMPONENTE.value,
                categoria="CARGADOR",
                activo=True,
            )
            art_ssd = CatalogoArticulo(
                sku=f"SSD-TEST-{suf}",
                descripcion="Disco SSD 256GB",
                tipo=TipoArticulo.COMPONENTE.value,
                categoria="DISCO",
                activo=True,
            )
            bd.add_all([art_ram, art_chg, art_ssd])
            bd.flush()

            # 4 equipos físicos (1 vendido mixto, 1 anulado, 1 devuelto, 1 para Pre-Nota online)
            eq_mix = Equipo(
                serial=f"SN-MIX-{suf}",
                marca="DELL",
                modelo="LATITUDE 5310",
                categoria="Laptop",
                ubicacion_id=tienda.id,
                sub_almacen=SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
                estado=EstadoEquipo.VENDIDO.value,
                costo_compra_usd=Decimal("120.00"),
                precio_promo_usd=Decimal("280.00"),
            )
            eq_anul = Equipo(
                serial=f"SN-ANUL-{suf}",
                marca="LENOVO",
                modelo="YOGA 260",
                categoria="Laptop",
                ubicacion_id=tienda.id,
                sub_almacen=SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
                estado=EstadoEquipo.LISTO.value,
                costo_compra_usd=Decimal("70.00"),
                precio_promo_usd=Decimal("200.00"),
            )
            eq_dev = Equipo(
                serial=f"SN-DEV-{suf}",
                marca="LENOVO",
                modelo="YOGA 370",
                categoria="Laptop",
                ubicacion_id=tienda.id,
                sub_almacen=SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
                estado=EstadoEquipo.LISTO.value,
                costo_compra_usd=Decimal("80.00"),
                precio_promo_usd=Decimal("240.00"),
            )
            eq_pn = Equipo(
                serial=f"SN-PN-{suf}",
                marca="DELL",
                modelo="LATITUDE 3400",
                categoria="Laptop",
                ubicacion_id=tienda.id,
                sub_almacen=SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
                estado=EstadoEquipo.LISTO.value,
                costo_compra_usd=Decimal("95.00"),
                precio_promo_usd=Decimal("260.00"),
            )
            bd.add_all([eq_mix, eq_anul, eq_dev, eq_pn])
            bd.flush()

            # Caso 1: Venta mixta (1 laptop + 1 RAM + 1 cargador) -> debe sumar 1 equipo y 2 componentes
            v_mix = Venta(
                numero_venta=f"N-MIX-{suf}",
                sucursal_id=tienda.id,
                fecha=hoy,
                asesor_id=u_mix.id,
                origen_venta=OrigenVenta.PASILLO.value,
                estado=EstadoVenta.CUADRADA.value,
                total_promo_usd=Decimal("325.00"),
                total_regular_usd=Decimal("325.00"),
                creado_por_id=u_mix.id,
            )
            bd.add(v_mix)
            bd.flush()
            bd.add_all(
                [
                    VentaDetalle(
                        venta_id=v_mix.id,
                        equipo_id=eq_mix.id,
                        descripcion="DELL LATITUDE 5310",
                        cantidad=1,
                        precio_promo_usd=Decimal("280.00"),
                        precio_regular_usd=Decimal("280.00"),
                    ),
                    VentaDetalle(
                        venta_id=v_mix.id,
                        articulo_id=art_ram.id,
                        descripcion="RAM 8GB",
                        cantidad=1,
                        precio_promo_usd=Decimal("25.00"),
                        precio_regular_usd=Decimal("25.00"),
                    ),
                    VentaDetalle(
                        venta_id=v_mix.id,
                        articulo_id=art_chg.id,
                        descripcion="Cargador Dell",
                        cantidad=1,
                        precio_promo_usd=Decimal("20.00"),
                        precio_regular_usd=Decimal("20.00"),
                    ),
                ]
            )

            # Caso 2: Venta de solo componentes (2 cargadores + 1 disco) -> debe sumar 0 equipos y 3 componentes
            v_comp = Venta(
                numero_venta=f"N-CMP-{suf}",
                sucursal_id=tienda.id,
                fecha=hoy,
                asesor_id=u_comp.id,
                origen_venta=OrigenVenta.PASILLO.value,
                estado=EstadoVenta.CUADRADA.value,
                total_promo_usd=Decimal("80.00"),
                total_regular_usd=Decimal("80.00"),
                creado_por_id=u_comp.id,
            )
            bd.add(v_comp)
            bd.flush()
            bd.add_all(
                [
                    VentaDetalle(
                        venta_id=v_comp.id,
                        articulo_id=art_chg.id,
                        descripcion="Cargador Dell",
                        cantidad=2,
                        precio_promo_usd=Decimal("20.00"),
                        precio_regular_usd=Decimal("20.00"),
                    ),
                    VentaDetalle(
                        venta_id=v_comp.id,
                        articulo_id=art_ssd.id,
                        descripcion="SSD 256GB",
                        cantidad=1,
                        precio_promo_usd=Decimal("40.00"),
                        precio_regular_usd=Decimal("40.00"),
                    ),
                ]
            )

            # Caso 3: Ventas de laptop ANULADA y DEVUELTA para u_mix -> NO suman al neto, suman 2 a devoluciones_equipos
            v_anul = Venta(
                numero_venta=f"N-ANU-{suf}",
                sucursal_id=tienda.id,
                fecha=hoy,
                asesor_id=u_mix.id,
                origen_venta=OrigenVenta.PASILLO.value,
                estado=EstadoVenta.ANULADA.value,
                total_promo_usd=Decimal("200.00"),
                total_regular_usd=Decimal("200.00"),
                creado_por_id=u_mix.id,
            )
            v_dev = Venta(
                numero_venta=f"N-DEV-{suf}",
                sucursal_id=tienda.id,
                fecha=hoy,
                asesor_id=u_mix.id,
                origen_venta=OrigenVenta.LEAD.value,
                estado=EstadoVenta.DEVUELTA.value,
                total_promo_usd=Decimal("240.00"),
                total_regular_usd=Decimal("240.00"),
                creado_por_id=u_mix.id,
            )
            bd.add_all([v_anul, v_dev])
            bd.flush()
            bd.add_all(
                [
                    VentaDetalle(
                        venta_id=v_anul.id,
                        equipo_id=eq_anul.id,
                        descripcion="YOGA 260",
                        cantidad=1,
                        precio_promo_usd=Decimal("200.00"),
                        precio_regular_usd=Decimal("200.00"),
                    ),
                    VentaDetalle(
                        venta_id=v_dev.id,
                        equipo_id=eq_dev.id,
                        descripcion="YOGA 370",
                        cantidad=1,
                        precio_promo_usd=Decimal("240.00"),
                        precio_regular_usd=Decimal("240.00"),
                    ),
                ]
            )

            inst_usd = (
                bd.query(InstrumentoFinanciero)
                .filter(InstrumentoFinanciero.moneda == "USD", InstrumentoFinanciero.activo.is_(True))
                .first()
            )
            assert inst_usd is not None
            bd.commit()

            tienda_id = tienda.id
            u_mix_id = u_mix.id
            u_comp_id = u_comp.id
            u_online_id = u_online.id
            eq_pn_id = eq_pn.id
            inst_usd_id = inst_usd.id
            usr_online = u_online.usuario
            usr_lider = u_lider.usuario
            usr_admin = u_admin.usuario
            usr_director = u_director.usuario
            usr_mix = u_mix.usuario
        finally:
            bd.close()

        # Caso 4: Venta real cerrada desde Pre-Nota Online atribuida a u_online (LEAD)
        hdr_online = _login(client, usr_online, "Clave123!")
        r_pn = client.post(
            "/api/pre-notas",
            headers=hdr_online,
            json={
                "sucursal_destino_id": tienda_id,
                "cliente_nombre": f"Cliente Record {suf}",
                "cliente_cedula": f"V-223344{suf[:2]}",
                "cliente_telefono": "04141234567",
                "modelo_ofrecido": "DELL LATITUDE 3400",
                "precio_ofrecido_usd": 260.0,
                "origen_venta": "LEAD",
            },
        )
        assert r_pn.status_code == 201, r_pn.text
        pn_id = r_pn.json()["id"]

        r_vta_pn = client.post(
            "/api/ventas",
            headers=hdr_dir,
            json={
                "sucursal_id": tienda_id,
                "pre_nota_id": pn_id,
                "origen_venta": "LEAD",
                "canal_visita": "WhatsApp",
                "entrega": "Tienda",
                "sin_cargador": True,
                "items": [{"equipo_id": eq_pn_id, "cantidad": 1, "precio_pactado_usd": 260.0}],
                "pagos": [{"instrumento_id": inst_usd_id, "monto_moneda_origen": 260.0, "referencia": f"REF-{suf}"}],
            },
        )
        assert r_vta_pn.status_code == 201, r_vta_pn.text

        # Validar permisos: LIDER_VENTAS, ADMINISTRACION, DIRECTOR y DIRECCION -> 200 OK
        hdr_lider = _login(client, usr_lider, "Clave123!")
        hdr_admin = _login(client, usr_admin, "Clave123!")
        hdr_director = _login(client, usr_director, "Clave123!")
        hdr_asesor = _login(client, usr_mix, "Clave123!")

        qs = f"?fecha_desde={hoy.isoformat()}&fecha_hasta={hoy.isoformat()}"
        for hdr in (hdr_lider, hdr_admin, hdr_director, hdr_dir):
            resp = client.get(f"/api/ventas/records-asesores{qs}", headers=hdr)
            assert resp.status_code == 200, resp.text

        # Asesor regular sin permiso de panel_lider recibe 403
        r_forb = client.get(f"/api/ventas/records-asesores{qs}", headers=hdr_asesor)
        assert r_forb.status_code == 403, r_forb.text

        # Verificar conteos exactos desde la respuesta del Líder de Ventas
        data = client.get(f"/api/ventas/records-asesores{qs}", headers=hdr_lider).json()
        por_id = {a["asesor_id"]: a for a in data["asesores"]}

        # 1) Asesor Mixto: 1 laptop + 1 RAM + 1 cargador (+ 1 anulada + 1 devuelta) -> exactamente 1 equipo
        a_mix = por_id[u_mix_id]
        assert a_mix["equipos_vendidos"] == 1
        assert a_mix["equipos_pasillo"] == 1
        assert a_mix["equipos_lead"] == 0
        assert a_mix["componentes_accesorios_vendidos"] == 2
        assert a_mix["devoluciones_equipos"] == 2
        assert len(a_mix["equipos_detalle"]) == 1
        assert a_mix["equipos_detalle"][0]["serial"] == f"SN-MIX-{suf}"

        # 2) Asesor Solo Componentes: 2 cargadores + 1 disco -> 0 equipos
        a_comp = por_id[u_comp_id]
        assert a_comp["equipos_vendidos"] == 0
        assert a_comp["componentes_accesorios_vendidos"] == 3
        assert len(a_comp["equipos_detalle"]) == 0

        # 3) Asesor Online (Pre-Nota): 1 equipo en Lead
        a_onl = por_id[u_online_id]
        assert a_onl["equipos_vendidos"] == 1
        assert a_onl["equipos_lead"] == 1
        assert a_onl["equipos_pasillo"] == 0
        assert a_onl["equipos_detalle"][0]["serial"] == f"SN-PN-{suf}"

        # 4) Exportación Excel -> 200 OK y archivo válido
        r_xlsx = client.get(f"/api/ventas/records-asesores/excel{qs}", headers=hdr_lider)
        assert r_xlsx.status_code == 200
        assert r_xlsx.content[:2] == b"PK"
