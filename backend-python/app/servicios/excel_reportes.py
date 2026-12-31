from __future__ import annotations

from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


COLOR_PRIMARIO = "003566"
COLOR_SECUNDARIO = "001D3D"
COLOR_SUBTOTAL = "EDF3FA"
COLOR_CEBRA = "F8FAFC"
COLOR_BORDE = "CBD5E1"

FUENTE_TITULO = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
FUENTE_SUBTITULO = Font(name="Calibri", size=10, italic=True, color="E2E8F0")
FUENTE_HEADER = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
FUENTE_NORMAL = Font(name="Calibri", size=10, color="0F172A")
FUENTE_BOLD = Font(name="Calibri", size=10, bold=True, color="0F172A")

FILL_TITULO = PatternFill("solid", fgColor=COLOR_SECUNDARIO)
FILL_HEADER = PatternFill("solid", fgColor=COLOR_PRIMARIO)
FILL_TOTAL = PatternFill("solid", fgColor=COLOR_SUBTOTAL)
FILL_CEBRA = PatternFill("solid", fgColor=COLOR_CEBRA)

BORDE_FINO = Border(
    left=Side(style="thin", color=COLOR_BORDE),
    right=Side(style="thin", color=COLOR_BORDE),
    top=Side(style="thin", color=COLOR_BORDE),
    bottom=Side(style="thin", color=COLOR_BORDE),
)

FMT_USD = "$#,##0.00"
FMT_PCT = "0.00%"


def _estilizar_banner(ws: Any, num_cols: int, titulo: str, subtitulo: str) -> int:
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=num_cols)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=num_cols)
    c1 = ws.cell(row=1, column=1, value=titulo)
    c1.font = FUENTE_TITULO
    c1.fill = FILL_TITULO
    c1.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 26

    c2 = ws.cell(row=2, column=1, value=subtitulo)
    c2.font = FUENTE_SUBTITULO
    c2.fill = FILL_TITULO
    c2.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[2].height = 18

    ws.row_dimensions[3].height = 8
    return 4


def _escribir_headers(ws: Any, fila: int, columnas: list[str]) -> None:
    ws.row_dimensions[fila].height = 22
    for idx, nombre in enumerate(columnas, start=1):
        c = ws.cell(row=fila, column=idx, value=nombre)
        c.font = FUENTE_HEADER
        c.fill = FILL_HEADER
        c.border = BORDE_FINO
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _autoajustar_columnas(ws: Any, min_w: int = 10, max_w: int = 46) -> None:
    for col in ws.columns:
        col_idx = col[0].column
        max_len = min_w
        for cell in col:
            if cell.row <= 2:
                continue
            val = "" if cell.value is None else str(cell.value)
            max_len = max(max_len, min(len(val) + 3, max_w))
        ws.column_dimensions[get_column_letter(col_idx)].width = max_len


def _guardar_bytes(wb: Workbook) -> bytes:
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _fmt_fecha_corta(valor: Any) -> str:
    if not valor:
        return ""
    s = str(valor)
    if "T" in s or ":" in s:
        from app.utils.timezone import format_datetime_caracas

        return format_datetime_caracas(s)
    return s[:10]


def generar_excel_comisiones(datos: dict[str, Any]) -> bytes:
    wb = Workbook()

    # -------- Hoja 1: Resumen por Colaborador --------
    ws1 = wb.active
    ws1.title = "Resumen Comisiones"
    cols1 = [
        "Colaborador",
        "Rol",
        "Modalidad",
        "% Pasillo",
        "% Lead",
        "Cant. Pasillo",
        "Base Pasillo (USD)",
        "Com. Pasillo (USD)",
        "Cant. Lead",
        "Base Lead (USD)",
        "Com. Lead (USD)",
        "Com. Liderazgo (USD)",
        "Pendiente (USD)",
        "Pagado (USD)",
        "Total Comisión (USD)",
        "Total Ventas",
    ]
    subtitulo = (
        f"Período: {datos.get('fecha_inicio', '')} al {datos.get('fecha_fin', '')}  |  "
        f"Estado: {datos.get('estado_comision', 'TODOS')}"
    )
    fila = _estilizar_banner(
        ws1,
        len(cols1),
        "ALFA IMPORTACIONES — REPORTE DE COMISIONES DE VENTAS",
        subtitulo,
    )
    _escribir_headers(ws1, fila, cols1)
    ws1.freeze_panes = f"A{fila + 1}"

    por_persona = datos.get("por_persona", [])
    usd_cols_1 = {7, 8, 10, 11, 12, 13, 14, 15}
    int_cols_1 = {6, 9, 16}

    for i, p in enumerate(por_persona):
        r = fila + 1 + i
        valores = [
            p.get("nombre", ""),
            p.get("rol", ""),
            p.get("modalidad", "PRESENCIAL"),
            float(p.get("porcentaje_pasillo") or 0) / 100.0,
            float(p.get("porcentaje_lead") or 0) / 100.0,
            int(p.get("cantidad_pasillo") or 0),
            float(p.get("base_pasillo_usd") or 0),
            float(p.get("comision_pasillo_usd") or 0),
            int(p.get("cantidad_lead") or 0),
            float(p.get("base_lead_usd") or 0),
            float(p.get("comision_lead_usd") or 0),
            float(p.get("comision_liderazgo_usd") or 0),
            float(p.get("pendiente_usd") or 0),
            float(p.get("pagado_usd") or 0),
            float(p.get("total_comision_usd") or 0),
            int(p.get("total_ventas") or 0),
        ]
        for c_idx, val in enumerate(valores, start=1):
            cell = ws1.cell(row=r, column=c_idx, value=val)
            cell.font = FUENTE_BOLD if c_idx == 15 else FUENTE_NORMAL
            cell.border = BORDE_FINO
            if i % 2 == 1:
                cell.fill = FILL_CEBRA
            if c_idx in (4, 5):
                cell.number_format = FMT_PCT
                cell.alignment = Alignment(horizontal="right")
            elif c_idx in usd_cols_1:
                cell.number_format = FMT_USD
                cell.alignment = Alignment(horizontal="right")
            elif c_idx in int_cols_1:
                cell.alignment = Alignment(horizontal="center")

    r_tot = fila + 1 + len(por_persona)
    totales_1 = [
        "TOTAL GENERAL",
        "",
        "",
        "",
        "",
        sum(int(p.get("cantidad_pasillo") or 0) for p in por_persona),
        sum(float(p.get("base_pasillo_usd") or 0) for p in por_persona),
        sum(float(p.get("comision_pasillo_usd") or 0) for p in por_persona),
        sum(int(p.get("cantidad_lead") or 0) for p in por_persona),
        sum(float(p.get("base_lead_usd") or 0) for p in por_persona),
        sum(float(p.get("comision_lead_usd") or 0) for p in por_persona),
        sum(float(p.get("comision_liderazgo_usd") or 0) for p in por_persona),
        sum(float(p.get("pendiente_usd") or 0) for p in por_persona),
        sum(float(p.get("pagado_usd") or 0) for p in por_persona),
        sum(float(p.get("total_comision_usd") or 0) for p in por_persona),
        sum(int(p.get("total_ventas") or 0) for p in por_persona),
    ]
    for c_idx, val in enumerate(totales_1, start=1):
        cell = ws1.cell(row=r_tot, column=c_idx, value=val)
        cell.font = FUENTE_BOLD
        cell.fill = FILL_TOTAL
        cell.border = BORDE_FINO
        if c_idx in usd_cols_1:
            cell.number_format = FMT_USD
            cell.alignment = Alignment(horizontal="right")
        elif c_idx in int_cols_1:
            cell.alignment = Alignment(horizontal="center")

    _autoajustar_columnas(ws1)

    # -------- Hoja 2: Detalle de Ventas --------
    ws2 = wb.create_sheet("Detalle Ventas")
    cols2 = [
        "Fecha",
        "Nro. Nota",
        "Asesor / Encargado",
        "Cliente",
        "Producto",
        "Origen",
        "% Aplicado",
        "Estado Comisión",
        "Base Promo (USD)",
        "Comisión (USD)",
    ]
    fila2 = _estilizar_banner(
        ws2,
        len(cols2),
        "DETALLE DE VENTAS COMISIONABLES",
        subtitulo,
    )
    _escribir_headers(ws2, fila2, cols2)
    ws2.freeze_panes = f"A{fila2 + 1}"

    detalles = datos.get("detalle_ventas", [])
    for i, d in enumerate(detalles):
        r = fila2 + 1 + i
        valores = [
            _fmt_fecha_corta(d.get("fecha")),
            d.get("numero_venta", ""),
            d.get("asesor", ""),
            d.get("cliente", ""),
            d.get("producto", ""),
            d.get("origen", ""),
            float(d.get("porcentaje_aplicado") or 0) / 100.0,
            d.get("estado_comision", ""),
            float(d.get("base_promo_usd") or 0),
            float(d.get("comision_usd") or 0),
        ]
        for c_idx, val in enumerate(valores, start=1):
            cell = ws2.cell(row=r, column=c_idx, value=val)
            cell.font = FUENTE_BOLD if c_idx == 10 else FUENTE_NORMAL
            cell.border = BORDE_FINO
            if i % 2 == 1:
                cell.fill = FILL_CEBRA
            if c_idx == 7:
                cell.number_format = FMT_PCT
                cell.alignment = Alignment(horizontal="right")
            elif c_idx in (9, 10):
                cell.number_format = FMT_USD
                cell.alignment = Alignment(horizontal="right")

    r_tot2 = fila2 + 1 + len(detalles)
    totales_2 = [
        "TOTAL",
        f"{len(detalles)} venta(s)",
        "",
        "",
        "",
        "",
        "",
        "",
        sum(float(d.get("base_promo_usd") or 0) for d in detalles),
        sum(float(d.get("comision_usd") or 0) for d in detalles),
    ]
    for c_idx, val in enumerate(totales_2, start=1):
        cell = ws2.cell(row=r_tot2, column=c_idx, value=val)
        cell.font = FUENTE_BOLD
        cell.fill = FILL_TOTAL
        cell.border = BORDE_FINO
        if c_idx in (9, 10):
            cell.number_format = FMT_USD
            cell.alignment = Alignment(horizontal="right")

    _autoajustar_columnas(ws2)
    return _guardar_bytes(wb)


def generar_excel_comisiones_tecnicos(
    resumenes: list[dict[str, Any]],
    titulo_periodo: str,
) -> bytes:
    wb = Workbook()

    # -------- Hoja 1: Resumen por Técnico --------
    ws1 = wb.active
    ws1.title = "Resumen Técnicos"
    cols1 = [
        "Técnico",
        "Cant. Preparaciones",
        "Pago Preparaciones (USD)",
        "Cant. Servicios (50%)",
        "Comisión Servicios 50% (USD)",
        "Comisión Asesor 2% (USD)",
        "Total a Pagar (USD)",
    ]
    fila = _estilizar_banner(
        ws1,
        len(cols1),
        "ALFA IMPORTACIONES — COMISIONES DE TÉCNICOS (PREPARACIONES Y SERVICIOS)",
        titulo_periodo,
    )
    _escribir_headers(ws1, fila, cols1)
    ws1.freeze_panes = f"A{fila + 1}"

    usd_cols = {3, 5, 6, 7}
    int_cols = {2, 4}

    for i, res in enumerate(resumenes):
        r = fila + 1 + i
        valores = [
            res.get("tecnico_nombre", ""),
            int(res.get("cantidad_preparaciones") or 0),
            float(res.get("pago_preparaciones_usd") or 0),
            int(res.get("cantidad_servicios") or 0),
            float(res.get("comision_servicios_usd") or 0),
            float(res.get("comision_asesor_usd") or 0),
            float(res.get("total_mes_usd") or 0),
        ]
        for c_idx, val in enumerate(valores, start=1):
            cell = ws1.cell(row=r, column=c_idx, value=val)
            cell.font = FUENTE_BOLD if c_idx == 7 else FUENTE_NORMAL
            cell.border = BORDE_FINO
            if i % 2 == 1:
                cell.fill = FILL_CEBRA
            if c_idx in usd_cols:
                cell.number_format = FMT_USD
                cell.alignment = Alignment(horizontal="right")
            elif c_idx in int_cols:
                cell.alignment = Alignment(horizontal="center")

    r_tot = fila + 1 + len(resumenes)
    totales_1 = [
        "TOTAL GENERAL",
        sum(int(res.get("cantidad_preparaciones") or 0) for res in resumenes),
        sum(float(res.get("pago_preparaciones_usd") or 0) for res in resumenes),
        sum(int(res.get("cantidad_servicios") or 0) for res in resumenes),
        sum(float(res.get("comision_servicios_usd") or 0) for res in resumenes),
        sum(float(res.get("comision_asesor_usd") or 0) for res in resumenes),
        sum(float(res.get("total_mes_usd") or 0) for res in resumenes),
    ]
    for c_idx, val in enumerate(totales_1, start=1):
        cell = ws1.cell(row=r_tot, column=c_idx, value=val)
        cell.font = FUENTE_BOLD
        cell.fill = FILL_TOTAL
        cell.border = BORDE_FINO
        if c_idx in usd_cols:
            cell.number_format = FMT_USD
            cell.alignment = Alignment(horizontal="right")
        elif c_idx in int_cols:
            cell.alignment = Alignment(horizontal="center")

    _autoajustar_columnas(ws1)

    # -------- Hoja 2: Detalle de Preparaciones --------
    ws2 = wb.create_sheet("Detalle Preparaciones")
    cols2 = [
        "Técnico",
        "Fecha",
        "Serial",
        "Modelo",
        "Tipo",
        "Resultado",
        "Pago Técnico (USD)",
    ]
    fila2 = _estilizar_banner(
        ws2,
        len(cols2),
        "DETALLE DE PREPARACIONES DE EQUIPOS",
        titulo_periodo,
    )
    _escribir_headers(ws2, fila2, cols2)
    ws2.freeze_panes = f"A{fila2 + 1}"

    filas_prep: list[tuple[str, dict[str, Any]]] = []
    for res in resumenes:
        nom = res.get("tecnico_nombre", "")
        for p in res.get("detalle_preparaciones", []):
            filas_prep.append((nom, p))

    for i, (nom, p) in enumerate(filas_prep):
        r = fila2 + 1 + i
        valores = [
            nom,
            _fmt_fecha_corta(p.get("fecha")),
            p.get("serial") or "",
            p.get("modelo") or "",
            p.get("tipo") or "",
            p.get("resultado") or "",
            float(p.get("pago_tecnico_usd") or 0),
        ]
        for c_idx, val in enumerate(valores, start=1):
            cell = ws2.cell(row=r, column=c_idx, value=val)
            cell.font = FUENTE_BOLD if c_idx == 7 else FUENTE_NORMAL
            cell.border = BORDE_FINO
            if i % 2 == 1:
                cell.fill = FILL_CEBRA
            if c_idx == 7:
                cell.number_format = FMT_USD
                cell.alignment = Alignment(horizontal="right")

    r_tot2 = fila2 + 1 + len(filas_prep)
    totales_2 = [
        "TOTAL",
        f"{len(filas_prep)} prep.",
        "",
        "",
        "",
        "",
        sum(float(p.get("pago_tecnico_usd") or 0) for _, p in filas_prep),
    ]
    for c_idx, val in enumerate(totales_2, start=1):
        cell = ws2.cell(row=r_tot2, column=c_idx, value=val)
        cell.font = FUENTE_BOLD
        cell.fill = FILL_TOTAL
        cell.border = BORDE_FINO
        if c_idx == 7:
            cell.number_format = FMT_USD
            cell.alignment = Alignment(horizontal="right")

    _autoajustar_columnas(ws2)

    # -------- Hoja 3: Detalle de Servicios Técnicos (50%) --------
    ws3 = wb.create_sheet("Detalle Servicios 50%")
    cols3 = [
        "Técnico",
        "Fecha",
        "Caso / Nota",
        "Equipo / Servicio",
        "Estado",
        "Mano de Obra (USD)",
        "Comisión 50% (USD)",
    ]
    fila3 = _estilizar_banner(
        ws3,
        len(cols3),
        "DETALLE DE SERVICIOS TÉCNICOS (COMISIÓN 50%)",
        titulo_periodo,
    )
    _escribir_headers(ws3, fila3, cols3)
    ws3.freeze_panes = f"A{fila3 + 1}"

    filas_serv: list[tuple[str, dict[str, Any]]] = []
    for res in resumenes:
        nom = res.get("tecnico_nombre", "")
        for s in res.get("detalle_servicios", []):
            filas_serv.append((nom, s))

    for i, (nom, s) in enumerate(filas_serv):
        r = fila3 + 1 + i
        valores = [
            nom,
            _fmt_fecha_corta(s.get("fecha")),
            s.get("numero_caso") or "",
            s.get("descripcion_equipo") or "",
            s.get("estado") or "",
            float(s.get("mano_obra_usd") or 0),
            float(s.get("comision_50_usd") or 0),
        ]
        for c_idx, val in enumerate(valores, start=1):
            cell = ws3.cell(row=r, column=c_idx, value=val)
            cell.font = FUENTE_BOLD if c_idx == 7 else FUENTE_NORMAL
            cell.border = BORDE_FINO
            if i % 2 == 1:
                cell.fill = FILL_CEBRA
            if c_idx in (6, 7):
                cell.number_format = FMT_USD
                cell.alignment = Alignment(horizontal="right")

    r_tot3 = fila3 + 1 + len(filas_serv)
    totales_3 = [
        "TOTAL",
        f"{len(filas_serv)} serv.",
        "",
        "",
        "",
        sum(float(s.get("mano_obra_usd") or 0) for _, s in filas_serv),
        sum(float(s.get("comision_50_usd") or 0) for _, s in filas_serv),
    ]
    for c_idx, val in enumerate(totales_3, start=1):
        cell = ws3.cell(row=r_tot3, column=c_idx, value=val)
        cell.font = FUENTE_BOLD
        cell.fill = FILL_TOTAL
        cell.border = BORDE_FINO
        if c_idx in (6, 7):
            cell.number_format = FMT_USD
            cell.alignment = Alignment(horizontal="right")

    _autoajustar_columnas(ws3)
    return _guardar_bytes(wb)


def generar_excel_despachos_tiendas(
    traslados: list[dict[str, Any]],
    subtitulo: str,
) -> bytes:
    wb = Workbook()

    # -------- Hoja 1: Resumen de Despachos / Traslados --------
    ws1 = wb.active
    ws1.title = "Resumen Despachos"
    cols1 = [
        "Nro. Traslado",
        "Fecha Envío",
        "Fecha Recepción",
        "Origen",
        "Destino",
        "Estado",
        "Enviado Por",
        "Recibido Por",
        "Cant. Equipos",
        "Cant. Componentes",
        "Total Unidades",
        "Nota Envío",
        "Nota Recepción",
    ]
    fila = _estilizar_banner(
        ws1,
        len(cols1),
        "ALFA IMPORTACIONES — REPORTE DE DESPACHOS Y TRASLADOS A TIENDAS",
        subtitulo,
    )
    _escribir_headers(ws1, fila, cols1)
    ws1.freeze_panes = f"A{fila + 1}"

    int_cols_1 = {9, 10, 11}
    sum_eq = 0
    sum_comp = 0
    sum_tot = 0

    for i, t in enumerate(traslados):
        detalles = t.get("detalles") or []
        cant_eq = sum(int(d.get("cantidad") or 1) for d in detalles if d.get("serial"))
        cant_comp = sum(int(d.get("cantidad") or 0) for d in detalles if not d.get("serial"))
        tot_u = cant_eq + cant_comp
        sum_eq += cant_eq
        sum_comp += cant_comp
        sum_tot += tot_u

        r = fila + 1 + i
        valores = [
            t.get("numero_traslado") or "",
            _fmt_fecha_corta(t.get("fecha_envio")),
            _fmt_fecha_corta(t.get("fecha_recepcion")),
            t.get("origen") or "",
            t.get("destino") or "",
            t.get("estado") or "",
            t.get("enviado_por") or "",
            t.get("recibido_por") or "",
            cant_eq,
            cant_comp,
            tot_u,
            t.get("nota") or "",
            t.get("nota_recepcion") or "",
        ]
        for c_idx, val in enumerate(valores, start=1):
            cell = ws1.cell(row=r, column=c_idx, value=val)
            cell.font = FUENTE_BOLD if c_idx == 1 else FUENTE_NORMAL
            cell.border = BORDE_FINO
            if i % 2 == 1:
                cell.fill = FILL_CEBRA
            if c_idx in int_cols_1:
                cell.alignment = Alignment(horizontal="center")

    r_tot1 = fila + 1 + len(traslados)
    totales_1 = [
        "TOTAL",
        f"{len(traslados)} despacho(s)",
        "",
        "",
        "",
        "",
        "",
        "",
        sum_eq,
        sum_comp,
        sum_tot,
        "",
        "",
    ]
    for c_idx, val in enumerate(totales_1, start=1):
        cell = ws1.cell(row=r_tot1, column=c_idx, value=val)
        cell.font = FUENTE_BOLD
        cell.fill = FILL_TOTAL
        cell.border = BORDE_FINO
        if c_idx in int_cols_1:
            cell.alignment = Alignment(horizontal="center")

    _autoajustar_columnas(ws1)

    # -------- Hoja 2: Detalle de Equipos y Componentes --------
    ws2 = wb.create_sheet("Detalle Ítems")
    cols2 = [
        "Nro. Traslado",
        "Fecha Envío",
        "Origen",
        "Destino",
        "Estado Traslado",
        "Tipo Ítem",
        "Serial / SKU",
        "Modelo / Descripción",
        "Cant. Enviada",
        "Cant. Recibida",
        "Verificado",
        "Observación Recepción",
    ]
    fila2 = _estilizar_banner(
        ws2,
        len(cols2),
        "DETALLE DE EQUIPOS Y COMPONENTES DESPACHADOS",
        subtitulo,
    )
    _escribir_headers(ws2, fila2, cols2)
    ws2.freeze_panes = f"A{fila2 + 1}"

    filas_det: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for t in traslados:
        for d in t.get("detalles") or []:
            filas_det.append((t, d))

    sum_env = 0
    sum_rec = 0
    for i, (t, d) in enumerate(filas_det):
        r = fila2 + 1 + i
        env = int(d.get("cantidad") or 0)
        rec = d.get("cantidad_recibida")
        rec_num = int(rec) if rec is not None else (env if t.get("estado") == "RECIBIDO" else 0)
        sum_env += env
        sum_rec += rec_num

        es_eq = bool(d.get("serial"))
        valores = [
            t.get("numero_traslado") or "",
            _fmt_fecha_corta(t.get("fecha_envio")),
            t.get("origen") or "",
            t.get("destino") or "",
            t.get("estado") or "",
            "EQUIPO" if es_eq else (d.get("tipo_articulo") or d.get("tipo_item") or "COMPONENTE"),
            d.get("serial") or d.get("sku") or "",
            d.get("modelo") if es_eq else (d.get("descripcion") or ""),
            env,
            rec_num if rec is not None or t.get("estado") == "RECIBIDO" else "",
            "SÍ" if d.get("verificado") else "NO",
            d.get("observacion_recepcion") or "",
        ]
        for c_idx, val in enumerate(valores, start=1):
            cell = ws2.cell(row=r, column=c_idx, value=val)
            cell.font = FUENTE_BOLD if c_idx == 7 else FUENTE_NORMAL
            cell.border = BORDE_FINO
            if i % 2 == 1:
                cell.fill = FILL_CEBRA
            if c_idx in (9, 10, 11):
                cell.alignment = Alignment(horizontal="center")

    r_tot2 = fila2 + 1 + len(filas_det)
    totales_2 = [
        "TOTAL",
        f"{len(filas_det)} línea(s)",
        "",
        "",
        "",
        "",
        "",
        "",
        sum_env,
        sum_rec,
        "",
        "",
    ]
    for c_idx, val in enumerate(totales_2, start=1):
        cell = ws2.cell(row=r_tot2, column=c_idx, value=val)
        cell.font = FUENTE_BOLD
        cell.fill = FILL_TOTAL
        cell.border = BORDE_FINO
        if c_idx in (9, 10):
            cell.alignment = Alignment(horizontal="center")

    _autoajustar_columnas(ws2)
    return _guardar_bytes(wb)
