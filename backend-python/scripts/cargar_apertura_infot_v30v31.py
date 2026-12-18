"""Carga inicial idempotente de apertura para los 52 equipos de Local V30-V31 (Tienda Infot).

Lee únicamente la hoja `Local_V30V31_Tienda_Infot` de `Inventario_Limpio_Apertura_Alfa_17_12-v4.xlsx`,
inserta los equipos en estado LISTO (sub_almacen=PRODUCTO_TERMINADO), registra su Hoja de Vida
Financiera (`APERTURA_INVENTARIO_INFOT`) y genera un único asiento contable cuadrado ($0.00):
  - Débito  1.1.03 (Inventario Producto Terminado)
  - Crédito 3.1.01 (Capital / Saldo de Apertura)

NUNCA toca la cuenta 1.1.01 ni las 21 cajas/bancos.

Uso:
  python scripts/cargar_apertura_infot_v30v31.py --excel "ruta/al/archivo-v4.xlsx"
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import openpyxl
from dotenv import load_dotenv
from sqlalchemy import func

_RAIZ_BACKEND = Path(__file__).resolve().parent.parent
if str(_RAIZ_BACKEND) not in sys.path:
    sys.path.insert(0, str(_RAIZ_BACKEND))

HOJA_OBJETIVO = "Local_V30V31_Tienda_Infot"
REFERENCIA_APERTURA = "APERTURA-INFOT-20261217"
ORIGEN_TIPO_APERTURA = "APERTURA_INVENTARIO_INFOT"
FECHA_APERTURA = date(2026, 12, 17)
DEFAULT_EXCEL = Path.home() / "Downloads" / "Inventario_Limpio_Apertura_Alfa_17_12-v4.xlsx"


def _q2(val: object) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _parse_gb(texto: str) -> int | None:
    t = (texto or "").strip().upper()
    if not t:
        return None
    m_tb = re.search(r"(\d+(?:\.\d+)?)\s*TB", t)
    if m_tb:
        return int(round(float(m_tb.group(1)) * 1000))
    m_gb = re.search(r"(\d+)\s*GB", t)
    if m_gb:
        return int(m_gb.group(1))
    return None


def _leer_filas_excel(ruta_excel: Path) -> list[dict]:
    if not ruta_excel.exists():
        raise SystemExit(f"ERROR: No se encontró el archivo Excel en {ruta_excel}")

    wb = openpyxl.load_workbook(ruta_excel, data_only=True)
    if HOJA_OBJETIVO not in wb.sheetnames:
        raise SystemExit(
            f"ERROR: La hoja '{HOJA_OBJETIVO}' no existe en {ruta_excel.name}. Hojas disponibles: {wb.sheetnames}"
        )

    ws = wb[HOJA_OBJETIVO]
    raw_rows = list(ws.iter_rows(values_only=True))
    if not raw_rows:
        raise SystemExit("ERROR: La hoja está vacía.")

    headers = [str(h or "").strip() for h in raw_rows[0]]
    requeridas = [
        "serial",
        "marca",
        "modelo",
        "cpu",
        "ram",
        "disco",
        "cargador_tipo",
        "costo_laptop_usd",
        "costo_cargador_usd",
        "costo_total_usd",
        "precio_venta_sugerido",
        "notas",
    ]
    faltantes = [c for c in requeridas if c not in headers]
    if faltantes:
        raise SystemExit(f"ERROR: Faltan columnas requeridas en '{HOJA_OBJETIVO}': {faltantes}")

    idx = {col: headers.index(col) for col in requeridas}
    filas: list[dict] = []
    vistos: set[str] = set()

    for nro_fila, row in enumerate(raw_rows[1:], start=2):
        if not any(row):
            continue
        serial = str(row[idx["serial"]] or "").strip().upper()
        if not serial:
            raise SystemExit(f"ERROR: Fila {nro_fila} sin serial.")
        if serial in vistos:
            raise SystemExit(f"ERROR: Serial duplicado en Excel (fila {nro_fila}): {serial}")
        vistos.add(serial)

        costo_laptop = _q2(row[idx["costo_laptop_usd"]])
        costo_cargador = _q2(row[idx["costo_cargador_usd"]])
        costo_total = _q2(row[idx["costo_total_usd"]])
        precio_venta = _q2(row[idx["precio_venta_sugerido"]])

        if abs((costo_laptop + costo_cargador) - costo_total) > Decimal("0.01"):
            raise SystemExit(
                f"ERROR: Fila {nro_fila} ({serial}) costo_laptop ({costo_laptop}) + costo_cargador ({costo_cargador}) != costo_total ({costo_total})"
            )

        filas.append(
            {
                "serial": serial,
                "marca": str(row[idx["marca"]] or "").strip(),
                "modelo": str(row[idx["modelo"]] or "").strip(),
                "cpu": str(row[idx["cpu"]] or "").strip(),
                "ram": str(row[idx["ram"]] or "").strip(),
                "disco": str(row[idx["disco"]] or "").strip(),
                "cargador_tipo": str(row[idx["cargador_tipo"]] or "").strip(),
                "costo_laptop_usd": costo_laptop,
                "costo_cargador_usd": costo_cargador,
                "costo_total_usd": costo_total,
                "precio_venta_sugerido": precio_venta,
                "notas": str(row[idx["notas"]] or "").strip(),
            }
        )

    return filas


def main() -> None:
    parser = argparse.ArgumentParser(description="Carga inicial idempotente de 52 equipos Local V30-V31 (Tienda Infot)")
    parser.add_argument("--excel", type=str, default=str(DEFAULT_EXCEL), help="Ruta al archivo Excel v4")
    args = parser.parse_args()

    # Cargar .env / .env.local si DATABASE_URL no viene en el entorno
    for candidate in (_RAIZ_BACKEND / ".env", _RAIZ_BACKEND / ".env.local", _RAIZ_BACKEND.parent / ".env.local", _RAIZ_BACKEND.parent / ".env"):
        if not os.getenv("DATABASE_URL") and candidate.exists():
            load_dotenv(candidate)

    if not os.getenv("DATABASE_URL"):
        raise SystemExit("ERROR: DATABASE_URL no está definido en el entorno ni en backend-python/.env")

    filas = _leer_filas_excel(Path(args.excel))
    suma_costo_excel = sum((f["costo_total_usd"] for f in filas), Decimal("0.00"))
    suma_venta_excel = sum((f["precio_venta_sugerido"] for f in filas), Decimal("0.00"))
    print(
        f"Excel validado: {len(filas)} equipos | Costo total: ${suma_costo_excel:,.2f} | Venta contado: ${suma_venta_excel:,.2f}"
    )

    # Importar app.main para registrar todos los modelos ORM
    import app.main  # noqa: F401
    from app.base_datos import SesionLocal
    from app.modelos import RolUsuario, Sucursal, Usuario
    from app.modelos_contabilidad import AsientoContable, AsientoDetalle, PlanCuenta
    from app.modelos_finanzas import InstrumentoFinanciero
    from app.modelos_logistica import Equipo, EstadoEquipo, HistorialCostoEquipo, SubAlmacenGuaparo
    from app.rutas.contabilidad import obtener_balance_general
    from app.servicios.contabilidad import crear_asiento_contable

    bd = SesionLocal()
    try:
        sucursal = (
            bd.query(Sucursal)
            .filter((Sucursal.nombre.ilike("%V30%")) | (Sucursal.nombre.ilike("%INFOT%")))
            .order_by(Sucursal.id.asc())
            .first()
        )
        if sucursal is None:
            raise SystemExit("ERROR: No se encontró la sucursal Local V30-V31 / INFOT en BD.")

        usuario_admin = (
            bd.query(Usuario)
            .filter(Usuario.correo == "direccion@alfaimportaciones.com")
            .first()
            or bd.query(Usuario)
            .filter(Usuario.rol == RolUsuario.DIRECCION.value)
            .order_by(Usuario.id.asc())
            .first()
        )
        admin_id = usuario_admin.id if usuario_admin else None

        # Snapshot previo de las 21 cajas/bancos (garantía de cero alteración)
        cajas_antes = {
            inst.id: _q2(inst.saldo_inicial)
            for inst in bd.query(InstrumentoFinanciero).order_by(InstrumentoFinanciero.id.asc()).all()
        }
        cta_caja = bd.query(PlanCuenta).filter(PlanCuenta.codigo == "1.1.01").first()
        movs_caja_antes = (
            bd.query(func.count(AsientoDetalle.id)).filter(AsientoDetalle.cuenta_contable_id == cta_caja.id).scalar()
            if cta_caja
            else 0
        )

        creados = 0
        omitidos = 0
        costo_creados = Decimal("0.00")

        for f in filas:
            existente = bd.query(Equipo).filter(Equipo.serial == f["serial"]).first()
            if existente is not None:
                omitidos += 1
                continue

            ram_txt = f["ram"]
            disco_txt = f["disco"]
            config_txt = f"{ram_txt} RAM / {disco_txt} SSD".strip(" /")
            nota_partes = []
            if f["cargador_tipo"]:
                nota_partes.append(f"Cargador: {f['cargador_tipo']}")
            if f["notas"]:
                nota_partes.append(f["notas"])
            nota_final = " | ".join(nota_partes)

            eq = Equipo(
                serial=f["serial"],
                marca=f["marca"],
                modelo=f["modelo"],
                procesador=f["cpu"],
                configuracion=config_txt,
                categoria="Laptop",
                ubicacion_id=sucursal.id,
                sub_almacen=SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
                estado=EstadoEquipo.LISTO.value,
                costo_compra_usd=f["costo_laptop_usd"],
                costo_flete_usd=Decimal("0.00"),
                costo_taller_usd=Decimal("0.00"),
                primer_costo_usd=f["costo_total_usd"],
                costo_base_usd=f["costo_laptop_usd"],
                costo_prep_usd=f["costo_cargador_usd"],
                costo_componentes_usd=f["costo_cargador_usd"],
                comision_preparacion_usd=Decimal("0.00"),
                costo_final_usd=f["costo_total_usd"],
                valor_remanente_usd=f["costo_total_usd"],
                precio_promo_usd=f["precio_venta_sugerido"],
                ram_gb=_parse_gb(ram_txt),
                ssd_gb=_parse_gb(disco_txt),
                ram_detectada=ram_txt,
                disco_detectado=disco_txt,
                incluye_cargador=bool(f["cargador_tipo"]),
                serial_provisional=False,
                enciende_recepcion=True,
                especificaciones_verificadas=True,
                fecha_recepcion=FECHA_APERTURA,
                recibido_por_id=admin_id,
                verificado_por_id=admin_id,
                lote_recepcion_codigo=REFERENCIA_APERTURA,
                nota=nota_final,
            )
            bd.add(eq)
            bd.flush()

            bd.add(
                HistorialCostoEquipo(
                    equipo_id=eq.id,
                    evento=ORIGEN_TIPO_APERTURA,
                    descripcion=(
                        f"Apertura inventario {sucursal.nombre} "
                        f"(laptop ${f['costo_laptop_usd']:.2f} + cargador ${f['costo_cargador_usd']:.2f})"
                    ),
                    cantidad=1,
                    monto_delta_usd=f["costo_total_usd"],
                    costo_resultante_usd=f["costo_total_usd"],
                    sub_almacen_destino=SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
                    referencia=REFERENCIA_APERTURA,
                    usuario_id=admin_id,
                )
            )
            creados += 1
            costo_creados += f["costo_total_usd"]

        asiento_existente = (
            bd.query(AsientoContable)
            .filter(
                AsientoContable.origen_tipo == ORIGEN_TIPO_APERTURA,
                AsientoContable.origen_id == REFERENCIA_APERTURA,
            )
            .first()
        )
        asiento_creado = False
        if asiento_existente is None and creados > 0:
            asiento_existente = crear_asiento_contable(
                bd=bd,
                usuario=usuario_admin,
                fecha_op=FECHA_APERTURA,
                descripcion=f"Apertura Inventario Producto Terminado {sucursal.nombre} ({creados} equipos)",
                origen_tipo=ORIGEN_TIPO_APERTURA,
                origen_id=REFERENCIA_APERTURA,
                lineas=[
                    {
                        "cuenta_codigo": "1.1.03",
                        "debe_usd": costo_creados,
                        "haber_usd": Decimal("0.00"),
                        "nota": f"Apertura Inventario Producto Terminado {sucursal.nombre} ({creados} uds)",
                    },
                    {
                        "cuenta_codigo": "3.1.01",
                        "debe_usd": Decimal("0.00"),
                        "haber_usd": costo_creados,
                        "nota": f"Capital / Saldo de Apertura Inventario {sucursal.nombre}",
                    },
                ],
            )
            asiento_creado = True

        bd.commit()

        # Verificación post-carga
        total_bd, sum_costo_bd, sum_venta_bd = (
            bd.query(
                func.count(Equipo.id),
                func.coalesce(func.sum(Equipo.costo_final_usd), 0),
                func.coalesce(func.sum(Equipo.precio_promo_usd), 0),
            )
            .filter(Equipo.ubicacion_id == sucursal.id, Equipo.estado == EstadoEquipo.LISTO.value)
            .one()
        )

        cajas_despues = {
            inst.id: _q2(inst.saldo_inicial)
            for inst in bd.query(InstrumentoFinanciero).order_by(InstrumentoFinanciero.id.asc()).all()
        }
        movs_caja_despues = (
            bd.query(func.count(AsientoDetalle.id)).filter(AsientoDetalle.cuenta_contable_id == cta_caja.id).scalar()
            if cta_caja
            else 0
        )
        cajas_modificadas = [cid for cid, val in cajas_antes.items() if cajas_despues.get(cid) != val]

        balance = obtener_balance_general(_usuario=usuario_admin, bd=bd)
        act_t = float((balance.get("activos") or {}).get("total_usd", 0) or 0)
        pas_t = float((balance.get("pasivos") or {}).get("total_usd", 0) or 0)
        pat_t = float((balance.get("patrimonio") or {}).get("total_usd", 0) or 0)
        varianza = round(abs(act_t - (pas_t + pat_t)), 2)

        print("\n=== RESUMEN CARGA APERTURA INFOT (Local V30-V31) ===")
        print(f"Sucursal destino        : {sucursal.nombre} (id={sucursal.id})")
        print(f"Equipos creados         : {creados}")
        print(f"Equipos omitidos (dup.) : {omitidos}")
        print(f"Asiento contable        : {'CREADO' if asiento_creado else 'YA EXISTÍA'} (id={asiento_existente.id if asiento_existente else None}, ref={REFERENCIA_APERTURA})")
        print(f"Total LISTO en sucursal : {total_bd}")
        print(f"Suma costo_final_usd    : ${_q2(sum_costo_bd):,.2f}")
        print(f"Suma precio_promo_usd   : ${_q2(sum_venta_bd):,.2f}")
        print(f"Cajas/Bancos alterados  : {len(cajas_modificadas)} (de {len(cajas_antes)} instrumentos; movs 1.1.01 {movs_caja_antes}->{movs_caja_despues})")
        print(f"Balance General         : Activos=${act_t:,.2f} | Pasivos=${pas_t:,.2f} | Patrimonio=${pat_t:,.2f} | Diferencia=${varianza:.2f}")
    except Exception:
        bd.rollback()
        raise
    finally:
        bd.close()


if __name__ == "__main__":
    main()
