from __future__ import annotations

from pathlib import Path
from typing import Any

from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader


MARCA_ALFA: dict[str, Any] = {
    "nombre_comercial": "Alfa Digital Store",
    "nombre_corto": "Alfa",
    "razon_social": "ALFA IMPORTACIONES, C.A.",
    "rif": "J-50793794-1",
    "direccion_principal": "CC Free Market, Local T38, Naguanagua, Valencia",
    "telefono_principal": "",
    "url_app": "https://alfa-admin-web-kappa.vercel.app",
    "sucursales": [
        "Almacén Guaparo Norte",
        "Local T38",
        "Local V30-V31",
    ],
    "colores": {
        "primario": "#003566",
        "secundario": "#001D3D",
        "tinta": "#000814",
        "superficie": "#EDF3FA",
        "fondo": "#F7F9FC",
    },
    "politica_garantia": (
        "POLÍTICAS DE GARANTÍA: Todos los equipos cuentan con garantía por defectos de fábrica "
        "según el periodo indicado en esta nota. La garantía no cubre daños físicos, humedad, "
        "sobrecargas eléctricas, manipulación por terceros ni sellos de seguridad removidos. "
        "Es indispensable presentar esta nota de entrega para cualquier revisión técnica."
    ),
}

DIRECTORIO_ASSETS = Path(__file__).resolve().parents[2] / "assets"
RUTA_LOGO_ALFA = DIRECTORIO_ASSETS / "logo-alfa.png"
RUTA_ISOTIPO_ALFA = DIRECTORIO_ASSETS / "isotipo-alfa.png"
RUTA_LOGO_INFOT = DIRECTORIO_ASSETS / "infot-logo-horizontal.png"
RUTA_WATERMARK_INFOT = DIRECTORIO_ASSETS / "infot-watermark.png"

MARCA_INFOT: dict[str, Any] = {
    "nombre_comercial": "Infot Electronics",
    "nombre_corto": "Infot",
    "razon_social": "INFOT ELECTRONICS, C.A.",
    "rif": "J-50793794-1",
    "direccion_principal": "C.C. Free Market, Piso 1, Local V30-V31, Naguanagua, Valencia",
    "telefono_principal": "",
    "url_app": "https://alfa-admin-web-kappa.vercel.app",
    "colores": {
        "primario": "#0B6B37",
        "secundario": "#074A26",
        "acento": "#58B677",
        "tinta": "#1D1D1B",
        "superficie": "#ECFDF5",
        "fondo": "#F0FDF4",
    },
    "rgb_primario": (0.043, 0.420, 0.216),
    "rgb_acento": (0.345, 0.714, 0.467),
    "rgb_tinta": (0.114, 0.114, 0.106),
    "rgb_superficie": (0.925, 0.992, 0.961),
    "politica_garantia": MARCA_ALFA["politica_garantia"],
}


def es_sucursal_infot(sucursal_nombre: str | None) -> bool:
    """Retorna True si la sucursal corresponde a Tienda INFOT (Local V30-V31)."""
    nom = (sucursal_nombre or "").strip().lower()
    return ("infot" in nom) or ("v30" in nom) or ("v31" in nom)


def obtener_marca_por_sucursal(sucursal_nombre: str | None) -> dict[str, Any]:
    """Devuelve la identidad visual (INFOT o ALFA) según el nombre de la sucursal."""
    if es_sucursal_infot(sucursal_nombre):
        return {
            **MARCA_INFOT,
            "es_infot": True,
            "logo_path": RUTA_LOGO_INFOT,
            "watermark_path": RUTA_WATERMARK_INFOT,
        }
    return {
        **MARCA_ALFA,
        "es_infot": False,
        "rgb_primario": (0.0, 0.208, 0.40),
        "rgb_acento": (0.0, 0.208, 0.40),
        "rgb_tinta": (0.0, 0.031, 0.078),
        "rgb_superficie": (0.929, 0.953, 0.980),
        "logo_path": DIRECTORIO_ASSETS / "alfa-logo-horizontal.png",
        "watermark_path": DIRECTORIO_ASSETS / "alfa-watermark.png",
    }


def dibujar_encabezado_y_marca_agua_alfa(
    c: Any,
    titulo_documento: str,
    subtitulo: str = "",
    ancho: float = 612.0,
    alto: float = 792.0,
    sucursal_nombre: str | None = None,
) -> float:
    """Dibuja marca de agua centrada (~7% opacidad) y encabezado oficial (ALFA o INFOT según sucursal); retorna Y inicial."""
    marca = obtener_marca_por_sucursal(sucursal_nombre)
    es_infot = bool(marca.get("es_infot"))
    primario = marca["colores"]["primario"]
    tinta = marca["colores"]["tinta"]
    linea_color = marca["colores"].get("acento", primario) if es_infot else primario

    # Marca de agua centrada con opacidad sutil
    if es_infot and RUTA_WATERMARK_INFOT.exists():
        c.saveState()
        tam_w = 370
        tam_h = 146
        c.drawImage(
            ImageReader(str(RUTA_WATERMARK_INFOT)),
            (ancho - tam_w) / 2,
            (alto - tam_h) / 2,
            width=tam_w,
            height=tam_h,
            mask="auto",
            preserveAspectRatio=True,
        )
        c.restoreState()
    elif RUTA_ISOTIPO_ALFA.exists():
        c.saveState()
        try:
            c.setFillAlpha(0.07)
            c.setStrokeAlpha(0.07)
        except Exception:
            pass
        tam_wm = 260
        c.drawImage(
            ImageReader(str(RUTA_ISOTIPO_ALFA)),
            (ancho - tam_wm) / 2,
            (alto - tam_wm) / 2,
            width=tam_wm,
            height=tam_wm,
            mask="auto",
            preserveAspectRatio=True,
        )
        c.restoreState()

    # Franja superior corporativa
    c.setFillColor(HexColor(primario))
    c.rect(0, alto - 10, ancho, 10, fill=1, stroke=0)

    # Logo oficial izquierdo
    ruta_logo = RUTA_LOGO_INFOT if (es_infot and RUTA_LOGO_INFOT.exists()) else RUTA_LOGO_ALFA
    if ruta_logo.exists():
        c.drawImage(
            ImageReader(str(ruta_logo)),
            42,
            alto - (68 if es_infot else 64),
            width=165 if es_infot else 135,
            height=50 if es_infot else 40,
            mask="auto",
            preserveAspectRatio=True,
        )

    # Datos fiscales alineados a la derecha
    c.setFillColor(HexColor(tinta))
    c.setFont("Helvetica-Bold", 10)
    c.drawRightString(ancho - 42, alto - 34, marca["razon_social"])
    c.setFont("Helvetica", 8.5)
    c.drawRightString(ancho - 42, alto - 47, f"RIF: {marca['rif']}")
    c.drawRightString(ancho - 42, alto - 59, marca["direccion_principal"])

    # Título del documento
    c.setStrokeColor(HexColor(linea_color))
    c.setLineWidth(1.4 if es_infot else 1.2)
    c.line(42, alto - 74, ancho - 42, alto - 74)

    c.setFillColor(HexColor(primario))
    c.setFont("Helvetica-Bold", 13)
    c.drawString(42, alto - 94, titulo_documento)
    if subtitulo:
        c.setFillColor(HexColor("#475569"))
        c.setFont("Helvetica", 9.5)
        c.drawString(42, alto - 109, subtitulo)
        return alto - 128
    return alto - 114
