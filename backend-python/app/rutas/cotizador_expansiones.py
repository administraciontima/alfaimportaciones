from __future__ import annotations

from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from app.utils.timezone import now_caracas

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import RolUsuario, Sucursal, TasaDiaria, Usuario
from app.modelos_cotizador import PrecioExpansion
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    StockComponentePonderado,
    SubAlmacenGuaparo,
)
from app.rutas.tasas import obtener_fecha_hoy, obtener_tasa_vigente_bd
from app.seguridad import ROLES_ADMINISTRATIVOS, obtener_usuario_actual
from app.utils.permisos import obtener_permisos_efectivos

enrutador = APIRouter(prefix="/api", tags=["Cotizador y Expansiones"])

ROLES_COTIZADOR_PERMITIDOS = {
    RolUsuario.ASESORA.value,
    RolUsuario.ENCARGADO_TIENDA.value,
    RolUsuario.LIDER.value,
    RolUsuario.LIDER_VENTAS.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.DIRECCION.value,
    "ASESOR",
    "ASESOR_ONLINE",
    "ADMIN",
    "DIRECTOR",
}

ROLES_ADMIN_SET = {getattr(r, "value", str(r)) for r in ROLES_ADMINISTRATIVOS} | {"ADMIN", "DIRECTOR"}

# Filas base en $0.00 (inactivas hasta que Administración o usuario autorizado cargue precios reales)
SEMILLA_PRECIOS_EXPANSION: list[dict[str, Any]] = [
    {
        "codigo": "RAM-DDR3-4G-ADD",
        "tipo": "RAM",
        "modalidad": "ADICIONAL",
        "etiqueta": "+4GB RAM DDR3 Adicional",
        "descripcion": "Instalación de módulo adicional de 4GB DDR3 en laptop compatible.",
        "sku_componente_referencia": "RAM-DDR3-4G",
        "precio_venta_usd": Decimal("0.00"),
        "activo": False,
        "orden_visual": 10,
    },
    {
        "codigo": "RAM-DDR3-8G-ADD",
        "tipo": "RAM",
        "modalidad": "ADICIONAL",
        "etiqueta": "+8GB RAM DDR3 Adicional",
        "descripcion": "Instalación de módulo adicional de 8GB DDR3 en laptop compatible.",
        "sku_componente_referencia": "RAM-DDR3-8G",
        "precio_venta_usd": Decimal("0.00"),
        "activo": False,
        "orden_visual": 20,
    },
    {
        "codigo": "RAM-DDR4-4G-ADD",
        "tipo": "RAM",
        "modalidad": "ADICIONAL",
        "etiqueta": "+4GB RAM DDR4 Adicional",
        "descripcion": "Instalación de módulo adicional de 4GB DDR4.",
        "sku_componente_referencia": "RAM-DDR4-4G",
        "precio_venta_usd": Decimal("0.00"),
        "activo": False,
        "orden_visual": 30,
    },
    {
        "codigo": "RAM-DDR4-8G-ADD",
        "tipo": "RAM",
        "modalidad": "ADICIONAL",
        "etiqueta": "+8GB RAM DDR4 Adicional",
        "descripcion": "Ampliación con módulo adicional de 8GB DDR4 (ej. 8GB → 16GB).",
        "sku_componente_referencia": "RAM-DDR4-8G",
        "precio_venta_usd": Decimal("0.00"),
        "activo": False,
        "orden_visual": 40,
    },
    {
        "codigo": "RAM-DDR4-16G-CHG",
        "tipo": "RAM",
        "modalidad": "CAMBIO",
        "etiqueta": "Cambio a 16GB RAM DDR4",
        "descripcion": "Reemplazo a módulo único de 16GB DDR4 para equipos de 1 solo slot.",
        "sku_componente_referencia": "RAM-DDR4-16G",
        "precio_venta_usd": Decimal("0.00"),
        "activo": False,
        "orden_visual": 50,
    },
    {
        "codigo": "SSD-128-256-CHG",
        "tipo": "DISCO",
        "modalidad": "CAMBIO",
        "etiqueta": "Cambio SSD 128GB → 256GB",
        "descripcion": "Reemplazo de unidad 128GB por SSD de 256GB con sistema instalado.",
        "sku_componente_referencia": "SSD-256-ALL",
        "precio_venta_usd": Decimal("0.00"),
        "activo": False,
        "orden_visual": 60,
    },
    {
        "codigo": "SSD-256-512-CHG",
        "tipo": "DISCO",
        "modalidad": "CAMBIO",
        "etiqueta": "Cambio SSD 256GB → 512GB",
        "descripcion": "Reemplazo de unidad 256GB por SSD de 512GB con sistema instalado.",
        "sku_componente_referencia": "SSD-512-ALL",
        "precio_venta_usd": Decimal("0.00"),
        "activo": False,
        "orden_visual": 70,
    },
    {
        "codigo": "SSD-256-1TB-CHG",
        "tipo": "DISCO",
        "modalidad": "CAMBIO",
        "etiqueta": "Cambio SSD 256GB → 1TB",
        "descripcion": "Reemplazo de unidad 256GB por SSD de 1TB de alta capacidad.",
        "sku_componente_referencia": "SSD-1TB-ALL",
        "precio_venta_usd": Decimal("0.00"),
        "activo": False,
        "orden_visual": 80,
    },
    {
        "codigo": "SSD-256-ADD",
        "tipo": "DISCO",
        "modalidad": "ADICIONAL",
        "etiqueta": "Agregar 2do Disco SSD 256GB",
        "descripcion": "Instalación de segunda unidad SSD de 256GB (sin retirar el disco base).",
        "sku_componente_referencia": "SSD-256-ALL",
        "precio_venta_usd": Decimal("0.00"),
        "activo": False,
        "orden_visual": 90,
    },
    {
        "codigo": "SSD-512-ADD",
        "tipo": "DISCO",
        "modalidad": "ADICIONAL",
        "etiqueta": "Agregar 2do Disco SSD 512GB",
        "descripcion": "Instalación de segunda unidad SSD de 512GB (sin retirar el disco base).",
        "sku_componente_referencia": "SSD-512-ALL",
        "precio_venta_usd": Decimal("0.00"),
        "activo": False,
        "orden_visual": 100,
    },
]

ALIAS_FAMILIA_SKU: dict[str, tuple[str, ...]] = {
    "SSD-256-ALL": ("SSD-256-ALL", "SSD-256-NVME", "SSD-256-M2SATA", "SSD-256-SATA25", "SSD-256-MSATA"),
    "SSD-512-ALL": ("SSD-512-ALL", "SSD-512-NVME", "SSD-512-M2SATA", "SSD-512-SATA25"),
    "SSD-1TB-ALL": ("SSD-1TB-ALL", "SSD-1TB-NVME", "SSD-1TB-M2SATA", "SSD-1TB-SATA25"),
    "SSD-128-ALL": ("SSD-128-ALL", "SSD-128-M2", "SSD-128-SATA25"),
}


def _q2(val: Decimal | float | int | None) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def ejecutar_semilla_precios_expansion(bd: Session) -> int:
    """Inserta filas base en $0.00 (inactivas) solo si la tabla aún no tiene esos códigos."""
    existentes = {
        r[0].upper()
        for r in bd.query(PrecioExpansion.codigo).all()
        if r[0]
    }
    creados = 0
    for item in SEMILLA_PRECIOS_EXPANSION:
        if item["codigo"].upper() in existentes:
            continue
        sku_ref = item.get("sku_componente_referencia") or ""
        bd.add(
            PrecioExpansion(
                codigo=item["codigo"],
                tipo=item["tipo"],
                modalidad=item["modalidad"],
                etiqueta=item["etiqueta"],
                descripcion=item["descripcion"],
                sku_componente_requerido=sku_ref,
                sku_componente_referencia=sku_ref or None,
                precio_venta_usd=item["precio_venta_usd"],
                activo=item["activo"],
                orden_visual=item["orden_visual"],
            )
        )
        creados += 1
    if creados > 0:
        bd.commit()
    return creados


def _resolver_almacen_guaparo_id(bd: Session) -> int | None:
    suc = (
        bd.query(Sucursal)
        .filter(Sucursal.nombre.ilike("%Guaparo%"))
        .order_by(Sucursal.id.asc())
        .first()
    )
    if suc is not None:
        return suc.id
    suc_alt = (
        bd.query(Sucursal)
        .filter(Sucursal.nombre.ilike("%Almac%"))
        .order_by(Sucursal.id.asc())
        .first()
    )
    return suc_alt.id if suc_alt is not None else None


def _sku_ref_efectivo(item: PrecioExpansion) -> str:
    return (
        (getattr(item, "sku_componente_referencia", None) or "")
        or (getattr(item, "sku_componente_requerido", None) or "")
    ).strip().upper()


def _consultar_stock_y_costo_alm01(
    bd: Session,
    sku_ref: str | None,
    almacen_id: int | None,
) -> tuple[int, Decimal]:
    sku_norm = (sku_ref or "").strip().upper()
    if not sku_norm:
        return 0, Decimal("0.00")
    skus_buscar = ALIAS_FAMILIA_SKU.get(sku_norm, (sku_norm,))

    q = bd.query(StockComponentePonderado).filter(
        func.upper(StockComponentePonderado.sku).in_(skus_buscar),
        StockComponentePonderado.cantidad > 0,
    )
    if almacen_id is not None:
        q = q.filter(StockComponentePonderado.sucursal_id == almacen_id)

    filas = q.all()
    if not filas:
        return 0, Decimal("0.00")

    total_qty = sum(int(f.cantidad or 0) for f in filas)
    total_val = sum(
        Decimal(str(f.costo_promedio_usd or 0)) * int(f.cantidad or 0)
        for f in filas
    )
    costo_prom = (
        (total_val / total_qty).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if total_qty > 0
        else Decimal("0.00")
    )
    return total_qty, costo_prom


def _nombre_corto_sede(nombre: str) -> str:
    n = (nombre or "").strip()
    u = n.upper()
    if "T38" in u or "ALFA" in u:
        return "Local T38"
    if "V30" in u or "INFOT" in u:
        return "Local V30-V31"
    if "GUAPARO" in u or "ALMAC" in u:
        return "Guaparo Listo"
    return n or "Sede"


def _normalizar_ram_equipo(eq: Equipo) -> str:
    if getattr(eq, "ram_gb", None):
        return f"{int(eq.ram_gb)}GB"
    txt = (getattr(eq, "ram_detectada", "") or "").strip()
    if txt:
        return txt.upper()
    return "N/D"


def _normalizar_disco_equipo(eq: Equipo) -> str:
    if getattr(eq, "ssd_gb", None):
        gb = int(eq.ssd_gb)
        return "1TB SSD" if gb >= 1000 else f"{gb}GB SSD"
    txt = (getattr(eq, "disco_detectado", "") or "").strip()
    if txt:
        return txt.upper()
    return "N/D"


def _verificar_acceso_cotizador(usuario: Usuario) -> None:
    if (usuario.rol or "").upper() not in ROLES_COTIZADOR_PERMITIDOS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tienes permisos para acceder al Cotizador de Stock.",
        )


def _es_admin_o_director(usuario: Usuario) -> bool:
    return (usuario.rol or "").upper() in ROLES_ADMIN_SET


def _requerir_gestion_precios_expansion(
    usuario: Usuario = Depends(obtener_usuario_actual),
) -> Usuario:
    if _es_admin_o_director(usuario):
        return usuario
    permisos = set(obtener_permisos_efectivos(usuario))
    if "gestionar_precios_expansion" in permisos or "gestionar_precios_expansion:editar" in permisos:
        return usuario
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="No tienes permiso para gestionar la Tabla de Precios de Expansión (requiere ADMIN, DIRECTOR o gestionar_precios_expansion).",
    )


# ==============================================================================
# 1. ENDPOINTS COMERCIALES (DESACOPLADOS DE BLOQUEO DE STOCK · SIN COSTOS)
# ==============================================================================


@enrutador.get("/ventas/cotizador/modelos-disponibles")
def listar_modelos_disponibles_cotizador(
    q: str | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    ram: str | None = Query(default=None),
    disco: str | None = Query(default=None),
    precio_min: Decimal | None = Query(default=None, ge=0),
    precio_max: Decimal | None = Query(default=None, ge=0),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    _verificar_acceso_cotizador(usuario_actual)

    almacen_id = _resolver_almacen_guaparo_id(bd)
    consulta = (
        bd.query(Equipo)
        .options(joinedload(Equipo.ubicacion))
        .filter(Equipo.estado.in_([EstadoEquipo.LISTO.value, "DISPONIBLE"]))
    )
    if sucursal_id is not None:
        consulta = consulta.filter(Equipo.ubicacion_id == sucursal_id)

    equipos = consulta.all()
    q_norm = (q or "").strip().lower()
    ram_norm = (ram or "").strip().lower()
    disco_norm = (disco or "").strip().lower()

    agrupados: dict[tuple[str, str, str, str, str, str], dict[str, Any]] = {}

    for eq in equipos:
        if almacen_id is not None and eq.ubicacion_id == almacen_id:
            sub = (getattr(eq, "sub_almacen", None) or "").strip().upper()
            if sub and sub != SubAlmacenGuaparo.PRODUCTO_TERMINADO.value:
                continue

        marca = (eq.marca or "").strip().upper() or "GENÉRICO"
        modelo = (eq.modelo or "").strip().upper() or "SIN MODELO"
        cpu = (eq.procesador or "").strip() or "N/D"
        ram_txt = _normalizar_ram_equipo(eq)
        disco_txt = _normalizar_disco_equipo(eq)
        precio_usd = _q2(eq.precio_promo_usd)

        if q_norm:
            haystack = f"{marca} {modelo} {cpu} {ram_txt} {disco_txt} {eq.configuracion or ''}".lower()
            if q_norm not in haystack:
                continue
        if ram_norm and ram_norm not in ram_txt.lower():
            continue
        if disco_norm and disco_norm not in disco_txt.lower():
            continue
        if precio_min is not None and precio_usd < precio_min:
            continue
        if precio_max is not None and precio_usd > precio_max:
            continue

        clave = (marca, modelo, cpu.upper(), ram_txt, disco_txt, f"{precio_usd:.2f}")
        if clave not in agrupados:
            agrupados[clave] = {
                "marca": marca,
                "modelo": modelo,
                "cpu": cpu,
                "ram": ram_txt,
                "disco": disco_txt,
                "configuracion": f"{cpu} · {ram_txt} RAM · {disco_txt}",
                "precio_contado_usd": float(precio_usd),
                "stock_total": 0,
                "_sedes": {},
            }

        g = agrupados[clave]
        g["stock_total"] += 1
        sid = eq.ubicacion_id or 0
        snombre = eq.ubicacion.nombre if eq.ubicacion else "Sin Sede"
        if sid not in g["_sedes"]:
            g["_sedes"][sid] = {
                "sucursal_id": sid,
                "sucursal_nombre": snombre,
                "nombre_corto": _nombre_corto_sede(snombre),
                "cantidad": 0,
            }
        g["_sedes"][sid]["cantidad"] += 1

    resultados: list[dict[str, Any]] = []
    for idx, g in enumerate(
        sorted(agrupados.values(), key=lambda x: (-x["stock_total"], x["precio_contado_usd"], x["marca"], x["modelo"])),
        start=1,
    ):
        sedes_lista = sorted(g["_sedes"].values(), key=lambda s: -s["cantidad"])
        tiendas_con_stock = [
            s for s in sedes_lista
            if almacen_id is None or s["sucursal_id"] != almacen_id
        ]
        sugerida = tiendas_con_stock[0] if tiendas_con_stock else (sedes_lista[0] if sedes_lista else None)
        resultados.append(
            {
                "grupo_id": idx,
                "marca": g["marca"],
                "modelo": g["modelo"],
                "cpu": g["cpu"],
                "ram": g["ram"],
                "disco": g["disco"],
                "configuracion": g["configuracion"],
                "precio_contado_usd": g["precio_contado_usd"],
                "stock_total": g["stock_total"],
                "stock_por_sede": sedes_lista,
                "sucursal_sugerida_id": sugerida["sucursal_id"] if sugerida else None,
                "sucursal_sugerida_nombre": sugerida["sucursal_nombre"] if sugerida else None,
            }
        )

    return {
        "total_modelos": len(resultados),
        "total_unidades": sum(r["stock_total"] for r in resultados),
        "modelos": resultados,
    }


@enrutador.get("/ventas/cotizador/expansiones")
def listar_expansiones_cotizador(
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Devuelve todas las expansiones activas con precio > 0 desde `precios_expansion`.
    DESACOPLADO DEL BLOQUEO DE STOCK: siempre seleccionables para cotizar.
    """
    _verificar_acceso_cotizador(usuario_actual)
    ejecutar_semilla_precios_expansion(bd)

    almacen_id = _resolver_almacen_guaparo_id(bd)
    filas = (
        bd.query(PrecioExpansion)
        .filter(
            PrecioExpansion.activo.is_(True),
            PrecioExpansion.precio_venta_usd > Decimal("0.00"),
        )
        .order_by(PrecioExpansion.orden_visual.asc(), PrecioExpansion.id.asc())
        .all()
    )

    ram_items: list[dict[str, Any]] = []
    disco_items: list[dict[str, Any]] = []

    for f in filas:
        sku_ref = _sku_ref_efectivo(f)
        etiqueta_deposito: str | None = None
        if sku_ref:
            stock_alm01, _costo_oculto = _consultar_stock_y_costo_alm01(bd, sku_ref, almacen_id)
            etiqueta_deposito = "En Depósito Guaparo" if stock_alm01 > 0 else "Bajo pedido a Depósito"

        # Respuesta estrictamente saneada: SIN costos, SIN márgenes y SIN bloqueo de stock
        item_pub = {
            "id": f.id,
            "codigo": f.codigo,
            "tipo": f.tipo,
            "modalidad": f.modalidad,
            "etiqueta": f.etiqueta,
            "descripcion": f.descripcion,
            "sku_componente_referencia": sku_ref or None,
            "precio_venta_usd": float(_q2(f.precio_venta_usd)),
            "disponible": True,  # Siempre cotizable sin bloqueo de stock
            "etiqueta_deposito": etiqueta_deposito,
            "orden_visual": f.orden_visual,
        }
        if f.tipo.upper() == "RAM":
            ram_items.append(item_pub)
        else:
            disco_items.append(item_pub)

    return {"ram": ram_items, "disco": disco_items}


class CotizadorCalcularEntrada(BaseModel):
    precio_base_usd: Decimal = Field(ge=0)
    expansion_ram_id: int | None = None
    expansion_ssd_id: int | None = None
    incluir_cashea: bool = False


@enrutador.post("/ventas/cotizador/calcular")
def calcular_cotizacion_expansion(
    datos: CotizadorCalcularEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    _verificar_acceso_cotizador(usuario_actual)

    precio_base = _q2(datos.precio_base_usd)
    precio_ram = Decimal("0.00")
    precio_ssd = Decimal("0.00")
    etiqueta_ram: str | None = None
    etiqueta_ssd: str | None = None

    if datos.expansion_ram_id is not None:
        exp_ram = (
            bd.query(PrecioExpansion)
            .filter(
                PrecioExpansion.id == datos.expansion_ram_id,
                PrecioExpansion.tipo == "RAM",
                PrecioExpansion.activo.is_(True),
                PrecioExpansion.precio_venta_usd > Decimal("0.00"),
            )
            .first()
        )
        if exp_ram is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Expansión de RAM no encontrada o sin precio activo.",
            )
        precio_ram = _q2(exp_ram.precio_venta_usd)
        etiqueta_ram = exp_ram.etiqueta

    if datos.expansion_ssd_id is not None:
        exp_ssd = (
            bd.query(PrecioExpansion)
            .filter(
                PrecioExpansion.id == datos.expansion_ssd_id,
                PrecioExpansion.tipo == "DISCO",
                PrecioExpansion.activo.is_(True),
                PrecioExpansion.precio_venta_usd > Decimal("0.00"),
            )
            .first()
        )
        if exp_ssd is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Expansión de Disco (SSD) no encontrada o sin precio activo.",
            )
        precio_ssd = _q2(exp_ssd.precio_venta_usd)
        etiqueta_ssd = exp_ssd.etiqueta

    total_contado = _q2(precio_base + precio_ram + precio_ssd)

    hoy = obtener_fecha_hoy()
    tasa = obtener_tasa_vigente_bd(bd, hoy)
    if tasa is None:
        tasa = bd.query(TasaDiaria).order_by(TasaDiaria.fecha.desc()).first()

    tasa_bcv = Decimal(str(tasa.tasa_bcv)) if (tasa and tasa.tasa_bcv) else Decimal("0.00")
    porcentaje_recargo = (
        Decimal(str(tasa.recargo_porcentaje))
        if (tasa and tasa.recargo_porcentaje is not None)
        else Decimal("30.00")
    )

    factor_recargo = Decimal("1") + (porcentaje_recargo / Decimal("100"))
    precio_total_usd_bcv = _q2(total_contado * factor_recargo)
    precio_total_bs_ref = _q2(precio_total_usd_bcv * tasa_bcv) if tasa_bcv > 0 else Decimal("0.00")

    cashea_ref = None
    if datos.incluir_cashea:
        inicial_pct = Decimal("40")
        inicial_usd = _q2(precio_total_usd_bcv * (inicial_pct / Decimal("100")))
        financiado_usd = _q2(precio_total_usd_bcv - inicial_usd)
        cuota_usd = _q2(financiado_usd / Decimal("3"))
        inicial_bs = _q2(inicial_usd * tasa_bcv) if tasa_bcv > 0 else Decimal("0.00")
        cashea_ref = {
            "precio_regular_usd": float(precio_total_usd_bcv),
            "inicial_pct": float(inicial_pct),
            "inicial_usd": float(inicial_usd),
            "inicial_bs": float(inicial_bs),
            "financiado_usd": float(financiado_usd),
            "cuotas": 3,
            "monto_cuota_usd": float(cuota_usd),
        }

    return {
        "precio_base_usd": float(precio_base),
        "precio_expansion_ram_usd": float(precio_ram),
        "precio_expansion_ssd_usd": float(precio_ssd),
        "etiqueta_expansion_ram": etiqueta_ram,
        "etiqueta_expansion_ssd": etiqueta_ssd,
        "precio_total_contado_usd": float(total_contado),
        "tasa_bcv": float(tasa_bcv),
        "porcentaje_recargo": float(porcentaje_recargo),
        "precio_total_usd_bcv": float(precio_total_usd_bcv),
        "precio_total_bs_ref": float(precio_total_bs_ref),
        "cashea": cashea_ref,
    }


# ==============================================================================
# 2. CRUD TABLA DE PRECIOS DE EXPANSIÓN (ADMIN / DIRECTOR / PERMISO DELEGABLE)
# ==============================================================================


class PrecioExpansionCrearEntrada(BaseModel):
    codigo: str = Field(min_length=2, max_length=60)
    tipo: Literal["RAM", "DISCO"]
    modalidad: Literal["ADICIONAL", "CAMBIO"]
    etiqueta: str = Field(min_length=2, max_length=160)
    descripcion: str = Field(default="", max_length=300)
    sku_componente_referencia: str | None = Field(default=None, max_length=60)
    sku_componente_requerido: str | None = Field(default=None, max_length=60)
    precio_venta_usd: Decimal = Field(ge=0)
    activo: bool = True
    orden_visual: int = Field(default=100, ge=0, le=9999)


class PrecioExpansionActualizarEntrada(BaseModel):
    tipo: Literal["RAM", "DISCO"] | None = None
    modalidad: Literal["ADICIONAL", "CAMBIO"] | None = None
    etiqueta: str | None = Field(default=None, min_length=2, max_length=160)
    descripcion: str | None = Field(default=None, max_length=300)
    sku_componente_referencia: str | None = Field(default=None, max_length=60)
    sku_componente_requerido: str | None = Field(default=None, max_length=60)
    precio_venta_usd: Decimal | None = Field(default=None, ge=0)
    activo: bool | None = None
    orden_visual: int | None = Field(default=None, ge=0, le=9999)


def _serializar_expansion_admin(
    bd: Session,
    item: PrecioExpansion,
    almacen_id: int | None,
    mostrar_costos: bool,
) -> dict[str, Any]:
    sku_ref = _sku_ref_efectivo(item)
    stock_alm01, costo_prom = _consultar_stock_y_costo_alm01(bd, sku_ref, almacen_id)
    precio = _q2(item.precio_venta_usd)

    salida: dict[str, Any] = {
        "id": item.id,
        "codigo": item.codigo,
        "tipo": item.tipo,
        "modalidad": item.modalidad,
        "etiqueta": item.etiqueta,
        "descripcion": item.descripcion,
        "sku_componente_referencia": sku_ref or None,
        "sku_componente_requerido": sku_ref,
        "precio_venta_usd": float(precio),
        "stock_alm01": stock_alm01,
        "activo": item.activo,
        "orden_visual": item.orden_visual,
        "updated_by": item.updated_by,
        "updated_at": item.updated_at.isoformat() if item.updated_at else None,
    }
    # Solo ADMIN / DIRECTOR ven costo referencial y margen estimado
    if mostrar_costos:
        margen_usd = _q2(precio - costo_prom) if (precio > 0 and costo_prom > 0) else Decimal("0.00")
        margen_pct = (
            float(((precio - costo_prom) / precio * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            if precio > 0 and costo_prom > 0
            else None
        )
        salida["costo_promedio_ponderado_usd"] = float(costo_prom)
        salida["margen_usd"] = float(margen_usd)
        salida["margen_pct"] = margen_pct
    return salida


@enrutador.get("/admin/precios-expansion")
def listar_precios_expansion_admin(
    usuario_actual: Usuario = Depends(_requerir_gestion_precios_expansion),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    ejecutar_semilla_precios_expansion(bd)
    almacen_id = _resolver_almacen_guaparo_id(bd)
    mostrar_costos = _es_admin_o_director(usuario_actual)
    filas = (
        bd.query(PrecioExpansion)
        .order_by(PrecioExpansion.orden_visual.asc(), PrecioExpansion.id.asc())
        .all()
    )
    return [_serializar_expansion_admin(bd, f, almacen_id, mostrar_costos) for f in filas]


@enrutador.post("/admin/precios-expansion", status_code=status.HTTP_201_CREATED)
def crear_precio_expansion_admin(
    datos: PrecioExpansionCrearEntrada,
    usuario_actual: Usuario = Depends(_requerir_gestion_precios_expansion),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cod = datos.codigo.strip().upper()
    if bd.query(PrecioExpansion).filter(func.upper(PrecioExpansion.codigo) == cod).first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Ya existe una expansión con el código '{cod}'.",
        )
    sku_ref = (datos.sku_componente_referencia or datos.sku_componente_requerido or "").strip().upper()
    nuevo = PrecioExpansion(
        codigo=cod,
        tipo=datos.tipo,
        modalidad=datos.modalidad,
        etiqueta=datos.etiqueta.strip(),
        descripcion=datos.descripcion.strip(),
        sku_componente_requerido=sku_ref,
        sku_componente_referencia=sku_ref or None,
        precio_venta_usd=_q2(datos.precio_venta_usd),
        activo=datos.activo,
        orden_visual=datos.orden_visual,
        updated_by=usuario_actual.id,
        updated_at=now_caracas(),
    )
    bd.add(nuevo)
    bd.commit()
    bd.refresh(nuevo)
    almacen_id = _resolver_almacen_guaparo_id(bd)
    return _serializar_expansion_admin(bd, nuevo, almacen_id, _es_admin_o_director(usuario_actual))


def _aplicar_actualizacion_expansion(
    item_id: int,
    datos: PrecioExpansionActualizarEntrada,
    usuario_actual: Usuario,
    bd: Session,
) -> dict[str, Any]:
    item = bd.query(PrecioExpansion).filter(PrecioExpansion.id == item_id).first()
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Opción de expansión no encontrada.")

    if datos.tipo is not None:
        item.tipo = datos.tipo
    if datos.modalidad is not None:
        item.modalidad = datos.modalidad
    if datos.etiqueta is not None:
        item.etiqueta = datos.etiqueta.strip()
    if datos.descripcion is not None:
        item.descripcion = datos.descripcion.strip()
    if datos.sku_componente_referencia is not None or datos.sku_componente_requerido is not None:
        sku_ref = (datos.sku_componente_referencia if datos.sku_componente_referencia is not None else datos.sku_componente_requerido) or ""
        sku_ref = sku_ref.strip().upper()
        item.sku_componente_referencia = sku_ref or None
        item.sku_componente_requerido = sku_ref
    if datos.precio_venta_usd is not None:
        item.precio_venta_usd = _q2(datos.precio_venta_usd)
    if datos.activo is not None:
        item.activo = datos.activo
    if datos.orden_visual is not None:
        item.orden_visual = datos.orden_visual
    item.updated_by = usuario_actual.id
    item.updated_at = now_caracas()

    bd.commit()
    bd.refresh(item)
    almacen_id = _resolver_almacen_guaparo_id(bd)
    return _serializar_expansion_admin(bd, item, almacen_id, _es_admin_o_director(usuario_actual))


@enrutador.put("/admin/precios-expansion/{item_id}")
def actualizar_precio_expansion_admin(
    item_id: int,
    datos: PrecioExpansionActualizarEntrada,
    usuario_actual: Usuario = Depends(_requerir_gestion_precios_expansion),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _aplicar_actualizacion_expansion(item_id, datos, usuario_actual, bd)


@enrutador.patch("/admin/precios-expansion/{item_id}")
def parchear_precio_expansion_admin(
    item_id: int,
    datos: PrecioExpansionActualizarEntrada,
    usuario_actual: Usuario = Depends(_requerir_gestion_precios_expansion),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _aplicar_actualizacion_expansion(item_id, datos, usuario_actual, bd)


@enrutador.delete("/admin/precios-expansion/{item_id}")
def eliminar_precio_expansion_admin(
    item_id: int,
    _usuario: Usuario = Depends(_requerir_gestion_precios_expansion),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    item = bd.query(PrecioExpansion).filter(PrecioExpansion.id == item_id).first()
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Opción de expansión no encontrada.")
    bd.delete(item)
    bd.commit()
    return {"ok": True, "id": item_id}
