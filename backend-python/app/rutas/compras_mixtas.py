"""
Endpoint unificado de Compras Puras o Mixtas (POST /api/compras) con desglose en 3 secciones:
1. Equipos CON Serial (PREPARACION o PRODUCTO_TERMINADO)
2. Equipos SIN Serial (genera seriales provisionales PROV-CMP-{compra_id}-{correlativo:03d} en PREPARACION)
3. Componentes / Accesorios (ingresa a ALM-01 Componentes 1.1.05.01 y cierra/actualiza RQC si se vincula)

Incluye prorrateo exacto al centavo (POR_VALOR_COSTO o POR_UNIDAD) y asiento contable atómico cuadrado en $0.00.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.base_datos import obtener_bd
from app.esquemas import normalizar_sku
from app.esquemas_logistica import PagoCompraEntrada, normalizar_serial
from app.modelos import CatalogoArticulo, CatalogoPrecio, RolUsuario, Sucursal, TipoArticulo, Usuario
from app.modelos_finanzas import CuentaPorPagar, InstrumentoFinanciero
from app.modelos_logistica import (
    Compra,
    CompraComponente,
    Equipo,
    EstadoCompra,
    EstadoEquipo,
    HistorialCostoEquipo,
    HistorialEstadoEquipo,
    MovimientoInventario,
    OrigenCompra,
    SubAlmacenGuaparo,
    TipoMovimientoInventario,
)
from app.rutas.logistica import ROLES_LOGISTICA, generar_correlativo
from app.rutas.logistica_avanzada import _actualizar_rqc_por_recepcion
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import requerir_roles
from app.servicios.contabilidad import crear_asiento_contable
from app.servicios.subalmacenes_servicio import (
    ingresar_componente_ponderado,
    obtener_almacen_guaparo,
)

enrutador = APIRouter(tags=["Compras Puras y Mixtas (Desglose 3 Secciones)"])


def _q2(val: Decimal | float | int | str | None) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class EquipoConSerialGrupoEntrada(BaseModel):
    marca: str = Field(default="", max_length=100)
    modelo: str = Field(min_length=2, max_length=160)
    cpu: str = Field(default="", max_length=160)
    ram: str = Field(default="", max_length=80)
    disco: str = Field(default="", max_length=120)
    costo_unitario_usd: Decimal = Field(ge=Decimal("0"))
    precio_promo_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    destino_sub_almacen: Literal["PREPARACION", "PRODUCTO_TERMINADO"] = "PREPARACION"
    seriales: list[str] = Field(min_length=1)
    observaciones: str = Field(default="", max_length=500)


class EquipoSinSerialGrupoEntrada(BaseModel):
    marca: str = Field(default="", max_length=100)
    modelo: str = Field(min_length=2, max_length=160)
    cpu: str = Field(default="", max_length=160)
    ram: str = Field(default="", max_length=80)
    disco: str = Field(default="", max_length=120)
    cantidad: int = Field(ge=1, le=500)
    costo_unitario_usd: Decimal = Field(ge=Decimal("0"))
    precio_promo_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    observaciones: str = Field(default="", max_length=500)


class ComponenteMixtoEntrada(BaseModel):
    sku_componente: str = Field(min_length=2, max_length=80)
    descripcion: str = Field(default="", max_length=220)
    categoria: str = Field(default="COMPONENTE", max_length=80)
    cantidad: int = Field(ge=1, le=5000)
    costo_unitario_usd: Decimal = Field(ge=Decimal("0"))
    requisicion_compra_id: int | None = None


class CompraMixtaCrearEntrada(BaseModel):
    origen: str = Field(default="COMPRA_NACIONAL", max_length=30)
    proveedor_id: int | None = None
    proveedor_nombre: str = Field(default="Proveedor General", min_length=2, max_length=160)
    fecha: date | None = None
    factura_orden: str = Field(default="", max_length=100)
    tracking_guia: str = Field(default="", max_length=120)
    almacen_destino_id: int | None = None
    costo_flete_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    costo_aduana_otros_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    metodo_prorrateo: Literal["POR_VALOR_COSTO", "POR_UNIDAD"] = "POR_VALOR_COSTO"
    forma_pago: Literal["CONTADO", "CREDITO", "MIXTO"] = "CREDITO"
    pagos_compra: list[PagoCompraEntrada] = Field(default_factory=list)
    nota: str = Field(default="", max_length=1000)
    equipos_con_serial: list[EquipoConSerialGrupoEntrada] = Field(default_factory=list)
    equipos_sin_serial: list[EquipoSinSerialGrupoEntrada] = Field(default_factory=list)
    componentes: list[ComponenteMixtoEntrada] = Field(default_factory=list)


@enrutador.post("/api/compras", status_code=status.HTTP_201_CREATED)
def crear_compra_mixta_unificada(
    datos: CompraMixtaCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if not datos.equipos_con_serial and not datos.equipos_sin_serial and not datos.componentes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Debes incluir al menos un ítem en equipos_con_serial, equipos_sin_serial o componentes.",
        )

    # 1. Validar seriales únicos dentro del payload y contra la BD (422 si duplicado)
    seriales_vistos: set[str] = set()
    seriales_payload_lista: list[str] = []
    for grp in datos.equipos_con_serial:
        for raw_sn in grp.seriales:
            sn = normalizar_serial(raw_sn)
            if not sn:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Se detectó un serial vacío en equipos_con_serial.",
                )
            if sn in seriales_vistos:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"El serial '{sn}' está duplicado dentro del mismo lote de compra.",
                )
            seriales_vistos.add(sn)
            seriales_payload_lista.append(sn)

    if seriales_payload_lista:
        duplicados_bd = [
            row[0]
            for row in bd.query(Equipo.serial)
            .filter(func.upper(Equipo.serial).in_(list(seriales_vistos)))
            .all()
        ]
        if duplicados_bd:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Los siguientes seriales ya existen en inventario: {', '.join(sorted(duplicados_bd))}.",
            )

    alm_guaparo = obtener_almacen_guaparo(bd)
    almacen_destino = (
        bd.query(Sucursal).filter(Sucursal.id == datos.almacen_destino_id).first()
        if datos.almacen_destino_id
        else alm_guaparo
    )
    if almacen_destino is None:
        raise HTTPException(status_code=404, detail="Almacén destino no encontrado.")

    fecha_op = datos.fecha or obtener_fecha_hoy()
    from app.utils.timezone import now_caracas

    ahora = now_caracas()

    # 2. Construir lista plana de líneas para prorrateo exacto al centavo
    # Cada línea: {"tipo": "EQ_SER"|"EQ_PROV"|"COMP", "cantidad": int, "costo_unit": Decimal, "ref": ...}
    lineas_prorrateo: list[dict[str, Any]] = []
    for grp in datos.equipos_con_serial:
        for raw_sn in grp.seriales:
            lineas_prorrateo.append(
                {
                    "tipo": "EQ_SER",
                    "serial": normalizar_serial(raw_sn),
                    "cantidad": 1,
                    "costo_unit": _q2(grp.costo_unitario_usd),
                    "grupo": grp,
                }
            )
    for grp in datos.equipos_sin_serial:
        for _ in range(int(grp.cantidad)):
            lineas_prorrateo.append(
                {
                    "tipo": "EQ_PROV",
                    "cantidad": 1,
                    "costo_unit": _q2(grp.costo_unitario_usd),
                    "grupo": grp,
                }
            )
    for comp in datos.componentes:
        lineas_prorrateo.append(
            {
                "tipo": "COMP",
                "cantidad": int(comp.cantidad),
                "costo_unit": _q2(comp.costo_unitario_usd),
                "comp": comp,
            }
        )

    total_unidades = sum(int(l["cantidad"]) for l in lineas_prorrateo)
    subtotal_mercancia = _q2(
        sum((l["costo_unit"] * Decimal(int(l["cantidad"])) for l in lineas_prorrateo), Decimal("0.00"))
    )
    gastos_adicionales = _q2(Decimal(str(datos.costo_flete_usd or 0)) + Decimal(str(datos.costo_aduana_otros_usd or 0)))
    total_general = _q2(subtotal_mercancia + gastos_adicionales)

    # Prorratear gastos adicionales entre TODAS las líneas con ajuste de centavos en la última línea
    acumulado_gastos = Decimal("0.00")
    n_lineas = len(lineas_prorrateo)
    for idx, lin in enumerate(lineas_prorrateo):
        if gastos_adicionales <= Decimal("0.00"):
            gasto_lin = Decimal("0.00")
        elif idx == n_lineas - 1:
            gasto_lin = _q2(gastos_adicionales - acumulado_gastos)
        elif datos.metodo_prorrateo == "POR_VALOR_COSTO" and subtotal_mercancia > Decimal("0.00"):
            val_lin = lin["costo_unit"] * Decimal(int(lin["cantidad"]))
            gasto_lin = _q2(gastos_adicionales * val_lin / subtotal_mercancia)
        else:
            gasto_lin = _q2(gastos_adicionales * Decimal(int(lin["cantidad"])) / Decimal(total_unidades))
        acumulado_gastos += gasto_lin
        lin["gasto_asignado"] = gasto_lin

    # 3. Crear cabecera de Compra
    prefijo = "CI" if "INTERNACIONAL" in (datos.origen or "").upper() else "CMP"
    numero_compra = generar_correlativo(bd, Compra, Compra.numero_compra, prefijo)
    compra = Compra(
        numero_compra=numero_compra,
        origen=datos.origen.strip().upper() or OrigenCompra.NACIONAL.value,
        proveedor_id=datos.proveedor_id,
        proveedor_nombre=datos.proveedor_nombre.strip(),
        fecha=fecha_op,
        factura_orden=datos.factura_orden.strip(),
        tracking_guia=datos.tracking_guia.strip(),
        monto_mercancia_usd=subtotal_mercancia,
        envio_usd=_q2(datos.costo_flete_usd),
        otros_gastos_usd=_q2(datos.costo_aduana_otros_usd),
        estado=EstadoCompra.RECIBIDA.value,
        nota=datos.nota.strip(),
        creado_por_id=usuario_actual.id,
    )
    bd.add(compra)
    bd.flush()

    # 4. Materializar ítems en inventario
    total_debe_prep = Decimal("0.00")  # 1.1.04
    total_debe_term = Decimal("0.00")  # 1.1.03
    total_debe_comp = Decimal("0.00")  # 1.1.05.01

    subtotal_eq_ser = Decimal("0.00")
    subtotal_eq_prov = Decimal("0.00")
    subtotal_comp = Decimal("0.00")

    seriales_creados: list[str] = []
    seriales_provisionales: list[str] = []
    componentes_ingresados: list[dict[str, Any]] = []
    rqc_skus_map: dict[int, dict[str, int]] = {}
    correlativo_prov = 0

    for lin in lineas_prorrateo:
        tipo_lin = lin["tipo"]
        costo_unit: Decimal = lin["costo_unit"]
        gasto_lin: Decimal = lin["gasto_asignado"]
        costo_final_lin = _q2(costo_unit + gasto_lin)

        if tipo_lin in ("EQ_SER", "EQ_PROV"):
            grp = lin["grupo"]
            es_prov = tipo_lin == "EQ_PROV"
            if es_prov:
                correlativo_prov += 1
                serial_eq = f"PROV-CMP-{compra.id}-{correlativo_prov:03d}"
                sub_alm = SubAlmacenGuaparo.PREPARACION.value
                estado_eq = EstadoEquipo.POR_PREPARAR.value
                ubicacion_eq_id = alm_guaparo.id
                subtotal_eq_prov += costo_unit
            else:
                serial_eq = lin["serial"]
                sub_alm = grp.destino_sub_almacen
                estado_eq = (
                    EstadoEquipo.LISTO.value
                    if sub_alm == SubAlmacenGuaparo.PRODUCTO_TERMINADO.value
                    else EstadoEquipo.POR_PREPARAR.value
                )
                ubicacion_eq_id = almacen_destino.id
                subtotal_eq_ser += costo_unit

            config_parts = [p for p in (grp.ram.strip(), grp.disco.strip()) if p]
            config_str = " / ".join(config_parts)

            eq = Equipo(
                serial=serial_eq,
                compra_id=compra.id,
                marca=grp.marca.strip(),
                modelo=grp.modelo.strip(),
                procesador=grp.cpu.strip(),
                configuracion=config_str,
                ubicacion_id=ubicacion_eq_id,
                sub_almacen=sub_alm,
                estado=estado_eq,
                serial_provisional=es_prov,
                costo_compra_usd=costo_unit,
                costo_flete_usd=gasto_lin,
                costo_base_usd=costo_final_lin,
                costo_final_usd=costo_final_lin,
                costo_taller_usd=Decimal("0.00"),
                precio_promo_usd=_q2(grp.precio_promo_usd),
                recibido_por_id=usuario_actual.id,
                fecha_recepcion=fecha_op,
                nota=grp.observaciones.strip(),
            )
            bd.add(eq)
            bd.flush()

            bd.add(
                HistorialEstadoEquipo(
                    equipo_id=eq.id,
                    estado_anterior="",
                    estado_nuevo=estado_eq,
                    usuario_id=usuario_actual.id,
                    nota_tecnica=(
                        f"Compra mixta {numero_compra} (Serial provisional)"
                        if es_prov
                        else f"Compra {numero_compra}"
                    ),
                )
            )
            bd.add(
                HistorialCostoEquipo(
                    equipo_id=eq.id,
                    evento="COMPRA_INGRESO" if gasto_lin == 0 else "COMPRA_PRORRATEO_GASTOS",
                    descripcion=(
                        f"Compra {numero_compra} ({datos.metodo_prorrateo}): "
                        f"Base ${costo_unit:.2f} + Flete/Gastos ${gasto_lin:.2f} = ${costo_final_lin:.2f}"
                    ),
                    cantidad=1,
                    monto_delta_usd=costo_final_lin,
                    costo_resultante_usd=costo_final_lin,
                    sub_almacen_destino=sub_alm,
                    referencia=numero_compra,
                    usuario_id=usuario_actual.id,
                )
            )
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.COMPRA.value,
                    equipo_id=eq.id,
                    sucursal_id=ubicacion_eq_id,
                    cantidad=1,
                    costo_unitario_usd=costo_final_lin,
                    documento_ref=numero_compra,
                    motivo=f"Ingreso compra {numero_compra} - {datos.proveedor_nombre.strip()}",
                    usuario_id=usuario_actual.id,
                )
            )

            if sub_alm == SubAlmacenGuaparo.PRODUCTO_TERMINADO.value:
                total_debe_term += costo_final_lin
            else:
                total_debe_prep += costo_final_lin

            if es_prov:
                seriales_provisionales.append(serial_eq)
            else:
                seriales_creados.append(serial_eq)

        else:
            comp: ComponenteMixtoEntrada = lin["comp"]
            cant = int(comp.cantidad)
            sku_norm = normalizar_sku(comp.sku_componente)
            art = (
                bd.query(CatalogoArticulo)
                .filter(func.upper(CatalogoArticulo.sku) == sku_norm)
                .first()
            )
            if art is None:
                art = CatalogoArticulo(
                    sku=sku_norm,
                    descripcion=(comp.descripcion or sku_norm).strip(),
                    tipo=TipoArticulo.COMPONENTE.value,
                    categoria=(comp.categoria or "COMPONENTE").strip().upper(),
                    activo=True,
                )
                bd.add(art)
                bd.flush()
                bd.add(
                    CatalogoPrecio(
                        articulo_id=art.id,
                        costo_referencia_usd=costo_unit,
                        precio_promo_usd=costo_unit,
                        fecha_vigencia=fecha_op,
                        creado_por_id=usuario_actual.id,
                    )
                )
                bd.flush()

            costo_total_comp = _q2((costo_unit * Decimal(cant)) + gasto_lin)
            flete_unit_comp = _q2(gasto_lin / Decimal(cant)) if cant > 0 else Decimal("0.00")
            costo_unit_final_comp = _q2(costo_total_comp / Decimal(cant)) if cant > 0 else costo_unit

            subtotal_comp += _q2(costo_unit * Decimal(cant))
            total_debe_comp += costo_total_comp

            bd.add(
                CompraComponente(
                    compra_id=compra.id,
                    articulo_id=art.id,
                    cantidad=cant,
                    cantidad_recibida=cant,
                    costo_unitario_usd=costo_unit,
                    costo_flete_unitario_usd=flete_unit_comp,
                )
            )
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.COMPRA.value,
                    articulo_id=art.id,
                    equipo_id=None,
                    sucursal_id=alm_guaparo.id,
                    cantidad=cant,
                    costo_unitario_usd=costo_unit_final_comp,
                    documento_ref=numero_compra,
                    motivo=f"Ingreso componente compra {numero_compra}",
                    usuario_id=usuario_actual.id,
                )
            )
            ingresar_componente_ponderado(
                bd,
                sku=sku_norm,
                nombre=art.descripcion or sku_norm,
                categoria=art.categoria or "COMPONENTE",
                cantidad=cant,
                costo_total_entrada_usd=costo_total_comp,
                sucursal_id=alm_guaparo.id,
                referencia=numero_compra,
                motivo=f"Ingreso compra {numero_compra}",
                usuario_id=usuario_actual.id,
            )
            componentes_ingresados.append(
                {
                    "sku": sku_norm,
                    "cantidad": cant,
                    "costo_unitario_base_usd": float(costo_unit),
                    "gasto_prorrateado_usd": float(gasto_lin),
                    "costo_total_usd": float(costo_total_comp),
                }
            )
            if comp.requisicion_compra_id is not None:
                compra.requisicion_compra_id = comp.requisicion_compra_id
                d_rqc = rqc_skus_map.setdefault(comp.requisicion_compra_id, {})
                d_rqc[sku_norm] = d_rqc.get(sku_norm, 0) + cant

    # Actualizar RQCs vinculadas si aplica
    rqcs_actualizadas: list[dict[str, Any]] = []
    for rqc_id, skus_rec in rqc_skus_map.items():
        res_rqc = _actualizar_rqc_por_recepcion(
            bd,
            requisicion_compra_id=rqc_id,
            skus_recibidos=skus_rec,
            compra_codigo=numero_compra,
        )
        if res_rqc:
            rqcs_actualizadas.append(res_rqc)

    # 5. Asiento Contable Atómico (Cuadre $0.00)
    asiento_id = None
    if total_general > Decimal("0.00"):
        lineas_asiento: list[dict[str, Any]] = []
        if total_debe_prep > Decimal("0.00"):
            lineas_asiento.append(
                {
                    "cuenta_codigo": "1.1.04",
                    "debe_usd": _q2(total_debe_prep),
                    "haber_usd": Decimal("0.00"),
                    "nota": f"Equipos en Preparación (con/sin serial) {numero_compra}",
                }
            )
        if total_debe_term > Decimal("0.00"):
            lineas_asiento.append(
                {
                    "cuenta_codigo": "1.1.03",
                    "debe_usd": _q2(total_debe_term),
                    "haber_usd": Decimal("0.00"),
                    "nota": f"Equipos Producto Terminado {numero_compra}",
                }
            )
        if total_debe_comp > Decimal("0.00"):
            lineas_asiento.append(
                {
                    "cuenta_codigo": "1.1.05.01",
                    "debe_usd": _q2(total_debe_comp),
                    "haber_usd": Decimal("0.00"),
                    "nota": f"Componentes ALM-01 {numero_compra}",
                }
            )

        # Contrapartida: Contado (1.1.01) / Crédito Proveedor (2.1.01) / Mixto
        monto_contado = Decimal("0.00")
        monto_credito = Decimal("0.00")
        if datos.pagos_compra:
            for p in datos.pagos_compra:
                m_p = _q2(p.monto_usd)
                if p.tipo.upper() == "CONTADO":
                    monto_contado += m_p
                else:
                    monto_credito += m_p
            # Ajustar residual a crédito proveedor si suma pagos != total_general
            diff_pago = _q2(total_general - (monto_contado + monto_credito))
            if diff_pago != Decimal("0.00"):
                monto_credito = _q2(monto_credito + diff_pago)
        elif datos.forma_pago == "CONTADO":
            monto_contado = total_general
        else:
            monto_credito = total_general

        if monto_contado > Decimal("0.00"):
            lineas_asiento.append(
                {
                    "cuenta_codigo": "1.1.01",
                    "debe_usd": Decimal("0.00"),
                    "haber_usd": _q2(monto_contado),
                    "nota": f"Pago contado compra {numero_compra}",
                }
            )
        if monto_credito > Decimal("0.00"):
            lineas_asiento.append(
                {
                    "cuenta_codigo": "2.1.01",
                    "debe_usd": Decimal("0.00"),
                    "haber_usd": _q2(monto_credito),
                    "nota": f"CxP Proveedor {datos.proveedor_nombre.strip()} ({numero_compra})",
                }
            )
            bd.add(
                CuentaPorPagar(
                    proveedor_nombre=datos.proveedor_nombre.strip(),
                    concepto=f"Compra {numero_compra}",
                    referencia=datos.factura_orden.strip() or numero_compra,
                    fecha_vencimiento=fecha_op,
                    monto_original_usd=_q2(monto_credito),
                    monto_pendiente_usd=_q2(monto_credito),
                    estado="PENDIENTE",
                    origen_tipo="COMPRA",
                )
            )

        asiento = crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=fecha_op,
            descripcion=f"Compra {numero_compra} - {datos.proveedor_nombre.strip()}",
            origen_tipo="COMPRA_MIXTA",
            origen_id=compra.id,
            lineas=lineas_asiento,
        )
        asiento_id = asiento.id

    tiene_eq = bool(seriales_creados or seriales_provisionales)
    tiene_comp = bool(componentes_ingresados)
    tipo_detectado = (
        "COMPRA_MIXTA"
        if (tiene_eq and tiene_comp)
        else ("COMPRA_EQUIPOS" if tiene_eq else "COMPRA_COMPONENTES")
    )

    bd.commit()
    return {
        "compra_id": compra.id,
        "numero_compra": numero_compra,
        "tipo_compra_detectado": tipo_detectado,
        "metodo_prorrateo": datos.metodo_prorrateo,
        "subtotal_equipos_con_serial_usd": float(_q2(subtotal_eq_ser)),
        "subtotal_equipos_sin_serial_usd": float(_q2(subtotal_eq_prov)),
        "subtotal_componentes_usd": float(_q2(subtotal_comp)),
        "gastos_adicionales_usd": float(gastos_adicionales),
        "total_general_usd": float(total_general),
        "seriales_creados": seriales_creados,
        "seriales_provisionales": seriales_provisionales,
        "componentes_ingresados": componentes_ingresados,
        "rqcs_actualizadas": rqcs_actualizadas,
        "asiento_id": asiento_id,
    }
