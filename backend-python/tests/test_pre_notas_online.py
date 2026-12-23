from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid

from fastapi.testclient import TestClient

from app.base_datos import SesionLocal
from app.main import app
from app.modelos import ModalidadPersonal, RolUsuario, Sucursal, Usuario
from app.modelos_finanzas import InstrumentoFinanciero
from app.modelos_logistica import Equipo, EstadoEquipo, SubAlmacenGuaparo
from app.modelos_prenotas import PreNotaVenta
from app.seguridad import generar_hash_clave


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
    assert abs(act - (pas + pat)) <= Decimal("0.01"), f"Balance descuadrado: Act={act}, Pas+Pat={pas + pat}"


def test_flujo_completo_prenotas_online_48h_pos_comision_y_rbac() -> None:
    suf = uuid.uuid4().hex[:6].upper()
    with TestClient(app) as client:
        hdr_admin = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")

        # 1. Preparar usuarios de prueba (Asesor Online, Líder de Ventas, Director) + equipo físico LISTO + instrumento POS
        bd = SesionLocal()
        try:
            tienda = (
                bd.query(Sucursal)
                .filter(Sucursal.nombre.ilike("%Local%"))
                .order_by(Sucursal.id.asc())
                .first()
            ) or bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
            assert tienda is not None

            u_asesora = Usuario(
                nombre=f"Asesora Online {suf}",
                usuario=f"asesora_on_{suf.lower()}",
                correo=f"asesora_on_{suf.lower()}@alfa.test",
                clave_hash=generar_hash_clave("Clave123!"),
                rol=RolUsuario.ASESORA.value,
                modalidad=ModalidadPersonal.ONLINE.value,
                sucursal_id=tienda.id,
                tiene_acceso=True,
                activo=True,
                debe_cambiar_clave=False,
                comision_pasillo_pct=Decimal("1.00"),
                comision_leads_pct=Decimal("8.00"),
            )
            u_lider = Usuario(
                nombre=f"Lider Ventas {suf}",
                usuario=f"lider_v_{suf.lower()}",
                correo=f"lider_v_{suf.lower()}@alfa.test",
                clave_hash=generar_hash_clave("Clave123!"),
                rol=RolUsuario.LIDER_VENTAS.value,
                modalidad=ModalidadPersonal.PRESENCIAL.value,
                sucursal_id=tienda.id,
                tiene_acceso=True,
                activo=True,
                debe_cambiar_clave=False,
            )
            u_director = Usuario(
                nombre=f"Director {suf}",
                usuario=f"director_{suf.lower()}",
                correo=f"director_{suf.lower()}@alfa.test",
                clave_hash=generar_hash_clave("Clave123!"),
                rol=RolUsuario.DIRECTOR.value,
                modalidad=ModalidadPersonal.PRESENCIAL.value,
                sucursal_id=tienda.id,
                tiene_acceso=True,
                activo=True,
                debe_cambiar_clave=False,
            )
            bd.add_all([u_asesora, u_lider, u_director])
            bd.flush()

            eq_fisico = Equipo(
                serial=f"PN-SN-{suf}",
                marca="Dell",
                modelo="Latitude 5420",
                procesador="Intel Core i5 11va",
                configuracion="16GB RAM / 256GB SSD",
                ubicacion_id=tienda.id,
                sub_almacen=SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
                estado=EstadoEquipo.LISTO.value,
                costo_compra_usd=Decimal("200.00"),
                primer_costo_usd=Decimal("200.00"),
                costo_base_usd=Decimal("200.00"),
                costo_final_usd=Decimal("200.00"),
                precio_promo_usd=Decimal("360.00"),
            )
            bd.add(eq_fisico)
            bd.flush()

            inst_pos = (
                bd.query(InstrumentoFinanciero)
                .filter(
                    InstrumentoFinanciero.activo.is_(True),
                    InstrumentoFinanciero.visible_en_pos.is_(True),
                    InstrumentoFinanciero.moneda == "USD",
                    InstrumentoFinanciero.tipo_instrumento != "PARTE_PAGO",
                )
                .order_by(InstrumentoFinanciero.id.asc())
                .first()
            )
            if inst_pos is None:
                inst_pos = (
                    bd.query(InstrumentoFinanciero)
                    .filter(InstrumentoFinanciero.activo.is_(True), InstrumentoFinanciero.moneda == "USD")
                    .first()
                )
                assert inst_pos is not None
                inst_pos.visible_en_pos = True
                inst_pos.sedes_permitidas_pos = None
                inst_pos.requiere_referencia = False
                inst_pos.requiere_titular = False
                inst_pos.requiere_orden_cashea = False
            else:
                inst_pos.sedes_permitidas_pos = None
                inst_pos.requiere_referencia = False
                inst_pos.requiere_titular = False
                inst_pos.requiere_orden_cashea = False

            bd.commit()
            tienda_id = tienda.id
            asesora_id = u_asesora.id
            asesora_user = u_asesora.usuario
            lider_user = u_lider.usuario
            director_user = u_director.usuario
            eq_id = eq_fisico.id
            inst_id = inst_pos.id
        finally:
            bd.close()

        hdr_asesora = _login(client, asesora_user, "Clave123!")
        hdr_lider = _login(client, lider_user, "Clave123!")
        hdr_director = _login(client, director_user, "Clave123!")

        # 2. Catálogo online disponible NO expone costos ni márgenes
        r_cat = client.get("/api/pre-notas/catalogo-disponible", headers=hdr_asesora)
        assert r_cat.status_code == 200, r_cat.text
        for item_c in r_cat.json()["items"]:
            assert "costo" not in str(item_c).lower()

        # 3. Asesora Online crea Pre-Nota y sube foto de cédula
        r_cr = client.post(
            "/api/pre-notas",
            headers=hdr_asesora,
            json={
                "sucursal_destino_id": tienda_id,
                "cliente_nombre": f"Cliente Lead {suf}",
                "cliente_cedula": f"V-2099{suf[:4]}",
                "cliente_telefono": "04141234567",
                "modelo_ofrecido": "Lenovo ThinkPad T495",
                "precio_ofrecido_usd": 325.00,
                "pagos_estimados": [
                    {"instrumento_id": inst_id, "metodo": "Zelle", "monto_usd": 200.00, "referencia": "ZEL-001"},
                    {"metodo": "Efectivo USD", "monto_usd": 125.00, "referencia": ""},
                ],
                "observaciones_online": "Retira hoy en la tarde",
            },
        )
        assert r_cr.status_code == 201, r_cr.text
        pn = r_cr.json()
        pn_id = pn["id"]
        assert pn["codigo"].startswith("PN-")
        assert pn["estado"] == "PENDIENTE"
        assert len(pn["pagos_estimados"]) == 2
        assert pn["pagos_estimados"][0]["monto_usd"] == 200.0
        assert pn["pagos_estimados"][1]["monto_usd"] == 125.0
        assert "Zelle ($200.00)" in pn["forma_pago_estimada"]
        assert pn["modelo_ofrecido_original"] == "Lenovo ThinkPad T495"
        assert pn["precio_ofrecido_original_usd"] == 325.0

        # Subir foto de cédula (multipart)
        r_foto = client.post(
            f"/api/pre-notas/{pn_id}/foto-cedula",
            headers=hdr_asesora,
            files={"archivo": ("cedula.jpg", b"\xff\xd8\xff\xe0FAKEJPEGDATA", "image/jpeg")},
        )
        assert r_foto.status_code == 200, r_foto.text
        assert r_foto.json()["tiene_foto_cedula"] is True
        assert r_foto.json()["foto_cedula_firmada_url"] is not None

        # 4. Edición por Asesora Online: oferta original permanece intacta y se audita en pre_nota_historial
        r_ed = client.patch(
            f"/api/pre-notas/{pn_id}",
            headers=hdr_asesora,
            json={
                "modelo_ofrecido_actual": "Lenovo ThinkPad T495 16GB",
                "precio_ofrecido_actual_usd": 340.00,
                "motivo": "Cliente pidió upgrade a 16GB",
            },
        )
        assert r_ed.status_code == 200, r_ed.text
        pn_ed = r_ed.json()
        assert pn_ed["modelo_ofrecido_original"] == "Lenovo ThinkPad T495"
        assert pn_ed["precio_ofrecido_original_usd"] == 325.0
        assert pn_ed["modelo_ofrecido_actual"] == "Lenovo ThinkPad T495 16GB"
        assert pn_ed["precio_ofrecido_actual_usd"] == 340.0
        assert any(h["evento"] == "EDICION_ONLINE" for h in pn_ed["historial"])

        # 5. Simular vencimiento > 48 horas -> rechazo 422 en POS y registro VENCIMIENTO_AUTO_48H
        bd = SesionLocal()
        try:
            pn_db = bd.query(PreNotaVenta).filter(PreNotaVenta.id == pn_id).first()
            assert pn_db is not None
            pn_db.vence_en = datetime.now(timezone.utc) - timedelta(hours=2)
            bd.commit()
        finally:
            bd.close()

        r_vta_venc = client.post(
            "/api/ventas",
            headers=hdr_admin,
            json={
                "sucursal_id": tienda_id,
                "pre_nota_id": pn_id,
                "motivo_cambio_tienda": "Cambio a Dell 5420",
                "items": [{"equipo_id": eq_id, "cantidad": 1}],
                "pagos": [{"instrumento_id": inst_id, "monto_moneda_origen": 360.00}],
            },
        )
        assert r_vta_venc.status_code == 422, r_vta_venc.text
        assert "venció automáticamente" in r_vta_venc.json()["detail"].lower()

        # Verificar evento VENCIMIENTO_AUTO_48H
        r_hist1 = client.get(f"/api/pre-notas/{pn_id}/historial", headers=hdr_lider)
        assert r_hist1.status_code == 200
        assert r_hist1.json()["estado"] == "VENCIDA"
        assert any(h["evento"] == "VENCIMIENTO_AUTO_48H" for h in r_hist1.json()["historial"])

        # 6. Permisos: Asesora NO puede ver auditoría global ni reactivar vigencia (403)
        assert client.get("/api/pre-notas/auditoria", headers=hdr_asesora).status_code == 403
        assert (
            client.patch(
                f"/api/pre-notas/{pn_id}/vigencia",
                headers=hdr_asesora,
                json={"accion": "REACTIVAR", "motivo": "Intento no autorizado"},
            ).status_code
            == 403
        )

        # Líder de Ventas reactiva (+48h) manualmente
        r_react = client.patch(
            f"/api/pre-notas/{pn_id}/vigencia",
            headers=hdr_lider,
            json={"accion": "REACTIVAR", "motivo": "Cliente confirmó llegada hoy"},
        )
        assert r_react.status_code == 200, r_react.text
        assert r_react.json()["estado"] == "PENDIENTE"
        assert any(h["evento"] == "REACTIVACION_MANUAL" for h in r_react.json()["historial"])

        # 7. En POS: si cambia de modelo y NO envía motivo_cambio_tienda -> 422
        r_sin_mot = client.post(
            "/api/ventas",
            headers=hdr_admin,
            json={
                "sucursal_id": tienda_id,
                "pre_nota_id": pn_id,
                "items": [{"equipo_id": eq_id, "cantidad": 1}],
                "pagos": [{"instrumento_id": inst_id, "monto_moneda_origen": 360.00}],
            },
        )
        assert r_sin_mot.status_code == 422, r_sin_mot.text

        # 8. Cierre exitoso en tienda colocando Serial real + motivo_cambio_tienda
        r_vta = client.post(
            "/api/ventas",
            headers=hdr_admin,
            json={
                "sucursal_id": tienda_id,
                "pre_nota_id": pn_id,
                "motivo_cambio_tienda": "Cliente prefirió Dell Latitude 5420 en tienda",
                "sin_cargador": True,
                "motivo_sin_cargador": "Prueba Pre-Nota",
                "items": [{"equipo_id": eq_id, "cantidad": 1}],
                "pagos": [{"instrumento_id": inst_id, "monto_moneda_origen": 360.00}],
            },
        )
        assert r_vta.status_code == 201, r_vta.text
        vta = r_vta.json()
        # Atribución automática de Lead (8%) al asesor online
        assert vta["origen_venta"] == "LEAD"
        assert vta["asesor_id"] == asesora_id

        _verificar_balance_cuadrado(client, hdr_admin)

        # 9. Verificar auditoría global para LIDER_VENTAS, ADMIN y DIRECTOR
        for hdr_sup in (hdr_lider, hdr_admin, hdr_director):
            r_aud = client.get(
                "/api/pre-notas/auditoria",
                headers=hdr_sup,
                params={"solo_con_diferencias": "true"},
            )
            assert r_aud.status_code == 200, r_aud.text
            encontrada = next((x for x in r_aud.json()["items"] if x["id"] == pn_id), None)
            assert encontrada is not None
            assert encontrada["estado"] == "COMPLETADA"
            assert encontrada["tiene_diferencia_vs_prenota"] is True
            assert encontrada["venta_id"] == vta["id"]
            assert any(h["evento"] == "COMPLETADA_EN_TIENDA" for h in encontrada["historial"])


def test_reasignacion_tienda_prenota_pos_validaciones_y_cierre() -> None:
    suf = uuid.uuid4().hex[:6].upper()
    with TestClient(app) as client:
        hdr_admin = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")

        bd = SesionLocal()
        try:
            sucs = bd.query(Sucursal).order_by(Sucursal.id.asc()).all()
            t38 = next((s for s in sucs if "T38" in (s.nombre or "").upper()), None)
            v30 = next((s for s in sucs if "V30" in (s.nombre or "").upper()), None)
            if t38 is None or v30 is None:
                tiendas = [s for s in sucs if "ALMAC" not in (s.nombre or "").upper()]
                assert len(tiendas) >= 2
                t38, v30 = tiendas[0], tiendas[1]

            u_asesora = Usuario(
                nombre=f"Asesora Reasig {suf}",
                usuario=f"as_reasig_{suf.lower()}",
                correo=f"as_reasig_{suf.lower()}@alfa.test",
                clave_hash=generar_hash_clave("Clave123!"),
                rol=RolUsuario.ASESORA.value,
                modalidad=ModalidadPersonal.ONLINE.value,
                sucursal_id=t38.id,
                tiene_acceso=True,
                activo=True,
                debe_cambiar_clave=False,
            )
            bd.add(u_asesora)
            bd.flush()

            eq_v30 = Equipo(
                serial=f"SN-REASIG-{suf}",
                marca="DELL",
                modelo="LATITUDE 5310",
                categoria="Laptop",
                ubicacion_id=v30.id,
                sub_almacen=SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
                estado=EstadoEquipo.LISTO.value,
                costo_compra_usd=Decimal("120.00"),
                costo_base_usd=Decimal("120.00"),
                costo_final_usd=Decimal("120.00"),
                valor_remanente_usd=Decimal("120.00"),
                precio_promo_usd=Decimal("280.00"),
            )
            bd.add(eq_v30)
            bd.flush()

            inst_usd = (
                bd.query(InstrumentoFinanciero)
                .filter(InstrumentoFinanciero.moneda == "USD", InstrumentoFinanciero.activo.is_(True))
                .first()
            )
            assert inst_usd is not None
            bd.commit()

            t38_id, v30_id = t38.id, v30.id
            eq_v30_id = eq_v30.id
            inst_id = inst_usd.id
            asesora_id = u_asesora.id
            usr_as = u_asesora.usuario
        finally:
            bd.close()

        hdr_as = _login(client, usr_as, "Clave123!")

        # 1. Crear Pre-Nota en Local T38 con pago estimado
        r_pn = client.post(
            "/api/pre-notas",
            headers=hdr_as,
            json={
                "sucursal_destino_id": t38_id,
                "origen_venta": "LEAD",
                "cliente_nombre": f"Cliente Reasignado {suf}",
                "cliente_cedula": f"V-259988{suf[:2]}",
                "cliente_telefono": "04149998877",
                "modelo_ofrecido": "DELL LATITUDE 5310",
                "precio_ofrecido_usd": 280.0,
                "pagos_estimados": [{"metodo": "Efectivo USD", "monto_usd": 280.0, "referencia": f"EF-{suf}"}],
            },
        )
        assert r_pn.status_code == 201, r_pn.text
        pn = r_pn.json()
        pn_id = pn["id"]
        vence_orig = pn["vence_en"]

        # 2. Rechazo 422 al intentar reasignar a la misma tienda (T38 -> T38)
        r_misma = client.patch(
            f"/api/pre-notas/{pn_id}/reasignar-tienda",
            headers=hdr_as,
            json={"nueva_sucursal_id": t38_id, "motivo_reasignacion": "SIN_STOCK_EN_TIENDA"},
        )
        assert r_misma.status_code == 422, r_misma.text

        # 3. Reasignación exitosa T38 -> V30 por EQUIPO_MALAS_CONDICIONES
        r_ok = client.patch(
            f"/api/pre-notas/{pn_id}/reasignar-tienda",
            headers=hdr_as,
            json={
                "nueva_sucursal_id": v30_id,
                "motivo_reasignacion": "EQUIPO_MALAS_CONDICIONES",
                "observacion": "Pantalla con línea en T38",
            },
        )
        assert r_ok.status_code == 200, r_ok.text
        pn_r = r_ok.json()
        assert pn_r["sucursal_destino_id"] == v30_id
        assert pn_r["asesor_online_id"] == asesora_id
        assert pn_r["vence_en"] == vence_orig
        assert pn_r["fue_reasignada"] is True
        assert len(pn_r["pagos_estimados"]) == 1
        assert any(h["evento"] == "REASIGNACION_TIENDA" for h in pn_r["historial"])

        # 4. Verificar cola POS: desapareció de T38 y aparece en V30 con fue_reasignada=True
        cola_t38 = client.get(f"/api/pre-notas/activas-pos?sucursal_id={t38_id}", headers=hdr_admin).json()["items"]
        assert all(x["id"] != pn_id for x in cola_t38)
        cola_v30 = client.get(f"/api/pre-notas/activas-pos?sucursal_id={v30_id}", headers=hdr_admin).json()["items"]
        en_v30 = next((x for x in cola_v30 if x["id"] == pn_id), None)
        assert en_v30 is not None
        assert en_v30["fue_reasignada"] is True

        # 5. Cerrar venta en la nueva tienda (V30-V31) asignando Serial y verificando Balance $0.00
        r_vta = client.post(
            "/api/ventas",
            headers=hdr_admin,
            json={
                "sucursal_id": v30_id,
                "pre_nota_id": pn_id,
                "origen_venta": "LEAD",
                "canal_visita": "WhatsApp",
                "entrega": "Tienda",
                "sin_cargador": True,
                "items": [{"equipo_id": eq_v30_id, "cantidad": 1, "precio_pactado_usd": 280.0}],
                "pagos": [{"instrumento_id": inst_id, "monto_moneda_origen": 280.0}],
            },
        )
        assert r_vta.status_code == 201, r_vta.text
        assert r_vta.json()["asesor_id"] == asesora_id
        _verificar_balance_cuadrado(client, hdr_admin)

        # 6. Rechazo 422 al intentar reasignar una Pre-Nota ya COMPLETADA
        r_comp = client.patch(
            f"/api/pre-notas/{pn_id}/reasignar-tienda",
            headers=hdr_admin,
            json={"nueva_sucursal_id": t38_id, "motivo_reasignacion": "SOLICITUD_CLIENTE"},
        )
        assert r_comp.status_code == 422, r_comp.text

        # 7. Rechazo 422 al intentar reasignar una Pre-Nota VENCIDA (>48h)
        r_pn2 = client.post(
            "/api/pre-notas",
            headers=hdr_as,
            json={
                "sucursal_destino_id": t38_id,
                "cliente_nombre": f"Cliente Vencido {suf}",
                "cliente_cedula": f"V-259977{suf[:2]}",
                "cliente_telefono": "04140001122",
                "modelo_ofrecido": "DELL LATITUDE 5310",
                "precio_ofrecido_usd": 280.0,
            },
        )
        assert r_pn2.status_code == 201, r_pn2.text
        pn2_id = r_pn2.json()["id"]
        bd2 = SesionLocal()
        try:
            obj2 = bd2.query(PreNotaVenta).filter(PreNotaVenta.id == pn2_id).first()
            obj2.vence_en = datetime.now(timezone.utc) - timedelta(hours=2)
            bd2.commit()
        finally:
            bd2.close()

        r_venc = client.patch(
            f"/api/pre-notas/{pn2_id}/reasignar-tienda",
            headers=hdr_as,
            json={"nueva_sucursal_id": v30_id, "motivo_reasignacion": "SIN_STOCK_EN_TIENDA"},
        )
        assert r_venc.status_code == 422, r_venc.text


def test_prenota_multi_equipo_pos_records_y_validaciones_422() -> None:
    suf = uuid.uuid4().hex[:6].upper()
    with TestClient(app) as client:
        hdr_admin = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")

        bd = SesionLocal()
        try:
            tienda = (
                bd.query(Sucursal)
                .filter(Sucursal.nombre.ilike("%Local%"))
                .order_by(Sucursal.id.asc())
                .first()
            ) or bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
            assert tienda is not None

            u_asesora = Usuario(
                nombre=f"Asesora Multi {suf}",
                usuario=f"as_multi_{suf.lower()}",
                correo=f"as_multi_{suf.lower()}@alfa.test",
                clave_hash=generar_hash_clave("Clave123!"),
                rol=RolUsuario.ASESORA.value,
                modalidad=ModalidadPersonal.ONLINE.value,
                sucursal_id=tienda.id,
                tiene_acceso=True,
                activo=True,
                debe_cambiar_clave=False,
                comision_pasillo_pct=Decimal("1.00"),
                comision_leads_pct=Decimal("8.00"),
            )
            bd.add(u_asesora)
            bd.flush()

            eq1 = Equipo(
                serial=f"MULTI-Y1-{suf}",
                marca="LENOVO",
                modelo="THINKPAD YOGA 11E",
                procesador="Intel Celeron",
                configuracion="8GB RAM / 128GB SSD",
                ubicacion_id=tienda.id,
                sub_almacen=SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
                estado=EstadoEquipo.LISTO.value,
                costo_compra_usd=Decimal("70.00"),
                primer_costo_usd=Decimal("70.00"),
                costo_base_usd=Decimal("70.00"),
                costo_final_usd=Decimal("70.00"),
                precio_promo_usd=Decimal("140.00"),
            )
            eq2 = Equipo(
                serial=f"MULTI-Y2-{suf}",
                marca="LENOVO",
                modelo="THINKPAD YOGA 11E",
                procesador="Intel Celeron",
                configuracion="8GB RAM / 128GB SSD",
                ubicacion_id=tienda.id,
                sub_almacen=SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
                estado=EstadoEquipo.LISTO.value,
                costo_compra_usd=Decimal("70.00"),
                primer_costo_usd=Decimal("70.00"),
                costo_base_usd=Decimal("70.00"),
                costo_final_usd=Decimal("70.00"),
                precio_promo_usd=Decimal("140.00"),
            )
            eq3 = Equipo(
                serial=f"MULTI-P3-{suf}",
                marca="DELL",
                modelo="PRECISION 3551",
                procesador="Intel Core i7",
                configuracion="16GB RAM / 512GB SSD",
                ubicacion_id=tienda.id,
                sub_almacen=SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
                estado=EstadoEquipo.LISTO.value,
                costo_compra_usd=Decimal("200.00"),
                primer_costo_usd=Decimal("200.00"),
                costo_base_usd=Decimal("200.00"),
                costo_final_usd=Decimal("200.00"),
                precio_promo_usd=Decimal("350.00"),
            )
            bd.add_all([eq1, eq2, eq3])
            bd.flush()

            inst_pos = (
                bd.query(InstrumentoFinanciero)
                .filter(
                    InstrumentoFinanciero.activo.is_(True),
                    InstrumentoFinanciero.visible_en_pos.is_(True),
                    InstrumentoFinanciero.moneda == "USD",
                    InstrumentoFinanciero.tipo_instrumento != "PARTE_PAGO",
                )
                .order_by(InstrumentoFinanciero.id.asc())
                .first()
            )
            assert inst_pos is not None

            tienda_id = tienda.id
            asesora_id = u_asesora.id
            asesora_user = u_asesora.usuario
            eq1_id, eq2_id, eq3_id = eq1.id, eq2.id, eq3.id
            inst_id = inst_pos.id
            bd.commit()
        finally:
            bd.close()

        hdr_as = _login(client, asesora_user, "Clave123!")

        # 1. Crear Pre-Nota multi-equipo: 2x Yoga 11e ($140 c/u) + 1x Precision 3551 ($350) = $630 (3 equipos)
        r_pn = client.post(
            "/api/pre-notas",
            headers=hdr_as,
            json={
                "sucursal_destino_id": tienda_id,
                "origen_venta": "LEAD",
                "cliente_nombre": f"Empresa Multi {suf}",
                "cliente_cedula": f"J-401122{suf[:2]}",
                "cliente_telefono": "04149998877",
                "items": [
                    {
                        "modelo_ofrecido": "LENOVO THINKPAD YOGA 11E",
                        "cantidad": 2,
                        "precio_unitario_usd": 140.0,
                        "detalle_expansion": "+4GB RAM",
                    },
                    {
                        "modelo_ofrecido": "DELL PRECISION 3551",
                        "cantidad": 1,
                        "precio_unitario_usd": 350.0,
                        "detalle_expansion": "SSD 512GB",
                    },
                ],
                "observaciones_online": "Compra corporativa 3 laptops",
            },
        )
        assert r_pn.status_code == 201, r_pn.text
        pn = r_pn.json()
        pn_id = pn["id"]
        assert pn["cantidad_equipos_total"] == 3
        assert len(pn["items"]) == 2
        assert pn["precio_ofrecido_original_usd"] == 630.0
        assert pn["precio_ofrecido_actual_usd"] == 630.0
        assert pn["items"][0]["subtotal_usd"] == 280.0
        assert pn["items"][1]["subtotal_usd"] == 350.0

        # 2. Rechazo 422 si se intenta cerrar en POS con MENOS seriales (2 en lugar de 3)
        r_menos = client.post(
            "/api/ventas",
            headers=hdr_admin,
            json={
                "sucursal_id": tienda_id,
                "pre_nota_id": pn_id,
                "sin_cargador": True,
                "motivo_sin_cargador": "Prueba multi-equipo",
                "items": [
                    {"equipo_id": eq1_id, "cantidad": 1, "precio_pactado_usd": 140.0},
                    {"equipo_id": eq3_id, "cantidad": 1, "precio_pactado_usd": 350.0},
                ],
                "pagos": [{"instrumento_id": inst_id, "monto_moneda_origen": 490.0}],
            },
        )
        assert r_menos.status_code == 422, r_menos.text
        assert "requiere exactamente 3" in r_menos.text

        # 3. Rechazo 422 si se intenta cerrar en POS con seriales DUPLICADOS
        r_dup = client.post(
            "/api/ventas",
            headers=hdr_admin,
            json={
                "sucursal_id": tienda_id,
                "pre_nota_id": pn_id,
                "sin_cargador": True,
                "motivo_sin_cargador": "Prueba multi-equipo",
                "items": [
                    {"equipo_id": eq1_id, "cantidad": 1, "precio_pactado_usd": 140.0},
                    {"equipo_id": eq1_id, "cantidad": 1, "precio_pactado_usd": 140.0},
                    {"equipo_id": eq3_id, "cantidad": 1, "precio_pactado_usd": 350.0},
                ],
                "pagos": [{"instrumento_id": inst_id, "monto_moneda_origen": 630.0}],
            },
        )
        assert r_dup.status_code == 422, r_dup.text
        assert "duplicado" in r_dup.text.lower()

        # 4. Cierre exitoso en POS asignando los 3 seriales distintos
        r_ok = client.post(
            "/api/ventas",
            headers=hdr_admin,
            json={
                "sucursal_id": tienda_id,
                "pre_nota_id": pn_id,
                "sin_cargador": True,
                "motivo_sin_cargador": "Prueba multi-equipo",
                "items": [
                    {"equipo_id": eq1_id, "cantidad": 1, "precio_pactado_usd": 140.0},
                    {"equipo_id": eq2_id, "cantidad": 1, "precio_pactado_usd": 140.0},
                    {"equipo_id": eq3_id, "cantidad": 1, "precio_pactado_usd": 350.0},
                ],
                "pagos": [{"instrumento_id": inst_id, "monto_moneda_origen": 630.0}],
            },
        )
        assert r_ok.status_code == 201, r_ok.text
        vta = r_ok.json()
        assert vta["asesor_id"] == asesora_id

        # 5. Verificar los 3 equipos marcados VENDIDO y Balance General cuadrado $0.00
        bd_chk = SesionLocal()
        try:
            for eid in (eq1_id, eq2_id, eq3_id):
                eq_db = bd_chk.query(Equipo).filter(Equipo.id == eid).first()
                assert eq_db is not None and eq_db.estado == EstadoEquipo.VENDIDO.value
        finally:
            bd_chk.close()
        _verificar_balance_cuadrado(client, hdr_admin)

        # 6. Verificar +3 en equipos_vendidos y equipos_lead en GET /api/ventas/records-asesores
        r_rec = client.get("/api/ventas/records-asesores", headers=hdr_admin)
        assert r_rec.status_code == 200, r_rec.text
        asesores_rec = r_rec.json().get("asesores", [])
        fila_as = next((x for x in asesores_rec if x["asesor_id"] == asesora_id), None)
        assert fila_as is not None, f"Asesora {asesora_id} no aparece en asesores: {asesores_rec}"
        assert fila_as["equipos_vendidos"] == 3, fila_as
        assert fila_as["equipos_lead"] == 3, fila_as
