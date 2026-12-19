from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import json
from types import SimpleNamespace

from app.servicios.pdf_etiqueta_envio import (
    generar_pdf_etiqueta_envio,
    generar_pdf_etiqueta_envio_prenota,
)


def test_etiqueta_envio_fragil_branding_infot_vs_alfa_1_pagina() -> None:
    datos_env = json.dumps(
        {
            "destinatario": "CARLOS PEREZ",
            "cedula": "V-18123456",
            "telefono": "0414-5551234",
            "empresa_envio": "MRW",
            "estado_ciudad": "Caracas, Dtto. Capital",
            "agencia_oficina": "MRW Sabana Grande",
            "direccion_oficina": "Av. Francisco Solano",
            "modalidad": "Cobro en destino",
        }
    )

    # 1. Venta INFOT (Local V30-V31) -> debe usar branding INFOT ELECTRONICS y NO ALFA
    v_infot = SimpleNamespace(
        numero_venta="N-0099",
        fecha=date(2026, 12, 19),
        tipo_entrega="ENVIO",
        datos_entrega_json=datos_env,
        sucursal=SimpleNamespace(nombre="INFOT (Local V30-V31)", telefono="0414-0000001"),
        cliente=None,
    )
    pdf_infot = generar_pdf_etiqueta_envio(v_infot, bultos=1)
    assert pdf_infot[:4] == b"%PDF"
    assert pdf_infot.count(b"/Type /Page\n") + pdf_infot.count(b"/Type /Page ") >= 1

    # 2. Venta ALFA (Local T38) -> debe usar branding ALFA IMPORTACIONES y NO INFOT
    v_alfa = SimpleNamespace(
        numero_venta="N-0100",
        fecha=date(2026, 12, 19),
        tipo_entrega="ENVIO",
        datos_entrega_json=datos_env,
        sucursal=SimpleNamespace(nombre="ALFA (Local T38)", telefono="0414-0000002"),
        cliente=None,
    )
    pdf_alfa = generar_pdf_etiqueta_envio(v_alfa, bultos=1)
    assert pdf_alfa[:4] == b"%PDF"
    assert pdf_infot != pdf_alfa

    # 3. Pre-Nota INFOT con Envío Nacional -> 1 página válida
    pn_infot = SimpleNamespace(
        codigo="PN-20261219-001",
        created_at=datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc),
        metodo_entrega="ENVIO",
        datos_entrega_json=datos_env,
        cliente_nombre="CARLOS PEREZ",
        cliente_cedula="V-18123456",
        cliente_telefono="0414-5551234",
        sucursal_destino=SimpleNamespace(nombre="INFOT (Local V30-V31)", telefono=""),
    )
    pdf_pn = generar_pdf_etiqueta_envio_prenota(pn_infot, bultos=1)
    assert pdf_pn[:4] == b"%PDF"

    # Verificar texto extraído con pypdf/fitz si está disponible (sin precios y marcas correctas)
    try:
        import fitz  # PyMuPDF

        doc_i = fitz.open(stream=pdf_infot, filetype="pdf")
        assert len(doc_i) == 1
        txt_i = doc_i[0].get_text()
        assert "INFOT ELECTRONICS" in txt_i
        assert "ALFA IMPORTACIONES" not in txt_i
        assert "FRÁGIL" in txt_i
        assert "CARLOS PEREZ" in txt_i
        assert "MRW" in txt_i

        doc_a = fitz.open(stream=pdf_alfa, filetype="pdf")
        assert len(doc_a) == 1
        txt_a = doc_a[0].get_text()
        assert "ALFA IMPORTACIONES" in txt_a
        assert "INFOT ELECTRONICS" not in txt_a

        doc_pn = fitz.open(stream=pdf_pn, filetype="pdf")
        assert len(doc_pn) == 1
        txt_pn = doc_pn[0].get_text()
        assert "INFOT ELECTRONICS" in txt_pn
        assert "PN-20261219-001" in txt_pn
    except ImportError:
        pass
