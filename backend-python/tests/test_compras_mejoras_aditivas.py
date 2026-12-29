from __future__ import annotations

from decimal import Decimal
import uuid

from fastapi.testclient import TestClient

from app.base_datos import SesionLocal
from app.main import app
from app.modelos import CatalogoArticulo, TipoArticulo
from app.modelos_logistica import (
    ComponenteDanado,
    Equipo,
    EstadoComponenteDanado,
    EstadoEquipo,
    HistorialCostoEquipo,
    OrigenComponenteDanado,
    StockComponentePonderado,
    SubAlmacenGuaparo,
)
from app.modelos_repuestos_compra import (
    EquipoRepuestoRequerido,
    EstadoRepuestoRequerido,
    EstadoRequisicionCompra,
    RequisicionCompraRepuesto,
)
from app.rutas.tasas import obtener_fecha_hoy
from app.servicios.subalmacenes_servicio import obtener_almacen_guaparo


def _login(client: TestClient, usuario: str, clave: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"usuario": usuario, "clave": clave})
    assert r.status_code == 200, r.text
    data = r.json()
    tok = data.get("access_token") or data.get("token_acceso")
    return {"Authorization": f"Bearer {tok}"}


def test_compras_inteligencia_prorrateo_valor_vinculo_rqc_y_health() -> None:
    suf = uuid.uuid4().hex[:6].upper()
    sku_bat = f"BAT-CMP-{suf}"
    sku_eq = f"LAP-CMP-{suf}"
    hoy = obtener_fecha_hoy()

    with TestClient(app) as client:
        hdr = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")

        # 1. Preparar catálogo, stock sano (1), dañado (2), 3 equipos con RQC pendiente (déficit 2)
        bd = SesionLocal()
        try:
            alm = obtener_almacen_guaparo(bd)
            assert alm is not None

            art_bat = CatalogoArticulo(
                sku=sku_bat,
                descripcion=f"Batería Prueba {suf}",
                tipo=TipoArticulo.COMPONENTE.value,
                categoria="BATERIA",
                activo=True,
            )
            art_eq = CatalogoArticulo(
                sku=sku_eq,
                descripcion=f"Laptop Prueba {suf}",
                tipo=TipoArticulo.EQUIPO.value,
                categoria="Laptop",
                activo=True,
            )
            bd.add_all([art_bat, art_eq])
            bd.flush()

            bd.add(
                StockComponentePonderado(
                    sku=sku_bat,
                    articulo_id=art_bat.id,
                    sucursal_id=alm.id,
                    sub_almacen=SubAlmacenGuaparo.COMPONENTES.value,
                    cantidad=1,
                    costo_promedio_usd=Decimal("20.00"),
                    valor_total_usd=Decimal("20.00"),
                )
            )
            bd.add(
                ComponenteDanado(
                    codigo=f"DAN-CMP-{suf}",
                    articulo_id=art_bat.id,
                    descripcion=art_bat.descripcion,
                    sku=sku_bat,
                    sucursal_id=alm.id,
                    cantidad=2,
                    origen=OrigenComponenteDanado.STOCK_DANADO.value,
                    estado=EstadoComponenteDanado.PENDIENTE_REVISION.value,
                    registrado_por_id=1,
                    fecha_registro=hoy,
                )
            )

            rqc = RequisicionCompraRepuesto(
                codigo=f"RQC-TEST-{suf}",
                estado=EstadoRequisicionCompra.ENVIADA_COMPRAS.value,
                total_items=1,
                total_unidades_requeridas=3,
                total_unidades_a_comprar=2,
                costo_estimado_usd=Decimal("40.00"),
            )
            bd.add(rqc)
            bd.flush()

            for i in range(1, 4):
                eq = Equipo(
                    serial=f"CMP-REQ-{suf}-{i}",
                    marca="Dell",
                    modelo="Latitude 5490",
                    ubicacion_id=alm.id,
                    sub_almacen=SubAlmacenGuaparo.INCIDENCIAS.value,
                    estado=EstadoEquipo.POR_INCIDENCIA.value,
                )
                bd.add(eq)
                bd.flush()
                bd.add(
                    EquipoRepuestoRequerido(
                        equipo_id=eq.id,
                        serial=eq.serial,
                        origen="LOGISTICA",
                        sku_componente=sku_bat,
                        categoria="BATERIA",
                        descripcion_repuesto=art_bat.descripcion,
                        cantidad=1,
                        prioridad="ALTA",
                        estado=EstadoRepuestoRequerido.EN_REQUISICION_COMPRA.value,
                        requisicion_compra_id=rqc.id,
                    )
                )

            bd.commit()
            alm_id = alm.id
            rqc_id = rqc.id
        finally:
            bd.close()

        # 2. Panel de Reposición y Anti-Duplicación en tiempo real
        r_intel = client.get(
            "/api/logistica/compras/sku-inteligencia",
            params={"q": f"  batería prueba {suf.lower()}  "},
            headers=hdr,
        )
        assert r_intel.status_code == 200, r_intel.text
        intel = r_intel.json()
        assert intel["coincidencia_exacta"] is not None
        ex = intel["coincidencia_exacta"]
        assert ex["sku"] == sku_bat
        assert ex["stock_sano_guaparo"] == 1
        assert ex["stock_danado_guaparo"] == 2
        assert ex["requerido_rqc"] == 3
        assert ex["deficit_pendiente_rqc"] == 2

        # 3. Compra con Prorrateo POR_VALOR_COSTO sobre 2 equipos ($100 y $300) con $40 de flete -> $10 y $30
        sn1 = f"PROR-1-{suf}"
        sn2 = f"PROR-2-{suf}"
        r_pror = client.post(
            "/api/logistica/ingresos",
            json={
                "tipo_ingreso": "COMPRA_NACIONAL",
                "proveedor_nombre": "Proveedor Prorrateo",
                "almacen_destino_id": alm_id,
                "costo_flete_usd": 40.0,
                "costo_aduana_otros_usd": 0.0,
                "metodo_prorrateo": "POR_VALOR_COSTO",
                "recibida": True,
                "items": [
                    {
                        "sku": sku_eq,
                        "serial": sn1,
                        "cantidad": 1,
                        "costo_unitario_usd": 100.0,
                        "estado_inicial": "POR_PREPARAR",
                    },
                    {
                        "sku": sku_eq,
                        "serial": sn2,
                        "cantidad": 1,
                        "costo_unitario_usd": 300.0,
                        "estado_inicial": "POR_PREPARAR",
                    },
                ],
            },
            headers=hdr,
        )
        assert r_pror.status_code == 201, r_pror.text

        bd = SesionLocal()
        try:
            e1 = bd.query(Equipo).filter(Equipo.serial == sn1).first()
            e2 = bd.query(Equipo).filter(Equipo.serial == sn2).first()
            assert e1 is not None and e2 is not None
            assert Decimal(str(e1.costo_flete_usd)) == Decimal("10.00")
            assert Decimal(str(e1.costo_final_usd)) == Decimal("110.00")
            assert Decimal(str(e2.costo_flete_usd)) == Decimal("30.00")
            assert Decimal(str(e2.costo_final_usd)) == Decimal("330.00")
            hv1 = (
                bd.query(HistorialCostoEquipo)
                .filter(
                    HistorialCostoEquipo.equipo_id == e1.id,
                    HistorialCostoEquipo.evento == "COMPRA_PRORRATEO_GASTOS",
                )
                .first()
            )
            assert hv1 is not None
        finally:
            bd.close()

        # 4. Compra vinculada a RQC recibiendo 2 de 3 baterías -> RQC pasa a RECIBIDA_PARCIAL
        r_rqc_parcial = client.post(
            "/api/logistica/ingresos",
            json={
                "tipo_ingreso": "COMPRA_NACIONAL",
                "proveedor_nombre": "Proveedor Repuestos",
                "almacen_destino_id": alm_id,
                "requisicion_compra_id": rqc_id,
                "recibida": True,
                "items": [
                    {
                        "sku": sku_bat,
                        "cantidad": 2,
                        "costo_unitario_usd": 21.0,
                    }
                ],
            },
            headers=hdr,
        )
        assert r_rqc_parcial.status_code == 201, r_rqc_parcial.text
        res_rqc = r_rqc_parcial.json()["requisicion_compra"]
        assert res_rqc is not None
        assert res_rqc["rqc_estado"] == EstadoRequisicionCompra.RECIBIDA_PARCIAL.value
        assert res_rqc["requerimientos_recibidos"] == 2
        assert res_rqc["requerimientos_pendientes"] == 1

        # Recibir la batería restante -> RQC pasa a CERRADA
        r_rqc_cierre = client.post(
            "/api/logistica/ingresos",
            json={
                "tipo_ingreso": "COMPRA_NACIONAL",
                "proveedor_nombre": "Proveedor Repuestos",
                "almacen_destino_id": alm_id,
                "requisicion_compra_id": rqc_id,
                "recibida": True,
                "items": [
                    {
                        "sku": sku_bat,
                        "cantidad": 1,
                        "costo_unitario_usd": 21.0,
                    }
                ],
            },
            headers=hdr,
        )
        assert r_rqc_cierre.status_code == 201, r_rqc_cierre.text
        assert r_rqc_cierre.json()["requisicion_compra"]["rqc_estado"] == EstadoRequisicionCompra.CERRADA.value

        # 5. Confirmar /api/health?diagnostico=true con diferencia_cuadre_usd == 0.0
        r_health = client.get("/api/health?diagnostico=true")
        assert r_health.status_code == 200, r_health.text
        hl = r_health.json()
        assert hl["balance_cuadrado"] is True
        assert float(hl["diferencia_cuadre_usd"]) == 0.0
