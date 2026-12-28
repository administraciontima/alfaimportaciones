from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
import uuid

from fastapi.testclient import TestClient

from app.base_datos import SesionLocal
from app.main import app
from app.modelos import ModalidadPersonal, RolUsuario, Sucursal, Usuario
from app.modelos_alertas_auditoria import AlertaAuditoria, TipoAlertaAuditoria
from app.modelos_finanzas import InstrumentoFinanciero
from app.modelos_logistica import (
    Compra,
    Equipo,
    EstadoCompra,
    EstadoEquipo,
    OrigenCompra,
    SubAlmacenGuaparo,
    Tercero,
    TipoTercero,
)
from app.rutas.tasas import obtener_fecha_hoy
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
    assert abs(act - (pas + pat)) <= Decimal("0.01"), (
        f"Balance descuadrado: Act={act}, Pas+Pat={pas + pat}"
    )


def test_bloqueo_fecha_asesor_alertas_criticas_conteo_fisico_y_rbac() -> None:
    suf = uuid.uuid4().hex[:6].upper()
    hoy = obtener_fecha_hoy()
    ayer = hoy - timedelta(days=1)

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

            inst_usd = (
                bd.query(InstrumentoFinanciero)
                .filter(InstrumentoFinanciero.moneda == "USD", InstrumentoFinanciero.activo.is_(True))
                .order_by(InstrumentoFinanciero.id.asc())
                .first()
            )
            assert inst_usd is not None

            asesor = Usuario(
                nombre=f"Asesor Bloqueo {suf}",
                usuario=f"asesor_blk_{suf.lower()}",
                correo=f"asesor_blk_{suf.lower()}@alfa.test",
                clave_hash=generar_hash_clave("Clave123!"),
                rol=RolUsuario.ASESORA.value,
                modalidad=ModalidadPersonal.PRESENCIAL.value,
                sucursal_id=tienda.id,
                tiene_acceso=True,
                activo=True,
                debe_cambiar_clave=False,
            )
            bd.add(asesor)
            bd.flush()

            eq_venta = Equipo(
                serial=f"ALR-VTA-{suf}",
                marca="Dell",
                modelo="Latitude 5420",
                procesador="Intel i5",
                configuracion="8GB/256GB",
                ubicacion_id=tienda.id,
                sub_almacen=SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
                estado=EstadoEquipo.LISTO.value,
                costo_compra_usd=Decimal("150.00"),
                costo_base_usd=Decimal("150.00"),
                costo_final_usd=Decimal("150.00"),
                precio_promo_usd=Decimal("250.00"),
            )
            # Dos equipos extra en sucursal para conteo físico: uno se escanea, otro falta
            eq_presente = Equipo(
                serial=f"ALR-OK-{suf}",
                marca="Lenovo",
                modelo="Yoga 11e",
                ubicacion_id=tienda.id,
                sub_almacen=SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
                estado=EstadoEquipo.LISTO.value,
                costo_compra_usd=Decimal("80.00"),
                costo_base_usd=Decimal("80.00"),
                costo_final_usd=Decimal("80.00"),
                precio_promo_usd=Decimal("140.00"),
            )
            eq_faltante = Equipo(
                serial=f"ALR-MISS-{suf}",
                marca="Lenovo",
                modelo="Yoga 370",
                ubicacion_id=tienda.id,
                sub_almacen=SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
                estado=EstadoEquipo.LISTO.value,
                costo_compra_usd=Decimal("110.00"),
                costo_base_usd=Decimal("110.00"),
                costo_final_usd=Decimal("110.00"),
                precio_promo_usd=Decimal("200.00"),
            )
            compra = Compra(
                numero_compra=f"CMP-ALR-{suf}",
                origen=OrigenCompra.NACIONAL.value,
                fecha=hoy,
                proveedor_nombre="Proveedor Test",
                monto_mercancia_usd=Decimal("1000.00"),
                envio_usd=Decimal("50.00"),
                otros_gastos_usd=Decimal("0.00"),
                estado=EstadoCompra.RECIBIDA.value,
            )
            proveedor = Tercero(
                nombre=f"Proveedor Banco {suf}",
                tipo=TipoTercero.PROVEEDOR.value,
                rif_cedula=f"J-{suf}",
                telefono="04140000000",
                cuenta_bancaria="0102-0000-0000-1111",
                activo=True,
            )
            bd.add_all([eq_venta, eq_presente, eq_faltante, compra, proveedor])
            bd.commit()

            tienda_id = tienda.id
            inst_usd_id = inst_usd.id
            asesor_id = asesor.id
            asesor_user = asesor.usuario
            eq_venta_id = eq_venta.id
            compra_id = compra.id
            compra_num = compra.numero_compra
            proveedor_id = proveedor.id
        finally:
            bd.close()

        hdr_asesor = _login(client, asesor_user, "Clave123!")

        # 1. ASESOR intenta crear venta con fecha de ayer -> se fuerza fecha de hoy + alerta INTENTO_CAMBIO_FECHA_NOTA
        r_vta = client.post(
            "/api/ventas",
            json={
                "sucursal_id": tienda_id,
                "fecha": ayer.isoformat(),
                "asesor_id": asesor_id,
                "sin_cargador": True,
                "motivo_sin_cargador": "Prueba sin cargador",
                "items": [
                    {
                        "equipo_id": eq_venta_id,
                        "cantidad": 1,
                        "precio_pactado_usd": 250.0,
                    }
                ],
                "pagos": [
                    {
                        "instrumento_id": inst_usd_id,
                        "monto_moneda_origen": 250.0,
                        "referencia": f"REF-{suf}",
                    }
                ],
            },
            headers=hdr_asesor,
        )
        assert r_vta.status_code == 201, r_vta.text
        vta = r_vta.json()
        assert vta["fecha"] == hoy.isoformat(), f"Se esperaba fecha forzada {hoy}, llegó {vta['fecha']}"
        venta_id = vta["id"]
        venta_num = vta["numero_venta"]

        # 2. Anular venta -> genera VENTA_ANULADA_ELIMINADA
        r_anu = client.post(
            f"/api/ventas/{venta_id}/anular",
            json={"motivo": "Prueba alerta anulación"},
            headers=hdr_admin,
        )
        assert r_anu.status_code == 200, r_anu.text

        # 3. Modificar costo de compra -> genera COSTO_COMPRA_MODIFICADO
        r_cmp = client.patch(
            f"/api/logistica/compras/{compra_id}/costo",
            json={
                "monto_mercancia_usd": 1250.0,
                "motivo": "Ajuste factura proveedor",
            },
            headers=hdr_admin,
        )
        assert r_cmp.status_code == 200, r_cmp.text

        # 4. Cambiar permisos de usuario -> genera PERMISO_USUARIO_MODIFICADO
        r_perm = client.put(
            f"/api/usuarios/{asesor_id}/permisos",
            json={"permisos": ["catalogo_precios", "auditoria"]},
            headers=hdr_admin,
        )
        assert r_perm.status_code == 200, r_perm.text

        # 5. Cambiar cuenta bancaria de proveedor -> genera CUENTA_BANCARIA_PROVEEDOR_MODIFICADA
        r_prov = client.put(
            f"/api/logistica/terceros/{proveedor_id}",
            json={
                "cuenta_bancaria": "0134-9999-8888-7777",
                "motivo": "Proveedor cambió de banco",
            },
            headers=hdr_admin,
        )
        assert r_prov.status_code == 200, r_prov.text

        # 6. Conteo físico conciliador -> detecta ALR-MISS-{suf} y dispara SERIAL_FALTANTE_CONTEO
        r_conteo = client.post(
            "/api/almacen/conteo-fisico/conciliar",
            json={
                "sucursal_id": tienda_id,
                "seriales_escaneados": [f"ALR-OK-{suf}", f"ALR-VTA-{suf}"],
                "notas": "Conteo nocturno prueba",
            },
            headers=hdr_admin,
        )
        assert r_conteo.status_code == 200, r_conteo.text
        conteo = r_conteo.json()
        faltantes_seriales = [f["serial"] for f in conteo["faltantes"]]
        assert f"ALR-MISS-{suf}" in faltantes_seriales
        assert f"ALR-OK-{suf}" not in faltantes_seriales
        assert conteo["alertas_generadas"] >= 1

        # 7. Verificar que ASESOR no puede leer ni alterar alertas_auditoria (403 Forbidden)
        assert client.get("/api/auditoria/alertas", headers=hdr_asesor).status_code == 403
        assert client.get("/api/auditoria/alertas/contador", headers=hdr_asesor).status_code == 403
        assert client.get("/api/auditoria/alertas/exportar", headers=hdr_asesor).status_code == 403

        # 8. Verificar que ADMIN sí recibe todas las alertas generadas y puede marcar revisada
        r_list = client.get("/api/auditoria/alertas", params={"estado": "PENDIENTES"}, headers=hdr_admin)
        assert r_list.status_code == 200, r_list.text
        alertas = r_list.json()["items"]
        tipos_encontrados = {a["tipo_alerta"] for a in alertas}

        assert TipoAlertaAuditoria.INTENTO_CAMBIO_FECHA_NOTA.value in tipos_encontrados
        assert TipoAlertaAuditoria.VENTA_ANULADA_ELIMINADA.value in tipos_encontrados
        assert TipoAlertaAuditoria.COSTO_COMPRA_MODIFICADO.value in tipos_encontrados
        assert TipoAlertaAuditoria.PERMISO_USUARIO_MODIFICADO.value in tipos_encontrados
        assert TipoAlertaAuditoria.CUENTA_BANCARIA_PROVEEDOR_MODIFICADA.value in tipos_encontrados
        assert TipoAlertaAuditoria.SERIAL_FALTANTE_CONTEO.value in tipos_encontrados

        # Confirmar entidad específica
        assert any(a["entidad_id"] == venta_num and a["tipo_alerta"] == "VENTA_ANULADA_ELIMINADA" for a in alertas)
        assert any(a["entidad_id"] == compra_num and a["tipo_alerta"] == "COSTO_COMPRA_MODIFICADO" for a in alertas)
        assert any(a["entidad_id"] == f"ALR-MISS-{suf}" and a["tipo_alerta"] == "SERIAL_FALTANTE_CONTEO" for a in alertas)

        primera_id = alertas[0]["id"]
        # Asesor no puede marcar revisada
        assert (
            client.patch(
                f"/api/auditoria/alertas/{primera_id}/marcar-revisada",
                headers=hdr_asesor,
            ).status_code
            == 403
        )
        # Admin sí puede marcar revisada
        r_rev = client.patch(
            f"/api/auditoria/alertas/{primera_id}/marcar-revisada",
            headers=hdr_admin,
        )
        assert r_rev.status_code == 200, r_rev.text
        assert r_rev.json()["leida"] is True

        # Export Excel OK
        r_exp = client.get("/api/auditoria/alertas/exportar", headers=hdr_admin)
        assert r_exp.status_code == 200
        assert "spreadsheetml" in r_exp.headers.get("content-type", "")

        # 9. Confirmar Balance General cuadrado en $0.00
        _verificar_balance_cuadrado(client, hdr_admin)
