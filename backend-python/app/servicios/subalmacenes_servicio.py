from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.configuracion import configuracion
from app.modelos import CatalogoArticulo, Sucursal, TipoArticulo, Usuario
from app.modelos_logistica import (
    ConfigSubAlmacenes,
    Equipo,
    EstadoEquipo,
    HistorialCostoEquipo,
    MovimientoInventario,
    StockComponentePonderado,
    SubAlmacenGuaparo,
    TabuladorComponente,
    TipoMovimientoInventario,
)
from app.modelos_taller import CasoPostventa, OrdenRecepcionTecnica
from app.servicios.contabilidad import crear_asiento_contable

CLAVE_TOPE_DESPIECE = "tope_max_despiece_pct"
TOPE_DESPIECE_DEFAULT = Decimal("0.7000")

# 27 SKUs exactos del Tabulador de Costeo de Componentes Extraídos (10% por debajo de referencia)
SEMILLA_TABULADOR_COMPONENTES: list[tuple[str, str, str, str, Decimal]] = [
    # RAM (9)
    ("RAM-DDR3-4G", "RAM", "Memoria RAM DDR3 4GB Laptop", "DESPIECE_RECEPCION", Decimal("4.50")),
    ("RAM-DDR3-8G", "RAM", "Memoria RAM DDR3 8GB Laptop", "DESPIECE_RECEPCION", Decimal("7.20")),
    ("RAM-DDR3-16G", "RAM", "Memoria RAM DDR3 16GB Laptop", "DESPIECE_RECEPCION", Decimal("22.50")),
    ("RAM-DDR4-4G", "RAM", "Memoria RAM DDR4 4GB Laptop", "DESPIECE_RECEPCION", Decimal("10.80")),
    ("RAM-DDR4-8G", "RAM", "Memoria RAM DDR4 8GB Laptop", "DESPIECE_RECEPCION", Decimal("24.30")),
    ("RAM-DDR4-16G", "RAM", "Memoria RAM DDR4 16GB Laptop", "DESPIECE_RECEPCION", Decimal("44.10")),
    ("RAM-DDR5-8G", "RAM", "Memoria RAM DDR5 8GB Laptop", "DESPIECE_RECEPCION", Decimal("45.00")),
    ("RAM-DDR5-16G", "RAM", "Memoria RAM DDR5 16GB Laptop", "DESPIECE_RECEPCION", Decimal("180.00")),
    ("RAM-DDR5-32G", "RAM", "Memoria RAM DDR5 32GB Laptop", "DESPIECE_RECEPCION", Decimal("405.00")),
    # DISCO (6)
    ("SSD-128-ALL", "DISCO", "Disco SSD 128GB (SATA / M.2 / NVMe)", "DESPIECE_RECEPCION", Decimal("10.80")),
    ("SSD-256-ALL", "DISCO", "Disco SSD 256GB (SATA / M.2 / NVMe)", "DESPIECE_RECEPCION", Decimal("27.00")),
    ("SSD-512-ALL", "DISCO", "Disco SSD 512GB (SATA / M.2 / NVMe)", "DESPIECE_RECEPCION", Decimal("49.50")),
    ("SSD-1TB-ALL", "DISCO", "Disco SSD 1TB (SATA / M.2 / NVMe)", "DESPIECE_RECEPCION", Decimal("99.00")),
    ("HDD-500G", "DISCO", "Disco Duro HDD 500GB Laptop", "DESPIECE_RECEPCION", Decimal("4.50")),
    ("HDD-1TB", "DISCO", "Disco Duro HDD 1TB Laptop", "DESPIECE_RECEPCION", Decimal("9.00")),
    # CARGADOR (9)
    ("CHG-DPG", "CARGADOR", "Cargador Dell Punta Gruesa", "DESPIECE_RECEPCION", Decimal("7.20")),
    ("CHG-DTC", "CARGADOR", "Cargador Dell Tipo C (USB-C)", "DESPIECE_RECEPCION", Decimal("10.80")),
    ("CHG-DPF", "CARGADOR", "Cargador Dell Punta Fina", "DESPIECE_RECEPCION", Decimal("7.20")),
    ("CHG-HPA", "CARGADOR", "Cargador HP Punta Azul", "DESPIECE_RECEPCION", Decimal("7.20")),
    ("CHG-HPG", "CARGADOR", "Cargador HP Punta Gruesa", "DESPIECE_RECEPCION", Decimal("7.20")),
    ("CHG-HTC", "CARGADOR", "Cargador HP Tipo C (USB-C)", "DESPIECE_RECEPCION", Decimal("10.80")),
    ("CHG-LPC", "CARGADOR", "Cargador Lenovo Punta Cuadrada", "DESPIECE_RECEPCION", Decimal("7.20")),
    ("CHG-LPF", "CARGADOR", "Cargador Lenovo Punta Fina", "DESPIECE_RECEPCION", Decimal("7.20")),
    ("CHG-LTC", "CARGADOR", "Cargador Lenovo Tipo C (USB-C)", "DESPIECE_RECEPCION", Decimal("10.80")),
    # PANTALLA / TECLADO (3)
    ("PANT-HD", "PANTALLA", "Pantalla Laptop HD (1366x768)", "CEMENTERIO", Decimal("40.50")),
    ("PANT-FHD", "PANTALLA", "Pantalla Laptop Full HD (1920x1080)", "CEMENTERIO", Decimal("58.50")),
    ("TEC-USADO", "TECLADO", "Teclado Laptop Usado Funcional", "CEMENTERIO", Decimal("22.50")),
]


def _q2(val: Decimal | float | int | str | None) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _q4(val: Decimal | float | int | str | None) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _hoy_ve() -> date:
    return datetime.now(ZoneInfo(configuracion.ZONA_HORARIA)).date()


def obtener_almacen_guaparo(bd: Session) -> Sucursal:
    """Retorna la sucursal del Almacén Guaparo Norte (ALM-01)."""
    alm = (
        bd.query(Sucursal)
        .filter(
            (Sucursal.nombre.ilike("%Guaparo%"))
            | (Sucursal.nombre.ilike("%Almacén%"))
            | (Sucursal.nombre.ilike("%Almacen%"))
        )
        .order_by(Sucursal.id.asc())
        .first()
    )
    if alm is None:
        alm = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
    if alm is None:
        raise HTTPException(status_code=404, detail="No existe ninguna sucursal de almacén configurada.")
    return alm


def es_sucursal_almacen(sucursal: Sucursal | None) -> bool:
    if sucursal is None:
        return False
    nom = (sucursal.nombre or "").lower()
    return ("guaparo" in nom) or ("almacén" in nom) or ("almacen" in nom) or ("alm-01" in nom)


def es_sucursal_tienda(sucursal: Sucursal | None) -> bool:
    return sucursal is not None and not es_sucursal_almacen(sucursal)


def resolver_sub_almacen_equipo(eq: Equipo) -> str:
    """Devuelve el sub-almacén oficial dentro de ALM-01 de forma segura para registros nuevos y heredados."""
    if getattr(eq, "sub_almacen", None):
        return str(eq.sub_almacen)
    est = (eq.estado or "").upper()
    if est in (EstadoEquipo.LISTO.value, EstadoEquipo.RESERVADO.value):
        return SubAlmacenGuaparo.PRODUCTO_TERMINADO.value
    if est in (EstadoEquipo.POR_INCIDENCIA.value, EstadoEquipo.HOSPITAL.value, EstadoEquipo.DEFECTUOSO.value):
        return SubAlmacenGuaparo.INCIDENCIAS.value
    if est == EstadoEquipo.CEMENTERIO.value:
        return SubAlmacenGuaparo.CEMENTERIO.value
    return SubAlmacenGuaparo.PREPARACION.value


def obtener_tope_despiece_pct(bd: Session) -> Decimal:
    cfg = bd.query(ConfigSubAlmacenes).filter(ConfigSubAlmacenes.clave == CLAVE_TOPE_DESPIECE).first()
    if cfg is None:
        return TOPE_DESPIECE_DEFAULT
    return _q4(cfg.valor_decimal)


def ejecutar_semilla_subalmacenes(bd: Session) -> None:
    """Puebla de forma idempotente los 27 SKUs del Tabulador de Componentes y el tope 70%, y mapea sub_almacen."""
    existentes = {r.sku for r in bd.query(TabuladorComponente.sku).all()}
    cambios = False
    for sku, cat, nom, orig, costo in SEMILLA_TABULADOR_COMPONENTES:
        if sku not in existentes:
            bd.add(
                TabuladorComponente(
                    sku=sku,
                    categoria=cat,
                    nombre=nom,
                    origen_tipico=orig,
                    costo_usd=costo,
                    activo=True,
                )
            )
            cambios = True

    cfg = bd.query(ConfigSubAlmacenes).filter(ConfigSubAlmacenes.clave == CLAVE_TOPE_DESPIECE).first()
    if cfg is None:
        bd.add(
            ConfigSubAlmacenes(
                clave=CLAVE_TOPE_DESPIECE,
                valor_decimal=TOPE_DESPIECE_DEFAULT,
                descripcion="Tope máximo porcentual de costo extraíble por despiece sobre el costo inicial del equipo.",
            )
        )
        cambios = True

    # Mapear sub_almacen de forma segura a equipos activos sin sub_almacen asignado
    equipos_sin_sub = bd.query(Equipo).filter(Equipo.sub_almacen.is_(None)).all()
    for eq in equipos_sin_sub:
        eq.sub_almacen = resolver_sub_almacen_equipo(eq)
        if _q2(eq.costo_base_usd) == Decimal("0") and _q2(eq.costo_compra_usd) > Decimal("0"):
            eq.costo_base_usd = _q2(eq.primer_costo_usd or eq.costo_compra_usd)
        if eq.sub_almacen == SubAlmacenGuaparo.CEMENTERIO.value and _q2(eq.valor_remanente_usd) == Decimal("0"):
            eq.valor_remanente_usd = _q2(eq.costo_final_usd or eq.costo_base_usd or eq.costo_compra_usd)
        cambios = True

    if cambios:
        bd.commit()


def calcular_despiece_con_tope(
    costo_inicial_usd: Decimal,
    piezas: list[dict[str, Any]],
    tope_pct: Decimal = TOPE_DESPIECE_DEFAULT,
) -> dict[str, Any]:
    """
    Calcula el costo a asignar a cada pieza extraída aplicando el Tope Máximo de Despiece (ej. 70%).
    Cada pieza en `piezas` debe traer: `sku`, `nombre`, `categoria`, `cantidad`, `costo_tabulador_usd`.
    Garantiza que `total_extraido <= round(costo_inicial * tope_pct, 2)` y que el equipo base nunca quede <= 0.
    """
    costo_ini = _q2(costo_inicial_usd)
    if costo_ini <= Decimal("0"):
        raise HTTPException(status_code=422, detail="El costo inicial del equipo debe ser mayor a $0.00.")

    tope_max_usd = _q2(costo_ini * Decimal(str(tope_pct)))
    bruto_items: list[dict[str, Any]] = []
    total_bruto = Decimal("0.00")
    for p in piezas:
        cant = int(p.get("cantidad", 1) or 1)
        if cant <= 0:
            continue
        c_tab = _q2(p["costo_tabulador_usd"])
        sub = _q2(c_tab * cant)
        total_bruto += sub
        bruto_items.append(
            {
                "sku": p["sku"],
                "nombre": p["nombre"],
                "categoria": p["categoria"],
                "cantidad": cant,
                "costo_tabulador_unitario_usd": c_tab,
                "subtotal_tabulador_usd": sub,
            }
        )

    prorrateado = False
    detalle_final: list[dict[str, Any]] = []
    if total_bruto <= Decimal("0.00"):
        total_extraido = Decimal("0.00")
    elif total_bruto > tope_max_usd:
        prorrateado = True
        factor = tope_max_usd / total_bruto
        acumulado = Decimal("0.00")
        for idx, item in enumerate(bruto_items):
            if idx == len(bruto_items) - 1:
                sub_asig = _q2(tope_max_usd - acumulado)
            else:
                sub_asig = _q2(item["subtotal_tabulador_usd"] * factor)
                acumulado += sub_asig
            unit_asig = _q4(sub_asig / Decimal(item["cantidad"]))
            detalle_final.append(
                {
                    **item,
                    "costo_asignado_unitario_usd": _q2(unit_asig),
                    "costo_asignado_total_usd": sub_asig,
                }
            )
        total_extraido = tope_max_usd
    else:
        for item in bruto_items:
            detalle_final.append(
                {
                    **item,
                    "costo_asignado_unitario_usd": item["costo_tabulador_unitario_usd"],
                    "costo_asignado_total_usd": item["subtotal_tabulador_usd"],
                }
            )
        total_extraido = _q2(total_bruto)

    costo_base_resultante = _q2(costo_ini - total_extraido)
    return {
        "costo_inicial_usd": costo_ini,
        "tope_max_despiece_pct": Decimal(str(tope_pct)),
        "tope_max_usd": tope_max_usd,
        "total_tabulador_bruto_usd": _q2(total_bruto),
        "prorrateado_por_tope": prorrateado,
        "total_extraido_usd": total_extraido,
        "costo_base_equipo_usd": costo_base_resultante,
        "piezas": detalle_final,
    }


def _obtener_o_crear_articulo_catalogo(
    bd: Session,
    sku: str,
    nombre: str,
    categoria: str,
) -> CatalogoArticulo:
    sku_norm = sku.strip().upper()
    art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.sku == sku_norm).first()
    if art is None:
        art = CatalogoArticulo(
            sku=sku_norm,
            descripcion=nombre,
            tipo=TipoArticulo.COMPONENTE.value,
            categoria=categoria,
            stock_minimo=2,
            activo=True,
        )
        bd.add(art)
        bd.flush()
    return art


def ingresar_componente_ponderado(
    bd: Session,
    *,
    sku: str,
    nombre: str,
    categoria: str,
    cantidad: int,
    costo_total_entrada_usd: Decimal,
    sucursal_id: int,
    referencia: str,
    motivo: str,
    usuario_id: int | None,
) -> StockComponentePonderado:
    """Ingresa stock al sub-almacén COMPONENTES recalculando el Costo Promedio Ponderado."""
    if cantidad <= 0:
        raise HTTPException(status_code=422, detail="La cantidad a ingresar debe ser mayor a 0.")
    sku_norm = sku.strip().upper()
    art = _obtener_o_crear_articulo_catalogo(bd, sku_norm, nombre, categoria)
    costo_ent = _q2(costo_total_entrada_usd)
    unit_ent = _q4(costo_ent / Decimal(cantidad))

    stock = (
        bd.query(StockComponentePonderado)
        .filter(
            StockComponentePonderado.sku == sku_norm,
            StockComponentePonderado.sucursal_id == sucursal_id,
        )
        .first()
    )
    if stock is None:
        stock = StockComponentePonderado(
            sku=sku_norm,
            articulo_id=art.id,
            sucursal_id=sucursal_id,
            sub_almacen=SubAlmacenGuaparo.COMPONENTES.value,
            cantidad=cantidad,
            costo_promedio_usd=unit_ent,
            valor_total_usd=costo_ent,
        )
        bd.add(stock)
    else:
        nueva_cant = int(stock.cantidad) + cantidad
        nuevo_valor = _q2(Decimal(str(stock.valor_total_usd)) + costo_ent)
        stock.cantidad = nueva_cant
        stock.valor_total_usd = nuevo_valor
        stock.costo_promedio_usd = _q4(nuevo_valor / Decimal(nueva_cant)) if nueva_cant > 0 else Decimal("0")
        stock.articulo_id = art.id

    bd.add(
        MovimientoInventario(
            tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
            articulo_id=art.id,
            sucursal_id=sucursal_id,
            cantidad=cantidad,
            costo_unitario_usd=_q2(unit_ent),
            documento_ref=referencia[:100],
            motivo=motivo[:255],
            usuario_id=usuario_id,
        )
    )
    bd.flush()
    return stock


def descontar_componente_ponderado(
    bd: Session,
    *,
    sku: str,
    cantidad: int,
    sucursal_id: int,
    referencia: str,
    motivo: str,
    usuario_id: int | None,
) -> tuple[StockComponentePonderado, Decimal]:
    """Descuenta del sub-almacén COMPONENTES a Costo Promedio Ponderado y retorna (stock, costo_total_usd)."""
    if cantidad <= 0:
        raise HTTPException(status_code=422, detail="La cantidad a descontar debe ser mayor a 0.")
    sku_norm = sku.strip().upper()
    stock = (
        bd.query(StockComponentePonderado)
        .filter(
            StockComponentePonderado.sku == sku_norm,
            StockComponentePonderado.sucursal_id == sucursal_id,
        )
        .first()
    )
    if stock is None or int(stock.cantidad) < cantidad:
        disp = int(stock.cantidad) if stock else 0
        raise HTTPException(
            status_code=422,
            detail=f"Stock insuficiente en sub-almacén COMPONENTES para SKU '{sku_norm}' (disponible: {disp}, solicitado: {cantidad}).",
        )

    if int(stock.cantidad) == cantidad:
        costo_salida = _q2(stock.valor_total_usd)
        stock.cantidad = 0
        stock.valor_total_usd = Decimal("0.00")
    else:
        costo_salida = _q2(Decimal(str(stock.costo_promedio_usd)) * Decimal(cantidad))
        stock.cantidad = int(stock.cantidad) - cantidad
        stock.valor_total_usd = max(Decimal("0.00"), _q2(Decimal(str(stock.valor_total_usd)) - costo_salida))

    bd.add(
        MovimientoInventario(
            tipo=TipoMovimientoInventario.TALLER.value,
            articulo_id=stock.articulo_id,
            sucursal_id=sucursal_id,
            cantidad=-cantidad,
            costo_unitario_usd=_q2(costo_salida / Decimal(cantidad)),
            documento_ref=referencia[:100],
            motivo=motivo[:255],
            usuario_id=usuario_id,
        )
    )
    bd.flush()
    return stock, costo_salida


def registrar_evento_costo(
    bd: Session,
    *,
    equipo_id: int,
    evento: str,
    descripcion: str,
    monto_delta_usd: Decimal,
    costo_resultante_usd: Decimal,
    sub_almacen_destino: str | None = None,
    sku_componente: str | None = None,
    cantidad: int = 1,
    referencia: str = "",
    usuario_id: int | None = None,
) -> HistorialCostoEquipo:
    reg = HistorialCostoEquipo(
        equipo_id=equipo_id,
        evento=evento,
        descripcion=descripcion,
        sku_componente=sku_componente,
        cantidad=cantidad,
        monto_delta_usd=_q2(monto_delta_usd),
        costo_resultante_usd=_q2(costo_resultante_usd),
        sub_almacen_destino=sub_almacen_destino,
        referencia=referencia[:120],
        usuario_id=usuario_id,
    )
    bd.add(reg)
    bd.flush()
    return reg


def recepcionar_y_desarmar_equipo(
    bd: Session,
    *,
    serial: str,
    marca: str,
    modelo: str,
    costo_inicial_usd: Decimal,
    skus_extraidos: list[dict[str, Any]],
    cuenta_origen_codigo: str,
    origen_referencia: str,
    nota: str,
    usuario: Usuario,
    sucursal_id: int | None = None,
    equipo_existente_id: int | None = None,
) -> dict[str, Any]:
    """
    Flujo atómico de Recepción y Desarme:
    - Calcula el despiece con Tope Máximo (70% por defecto).
    - Ingresa piezas a COMPONENTES (1.1.05) con Costo Promedio Ponderado.
    - Ingresa equipo base a PREPARACION (1.1.04) con costo_base_usd = costo_inicial - total_extraido.
    - Registra Hoja de Vida Financiera y genera asiento contable cuadrado ($0.00).
    """
    almacen = (
        bd.query(Sucursal).filter(Sucursal.id == sucursal_id).first()
        if sucursal_id
        else obtener_almacen_guaparo(bd)
    )
    if almacen is None:
        almacen = obtener_almacen_guaparo(bd)

    serial_norm = serial.strip().upper()
    if not serial_norm:
        raise HTTPException(status_code=422, detail="El serial del equipo es obligatorio.")

    # Resolver SKUs del Tabulador
    piezas_eval: list[dict[str, Any]] = []
    for item in skus_extraidos:
        sku_in = str(item.get("sku", "")).strip().upper()
        cant_in = int(item.get("cantidad", 1) or 1)
        if not sku_in or cant_in <= 0:
            continue
        tab = (
            bd.query(TabuladorComponente)
            .filter(TabuladorComponente.sku == sku_in, TabuladorComponente.activo.is_(True))
            .first()
        )
        if tab is None:
            raise HTTPException(status_code=404, detail=f"SKU '{sku_in}' no existe o está inactivo en el Tabulador de Componentes.")
        piezas_eval.append(
            {
                "sku": tab.sku,
                "nombre": tab.nombre,
                "categoria": tab.categoria,
                "cantidad": cant_in,
                "costo_tabulador_usd": tab.costo_usd,
            }
        )

    tope_pct = obtener_tope_despiece_pct(bd)
    calculo = calcular_despiece_con_tope(costo_inicial_usd, piezas_eval, tope_pct=tope_pct)
    total_extraido = calculo["total_extraido_usd"]
    costo_base = calculo["costo_base_equipo_usd"]
    costo_ini = calculo["costo_inicial_usd"]

    # Crear o actualizar Equipo
    if equipo_existente_id is not None:
        eq = bd.query(Equipo).filter(Equipo.id == equipo_existente_id).first()
        if eq is None:
            raise HTTPException(status_code=404, detail="Equipo no encontrado.")
    else:
        eq_dup = bd.query(Equipo).filter(Equipo.serial == serial_norm).first()
        if eq_dup is not None:
            raise HTTPException(status_code=409, detail=f"Ya existe un equipo registrado con el serial '{serial_norm}'.")
        eq = Equipo(
            serial=serial_norm,
            marca=marca.strip(),
            modelo=modelo.strip(),
            ubicacion_id=almacen.id,
            recibido_por_id=usuario.id,
            fecha_recepcion=_hoy_ve(),
        )
        bd.add(eq)

    eq.ubicacion_id = almacen.id
    eq.sub_almacen = SubAlmacenGuaparo.PREPARACION.value
    eq.estado = EstadoEquipo.POR_PREPARAR.value
    eq.costo_compra_usd = costo_ini
    eq.primer_costo_usd = costo_ini
    eq.costo_base_usd = costo_base
    eq.costo_prep_usd = Decimal("0.00")
    eq.costo_componentes_usd = Decimal("0.00")
    eq.costo_final_usd = costo_base
    if nota.strip():
        eq.nota = nota.strip()
    bd.flush()

    ref_doc = origen_referencia.strip() or f"REC-DES-{eq.serial}"
    registrar_evento_costo(
        bd,
        equipo_id=eq.id,
        evento="RECEPCION_INICIAL",
        descripcion=f"Recepción inicial del serial {eq.serial} ({eq.marca} {eq.modelo})",
        monto_delta_usd=costo_ini,
        costo_resultante_usd=costo_ini,
        sub_almacen_destino=SubAlmacenGuaparo.PREPARACION.value,
        referencia=ref_doc,
        usuario_id=usuario.id,
    )

    acumulado_restante = costo_ini
    for p in calculo["piezas"]:
        ingresar_componente_ponderado(
            bd,
            sku=p["sku"],
            nombre=p["nombre"],
            categoria=p["categoria"],
            cantidad=p["cantidad"],
            costo_total_entrada_usd=p["costo_asignado_total_usd"],
            sucursal_id=almacen.id,
            referencia=ref_doc,
            motivo=f"Despiece en recepción de serial {eq.serial}",
            usuario_id=usuario.id,
        )
        acumulado_restante = _q2(acumulado_restante - p["costo_asignado_total_usd"])
        registrar_evento_costo(
            bd,
            equipo_id=eq.id,
            evento="DESPIECE_RECEPCION",
            descripcion=f"Extraído a COMPONENTES: {p['cantidad']}x {p['nombre']} ({p['sku']})"
            + (" [prorrateado tope 70%]" if calculo["prorrateado_por_tope"] else ""),
            sku_componente=p["sku"],
            cantidad=p["cantidad"],
            monto_delta_usd=-p["costo_asignado_total_usd"],
            costo_resultante_usd=acumulado_restante,
            sub_almacen_destino=SubAlmacenGuaparo.COMPONENTES.value,
            referencia=ref_doc,
            usuario_id=usuario.id,
        )

    # Asiento contable cuadrado: Débito 1.1.05 (total_extraido) + Débito 1.1.04 (costo_base) vs Crédito cuenta_origen
    lineas_asiento: list[dict[str, Any]] = []
    if total_extraido > Decimal("0.00"):
        lineas_asiento.append(
            {
                "cuenta_codigo": "1.1.05",
                "debe_usd": total_extraido,
                "haber_usd": Decimal("0.00"),
                "nota": f"Componentes extraídos en recepción - Serial {eq.serial}",
            }
        )
    if costo_base > Decimal("0.00"):
        lineas_asiento.append(
            {
                "cuenta_codigo": "1.1.04",
                "debe_usd": costo_base,
                "haber_usd": Decimal("0.00"),
                "nota": f"Equipo base en preparación - Serial {eq.serial}",
            }
        )
    lineas_asiento.append(
        {
            "cuenta_codigo": cuenta_origen_codigo.strip() or "1.1.06",
            "debe_usd": Decimal("0.00"),
            "haber_usd": costo_ini,
            "nota": f"Origen recepción/desarme - {ref_doc}",
        }
    )

    asiento = crear_asiento_contable(
        bd=bd,
        usuario=usuario,
        fecha_op=_hoy_ve(),
        descripcion=f"Recepción y desarme Serial {eq.serial} ({ref_doc})",
        origen_tipo="RECEPCION_DESARME",
        origen_id=eq.id,
        lineas=lineas_asiento,
    )

    return {
        "equipo": eq,
        "calculo": calculo,
        "asiento_id": asiento.id,
    }


def finalizar_preparacion_equipo(
    bd: Session,
    *,
    equipo_id: int,
    skus_instalados: list[dict[str, Any]],
    nota: str,
    usuario: Usuario,
    especificaciones: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Instala componentes desde COMPONENTES (1.1.05 -> 1.1.04), cierra costo_final_usd = costo_base + costo_prep,
    mueve el equipo de PREPARACION -> PRODUCTO_TERMINADO (LISTO) y reclasifica 1.1.04 -> 1.1.03.
    """
    eq = bd.query(Equipo).filter(Equipo.id == equipo_id).first()
    if eq is None:
        raise HTTPException(status_code=404, detail="Equipo no encontrado.")

    if bool(eq.serial_provisional):
        raise HTTPException(
            status_code=422,
            detail="Debe regularizar el serial real del equipo antes de pasarlo a Producto Terminado.",
        )

    sub_actual = resolver_sub_almacen_equipo(eq)
    if sub_actual not in (SubAlmacenGuaparo.PREPARACION.value, SubAlmacenGuaparo.INCIDENCIAS.value):
        raise HTTPException(
            status_code=422,
            detail=f"El equipo '{eq.serial}' está en '{sub_actual}' y debe estar en PREPARACION para finalizar.",
        )

    costo_base = _q2(eq.costo_base_usd if _q2(eq.costo_base_usd) > 0 else (eq.primer_costo_usd or eq.costo_compra_usd))
    eq.costo_base_usd = costo_base
    costo_prep_prev = _q2(eq.costo_prep_usd or eq.costo_componentes_usd)
    total_instalado_ahora = Decimal("0.00")
    piezas_aplicadas: list[dict[str, Any]] = []
    ref_prep = f"PREP-{eq.serial}"

    for item in skus_instalados:
        sku_in = str(item.get("sku", "")).strip().upper()
        cant_in = int(item.get("cantidad", 1) or 1)
        if not sku_in or cant_in <= 0:
            continue
        _stk, costo_comp = descontar_componente_ponderado(
            bd,
            sku=sku_in,
            cantidad=cant_in,
            sucursal_id=eq.ubicacion_id,
            referencia=ref_prep,
            motivo=f"Instalado en preparación del serial {eq.serial}",
            usuario_id=usuario.id,
        )
        total_instalado_ahora = _q2(total_instalado_ahora + costo_comp)
        piezas_aplicadas.append({"sku": sku_in, "cantidad": cant_in, "costo_usd": costo_comp})
        registrar_evento_costo(
            bd,
            equipo_id=eq.id,
            evento="COMPONENTE_INSTALADO",
            descripcion=f"Instalado desde COMPONENTES: {cant_in}x {sku_in}",
            sku_componente=sku_in,
            cantidad=cant_in,
            monto_delta_usd=costo_comp,
            costo_resultante_usd=_q2(costo_base + costo_prep_prev + total_instalado_ahora),
            sub_almacen_destino=SubAlmacenGuaparo.PREPARACION.value,
            referencia=ref_prep,
            usuario_id=usuario.id,
        )

    # Asiento 1: reclasificar componentes instalados 1.1.05 -> 1.1.04
    asiento_comp_id = None
    if total_instalado_ahora > Decimal("0.00"):
        as_c = crear_asiento_contable(
            bd=bd,
            usuario=usuario,
            fecha_op=_hoy_ve(),
            descripcion=f"Componentes instalados en preparación - Serial {eq.serial}",
            origen_tipo="PREPARACION_COMPONENTES",
            origen_id=eq.id,
            lineas=[
                {"cuenta_codigo": "1.1.04", "debe_usd": total_instalado_ahora, "haber_usd": Decimal("0.00"), "nota": f"Prep {eq.serial}"},
                {"cuenta_codigo": "1.1.05", "debe_usd": Decimal("0.00"), "haber_usd": total_instalado_ahora, "nota": f"Salida componentes {eq.serial}"},
            ],
        )
        asiento_comp_id = as_c.id

    costo_prep_total = _q2(costo_prep_prev + total_instalado_ahora)
    costo_final = _q2(costo_base + costo_prep_total)

    eq.costo_prep_usd = costo_prep_total
    eq.costo_componentes_usd = costo_prep_total
    eq.costo_final_usd = costo_final
    eq.sub_almacen = SubAlmacenGuaparo.PRODUCTO_TERMINADO.value
    eq.estado = EstadoEquipo.LISTO.value
    eq.especificaciones_verificadas = True
    eq.fecha_revision_tecnica = _hoy_ve()
    eq.tecnico_revision = usuario.nombre
    if nota.strip():
        eq.observaciones_tecnico = nota.strip()
    if especificaciones:
        for campo in ("procesador", "configuracion", "windows_os", "ram_detectada", "disco_detectado", "bateria_salud_real"):
            if campo in especificaciones and especificaciones[campo] is not None:
                setattr(eq, campo, str(especificaciones[campo])[:255])

    registrar_evento_costo(
        bd,
        equipo_id=eq.id,
        evento="FINALIZAR_PREPARACION",
        descripcion=f"Equipo terminado listo para despacho a tiendas (Base ${costo_base:.2f} + Prep ${costo_prep_total:.2f})",
        monto_delta_usd=Decimal("0.00"),
        costo_resultante_usd=costo_final,
        sub_almacen_destino=SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
        referencia=ref_prep,
        usuario_id=usuario.id,
    )

    # Asiento 2: reclasificar 1.1.04 -> 1.1.03 por costo_final_usd
    asiento_term_id = None
    if costo_final > Decimal("0.00"):
        as_t = crear_asiento_contable(
            bd=bd,
            usuario=usuario,
            fecha_op=_hoy_ve(),
            descripcion=f"Cierre de preparación a Producto Terminado - Serial {eq.serial}",
            origen_tipo="PRODUCTO_TERMINADO",
            origen_id=eq.id,
            lineas=[
                {"cuenta_codigo": "1.1.03", "debe_usd": costo_final, "haber_usd": Decimal("0.00"), "nota": f"Producto Terminado {eq.serial}"},
                {"cuenta_codigo": "1.1.04", "debe_usd": Decimal("0.00"), "haber_usd": costo_final, "nota": f"Salida Preparación {eq.serial}"},
            ],
        )
        asiento_term_id = as_t.id

    return {
        "equipo": eq,
        "piezas_instaladas": piezas_aplicadas,
        "costo_base_usd": costo_base,
        "costo_prep_usd": costo_prep_total,
        "costo_final_usd": costo_final,
        "asiento_componentes_id": asiento_comp_id,
        "asiento_producto_terminado_id": asiento_term_id,
    }


def mover_equipo_subalmacen(
    bd: Session,
    *,
    equipo_id: int,
    destino_sub_almacen: str,
    motivo: str,
    usuario: Usuario,
) -> Equipo:
    """Mueve un equipo entre PREPARACION -> INCIDENCIAS o INCIDENCIAS -> CEMENTERIO conservando su costo."""
    eq = bd.query(Equipo).filter(Equipo.id == equipo_id).first()
    if eq is None:
        raise HTTPException(status_code=404, detail="Equipo no encontrado.")

    dest = destino_sub_almacen.strip().upper()
    sub_anterior = resolver_sub_almacen_equipo(eq)
    est_anterior = (eq.estado or "").strip().upper()
    venia_de_terminado = (
        sub_anterior == SubAlmacenGuaparo.PRODUCTO_TERMINADO.value
        or est_anterior == EstadoEquipo.LISTO.value
    )
    costo_actual = _q2(eq.costo_final_usd if _q2(eq.costo_final_usd) > 0 else (eq.costo_base_usd or eq.costo_compra_usd))

    if dest == SubAlmacenGuaparo.INCIDENCIAS.value:
        eq.sub_almacen = SubAlmacenGuaparo.INCIDENCIAS.value
        eq.estado = EstadoEquipo.POR_INCIDENCIA.value
        eq.valor_remanente_usd = costo_actual
        if venia_de_terminado and costo_actual > Decimal("0.00"):
            crear_asiento_contable(
                bd=bd,
                usuario=usuario,
                fecha_op=_hoy_ve(),
                descripcion=f"Reclasificación Producto Terminado -> Incidencias ({eq.serial})",
                origen_tipo="RECLASIFICACION_INCIDENCIAS",
                origen_id=eq.id,
                lineas=[
                    {"cuenta_codigo": "1.1.04", "debe_usd": costo_actual, "haber_usd": Decimal("0.00"), "nota": f"Ingreso Incidencias {eq.serial}"},
                    {"cuenta_codigo": "1.1.03", "debe_usd": Decimal("0.00"), "haber_usd": costo_actual, "nota": f"Salida Producto Terminado {eq.serial}"},
                ],
            )
        registrar_evento_costo(
            bd,
            equipo_id=eq.id,
            evento="PASO_INCIDENCIAS",
            descripcion=motivo.strip() or "Trasladado a Almacén de Incidencias",
            monto_delta_usd=Decimal("0.00"),
            costo_resultante_usd=costo_actual,
            sub_almacen_destino=SubAlmacenGuaparo.INCIDENCIAS.value,
            usuario_id=usuario.id,
        )
    elif dest == SubAlmacenGuaparo.CEMENTERIO.value:
        eq.sub_almacen = SubAlmacenGuaparo.CEMENTERIO.value
        eq.estado = EstadoEquipo.CEMENTERIO.value
        eq.valor_remanente_usd = costo_actual
        registrar_evento_costo(
            bd,
            equipo_id=eq.id,
            evento="PASO_CEMENTERIO",
            descripcion=motivo.strip() or "Enviado a Cementerio como equipo donante",
            monto_delta_usd=Decimal("0.00"),
            costo_resultante_usd=costo_actual,
            sub_almacen_destino=SubAlmacenGuaparo.CEMENTERIO.value,
            usuario_id=usuario.id,
        )
    elif dest == SubAlmacenGuaparo.PREPARACION.value:
        eq.sub_almacen = SubAlmacenGuaparo.PREPARACION.value
        eq.estado = EstadoEquipo.POR_PREPARAR.value
        registrar_evento_costo(
            bd,
            equipo_id=eq.id,
            evento="RETORNO_PREPARACION",
            descripcion=motivo.strip() or "Retornado a Preparación",
            monto_delta_usd=Decimal("0.00"),
            costo_resultante_usd=costo_actual,
            sub_almacen_destino=SubAlmacenGuaparo.PREPARACION.value,
            usuario_id=usuario.id,
        )
    else:
        raise HTTPException(status_code=422, detail=f"Destino de sub-almacén inválido: '{dest}'.")

    bd.flush()
    return eq


def extraer_componente_cementerio(
    bd: Session,
    *,
    equipo_donante_id: int,
    sku: str,
    cantidad: int,
    destino_tipo: str,  # COMPONENTES | PREPARACION | SERVICIO_TECNICO
    equipo_destino_id: int | None,
    orden_st_id: int | None,
    nota: str,
    usuario: Usuario,
) -> dict[str, Any]:
    """
    Extrae una pieza de un donante en CEMENTERIO (topada a valor_remanente_usd) hacia:
      1. COMPONENTES (1.1.04 -> 1.1.05 + Costo Promedio Ponderado)
      2. PREPARACION (descuenta del donante y suma a costo_prep_usd del equipo destino en 1.1.04)
      3. SERVICIO_TECNICO (descuenta del donante, suma costo repuesto a la orden ST y contabiliza 6.1.03 vs 1.1.04)
    """
    donante = bd.query(Equipo).filter(Equipo.id == equipo_donante_id).first()
    if donante is None:
        raise HTTPException(status_code=404, detail="Equipo donante no encontrado.")
    sub_donante = resolver_sub_almacen_equipo(donante)
    if sub_donante not in (SubAlmacenGuaparo.CEMENTERIO.value, SubAlmacenGuaparo.INCIDENCIAS.value):
        raise HTTPException(
            status_code=422,
            detail="El equipo debe estar en el sub-almacén INCIDENCIAS o CEMENTERIO para extraer componentes.",
        )

    remanente = _q2(donante.valor_remanente_usd)
    if remanente <= Decimal("0.00"):
        remanente = _q2(donante.costo_final_usd or donante.costo_base_usd or donante.costo_compra_usd)
    if remanente <= Decimal("0.00"):
        raise HTTPException(status_code=422, detail="El equipo ya no tiene valor remanente disponible ($0.00).")

    sku_norm = sku.strip().upper()
    tab = bd.query(TabuladorComponente).filter(TabuladorComponente.sku == sku_norm, TabuladorComponente.activo.is_(True)).first()
    if tab is None:
        raise HTTPException(status_code=404, detail=f"SKU '{sku_norm}' no encontrado en el Tabulador de Componentes.")

    cant = max(1, int(cantidad or 1))
    costo_teorico = _q2(Decimal(str(tab.costo_usd)) * Decimal(cant))
    costo_extraido = min(costo_teorico, remanente)
    nuevo_remanente = _q2(remanente - costo_extraido)

    donante.valor_remanente_usd = nuevo_remanente
    donante.costo_final_usd = nuevo_remanente
    # Ajustar costo_prep_usd / costo_base_usd para que al repreparar luego no duplique el costo extraído
    prep_act = _q2(donante.costo_prep_usd or donante.costo_componentes_usd)
    if prep_act >= costo_extraido:
        donante.costo_prep_usd = _q2(prep_act - costo_extraido)
        donante.costo_componentes_usd = donante.costo_prep_usd
    else:
        resto_base = _q2(costo_extraido - prep_act)
        donante.costo_prep_usd = Decimal("0.00")
        donante.costo_componentes_usd = Decimal("0.00")
        base_act = _q2(donante.costo_base_usd or donante.costo_compra_usd)
        donante.costo_base_usd = max(Decimal("0.00"), _q2(base_act - resto_base))
    dest = destino_tipo.strip().upper()
    asiento_id = None
    es_inc = sub_donante == SubAlmacenGuaparo.INCIDENCIAS.value
    ref_des = f"{'INC' if es_inc else 'CEM'}-{donante.serial}"
    etiqueta_origen = "Incidencias" if es_inc else "Cementerio"

    if dest == "COMPONENTES":
        ingresar_componente_ponderado(
            bd,
            sku=tab.sku,
            nombre=tab.nombre,
            categoria=tab.categoria,
            cantidad=cant,
            costo_total_entrada_usd=costo_extraido,
            sucursal_id=donante.ubicacion_id,
            referencia=ref_des,
            motivo=f"Extracción desde {etiqueta_origen} ({donante.serial})",
            usuario_id=usuario.id,
        )
        asiento = crear_asiento_contable(
            bd=bd,
            usuario=usuario,
            fecha_op=_hoy_ve(),
            descripcion=f"Extracción {etiqueta_origen} {donante.serial} -> COMPONENTES ({tab.sku})",
            origen_tipo="INCIDENCIAS_EXTRACCION" if es_inc else "CEMENTERIO_EXTRACCION",
            origen_id=donante.id,
            lineas=[
                {"cuenta_codigo": "1.1.05", "debe_usd": costo_extraido, "haber_usd": Decimal("0.00"), "nota": f"Pieza {tab.sku}"},
                {"cuenta_codigo": "1.1.04", "debe_usd": Decimal("0.00"), "haber_usd": costo_extraido, "nota": f"Equipo {donante.serial} ({etiqueta_origen})"},
            ],
        )
        asiento_id = asiento.id
        desc_don = f"Extraído {cant}x {tab.sku} hacia COMPONENTES. {nota}".strip()

    elif dest == "PREPARACION":
        if not equipo_destino_id:
            raise HTTPException(status_code=422, detail="Debes indicar equipo_destino_id para enviar la pieza a PREPARACION.")
        eq_dest = bd.query(Equipo).filter(Equipo.id == equipo_destino_id).first()
        if eq_dest is None:
            raise HTTPException(status_code=404, detail="Equipo destino en preparación no encontrado.")
        if resolver_sub_almacen_equipo(eq_dest) not in (SubAlmacenGuaparo.PREPARACION.value, SubAlmacenGuaparo.INCIDENCIAS.value):
            raise HTTPException(status_code=422, detail="El equipo destino debe estar en PREPARACION o INCIDENCIAS.")

        eq_dest.costo_prep_usd = _q2(Decimal(str(eq_dest.costo_prep_usd)) + costo_extraido)
        eq_dest.costo_componentes_usd = eq_dest.costo_prep_usd
        base_dest = _q2(eq_dest.costo_base_usd if _q2(eq_dest.costo_base_usd) > 0 else eq_dest.costo_compra_usd)
        eq_dest.costo_base_usd = base_dest
        eq_dest.costo_final_usd = _q2(base_dest + eq_dest.costo_prep_usd)

        registrar_evento_costo(
            bd,
            equipo_id=eq_dest.id,
            evento="COMPONENTE_INSTALADO",
            descripcion=f"Pieza {cant}x {tab.sku} recibida desde Cementerio (donante {donante.serial}). {nota}".strip(),
            sku_componente=tab.sku,
            cantidad=cant,
            monto_delta_usd=costo_extraido,
            costo_resultante_usd=eq_dest.costo_final_usd,
            sub_almacen_destino=SubAlmacenGuaparo.PREPARACION.value,
            referencia=ref_des,
            usuario_id=usuario.id,
        )
        # Ambos están en 1.1.04: registramos asiento de reclasificación interna cuadrado (1.1.04 -> 1.1.04) para trazabilidad
        asiento = crear_asiento_contable(
            bd=bd,
            usuario=usuario,
            fecha_op=_hoy_ve(),
            descripcion=f"Deshuese Cementerio {donante.serial} -> Preparación {eq_dest.serial} ({tab.sku})",
            origen_tipo="CEMENTERIO_A_PREP",
            origen_id=donante.id,
            lineas=[
                {"cuenta_codigo": "1.1.04", "debe_usd": costo_extraido, "haber_usd": Decimal("0.00"), "nota": f"Destino {eq_dest.serial}"},
                {"cuenta_codigo": "1.1.04", "debe_usd": Decimal("0.00"), "haber_usd": costo_extraido, "nota": f"Donante {donante.serial}"},
            ],
        )
        asiento_id = asiento.id
        desc_don = f"Extraído {cant}x {tab.sku} hacia equipo en Preparación ({eq_dest.serial}). {nota}".strip()

    elif dest == "SERVICIO_TECNICO":
        if not orden_st_id:
            raise HTTPException(status_code=422, detail="Debes indicar orden_st_id para enviar la pieza a Servicio Técnico.")
        orden = bd.query(OrdenRecepcionTecnica).filter(OrdenRecepcionTecnica.id == orden_st_id).first()
        caso = None
        if orden is not None:
            orden.costo_garantia_usd = _q2(Decimal(str(getattr(orden, "costo_garantia_usd", 0) or 0)) + costo_extraido)
            ref_st = orden.codigo
        else:
            caso = bd.query(CasoPostventa).filter(CasoPostventa.id == orden_st_id).first()
            if caso is None:
                raise HTTPException(status_code=404, detail="Orden o Caso de Servicio Técnico no encontrado.")
            caso.costo_repuestos_usd = _q2(Decimal(str(getattr(caso, "costo_repuestos_usd", 0) or 0)) + costo_extraido)
            ref_st = caso.numero_caso

        asiento = crear_asiento_contable(
            bd=bd,
            usuario=usuario,
            fecha_op=_hoy_ve(),
            descripcion=f"Deshuese Cementerio {donante.serial} -> Servicio Técnico {ref_st} ({tab.sku})",
            origen_tipo="CEMENTERIO_A_ST",
            origen_id=donante.id,
            lineas=[
                {"cuenta_codigo": "6.1.03", "debe_usd": costo_extraido, "haber_usd": Decimal("0.00"), "nota": f"Repuesto {tab.sku} para ST {ref_st}"},
                {"cuenta_codigo": "1.1.04", "debe_usd": Decimal("0.00"), "haber_usd": costo_extraido, "nota": f"Donante Cementerio {donante.serial}"},
            ],
        )
        asiento_id = asiento.id
        desc_don = f"Extraído {cant}x {tab.sku} hacia Servicio Técnico ({ref_st}). {nota}".strip()
    else:
        raise HTTPException(status_code=422, detail="destino_tipo debe ser COMPONENTES, PREPARACION o SERVICIO_TECNICO.")

    registrar_evento_costo(
        bd,
        equipo_id=donante.id,
        evento="EXTRACCION_CEMENTERIO",
        descripcion=desc_don,
        sku_componente=tab.sku,
        cantidad=cant,
        monto_delta_usd=-costo_extraido,
        costo_resultante_usd=nuevo_remanente,
        sub_almacen_destino=dest,
        referencia=ref_des,
        usuario_id=usuario.id,
    )

    return {
        "donante_id": donante.id,
        "donante_serial": donante.serial,
        "sku": tab.sku,
        "cantidad": cant,
        "destino_tipo": dest,
        "costo_extraido_usd": costo_extraido,
        "valor_remanente_anterior_usd": remanente,
        "valor_remanente_nuevo_usd": nuevo_remanente,
        "asiento_id": asiento_id,
    }


def dar_baja_cementerio(
    bd: Session,
    *,
    equipo_id: int,
    motivo: str,
    usuario: Usuario,
) -> dict[str, Any]:
    """Da de baja (chatarra) un equipo en CEMENTERIO llevando su valor remanente a gasto de merma (7.3.02 vs 1.1.04)."""
    eq = bd.query(Equipo).filter(Equipo.id == equipo_id).first()
    if eq is None:
        raise HTTPException(status_code=404, detail="Equipo no encontrado.")
    if resolver_sub_almacen_equipo(eq) != SubAlmacenGuaparo.CEMENTERIO.value:
        raise HTTPException(status_code=422, detail="Solo se pueden dar de baja por chatarra equipos en CEMENTERIO.")

    remanente = _q2(eq.valor_remanente_usd)
    asiento_id = None
    if remanente > Decimal("0.00"):
        asiento = crear_asiento_contable(
            bd=bd,
            usuario=usuario,
            fecha_op=_hoy_ve(),
            descripcion=f"Baja por chatarra/merma Cementerio - Serial {eq.serial}: {motivo.strip()}",
            origen_tipo="BAJA_CEMENTERIO",
            origen_id=eq.id,
            lineas=[
                {"cuenta_codigo": "7.3.02", "debe_usd": remanente, "haber_usd": Decimal("0.00"), "nota": f"Merma/Desecho {eq.serial}"},
                {"cuenta_codigo": "1.1.04", "debe_usd": Decimal("0.00"), "haber_usd": remanente, "nota": f"Baja Cementerio {eq.serial}"},
            ],
        )
        asiento_id = asiento.id

    eq.valor_remanente_usd = Decimal("0.00")
    eq.costo_final_usd = Decimal("0.00")
    eq.estado = EstadoEquipo.DEFECTUOSO.value
    eq.sub_almacen = "BAJA_CHATARRA"
    eq.nota = f"{eq.nota} | BAJA CHATARRA: {motivo.strip()}".strip(" |")

    registrar_evento_costo(
        bd,
        equipo_id=eq.id,
        evento="BAJA_CHATARRA",
        descripcion=f"Baja definitiva por chatarra: {motivo.strip()}",
        monto_delta_usd=-remanente,
        costo_resultante_usd=Decimal("0.00"),
        sub_almacen_destino="BAJA_CHATARRA",
        referencia=f"BAJA-{eq.serial}",
        usuario_id=usuario.id,
    )

    return {
        "equipo_id": eq.id,
        "serial": eq.serial,
        "merma_contabilizada_usd": remanente,
        "asiento_id": asiento_id,
    }
