from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import io
import json
import re
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

from app.configuracion import configuracion
from app.modelos import Usuario
from app.modelos_admin import AuditLog
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    SubAlmacenGuaparo,
    TabuladorComponente,
)
from app.servicios.contabilidad import crear_asiento_contable
from app.servicios.subalmacenes_servicio import (
    calcular_despiece_con_tope,
    ejecutar_semilla_subalmacenes,
    ingresar_componente_ponderado,
    obtener_almacen_guaparo,
    obtener_tope_despiece_pct,
    registrar_evento_costo,
)

TIPOS_ORIGEN_VALIDOS = {"TRANSITO", "COMPRA_HISTORICA", "COMPRA_NUEVA"}
DESTINOS_SUBALMACEN_VALIDOS = {
    SubAlmacenGuaparo.PREPARACION.value,
    SubAlmacenGuaparo.INCIDENCIAS.value,
    SubAlmacenGuaparo.CEMENTERIO.value,
}

CUENTA_POR_TIPO_ORIGEN: dict[str, str] = {
    "TRANSITO": "1.1.06",
    "COMPRA_HISTORICA": "3.1.01",
    "COMPRA_NUEVA": "2.1.01",
}

ESTADO_POR_DESTINO: dict[str, str] = {
    SubAlmacenGuaparo.PREPARACION.value: EstadoEquipo.POR_PREPARAR.value,
    SubAlmacenGuaparo.INCIDENCIAS.value: EstadoEquipo.POR_INCIDENCIA.value,
    SubAlmacenGuaparo.CEMENTERIO.value: EstadoEquipo.CEMENTERIO.value,
}


def _q2(val: Decimal | float | int | str | None) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _hoy_ve():
    return datetime.now(ZoneInfo(configuracion.ZONA_HORARIA)).date()


def _norm_header(val: Any) -> str:
    txt = str(val or "").strip().lower()
    reemplazos = (
        ("á", "a"),
        ("é", "e"),
        ("í", "i"),
        ("ó", "o"),
        ("ú", "u"),
        ("ñ", "n"),
    )
    for a, b in reemplazos:
        txt = txt.replace(a, b)
    txt = re.sub(r"[^a-z0-9]+", "_", txt).strip("_")
    return txt


def _str_celda(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    return str(val).strip()


def _parse_decimal(val: Any) -> Decimal | None:
    if val is None:
        return None
    txt = str(val).strip().replace("$", "").replace("USD", "").replace(" ", "")
    if not txt:
        return None
    # Soporta coma decimal si no hay punto
    if "," in txt and "." not in txt:
        txt = txt.replace(",", ".")
    elif "," in txt and "." in txt:
        txt = txt.replace(",", "")
    try:
        return _q2(Decimal(txt))
    except (InvalidOperation, ValueError):
        return None


def _parse_bool_enciende(val: Any) -> bool:
    txt = _str_celda(val).upper()
    if not txt:
        return True
    if txt in {"NO", "N", "FALSE", "0", "APAGADA", "APAGADO", "NO ENCIENDE", "MUERTA"}:
        return False
    return True


def _parse_skus_extraidos_fila(fila_dict: dict[str, Any]) -> list[tuple[str, int]]:
    """Extrae pares (SKU, cantidad) desde las columnas de despiece de una fila."""
    resultado: list[tuple[str, int]] = []
    for col in ("ram_extraida_sku", "disco_extraido_sku", "cargador_extraido_sku"):
        raw = _str_celda(fila_dict.get(col)).upper()
        if not raw:
            continue
        for token in re.split(r"[,;+]+", raw):
            t = token.strip()
            if not t:
                continue
            if ":" in t:
                sku_p, cant_p = t.split(":", 1)
                cant = int(cant_p.strip()) if cant_p.strip().isdigit() else 1
                resultado.append((sku_p.strip().upper(), max(1, cant)))
            elif "*" in t:
                sku_p, cant_p = t.split("*", 1)
                cant = int(cant_p.strip()) if cant_p.strip().isdigit() else 1
                resultado.append((sku_p.strip().upper(), max(1, cant)))
            else:
                resultado.append((t, 1))

    otros = _str_celda(fila_dict.get("otros_skus_extraidos")).upper()
    if otros:
        for token in re.split(r"[,;+]+", otros):
            t = token.strip()
            if not t:
                continue
            if ":" in t:
                sku_p, cant_p = t.split(":", 1)
                cant = int(cant_p.strip()) if cant_p.strip().isdigit() else 1
                resultado.append((sku_p.strip().upper(), max(1, cant)))
            elif "*" in t:
                sku_p, cant_p = t.split("*", 1)
                cant = int(cant_p.strip()) if cant_p.strip().isdigit() else 1
                resultado.append((sku_p.strip().upper(), max(1, cant)))
            else:
                resultado.append((t, 1))
    return resultado


def _siguiente_secuencia_prefijo(bd: Session, prefijo: str, columna) -> int:
    existentes = (
        bd.query(columna)
        .filter(columna.like(f"{prefijo}%"))
        .all()
    )
    max_n = 0
    for (val,) in existentes:
        if not val:
            continue
        suf = str(val)[len(prefijo):]
        if suf.isdigit():
            max_n = max(max_n, int(suf))
    return max_n + 1


def generar_plantilla_recepcion_masiva_xlsx(bd: Session) -> bytes:
    """Genera Plantilla_Recepcion_Masiva_Alfa.xlsx con 3 pestañas cargadas en vivo."""
    ejecutar_semilla_subalmacenes(bd)
    tope_pct = obtener_tope_despiece_pct(bd)
    skus = (
        bd.query(TabuladorComponente)
        .filter(TabuladorComponente.activo.is_(True))
        .order_by(TabuladorComponente.categoria.asc(), TabuladorComponente.sku.asc())
        .all()
    )

    wb = Workbook()
    azul_alfa = PatternFill("solid", fgColor="0B2A59")
    azul_claro = PatternFill("solid", fgColor="EAF2FB")
    gris_suave = PatternFill("solid", fgColor="F8FAFC")
    verde_suave = PatternFill("solid", fgColor="ECFDF5")
    fuente_hdr = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    fuente_sub = Font(name="Calibri", size=10, bold=True, color="0B2A59")
    fuente_norm = Font(name="Calibri", size=10, color="1E293B")
    borde = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    # 1) Pestaña Recepcion_Equipos
    ws_eq = wb.active
    ws_eq.title = "Recepcion_Equipos"
    headers_eq = [
        "serial",
        "marca",
        "modelo",
        "costo_inicial_usd",
        "tipo_origen",
        "destino_sub_almacen",
        "enciende",
        "ram_extraida_sku",
        "disco_extraido_sku",
        "cargador_extraido_sku",
        "otros_skus_extraidos",
        "origen_referencia",
        "observaciones",
    ]
    ws_eq.append(headers_eq)
    for col_idx in range(1, len(headers_eq) + 1):
        c = ws_eq.cell(row=1, column=col_idx)
        c.fill = azul_alfa
        c.font = fuente_hdr
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = borde

    # 2 filas de ejemplo instructivas (fáciles de reemplazar o borrar)
    ejemplos_eq = [
        [
            "EJEMPLO-SN-001",
            "Lenovo",
            "ThinkPad T495",
            100.00,
            "TRANSITO",
            "PREPARACION",
            "SI",
            "RAM-DDR4-8G",
            "SSD-256-ALL",
            "CHG-LTC",
            "",
            "LOTE-EBAY-01",
            "Ejemplo: borrar o reemplazar antes de subir",
        ],
        [
            "",
            "Dell",
            "Latitude 5420",
            95.00,
            "COMPRA_HISTORICA",
            "",
            "NO",
            "RAM-DDR4-8G",
            "",
            "",
            "",
            "APERTURA-DEP",
            "Sin serial y no enciende -> genera PROV-... y sugiere INCIDENCIAS",
        ],
    ]
    for fila in ejemplos_eq:
        ws_eq.append(fila)
        r = ws_eq.max_row
        for col_idx in range(1, len(headers_eq) + 1):
            c = ws_eq.cell(row=r, column=col_idx)
            c.fill = gris_suave
            c.font = fuente_norm
            c.border = borde
            if col_idx == 4:
                c.number_format = "#,##0.00"

    ws_eq.freeze_panes = "A2"
    anchos_eq = [20, 14, 24, 18, 20, 22, 12, 18, 18, 20, 22, 18, 38]
    for i, w in enumerate(anchos_eq, start=1):
        ws_eq.column_dimensions[get_column_letter(i)].width = w

    # 2) Pestaña Componentes_Directos
    ws_comp = wb.create_sheet("Componentes_Directos")
    headers_comp = [
        "sku",
        "cantidad",
        "costo_unitario_usd",
        "tipo_origen",
        "origen_referencia",
        "observaciones",
    ]
    ws_comp.append(headers_comp)
    for col_idx in range(1, len(headers_comp) + 1):
        c = ws_comp.cell(row=1, column=col_idx)
        c.fill = azul_alfa
        c.font = fuente_hdr
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = borde

    ws_comp.append(["RAM-DDR4-8G", 5, 24.30, "TRANSITO", "CAJA-COMP-01", "Ejemplo de compra directa de RAM"])
    for col_idx in range(1, len(headers_comp) + 1):
        c = ws_comp.cell(row=2, column=col_idx)
        c.fill = gris_suave
        c.font = fuente_norm
        c.border = borde
        if col_idx == 3:
            c.number_format = "#,##0.00"

    ws_comp.freeze_panes = "A2"
    anchos_comp = [20, 12, 20, 20, 20, 38]
    for i, w in enumerate(anchos_comp, start=1):
        ws_comp.column_dimensions[get_column_letter(i)].width = w

    # 3) Pestaña Catalogo_Tabulador (en vivo desde BD)
    ws_tab = wb.create_sheet("Catalogo_Tabulador")
    ws_tab["A1"] = "TABULADOR DE COSTEO DE COMPONENTES — ALFA IMPORTACIONES (ALM-01)"
    ws_tab["A1"].font = Font(name="Calibri", size=12, bold=True, color="0B2A59")
    ws_tab["A2"] = f"Tope Máximo de Despiece Activo: {float(tope_pct * Decimal('100')):.1f}% del costo inicial del equipo"
    ws_tab["A2"].font = fuente_sub
    ws_tab["A2"].fill = verde_suave
    ws_tab["A3"] = "Valores válidos tipo_origen: TRANSITO | COMPRA_HISTORICA | COMPRA_NUEVA — destino_sub_almacen: PREPARACION | INCIDENCIAS | CEMENTERIO"
    ws_tab["A3"].font = fuente_norm
    ws_tab["A3"].fill = azul_claro

    headers_tab = ["sku", "categoria", "nombre", "origen_tipico", "costo_usd"]
    ws_tab.append([])  # fila 4 vacía
    ws_tab.append(headers_tab)  # fila 5
    for col_idx in range(1, len(headers_tab) + 1):
        c = ws_tab.cell(row=5, column=col_idx)
        c.fill = azul_alfa
        c.font = fuente_hdr
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = borde

    for item in skus:
        ws_tab.append([item.sku, item.categoria, item.nombre, item.origen_tipico, float(_q2(item.costo_usd))])
        r = ws_tab.max_row
        for col_idx in range(1, len(headers_tab) + 1):
            c = ws_tab.cell(row=r, column=col_idx)
            c.font = fuente_norm
            c.border = borde
            if col_idx == 5:
                c.number_format = "#,##0.00"

    ws_tab.freeze_panes = "A6"
    anchos_tab = [18, 15, 42, 22, 14]
    for i, w in enumerate(anchos_tab, start=1):
        ws_tab.column_dimensions[get_column_letter(i)].width = w

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()


def _leer_hoja_como_dicts(ws) -> list[tuple[int, dict[str, Any]]]:
    filas = list(ws.iter_rows(values_only=True))
    if not filas:
        return []
    headers = [_norm_header(h) for h in filas[0]]
    salida: list[tuple[int, dict[str, Any]]] = []
    for idx, valores in enumerate(filas[1:], start=2):
        if all(v is None or str(v).strip() == "" for v in valores):
            continue
        reg: dict[str, Any] = {}
        for c_idx, h in enumerate(headers):
            if not h:
                continue
            reg[h] = valores[c_idx] if c_idx < len(valores) else None
        salida.append((idx, reg))
    return salida


def simular_recepcion_masiva_xlsx(bd: Session, contenido_bytes: bytes) -> dict[str, Any]:
    """
    Auditoría Dry-Run de un archivo Excel de Recepción Masiva.
    NO escribe ni modifica ningún dato en base de datos.
    """
    ejecutar_semilla_subalmacenes(bd)
    tope_pct = obtener_tope_despiece_pct(bd)

    try:
        wb = load_workbook(filename=io.BytesIO(contenido_bytes), data_only=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Archivo Excel (.xlsx) inválido o corrupto: {exc}")

    # Mapa de hojas insensible a mayúsculas/acentos
    mapa_hojas = {_norm_header(name): name for name in wb.sheetnames}
    hoja_eq_nombre = mapa_hojas.get("recepcion_equipos")
    hoja_comp_nombre = mapa_hojas.get("componentes_directos")

    if hoja_eq_nombre is None and hoja_comp_nombre is None:
        raise HTTPException(
            status_code=422,
            detail="El Excel debe contener al menos la pestaña 'Recepcion_Equipos' o 'Componentes_Directos'.",
        )

    tabulador_activo = {
        t.sku.strip().upper(): t
        for t in bd.query(TabuladorComponente).filter(TabuladorComponente.activo.is_(True)).all()
    }
    seriales_en_bd = {
        str(s).strip().upper()
        for (s,) in bd.query(Equipo.serial).all()
        if s
    }

    hoy = _hoy_ve()
    prefijo_prov = f"PROV-{hoy.strftime('%Y%m%d')}-"
    seq_prov = _siguiente_secuencia_prefijo(bd, prefijo_prov, Equipo.serial)

    errores: list[dict[str, Any]] = []
    advertencias: list[str] = []
    equipos_preview: list[dict[str, Any]] = []
    componentes_preview: list[dict[str, Any]] = []
    resumen_skus: dict[str, dict[str, Any]] = {}
    seriales_en_archivo: dict[str, int] = {}

    equipos_por_destino = {
        SubAlmacenGuaparo.PREPARACION.value: 0,
        SubAlmacenGuaparo.INCIDENCIAS.value: 0,
        SubAlmacenGuaparo.CEMENTERIO.value: 0,
    }
    equipos_serial_real = 0
    equipos_serial_provisional = 0
    costo_inicial_equipos = Decimal("0.00")
    total_1105_despiece = Decimal("0.00")
    total_1104_base = Decimal("0.00")
    costo_componentes_directos = Decimal("0.00")
    total_comp_directos_uds = 0

    # --- 1) Validar Recepcion_Equipos ---
    if hoja_eq_nombre is not None:
        filas_eq = _leer_hoja_como_dicts(wb[hoja_eq_nombre])
        for num_fila, row in filas_eq:
            fila_errores_antes = len(errores)

            serial_raw = _str_celda(row.get("serial")).upper()
            marca = _str_celda(row.get("marca"))
            modelo = _str_celda(row.get("modelo"))
            costo_ini = _parse_decimal(row.get("costo_inicial_usd"))
            tipo_origen = _str_celda(row.get("tipo_origen")).upper() or "TRANSITO"
            enciende = _parse_bool_enciende(row.get("enciende"))
            destino_raw = _str_celda(row.get("destino_sub_almacen")).upper()
            origen_ref = _str_celda(row.get("origen_referencia"))
            obs = _str_celda(row.get("observaciones"))

            if not modelo:
                errores.append({
                    "hoja": hoja_eq_nombre,
                    "fila": num_fila,
                    "campo": "modelo",
                    "mensaje": "El campo 'modelo' es obligatorio.",
                })

            if costo_ini is None or costo_ini <= Decimal("0.00"):
                errores.append({
                    "hoja": hoja_eq_nombre,
                    "fila": num_fila,
                    "campo": "costo_inicial_usd",
                    "mensaje": "El campo 'costo_inicial_usd' debe ser un número mayor a 0.",
                })

            if tipo_origen not in TIPOS_ORIGEN_VALIDOS:
                errores.append({
                    "hoja": hoja_eq_nombre,
                    "fila": num_fila,
                    "campo": "tipo_origen",
                    "mensaje": f"tipo_origen '{tipo_origen}' inválido. Use: TRANSITO, COMPRA_HISTORICA o COMPRA_NUEVA.",
                })

            if not destino_raw:
                destino = SubAlmacenGuaparo.INCIDENCIAS.value if not enciende else SubAlmacenGuaparo.PREPARACION.value
                if not enciende:
                    advertencias.append(
                        f"Fila {num_fila} ({modelo or 'Equipo'}): no enciende y sin destino especificado -> asignado automáticamente a INCIDENCIAS."
                    )
            else:
                destino = destino_raw
                if destino not in DESTINOS_SUBALMACEN_VALIDOS:
                    errores.append({
                        "hoja": hoja_eq_nombre,
                        "fila": num_fila,
                        "campo": "destino_sub_almacen",
                        "mensaje": f"destino_sub_almacen '{destino}' inválido. Use: PREPARACION, INCIDENCIAS o CEMENTERIO.",
                    })

            es_provisional = False
            serial_final = serial_raw
            if not serial_raw:
                es_provisional = True
                serial_final = f"{prefijo_prov}{seq_prov:03d}"
                seq_prov += 1
            else:
                if serial_raw in seriales_en_archivo:
                    errores.append({
                        "hoja": hoja_eq_nombre,
                        "fila": num_fila,
                        "campo": "serial",
                        "mensaje": f"Serial '{serial_raw}' duplicado dentro del archivo (ya apareció en la fila {seriales_en_archivo[serial_raw]}).",
                    })
                else:
                    seriales_en_archivo[serial_raw] = num_fila
                if serial_raw in seriales_en_bd:
                    errores.append({
                        "hoja": hoja_eq_nombre,
                        "fila": num_fila,
                        "campo": "serial",
                        "mensaje": f"El serial '{serial_raw}' ya existe registrado en la base de datos.",
                    })

            skus_pares = _parse_skus_extraidos_fila(row)
            piezas_eval: list[dict[str, Any]] = []
            for sku_code, cant_sku in skus_pares:
                tab = tabulador_activo.get(sku_code)
                if tab is None:
                    errores.append({
                        "hoja": hoja_eq_nombre,
                        "fila": num_fila,
                        "campo": "skus_extraidos",
                        "mensaje": f"SKU '{sku_code}' no existe o está inactivo en el Tabulador de Componentes.",
                    })
                    continue
                piezas_eval.append({
                    "sku": tab.sku,
                    "nombre": tab.nombre,
                    "categoria": tab.categoria,
                    "cantidad": cant_sku,
                    "costo_tabulador_usd": tab.costo_usd,
                })

            if len(errores) > fila_errores_antes:
                continue

            assert costo_ini is not None
            calc = calcular_despiece_con_tope(costo_ini, piezas_eval, tope_pct=tope_pct)
            total_ext = calc["total_extraido_usd"]
            costo_base = calc["costo_base_equipo_usd"]

            costo_inicial_equipos = _q2(costo_inicial_equipos + costo_ini)
            total_1105_despiece = _q2(total_1105_despiece + total_ext)
            total_1104_base = _q2(total_1104_base + costo_base)
            equipos_por_destino[destino] = equipos_por_destino.get(destino, 0) + 1
            if es_provisional:
                equipos_serial_provisional += 1
            else:
                equipos_serial_real += 1

            for p in calc["piezas"]:
                s_key = p["sku"]
                if s_key not in resumen_skus:
                    resumen_skus[s_key] = {
                        "sku": s_key,
                        "nombre": p["nombre"],
                        "categoria": p["categoria"],
                        "cantidad": 0,
                        "costo_total_usd": Decimal("0.00"),
                    }
                resumen_skus[s_key]["cantidad"] += int(p["cantidad"])
                resumen_skus[s_key]["costo_total_usd"] = _q2(
                    resumen_skus[s_key]["costo_total_usd"] + _q2(p["costo_asignado_total_usd"])
                )

            equipos_preview.append({
                "fila": num_fila,
                "serial_sugerido": serial_final,
                "serial_provisional": es_provisional,
                "estado_serial": "PROVISIONAL_AUTO" if es_provisional else "REAL",
                "marca": marca,
                "modelo": modelo,
                "enciende": enciende,
                "tipo_origen": tipo_origen,
                "destino_sub_almacen": destino,
                "costo_inicial_usd": float(costo_ini),
                "total_extraido_usd": float(total_ext),
                "costo_base_usd": float(costo_base),
                "tope_aplicado": bool(calc["prorrateado_por_tope"]),
                "skus_extraidos": [
                    {
                        "sku": p["sku"],
                        "nombre": p["nombre"],
                        "categoria": p["categoria"],
                        "cantidad": int(p["cantidad"]),
                        "costo_unitario_asignado_usd": float(p["costo_asignado_unitario_usd"]),
                        "subtotal_asignado_usd": float(p["costo_asignado_total_usd"]),
                    }
                    for p in calc["piezas"]
                ],
                "origen_referencia": origen_ref,
                "observaciones": obs,
            })

    # --- 2) Validar Componentes_Directos ---
    if hoja_comp_nombre is not None:
        filas_comp = _leer_hoja_como_dicts(wb[hoja_comp_nombre])
        for num_fila, row in filas_comp:
            fila_errores_antes = len(errores)
            sku_code = _str_celda(row.get("sku")).upper()
            cant_raw = _str_celda(row.get("cantidad"))
            costo_u = _parse_decimal(row.get("costo_unitario_usd"))
            tipo_origen = _str_celda(row.get("tipo_origen")).upper() or "TRANSITO"
            origen_ref = _str_celda(row.get("origen_referencia"))
            obs = _str_celda(row.get("observaciones"))

            tab = tabulador_activo.get(sku_code)
            if not sku_code or tab is None:
                errores.append({
                    "hoja": hoja_comp_nombre,
                    "fila": num_fila,
                    "campo": "sku",
                    "mensaje": f"SKU '{sku_code}' no existe o está inactivo en el Tabulador de Componentes.",
                })

            try:
                cantidad = int(float(cant_raw)) if cant_raw else 0
            except ValueError:
                cantidad = 0
            if cantidad <= 0:
                errores.append({
                    "hoja": hoja_comp_nombre,
                    "fila": num_fila,
                    "campo": "cantidad",
                    "mensaje": "La cantidad debe ser un entero mayor o igual a 1.",
                })

            if costo_u is None and tab is not None:
                costo_u = _q2(tab.costo_usd)
            if costo_u is None or costo_u <= Decimal("0.00"):
                errores.append({
                    "hoja": hoja_comp_nombre,
                    "fila": num_fila,
                    "campo": "costo_unitario_usd",
                    "mensaje": "El costo_unitario_usd debe ser mayor a 0.",
                })

            if tipo_origen not in TIPOS_ORIGEN_VALIDOS:
                errores.append({
                    "hoja": hoja_comp_nombre,
                    "fila": num_fila,
                    "campo": "tipo_origen",
                    "mensaje": f"tipo_origen '{tipo_origen}' inválido. Use: TRANSITO, COMPRA_HISTORICA o COMPRA_NUEVA.",
                })

            if len(errores) > fila_errores_antes:
                continue

            assert tab is not None and costo_u is not None
            subtotal = _q2(costo_u * Decimal(cantidad))
            costo_componentes_directos = _q2(costo_componentes_directos + subtotal)
            total_comp_directos_uds += cantidad

            if sku_code not in resumen_skus:
                resumen_skus[sku_code] = {
                    "sku": sku_code,
                    "nombre": tab.nombre,
                    "categoria": tab.categoria,
                    "cantidad": 0,
                    "costo_total_usd": Decimal("0.00"),
                }
            resumen_skus[sku_code]["cantidad"] += cantidad
            resumen_skus[sku_code]["costo_total_usd"] = _q2(resumen_skus[sku_code]["costo_total_usd"] + subtotal)

            componentes_preview.append({
                "fila": num_fila,
                "sku": sku_code,
                "nombre": tab.nombre,
                "categoria": tab.categoria,
                "cantidad": cantidad,
                "costo_unitario_usd": float(costo_u),
                "subtotal_usd": float(subtotal),
                "tipo_origen": tipo_origen,
                "origen_referencia": origen_ref,
                "observaciones": obs,
            })

    total_filas_validas = len(equipos_preview) + len(componentes_preview)
    if total_filas_validas == 0 and len(errores) == 0:
        errores.append({
            "hoja": "General",
            "fila": 0,
            "campo": "archivo",
            "mensaje": "El archivo no contiene filas de equipos ni de componentes directos para procesar.",
        })

    costo_inicial_total = _q2(costo_inicial_equipos + costo_componentes_directos)
    total_1105_total = _q2(total_1105_despiece + costo_componentes_directos)
    diferencia = _q2((total_1105_total + total_1104_base) - costo_inicial_total)

    resumen_skus_lista = []
    for s_key in sorted(resumen_skus.keys()):
        d = resumen_skus[s_key]
        cant_s = d["cantidad"]
        tot_s = d["costo_total_usd"]
        prom_s = _q2(tot_s / Decimal(cant_s)) if cant_s > 0 else Decimal("0.00")
        resumen_skus_lista.append({
            "sku": d["sku"],
            "nombre": d["nombre"],
            "categoria": d["categoria"],
            "cantidad": cant_s,
            "costo_total_usd": float(tot_s),
            "costo_promedio_lote_usd": float(prom_s),
        })

    return {
        "valido": len(errores) == 0 and total_filas_validas > 0,
        "tope_max_despiece_pct": float(tope_pct),
        "errores": errores,
        "advertencias": advertencias,
        "resumen": {
            "total_equipos": len(equipos_preview),
            "equipos_serial_real": equipos_serial_real,
            "equipos_serial_provisional": equipos_serial_provisional,
            "equipos_por_destino": equipos_por_destino,
            "total_componentes_directos_filas": len(componentes_preview),
            "total_componentes_directos_unidades": total_comp_directos_uds,
            "costo_inicial_equipos_usd": float(costo_inicial_equipos),
            "costo_componentes_directos_usd": float(costo_componentes_directos),
            "costo_inicial_total_usd": float(costo_inicial_total),
            "total_1105_componentes_usd": float(total_1105_total),
            "total_1104_equipos_base_usd": float(total_1104_base),
            "diferencia_cuadre_usd": float(diferencia),
            "cuadrado": diferencia == Decimal("0.00"),
        },
        "resumen_skus_componentes": resumen_skus_lista,
        "equipos_preview": equipos_preview,
        "componentes_directos_preview": componentes_preview,
    }


def confirmar_recepcion_masiva_xlsx(
    bd: Session,
    *,
    contenido_bytes: bytes,
    usuario: Usuario,
) -> dict[str, Any]:
    """
    Ejecuta todo el lote en UNA SOLA transacción atómica (todo o nada):
    - Genera código de lote REC-YYYYMMDD-NNN.
    - Crea equipos en ALM-01 en PREPARACION / INCIDENCIAS / CEMENTERIO (con serial_provisional si corresponde).
    - Ingresa piezas extraídas y componentes directos en COMPONENTES (1.1.05) con Costo Promedio Ponderado.
    - Registra Hoja de Vida Financiera por equipo y genera asiento contable cuadrado ($0.00) según tipo_origen.
    """
    sim = simular_recepcion_masiva_xlsx(bd, contenido_bytes)
    if not sim["valido"]:
        raise HTTPException(
            status_code=422,
            detail={
                "mensaje": f"Carga masiva rechazada: se detectaron {len(sim['errores'])} error(es) de validación. No se guardó ningún registro.",
                "errores": sim["errores"],
            },
        )

    almacen = obtener_almacen_guaparo(bd)
    hoy = _hoy_ve()
    prefijo_lote = f"REC-{hoy.strftime('%Y%m%d')}-"
    seq_lote = _siguiente_secuencia_prefijo(bd, prefijo_lote, Equipo.lote_recepcion_codigo)
    lote_codigo = f"{prefijo_lote}{seq_lote:03d}"

    equipos_creados: list[dict[str, Any]] = []
    equipos_provisionales: list[dict[str, Any]] = []
    creditos_por_cuenta: dict[str, Decimal] = {}
    debito_1105_total = Decimal("0.00")
    debito_1104_total = Decimal("0.00")

    try:
        # 1) Crear equipos y despiece
        for item in sim["equipos_preview"]:
            destino = item["destino_sub_almacen"]
            estado_eq = ESTADO_POR_DESTINO[destino]
            costo_ini = _q2(item["costo_inicial_usd"])
            costo_base = _q2(item["costo_base_usd"])
            total_ext = _q2(item["total_extraido_usd"])
            es_prov = bool(item["serial_provisional"])
            enciende = bool(item["enciende"])
            tipo_origen = item["tipo_origen"]
            cta_origen = CUENTA_POR_TIPO_ORIGEN[tipo_origen]
            ref_doc = item["origen_referencia"] or lote_codigo

            eq = Equipo(
                serial=item["serial_sugerido"],
                marca=item["marca"],
                modelo=item["modelo"],
                ubicacion_id=almacen.id,
                sub_almacen=destino,
                estado=estado_eq,
                costo_compra_usd=costo_ini,
                primer_costo_usd=costo_ini,
                costo_base_usd=costo_base,
                costo_prep_usd=Decimal("0.00"),
                costo_componentes_usd=Decimal("0.00"),
                costo_final_usd=costo_base,
                valor_remanente_usd=costo_base if destino == SubAlmacenGuaparo.CEMENTERIO.value else Decimal("0.00"),
                serial_provisional=es_prov,
                enciende_recepcion=enciende,
                lote_recepcion_codigo=lote_codigo,
                recibido_por_id=usuario.id,
                fecha_recepcion=hoy,
                nota=item["observaciones"] or f"Recepción masiva {lote_codigo} ({tipo_origen})",
            )
            bd.add(eq)
            bd.flush()

            registrar_evento_costo(
                bd,
                equipo_id=eq.id,
                evento="RECEPCION_INICIAL",
                descripcion=(
                    f"Recepción masiva {lote_codigo} ({tipo_origen}) -> {destino}"
                    + (" [SERIAL PROVISIONAL]" if es_prov else "")
                ),
                monto_delta_usd=costo_ini,
                costo_resultante_usd=costo_ini,
                sub_almacen_destino=destino,
                referencia=ref_doc,
                usuario_id=usuario.id,
            )

            costo_acum = costo_ini
            for pieza in item["skus_extraidos"]:
                sub_p = _q2(pieza["subtotal_asignado_usd"])
                ingresar_componente_ponderado(
                    bd,
                    sku=pieza["sku"],
                    nombre=pieza["nombre"],
                    categoria=pieza["categoria"],
                    cantidad=int(pieza["cantidad"]),
                    costo_total_entrada_usd=sub_p,
                    sucursal_id=almacen.id,
                    referencia=lote_codigo,
                    motivo=f"Despiece recepción masiva {lote_codigo} — Serial {eq.serial}",
                    usuario_id=usuario.id,
                )
                costo_acum = _q2(costo_acum - sub_p)
                registrar_evento_costo(
                    bd,
                    equipo_id=eq.id,
                    evento="DESPIECE_RECEPCION",
                    descripcion=f"Extraído a COMPONENTES: {pieza['cantidad']}x {pieza['sku']} ({pieza['nombre']})",
                    sku_componente=pieza["sku"],
                    cantidad=int(pieza["cantidad"]),
                    monto_delta_usd=_q2(-sub_p),
                    costo_resultante_usd=costo_acum,
                    sub_almacen_destino=SubAlmacenGuaparo.COMPONENTES.value,
                    referencia=lote_codigo,
                    usuario_id=usuario.id,
                )

            debito_1105_total = _q2(debito_1105_total + total_ext)
            debito_1104_total = _q2(debito_1104_total + costo_base)
            creditos_por_cuenta[cta_origen] = _q2(creditos_por_cuenta.get(cta_origen, Decimal("0.00")) + costo_ini)

            info_eq = {
                "id": eq.id,
                "serial": eq.serial,
                "serial_provisional": es_prov,
                "enciende_recepcion": enciende,
                "marca": eq.marca,
                "modelo": eq.modelo,
                "destino_sub_almacen": destino,
                "costo_inicial_usd": float(costo_ini),
                "total_extraido_usd": float(total_ext),
                "costo_base_usd": float(costo_base),
                "lote_recepcion_codigo": lote_codigo,
            }
            equipos_creados.append(info_eq)
            if es_prov:
                equipos_provisionales.append(info_eq)

        # 2) Ingresar Componentes_Directos
        for c_item in sim["componentes_directos_preview"]:
            subtotal = _q2(c_item["subtotal_usd"])
            cta_origen = CUENTA_POR_TIPO_ORIGEN[c_item["tipo_origen"]]
            ingresar_componente_ponderado(
                bd,
                sku=c_item["sku"],
                nombre=c_item["nombre"],
                categoria=c_item["categoria"],
                cantidad=int(c_item["cantidad"]),
                costo_total_entrada_usd=subtotal,
                sucursal_id=almacen.id,
                referencia=c_item["origen_referencia"] or lote_codigo,
                motivo=c_item["observaciones"] or f"Componente directo recepción masiva {lote_codigo}",
                usuario_id=usuario.id,
            )
            debito_1105_total = _q2(debito_1105_total + subtotal)
            creditos_por_cuenta[cta_origen] = _q2(creditos_por_cuenta.get(cta_origen, Decimal("0.00")) + subtotal)

        # 3) Asiento contable cuadrado ($0.00)
        lineas_asiento: list[dict[str, Any]] = []
        if debito_1105_total > Decimal("0.00"):
            lineas_asiento.append({
                "cuenta_codigo": "1.1.05",
                "debe_usd": debito_1105_total,
                "haber_usd": Decimal("0.00"),
                "nota": f"Componentes (despiece + directos) lote {lote_codigo}",
            })
        if debito_1104_total > Decimal("0.00"):
            lineas_asiento.append({
                "cuenta_codigo": "1.1.04",
                "debe_usd": debito_1104_total,
                "haber_usd": Decimal("0.00"),
                "nota": f"Equipos base recibidos en ALM-01 lote {lote_codigo}",
            })
        for cta_cod, monto_cred in sorted(creditos_por_cuenta.items()):
            if monto_cred > Decimal("0.00"):
                lineas_asiento.append({
                    "cuenta_codigo": cta_cod,
                    "debe_usd": Decimal("0.00"),
                    "haber_usd": monto_cred,
                    "nota": f"Contrapartida recepción masiva {lote_codigo} ({cta_cod})",
                })

        asiento = crear_asiento_contable(
            bd=bd,
            usuario=usuario,
            fecha_op=hoy,
            descripcion=f"Recepción Masiva ALM-01 Lote {lote_codigo} ({len(equipos_creados)} equipos)",
            origen_tipo="RECEPCION_MASIVA",
            origen_id=lote_codigo,
            lineas=lineas_asiento,
        )

        bd.add(
            AuditLog(
                usuario_id=usuario.id,
                usuario_nombre=usuario.nombre,
                rol=usuario.rol,
                modulo="SUBALMACENES",
                accion="RECEPCION_MASIVA_CONFIRMADA",
                entidad_id=lote_codigo,
                datos_nuevos_json=json.dumps(
                    {
                        "lote_codigo": lote_codigo,
                        "asiento_id": asiento.id,
                        "total_equipos": len(equipos_creados),
                        "equipos_provisionales": len(equipos_provisionales),
                        "total_1105_usd": float(debito_1105_total),
                        "total_1104_usd": float(debito_1104_total),
                    },
                    ensure_ascii=False,
                ),
            )
        )

        bd.commit()
    except HTTPException:
        bd.rollback()
        raise
    except Exception as exc:
        bd.rollback()
        raise HTTPException(status_code=500, detail=f"Error atómico en recepción masiva (sin cambios guardados): {exc}")

    return {
        "ok": True,
        "lote_codigo": lote_codigo,
        "asiento_id": asiento.id,
        "resumen": sim["resumen"],
        "equipos_creados": equipos_creados,
        "equipos_provisionales": equipos_provisionales,
        "componentes_directos_ingresados": sim["componentes_directos_preview"],
    }


def regularizar_serial_equipo(
    bd: Session,
    *,
    equipo_id: int,
    serial_real: str,
    motivo: str,
    usuario: Usuario,
) -> dict[str, Any]:
    """Reemplaza un serial provisional (PROV-...) por el serial real definitivo con trazabilidad completa."""
    eq = bd.query(Equipo).filter(Equipo.id == equipo_id).first()
    if eq is None:
        raise HTTPException(status_code=404, detail="Equipo no encontrado.")

    nuevo_serial = serial_real.strip().upper()
    if len(nuevo_serial) < 3:
        raise HTTPException(status_code=422, detail="El serial real debe tener al menos 3 caracteres.")
    if nuevo_serial.startswith("PROV-"):
        raise HTTPException(status_code=422, detail="El serial real no puede comenzar con 'PROV-'.")

    dup = bd.query(Equipo).filter(Equipo.serial == nuevo_serial, Equipo.id != eq.id).first()
    if dup is not None:
        raise HTTPException(
            status_code=409,
            detail=f"El serial '{nuevo_serial}' ya pertenece a otro equipo (ID {dup.id}).",
        )

    serial_anterior = eq.serial
    costo_ref = _q2(eq.costo_final_usd if _q2(eq.costo_final_usd) > 0 else (eq.costo_base_usd or eq.costo_compra_usd))

    eq.serial_provisional_anterior = serial_anterior
    eq.serial = nuevo_serial
    eq.serial_provisional = False
    bd.flush()

    registrar_evento_costo(
        bd,
        equipo_id=eq.id,
        evento="REGULARIZACION_SERIAL",
        descripcion=f"Serial provisional '{serial_anterior}' regularizado a serial real '{nuevo_serial}'. {motivo.strip()}".strip(),
        monto_delta_usd=Decimal("0.00"),
        costo_resultante_usd=costo_ref,
        sub_almacen_destino=eq.sub_almacen or "",
        referencia=serial_anterior,
        usuario_id=usuario.id,
    )

    bd.add(
        AuditLog(
            usuario_id=usuario.id,
            usuario_nombre=usuario.nombre,
            rol=usuario.rol,
            modulo="SUBALMACENES",
            accion="REGULARIZAR_SERIAL",
            entidad_id=str(eq.id),
            datos_anteriores_json=json.dumps(
                {"serial": serial_anterior, "serial_provisional": True},
                ensure_ascii=False,
            ),
            datos_nuevos_json=json.dumps(
                {
                    "serial": nuevo_serial,
                    "serial_provisional": False,
                    "serial_provisional_anterior": serial_anterior,
                    "motivo": motivo.strip(),
                },
                ensure_ascii=False,
            ),
        )
    )
    bd.commit()
    bd.refresh(eq)

    return {
        "ok": True,
        "equipo_id": eq.id,
        "serial_anterior": serial_anterior,
        "serial_real": eq.serial,
        "serial_provisional": eq.serial_provisional,
        "serial_provisional_anterior": eq.serial_provisional_anterior,
        "sub_almacen": eq.sub_almacen,
    }
