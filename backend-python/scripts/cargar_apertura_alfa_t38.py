"""Carga inicial idempotente de apertura para los 62 equipos confirmados de Local T38 (Tienda Alfa).

Toma los 43 equipos vigentes de `Local_T38_Tienda_Alfa` (`Inventario_Limpio_Apertura_Alfa_17_12-v4.xlsx`)
más las 19 Lenovo ThinkPad Yoga 11E confirmadas en físico desde la pestaña `LAPTOPS` de
`Inventario_Laptops_ALFA_AL_17_12.xlsx` (incluyendo su cargador Punta Cuadrada de $10.91 igual que Infot
y corrigiendo `R9026Y1M` -> `R90Z6Y1M` y `PRESISSION 3551` -> `PRECISION 3551`).

Inserta los equipos en estado LISTO (`sub_almacen=PRODUCTO_TERMINADO`), registra su Hoja de Vida
Financiera (`APERTURA_INVENTARIO_ALFA`) y genera un único asiento contable cuadrado ($0.00):
  - Débito  1.1.03 (Inventario Producto Terminado)
  - Crédito 3.1.01 (Capital / Saldo de Apertura)

NUNCA toca la cuenta 1.1.01 ni las 21 cajas/bancos.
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

REFERENCIA_APERTURA = "APERTURA-ALFA-20261217"
ORIGEN_TIPO_APERTURA = "APERTURA_INVENTARIO_ALFA"
FECHA_APERTURA = date(2026, 12, 17)
COSTO_CARGADOR_11E = Decimal("10.91")

# 62 seriales confirmados en físico para Tienda Alfa (Local T38)
SERIALES_62_CONFIRMADOS = [
    # 43 de Local_T38_Tienda_Alfa (v4) excluyendo ventas anteriores en rojo y los 2 duplicados
    "MP1DK1HJ", "MP1CYXZK", "LR06G06S", "LR06RL5B", "LR09FMH5", "LR09Q3MW",
    "LR06E0E6", "LR09XW0A", "LR06E0E8", "LR06E0DZ", "LR063PJL", "LR087R23",
    "LR06E0DW", "R90SV35N", "R90SV2PR", "LR06FNXW", "LR09XWX3", "LR09XW6A",
    "R90S8YML", "R90Z87ML", "R90SV2NJ", "R90W3RV3", "R90SV348", "R90SV38T",
    "R910Z67H", "R90W3SG2", "R90W2D26", "R90Z5ESX", "R910Z549", "R90ZY25Q",
    "7DXW8D3", "HPBSM53", "DGJF7D3", "GT9Q8D3", "B0N24D3", "8JMWM53",
    "7SWT8D3", "CK3B6D3", "460LM53", "1MTTZ33", "1B696D3", "G0FJ303",
    "8XFZ1B3",
    # 19 Lenovo ThinkPad Yoga 11E confirmadas en físico (rescatadas de pestaña LAPTOPS)
    "LR0A6DD8", "LR0A4SPW", "LR06E0E1", "LR063NAW", "R90ZD8FQ", "R90Z6Y1M",
    "R90RJ11S", "LR05RUMY", "R9112ELF", "LR06E0EG", "R90ZD4WA", "LR09FP9W",
    "R90TDG14", "R90W45SE", "LR09XW6X", "LR06RT04", "LR063FR3", "LR0A4SRN",
    "LR05RUJ2",
]


def _q2(val: object) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _norm(val: object) -> str:
    return "" if val is None else str(val).strip().upper()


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


def _precio_confirmado(modelo: str, ram: str) -> Decimal:
    m = modelo.upper()
    r = ram.upper()
    if "YOGA 11E" in m:
        return Decimal("120.00") if "4GB" in r else Decimal("140.00")
    if "YOGA 370" in m:
        return Decimal("220.00")
    if "PRECISION 3551" in m:
        return Decimal("350.00")
    if "5310" in m:
        return Decimal("370.00")
    if "5520" in m:
        return Decimal("425.00")
    raise SystemExit(f"ERROR: Modelo sin precio confirmado: {modelo} ({ram})")


def _cargar_filas(ruta_v4: Path, ruta_maestro: Path) -> list[dict]:
    if not ruta_v4.exists():
        raise SystemExit(f"ERROR: No se encontró Excel v4 en {ruta_v4}")
    if not ruta_maestro.exists():
        raise SystemExit(f"ERROR: No se encontró Excel maestro en {ruta_maestro}")

    wb_v4 = openpyxl.load_workbook(ruta_v4, data_only=True)
    ws_v4 = wb_v4["Local_T38_Tienda_Alfa"]
    hdrs_v4 = [str(ws_v4.cell(1, c).value or "").strip() for c in range(1, ws_v4.max_column + 1)]
    map_v4: dict[str, dict] = {}
    for r in range(2, ws_v4.max_row + 1):
        row = {hdrs_v4[c - 1]: ws_v4.cell(r, c).value for c in range(1, ws_v4.max_column + 1)}
        s = _norm(row.get("serial"))
        if s:
            map_v4[s] = row

    wb_m = openpyxl.load_workbook(ruta_maestro, data_only=True)
    ws_lap = wb_m["LAPTOPS"]
    hdrs_lap = [str(ws_lap.cell(2, c).value or "").strip() for c in range(1, ws_lap.max_column + 1)]
    map_lap: dict[str, dict] = {}
    for r in range(3, ws_lap.max_row + 1):
        row = {hdrs_lap[c - 1]: ws_lap.cell(r, c).value for c in range(1, ws_lap.max_column + 1) if hdrs_lap[c - 1]}
        s = _norm(row.get("SERIAL"))
        if s:
            map_lap[s] = row

    filas: list[dict] = []
    vistos: set[str] = set()

    for serial in SERIALES_62_CONFIRMADOS:
        if serial in vistos:
            raise SystemExit(f"ERROR: Serial duplicado en lista confirmada: {serial}")
        vistos.add(serial)

        if serial in map_v4:
            ra = map_v4[serial]
            marca = _norm(ra.get("marca"))
            modelo = _norm(ra.get("modelo")).replace("PRESISSION", "PRECISION")
            cpu = _norm(ra.get("cpu"))
            ram = _norm(ra.get("ram"))
            disco = _norm(ra.get("disco"))
            cargador_tipo = _norm(ra.get("cargador_tipo"))
            costo_laptop = _q2(ra.get("costo_laptop_usd"))
            costo_cargador = _q2(ra.get("costo_cargador_usd"))
            costo_total = _q2(ra.get("costo_total_usd"))
            notas = str(ra.get("notas") or "").strip()
        elif serial in map_lap:
            rl = map_lap[serial]
            marca = _norm(rl.get("MARCA"))
            modelo = _norm(rl.get("MODELO")).replace("PRESISSION", "PRECISION")
            cpu = _norm(rl.get("CPU"))
            ram = _norm(rl.get("RAM"))
            disco = _norm(rl.get("DISCO"))
            costo_laptop = _q2(rl.get("COSTO TOTAL") or rl.get("COSTO LAPTOP"))
            # Cargador Punta Cuadrada de $10.91 para todas las Yoga 11E (igual que Infot)
            if "YOGA 11E" in modelo:
                cargador_tipo = "PUNTA CUADRADA"
                costo_cargador = COSTO_CARGADOR_11E
            else:
                cargador_tipo = ""
                costo_cargador = Decimal("0.00")
            costo_total = _q2(costo_laptop + costo_cargador)
            notas = "Apertura Tienda Alfa (verificado en físico)"
        else:
            raise SystemExit(f"ERROR: Serial confirmado no encontrado en ninguno de los Excels: {serial}")

        precio_venta = _precio_confirmado(modelo, ram)
        filas.append(
            {
                "serial": serial,
                "marca": marca,
                "modelo": modelo,
                "cpu": cpu,
                "ram": ram,
                "disco": disco,
                "cargador_tipo": cargador_tipo,
                "costo_laptop_usd": costo_laptop,
                "costo_cargador_usd": costo_cargador,
                "costo_total_usd": costo_total,
                "precio_venta_sugerido": precio_venta,
                "notas": notas,
            }
        )

    return filas


def main() -> None:
    parser = argparse.ArgumentParser(description="Carga inicial idempotente de 62 equipos Local T38 (Tienda Alfa)")
    parser.add_argument("--excel-v4", type=str, required=True, help="Ruta al archivo Excel v4")
    parser.add_argument("--excel-maestro", type=str, required=True, help="Ruta al archivo Excel maestro AL_17_12")
    args = parser.parse_args()

    for candidate in (_RAIZ_BACKEND / ".env", _RAIZ_BACKEND / ".env.local", _RAIZ_BACKEND.parent / ".env.local", _RAIZ_BACKEND.parent / ".env"):
        if not os.getenv("DATABASE_URL") and candidate.exists():
            load_dotenv(candidate)

    if not os.getenv("DATABASE_URL"):
        raise SystemExit("ERROR: DATABASE_URL no está definido en el entorno ni en backend-python/.env")

    filas = _cargar_filas(Path(args.excel_v4), Path(args.excel_maestro))
    suma_costo = sum((f["costo_total_usd"] for f in filas), Decimal("0.00"))
    suma_venta = sum((f["precio_venta_sugerido"] for f in filas), Decimal("0.00"))
    print(
        f"Datos validados: {len(filas)} equipos | Costo total: ${suma_costo:,.2f} | Venta contado: ${suma_venta:,.2f}"
    )

    if len(filas) != 62:
        raise SystemExit(f"ERROR: Se esperaban 62 equipos, se encontraron {len(filas)}")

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
            .filter(Sucursal.nombre.ilike("%T38%"))
            .order_by(Sucursal.id.asc())
            .first()
        )
        if sucursal is None:
            raise SystemExit("ERROR: No se encontró la sucursal Local T38 (Tienda Alfa) en BD.")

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

        # Snapshot previo de las 21 cajas/bancos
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

        print("\n=== RESUMEN CARGA APERTURA ALFA (Local T38) ===")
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
