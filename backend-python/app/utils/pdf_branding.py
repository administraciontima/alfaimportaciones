from __future__ import annotations

from pathlib import Path
from typing import Any

from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.pdfgen.canvas import Canvas


ASSETS_DIR = Path(__file__).resolve().parent.parent.parent / "assets"
RUTA_MARCA_AGUA = ASSETS_DIR / "alfa-watermark.png"
RUTA_ISOTIPO = ASSETS_DIR / "alfa-isotipo.png"
RUTA_MARCA_AGUA_INFOT = ASSETS_DIR / "infot-watermark.png"


def dibujar_marca_de_agua(
    pdf_canvas: Canvas,
    doc: Any = None,
    sucursal_nombre: str | None = None,
) -> None:
    """
    Dibuja la marca de agua oficial (INFOT o Alfa según sucursal) centrada detrás del contenido
    de cada página con opacidad sutil (~7%). Compatible con SimpleDocTemplate
    (onFirstPage / onLaterPages) y con uso directo sobre Canvas.
    """
    ancho, alto = getattr(doc, "pagesize", None) or getattr(pdf_canvas, "_pagesize", letter)
    nom_low = (sucursal_nombre or "").strip().lower()
    es_infot = ("infot" in nom_low) or ("v30" in nom_low) or ("v31" in nom_low)

    pdf_canvas.saveState()
    if es_infot and RUTA_MARCA_AGUA_INFOT.exists():
        w_wm = 5.2 * inch
        h_wm = 2.05 * inch
        pdf_canvas.drawImage(
            str(RUTA_MARCA_AGUA_INFOT),
            (ancho - w_wm) / 2,
            (alto - h_wm) / 2,
            width=w_wm,
            height=h_wm,
            preserveAspectRatio=True,
            mask="auto",
        )
    elif RUTA_MARCA_AGUA.exists():
        lado = 3.8 * inch
        x = (ancho - lado) / 2
        y = (alto - lado) / 2
        # Imagen preprocesada con 7% de canal alfa para compatibilidad universal en visores PDF
        pdf_canvas.drawImage(
            str(RUTA_MARCA_AGUA),
            x,
            y,
            width=lado,
            height=lado,
            preserveAspectRatio=True,
            mask="auto",
        )
    elif RUTA_ISOTIPO.exists():
        lado = 3.8 * inch
        x = (ancho - lado) / 2
        y = (alto - lado) / 2
        if hasattr(pdf_canvas, "setFillAlpha"):
            pdf_canvas.setFillAlpha(0.07)
        pdf_canvas.drawImage(
            str(RUTA_ISOTIPO),
            x,
            y,
            width=lado,
            height=lado,
            preserveAspectRatio=True,
            mask="auto",
        )
    pdf_canvas.restoreState()
