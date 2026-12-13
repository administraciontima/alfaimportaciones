from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import re
from typing import Any

from sqlalchemy.orm import Session

from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    TabuladorPrecioAdicional,
    TabuladorPrecioCPU,
)

# 57 filas oficiales del Tabulador 2026 (base 8 GB RAM · 128 GB SSD · Pantalla 14")
# Tupla: (marca_cpu, familia, generacion_serie, pantalla_base, equivalente_intel, ejemplos, precio_base_usd)
SEMILLA_TABULADOR_CPU_2026: list[tuple[str, str, str, str, str, str, Decimal]] = [
    # Intel Celeron / Pentium (3)
    ("INTEL", "CELERON_PENTIUM", '13"', '13"', "Celeron / Pentium", "N4020, N4120, Silver N5030", Decimal("140.00")),
    ("INTEL", "CELERON_PENTIUM", '14"', '14"', "Celeron / Pentium", "N4020, N4500, Silver N6000", Decimal("150.00")),
    ("INTEL", "CELERON_PENTIUM", '15.6"', '15.6"', "Celeron / Pentium", "N4020, N4500, Gold 7505", Decimal("160.00")),
    # Intel Core i3 (11)
    ("INTEL", "CORE_I3", "3ra Gen", '14"', "Core i3 3ra", "i3-3110M, i3-3217U", Decimal("140.00")),
    ("INTEL", "CORE_I3", "4ta Gen", '14"', "Core i3 4ta", "i3-4005U, i3-4030U", Decimal("140.00")),
    ("INTEL", "CORE_I3", "5ta Gen", '14"', "Core i3 5ta", "i3-5005U, i3-5010U", Decimal("150.00")),
    ("INTEL", "CORE_I3", "6ta Gen", '14"', "Core i3 6ta", "i3-6006U, i3-6100U", Decimal("160.00")),
    ("INTEL", "CORE_I3", "7ma Gen", '14"', "Core i3 7ma", "i3-7020U, i3-7100U", Decimal("170.00")),
    ("INTEL", "CORE_I3", "8va Gen", '14"', "Core i3 8va", "i3-8130U, i3-8145U", Decimal("190.00")),
    ("INTEL", "CORE_I3", "9na Gen", '14"', "Core i3 9na", "i3-9100H", Decimal("250.00")),
    ("INTEL", "CORE_I3", "10ma Gen", '14"', "Core i3 10ma", "i3-1005G1, i3-10110U", Decimal("260.00")),
    ("INTEL", "CORE_I3", "11va Gen", '14"', "Core i3 11va", "i3-1115G4, i3-1125G4", Decimal("270.00")),
    ("INTEL", "CORE_I3", "12va Gen", '14"', "Core i3 12va", "i3-1215U", Decimal("280.00")),
    ("INTEL", "CORE_I3", "13va Gen", '14"', "Core i3 13va", "i3-1315U, i3-N305", Decimal("330.00")),
    # Intel Core i5 (11)
    ("INTEL", "CORE_I5", "3ra Gen", '14"', "Core i5 3ra", "i5-3210M, i5-3320M", Decimal("130.00")),
    ("INTEL", "CORE_I5", "4ta Gen", '14"', "Core i5 4ta", "i5-4200U, i5-4300U", Decimal("140.00")),
    ("INTEL", "CORE_I5", "5ta Gen", '14"', "Core i5 5ta", "i5-5200U, i5-5300U", Decimal("170.00")),
    ("INTEL", "CORE_I5", "6ta Gen", '14"', "Core i5 6ta", "i5-6200U, i5-6300U", Decimal("190.00")),
    ("INTEL", "CORE_I5", "7ma Gen", '14"', "Core i5 7ma", "i5-7200U, i5-7300U", Decimal("210.00")),
    ("INTEL", "CORE_I5", "8va Gen", '14"', "Core i5 8va", "i5-8250U, i5-8350U, i5-8365U", Decimal("220.00")),
    ("INTEL", "CORE_I5", "9na Gen", '14"', "Core i5 9na", "i5-9300H, i5-9400H", Decimal("260.00")),
    ("INTEL", "CORE_I5", "10ma Gen", '14"', "Core i5 10ma", "i5-10210U, i5-10310U, i5-1035G1", Decimal("280.00")),
    ("INTEL", "CORE_I5", "11va Gen", '14"', "Core i5 11va", "i5-1135G7, i5-1145G7", Decimal("320.00")),
    ("INTEL", "CORE_I5", "12va Gen", '14"', "Core i5 12va", "i5-1235U, i5-1245U", Decimal("340.00")),
    ("INTEL", "CORE_I5", "13va Gen", '14"', "Core i5 13va", "i5-1335U, i5-1345U", Decimal("350.00")),
    # Intel Core i7 (11)
    ("INTEL", "CORE_I7", "3ra Gen", '14"', "Core i7 3ra", "i7-3520M, i7-3630QM", Decimal("170.00")),
    ("INTEL", "CORE_I7", "4ta Gen", '14"', "Core i7 4ta", "i7-4600U, i7-4700MQ", Decimal("180.00")),
    ("INTEL", "CORE_I7", "5ta Gen", '14"', "Core i7 5ta", "i7-5600U", Decimal("210.00")),
    ("INTEL", "CORE_I7", "6ta Gen", '14"', "Core i7 6ta", "i7-6600U, i7-6700HQ", Decimal("220.00")),
    ("INTEL", "CORE_I7", "7ma Gen", '14"', "Core i7 7ma", "i7-7500U, i7-7600U, i7-7700HQ", Decimal("260.00")),
    ("INTEL", "CORE_I7", "8va Gen", '14"', "Core i7 8va", "i7-8550U, i7-8650U, i7-8665U", Decimal("280.00")),
    ("INTEL", "CORE_I7", "9na Gen", '14"', "Core i7 9na", "i7-9750H, i7-9850H", Decimal("310.00")),
    ("INTEL", "CORE_I7", "10ma Gen", '14"', "Core i7 10ma", "i7-10510U, i7-10610U, i7-10750H", Decimal("340.00")),
    ("INTEL", "CORE_I7", "11va Gen", '14"', "Core i7 11va", "i7-1165G7, i7-1185G7", Decimal("350.00")),
    ("INTEL", "CORE_I7", "12va Gen", '14"', "Core i7 12va", "i7-1255U, i7-1265U, i7-12700H", Decimal("370.00")),
    ("INTEL", "CORE_I7", "13va Gen", '14"', "Core i7 13va", "i7-1355U, i7-1365U, i7-13700H", Decimal("380.00")),
    # AMD Athlon / A-Series (3)
    ("AMD", "ATHLON_A_SERIES", '13"', '13"', "Celeron / Pentium 13\"", "Athlon Silver 3050U, A6/A9", Decimal("140.00")),
    ("AMD", "ATHLON_A_SERIES", '14"', '14"', "Celeron / Pentium 14\"", "Athlon Gold 3150U, A9-9425", Decimal("150.00")),
    ("AMD", "ATHLON_A_SERIES", '15.6"', '15.6"', "Celeron / Pentium 15.6\"", "Athlon Silver 3050U, A12", Decimal("160.00")),
    # AMD Ryzen 3 (6)
    ("AMD", "RYZEN_3", "Serie 2000", '14"', "Core i3 8va", "Ryzen 3 2200U, 2300U", Decimal("190.00")),
    ("AMD", "RYZEN_3", "Serie 3000", '14"', "Core i3 9na", "Ryzen 3 3200U, 3250U, 3300U", Decimal("250.00")),
    ("AMD", "RYZEN_3", "Serie 4000", '14"', "Core i3 10ma", "Ryzen 3 4300U, PRO 4450U", Decimal("260.00")),
    ("AMD", "RYZEN_3", "Serie 5000", '14"', "Core i3 11va", "Ryzen 3 5300U, 5425U", Decimal("270.00")),
    ("AMD", "RYZEN_3", "Serie 6000/7020", '14"', "Core i3 12va", "Ryzen 3 7320U", Decimal("280.00")),
    ("AMD", "RYZEN_3", "Serie 7000", '14"', "Core i3 13va", "Ryzen 3 7330U, 7335U", Decimal("330.00")),
    # AMD Ryzen 5 (6)
    ("AMD", "RYZEN_5", "Serie 2000", '14"', "Core i5 8va", "Ryzen 5 2500U, PRO 2500U", Decimal("220.00")),
    ("AMD", "RYZEN_5", "Serie 3000", '14"', "Core i5 9na", "Ryzen 5 3500U, PRO 3500U (T495)", Decimal("260.00")),
    ("AMD", "RYZEN_5", "Serie 4000", '14"', "Core i5 10ma", "Ryzen 5 4500U, PRO 4650U", Decimal("280.00")),
    ("AMD", "RYZEN_5", "Serie 5000", '14"', "Core i5 11va", "Ryzen 5 5500U, 5600H, PRO 5650U", Decimal("320.00")),
    ("AMD", "RYZEN_5", "Serie 6000", '14"', "Core i5 12va", "Ryzen 5 6600U, 6600H, PRO 6650U", Decimal("340.00")),
    ("AMD", "RYZEN_5", "Serie 7000", '14"', "Core i5 13va", "Ryzen 5 7530U, 7535U, 7640HS", Decimal("350.00")),
    # AMD Ryzen 7 (6)
    ("AMD", "RYZEN_7", "Serie 2000", '14"', "Core i7 8va", "Ryzen 7 2700U, PRO 2700U", Decimal("280.00")),
    ("AMD", "RYZEN_7", "Serie 3000", '14"', "Core i7 9na", "Ryzen 7 3700U, PRO 3700U", Decimal("310.00")),
    ("AMD", "RYZEN_7", "Serie 4000", '14"', "Core i7 10ma", "Ryzen 7 4700U, PRO 4750U", Decimal("340.00")),
    ("AMD", "RYZEN_7", "Serie 5000", '14"', "Core i7 11va", "Ryzen 7 5700U, 5800H, PRO 5850U", Decimal("350.00")),
    ("AMD", "RYZEN_7", "Serie 6000", '14"', "Core i7 12va", "Ryzen 7 6800U, 6800H, PRO 6850U", Decimal("370.00")),
    ("AMD", "RYZEN_7", "Serie 7000", '14"', "Core i7 13va", "Ryzen 7 7730U, 7735HS, 7840HS", Decimal("380.00")),
]

SEMILLA_TABULADOR_ADICIONALES_2026: list[tuple[str, str, str, Decimal]] = [
    ("ssd_128", "SSD 128 GB (Base)", "ALMACENAMIENTO", Decimal("0.00")),
    ("ssd_256", "SSD 256 GB", "ALMACENAMIENTO", Decimal("30.00")),
    ("ssd_480_512", "SSD 480 / 512 GB", "ALMACENAMIENTO", Decimal("55.00")),
    ("ssd_1tb", "SSD 1 TB", "ALMACENAMIENTO", Decimal("120.00")),
    ("ram_bloque_8gb_ddr3", "Bloque +8 GB RAM DDR3 (Intel 3ra–5ta)", "RAM", Decimal("25.00")),
    ("ram_bloque_8gb_ddr4", "Bloque +8 GB RAM DDR4/DDR5 (Intel 6ta+ y Ryzen)", "RAM", Decimal("35.00")),
    ("pantalla_12_5", 'Pantalla 12.5"', "PANTALLA", Decimal("0.00")),
    ("pantalla_13", 'Pantalla 13"', "PANTALLA", Decimal("0.00")),
    ("pantalla_14", 'Pantalla 14" (Base)', "PANTALLA", Decimal("0.00")),
    ("pantalla_15_6", 'Pantalla 15.6"', "PANTALLA", Decimal("15.00")),
    ("pantalla_17_3", 'Pantalla 17.3"', "PANTALLA", Decimal("25.00")),
    ("pantalla_tactil", "Pantalla Táctil (Touch)", "EXTRAS", Decimal("10.00")),
    ("grafica_dedicada", "Tarjeta Gráfica Dedicada", "EXTRAS", Decimal("20.00")),
    ("procesador_serie_h", "Procesador Alto Rendimiento (Serie H / HQ / HK)", "EXTRAS", Decimal("10.00")),
    ("umbral_alerta_margen_pct", "Umbral de Alerta de Margen Bajo (%)", "ALERTAS", Decimal("15.00")),
]

ESTADOS_DISPONIBLES_RECALCULO = {
    EstadoEquipo.EN_TRANSITO.value,
    EstadoEquipo.PENDIENTE_REVISION.value,
    EstadoEquipo.POR_PREPARAR.value,
    EstadoEquipo.EN_PREPARACION.value,
    EstadoEquipo.LISTO.value,
    EstadoEquipo.RESERVADO.value,
}


def _r2(val: Decimal | float | int | None) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def ejecutar_semilla_tabulador(bd: Session) -> None:
    """Puebla de forma idempotente las 57 filas CPU y las 15 reglas adicionales del Tabulador 2026."""
    existentes_cpu = {
        (c.marca_cpu, c.familia, c.generacion_serie)
        for c in bd.query(
            TabuladorPrecioCPU.marca_cpu,
            TabuladorPrecioCPU.familia,
            TabuladorPrecioCPU.generacion_serie,
        ).all()
    }
    cambios = False
    for marca_cpu, familia, gen, pant, equiv, ejemplos, precio in SEMILLA_TABULADOR_CPU_2026:
        if (marca_cpu, familia, gen) not in existentes_cpu:
            bd.add(
                TabuladorPrecioCPU(
                    marca_cpu=marca_cpu,
                    familia=familia,
                    generacion_serie=gen,
                    pantalla_base=pant,
                    equivalente_intel=equiv,
                    ejemplos=ejemplos,
                    precio_base_usd=precio,
                    activo=True,
                )
            )
            cambios = True

    existentes_ad = {a.clave for a in bd.query(TabuladorPrecioAdicional.clave).all()}
    for clave, etiqueta, categoria, valor in SEMILLA_TABULADOR_ADICIONALES_2026:
        if clave not in existentes_ad:
            bd.add(
                TabuladorPrecioAdicional(
                    clave=clave,
                    etiqueta=etiqueta,
                    categoria=categoria,
                    valor=valor,
                )
            )
            cambios = True

    if cambios:
        bd.commit()


def detectar_serie_h_desde_texto(texto_cpu: str | None) -> bool:
    if not texto_cpu:
        return False
    # Busca sufijos H, HQ, HK, HS pegados a un número de modelo (ej. 5600H, 5800H, 9750H, 6700HQ, 10750H)
    return bool(re.search(r"\b\d{4,5}(?:HQ|HK|HS|H)\b", texto_cpu.upper()))


def _normalizar_pantalla(pantalla: str | None) -> str:
    p = (pantalla or '14"').strip().replace("”", '"').replace("''", '"')
    if "12.5" in p or "12,5" in p:
        return '12.5"'
    if "13" in p:
        return '13"'
    if "15" in p:
        return '15.6"'
    if "17" in p:
        return '17.3"'
    return '14"'


def _es_generacion_ddr3(marca_cpu: str, generacion_cpu: str) -> bool:
    if marca_cpu.upper() != "INTEL":
        return False
    g = (generacion_cpu or "").lower()
    return any(x in g for x in ("3ra", "4ta", "5ta", "3rd", "4th", "5th"))


def obtener_mapa_adicionales(bd: Session) -> dict[str, Decimal]:
    ejecutar_semilla_tabulador(bd)
    return {a.clave: Decimal(a.valor) for a in bd.query(TabuladorPrecioAdicional).all()}


def calcular_precio_tabulador(
    bd: Session,
    *,
    marca_cpu: str | None,
    familia_cpu: str | None,
    generacion_cpu: str | None,
    ram_gb: int | None = 8,
    tipo_ram: str | None = None,
    ssd_gb: int | None = 128,
    pantalla_pulgadas: str | None = '14"',
    es_serie_h: bool = False,
    es_tactil: bool = False,
    tiene_grafica_dedicada: bool = False,
    texto_procesador: str | None = None,
) -> dict[str, Any]:
    """Calcula el precio exacto según Tabulador 2026 y devuelve el desglose completo."""
    ejecutar_semilla_tabulador(bd)
    marca = (marca_cpu or "").strip().upper()
    familia = (familia_cpu or "").strip().upper()
    pantalla = _normalizar_pantalla(pantalla_pulgadas)
    generacion = (generacion_cpu or "").strip()

    # Para Celeron/Pentium y Athlon/A-Series la "generación/serie" en la tabla es la pantalla (13", 14", 15.6")
    es_familia_entrada = familia in ("CELERON_PENTIUM", "ATHLON_A_SERIES")
    if es_familia_entrada and not generacion:
        generacion = pantalla if pantalla in ('13"', '14"', '15.6"') else '14"'

    fila_cpu = None
    if marca and familia and generacion:
        fila_cpu = (
            bd.query(TabuladorPrecioCPU)
            .filter(
                TabuladorPrecioCPU.marca_cpu == marca,
                TabuladorPrecioCPU.familia == familia,
                TabuladorPrecioCPU.generacion_serie.ilike(generacion),
                TabuladorPrecioCPU.activo.is_(True),
            )
            .first()
        )
    if fila_cpu is None and familia and generacion:
        fila_cpu = (
            bd.query(TabuladorPrecioCPU)
            .filter(
                TabuladorPrecioCPU.familia == familia,
                TabuladorPrecioCPU.generacion_serie.ilike(generacion),
                TabuladorPrecioCPU.activo.is_(True),
            )
            .first()
        )

    if fila_cpu is None:
        return {
            "encontrado": False,
            "precio_tabulador_usd": None,
            "desglose": {},
            "detalle": "No se encontró combinación CPU/generación en el Tabulador 2026.",
        }

    ad = obtener_mapa_adicionales(bd)
    precio_base = _r2(fila_cpu.precio_base_usd)

    # Adicional SSD
    ssd_val = int(ssd_gb or 128)
    if ssd_val >= 900:
        ad_ssd = _r2(ad.get("ssd_1tb", Decimal("120.00")))
    elif ssd_val >= 400:
        ad_ssd = _r2(ad.get("ssd_480_512", Decimal("55.00")))
    elif ssd_val >= 200:
        ad_ssd = _r2(ad.get("ssd_256", Decimal("30.00")))
    else:
        ad_ssd = _r2(ad.get("ssd_128", Decimal("0.00")))

    # Adicional RAM (por cada 8 GB extra sobre 8 GB)
    ram_val = int(ram_gb or 8)
    tipo_ram_norm = (tipo_ram or "").strip().upper()
    if not tipo_ram_norm:
        tipo_ram_norm = "DDR3" if _es_generacion_ddr3(fila_cpu.marca_cpu, fila_cpu.generacion_serie) else "DDR4"
    tarifa_ram = (
        _r2(ad.get("ram_bloque_8gb_ddr3", Decimal("25.00")))
        if tipo_ram_norm == "DDR3"
        else _r2(ad.get("ram_bloque_8gb_ddr4", Decimal("35.00")))
    )
    bloques_ram_extra = max(Decimal("0"), (Decimal(ram_val) - Decimal("8")) / Decimal("8"))
    ad_ram = _r2(bloques_ram_extra * tarifa_ram)

    # Adicional Pantalla (evitar doble cobro de +$15 en 15.6" para CELERON_PENTIUM y ATHLON_A_SERIES)
    if es_familia_entrada and pantalla in ('13"', '14"', '15.6"'):
        ad_pantalla = Decimal("0.00")
    elif pantalla == '12.5"':
        ad_pantalla = _r2(ad.get("pantalla_12_5", Decimal("0.00")))
    elif pantalla == '13"':
        ad_pantalla = _r2(ad.get("pantalla_13", Decimal("0.00")))
    elif pantalla == '15.6"':
        ad_pantalla = _r2(ad.get("pantalla_15_6", Decimal("15.00")))
    elif pantalla == '17.3"':
        ad_pantalla = _r2(ad.get("pantalla_17_3", Decimal("25.00")))
    else:
        ad_pantalla = _r2(ad.get("pantalla_14", Decimal("0.00")))

    # Serie H (manual o autodetectada en texto del procesador)
    serie_h_eff = bool(es_serie_h) or detectar_serie_h_desde_texto(texto_procesador)
    ad_serie_h = _r2(ad.get("procesador_serie_h", Decimal("10.00"))) if serie_h_eff else Decimal("0.00")
    ad_tactil = _r2(ad.get("pantalla_tactil", Decimal("10.00"))) if es_tactil else Decimal("0.00")
    ad_grafica = _r2(ad.get("grafica_dedicada", Decimal("20.00"))) if tiene_grafica_dedicada else Decimal("0.00")

    total = _r2(precio_base + ad_ssd + ad_ram + ad_pantalla + ad_serie_h + ad_tactil + ad_grafica)

    return {
        "encontrado": True,
        "cpu_id": fila_cpu.id,
        "marca_cpu": fila_cpu.marca_cpu,
        "familia_cpu": fila_cpu.familia,
        "generacion_cpu": fila_cpu.generacion_serie,
        "es_serie_h": serie_h_eff,
        "tipo_ram": tipo_ram_norm,
        "pantalla_pulgadas": pantalla,
        "precio_tabulador_usd": float(total),
        "desglose": {
            "precio_base_cpu": float(precio_base),
            "adicional_ssd": float(ad_ssd),
            "adicional_ram": float(ad_ram),
            "tarifa_bloque_8gb": float(tarifa_ram),
            "adicional_pantalla": float(ad_pantalla),
            "adicional_serie_h": float(ad_serie_h),
            "adicional_tactil": float(ad_tactil),
            "adicional_grafica": float(ad_grafica),
        },
    }


def costo_total_efectivo_equipo(equipo: Equipo) -> Decimal:
    cf = Decimal(equipo.costo_final_usd or 0)
    if cf > 0:
        return _r2(cf)
    return _r2(
        Decimal(equipo.costo_compra_usd or 0)
        + Decimal(equipo.costo_flete_usd or 0)
        + Decimal(equipo.costo_taller_usd or 0)
        + Decimal(equipo.costo_componentes_usd or 0)
        + Decimal(equipo.comision_preparacion_usd or 0)
    )


def evaluar_alerta_costo_equipo(
    bd: Session,
    equipo: Equipo,
    precio_venta_usd: Decimal | None = None,
) -> dict[str, Any]:
    """Evalúa la Alerta Pasiva (BAJO_COSTO / MARGEN_BAJO / OK) sin bloquear jamás."""
    ad = obtener_mapa_adicionales(bd)
    umbral_pct = Decimal(ad.get("umbral_alerta_margen_pct", Decimal("15.00")))
    costo = costo_total_efectivo_equipo(equipo)
    precio = _r2(precio_venta_usd if precio_venta_usd is not None else equipo.precio_promo_usd)

    if costo <= Decimal("0.00") or precio <= Decimal("0.00"):
        return {
            "nivel_alerta": "OK",
            "alerta_margen_bajo": False,
            "costo_total_usd": float(costo),
            "margen_usd": float(_r2(precio - costo)) if precio > 0 else 0.0,
            "margen_pct": None,
            "umbral_alerta_margen_pct": float(umbral_pct),
        }

    margen_usd = _r2(precio - costo)
    margen_pct = _r2((margen_usd / precio) * Decimal("100"))
    if precio <= costo:
        nivel = "BAJO_COSTO"
        alerta = True
    elif margen_pct < umbral_pct:
        nivel = "MARGEN_BAJO"
        alerta = True
    else:
        nivel = "OK"
        alerta = False

    return {
        "nivel_alerta": nivel,
        "alerta_margen_bajo": alerta,
        "costo_total_usd": float(costo),
        "margen_usd": float(margen_usd),
        "margen_pct": float(margen_pct),
        "umbral_alerta_margen_pct": float(umbral_pct),
    }


def recalcular_precio_equipo_desde_tabulador(bd: Session, equipo: Equipo) -> dict[str, Any]:
    """Recalcula precio_tabulador_usd, actualiza precio_promo_usd solo si precio_personalizado==False, y evalúa alerta pasiva."""
    calc = calcular_precio_tabulador(
        bd,
        marca_cpu=equipo.marca_cpu,
        familia_cpu=equipo.familia_cpu,
        generacion_cpu=equipo.generacion_cpu,
        ram_gb=equipo.ram_gb,
        tipo_ram=equipo.tipo_ram,
        ssd_gb=equipo.ssd_gb,
        pantalla_pulgadas=equipo.pantalla_pulgadas,
        es_serie_h=bool(equipo.es_serie_h),
        es_tactil=bool(equipo.es_tactil),
        tiene_grafica_dedicada=bool(equipo.tiene_grafica_dedicada),
        texto_procesador=equipo.procesador,
    )
    if calc.get("encontrado") and calc.get("precio_tabulador_usd") is not None:
        precio_tab = _r2(calc["precio_tabulador_usd"])
        equipo.precio_tabulador_usd = precio_tab
        equipo.es_serie_h = bool(calc["es_serie_h"])
        equipo.tipo_ram = str(calc["tipo_ram"])
        equipo.pantalla_pulgadas = str(calc["pantalla_pulgadas"])
        if not bool(equipo.precio_personalizado):
            equipo.precio_promo_usd = precio_tab

    alerta = evaluar_alerta_costo_equipo(bd, equipo)
    equipo.alerta_margen_bajo = bool(alerta["alerta_margen_bajo"])
    return {"calculo": calc, "alerta": alerta}
