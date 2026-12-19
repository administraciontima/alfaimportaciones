from __future__ import annotations

import base64
from datetime import date
from decimal import Decimal
import re
from types import SimpleNamespace
import zlib

from app.servicios.pdf_nota import generar_pdf_nota_entrega


def _extraer_texto_pdf(pdf_bytes: bytes) -> str:
    partes: list[str] = [pdf_bytes.decode("latin-1", errors="ignore")]
    for m in re.finditer(rb"stream\r?\n(.*?)\s*endstream", pdf_bytes, flags=re.S):
        raw = m.group(1)
        for candidato in (raw,):
            try:
                partes.append(zlib.decompress(candidato).decode("latin-1", errors="ignore"))
            except Exception:
                try:
                    dec = base64.a85decode(candidato, adobe=True)
                    partes.append(zlib.decompress(dec).decode("latin-1", errors="ignore"))
                except Exception:
                    pass
    return "\n".join(partes)


def _venta_dummy(estado: str = "CUADRADA", sucursal_nombre: str = "ALFA (Local T38)") -> SimpleNamespace:
    return SimpleNamespace(
        id=999,
        numero_venta="N-0099",
        fecha=date(2026, 12, 19),
        estado=estado,
        sucursal=SimpleNamespace(nombre=sucursal_nombre),
        cliente=SimpleNamespace(
            nombre="CLIENTE PRUEBA",
            tipo_persona="NATURAL",
            tipo_documento="V",
            documento="12345678",
            rif_cedula="V-12345678",
            telefono="0414-1234567",
            direccion="Valencia",
        ),
        asesor=SimpleNamespace(nombre="ASESOR PRUEBA"),
        tecnico=None,
        canal_visita="Tienda",
        origen_venta="PASILLO",
        entrega="Tienda",
        tipo_entrega="Tienda",
        datos_entrega_json="",
        total_promo_usd=Decimal("220.00"),
        total_regular_usd=Decimal("260.00"),
        tasa_bcv_snapshot=Decimal("50.00"),
        tasa_usdt_snapshot=Decimal("60.00"),
        recargo_porcentaje_snapshot=Decimal("20.00"),
        sin_cargador=False,
        motivo_sin_cargador="",
        nota="Nota de prueba",
        numero_orden_cashea=None,
        detalles=[
            SimpleNamespace(
                equipo=SimpleNamespace(
                    serial="TEST123",
                    marca="DELL",
                    modelo="LATITUDE 3400",
                    procesador="Core i5",
                    configuracion="8GB RAM / 128GB SSD",
                ),
                articulo=None,
                cantidad=1,
                descripcion="DELL LATITUDE 3400",
                descripcion_servicio="",
                precio_promo_usd=Decimal("220.00"),
                precio_regular_usd=Decimal("260.00"),
                subtotal_promo_usd=Decimal("220.00"),
                subtotal_regular_usd=Decimal("260.00"),
            )
        ],
        pagos=[],
    )


def test_pdf_nota_anulada_muestra_sello_grande() -> None:
    pdf_bytes = generar_pdf_nota_entrega(_venta_dummy(estado="ANULADA"))
    assert pdf_bytes.startswith(b"%PDF")
    texto = _extraer_texto_pdf(pdf_bytes)
    assert "ANULADA" in texto
    assert "DOCUMENTO SIN VALIDEZ" in texto
    assert "NOTA ANULADA" in texto


def test_pdf_nota_valida_no_muestra_sello_anulada() -> None:
    pdf_bytes = generar_pdf_nota_entrega(_venta_dummy(estado="CUADRADA", sucursal_nombre="INFOT (Local V30-V31)"))
    assert pdf_bytes.startswith(b"%PDF")
    texto = _extraer_texto_pdf(pdf_bytes)
    assert "DOCUMENTO SIN VALIDEZ" not in texto
    assert "NOTA ANULADA" not in texto
