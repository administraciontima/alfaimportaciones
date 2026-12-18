"""Carga idempotente de los 91 cargadores de apertura como Componentes (1.1.05) en INFOT y ALFA.

Reglas contables (Balance General cuadrado en $0.00, sin tocar 1.1.01 ni las 21 cajas/bancos):
- Carga 91 cargadores a `stock_componentes_ponderado` y `movimientos_inventario` (`1.1.05`):
  * INFOT (Local V30-V31): 40 cargadores ($435.30)
      - 37× CHG-LPC (Lenovo Punta Cuadrada, Ord. 26-15312-13995) @ $10.91 = $403.67
      -  1× CHG-LPC (Lenovo Punta Cuadrada 65W, MP1CYXZ0, Ord. 01-15181-30166) @ $9.19 = $9.19
      -  1× CHG-DTC (Dell Tipo C 65W, ZK68480140, Ord. 24-15143-35950) @ $15.26 = $15.26
      -  1× CHG-HPA (HP Punta Azul 65W, 5CG932631X, Ord. 01-15181-30165) @ $7.18 = $7.18
  * ALFA (Local T38): 51 cargadores ($555.15)
      - 47× CHG-LPC (Lenovo Punta Cuadrada, Ord. 26-15312-13995) @ $10.91 = $512.77
      -  2× CHG-LPC (Lenovo Punta Cuadrada 65W, MP1DK1HJ/MP1CYXZK, Ord. 01-15181-30166) @ $9.19 = $18.38
      -  2× CHG-DTC (Dell Tipo C, Latitude 5310 G0FJ303 + Latitude 5520 8XFZ1B3) @ $12.00 = $24.00
- Reclasifica los 89 cargadores que estaban sumados dentro del costo de las laptops (`1.1.03` -> `1.1.05` = $966.45)
  para evitar doble conteo de inventario, registrando `RECLASIFICACION_CARGADOR_COMPONENTE` en `historial_costos_equipo`.
- Registra los 2 cargadores Dell Tipo C nuevos de ALFA ($24.00) contra `3.1.01` (Capital / Saldo de Apertura).
- Las 23 Dell Precision 3551 quedan sin cargador asignado por ahora.
"""
from __future__ import annotations

import os
import sys
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import func

_RAIZ_BACKEND = Path(__file__).resolve().parent.parent
if str(_RAIZ_BACKEND) not in sys.path:
    sys.path.insert(0, str(_RAIZ_BACKEND))

ORIGEN_TIPO_ASIENTO = "APERTURA_CARGADORES_TIENDAS"
REFERENCIA_ASIENTO = "APERTURA-CARGADORES-TIENDAS-20261217"
FECHA_APERTURA = date(2026, 12, 17)

COSTO_LENOVO_11E = Decimal("10.91")
COSTO_LENOVO_370 = Decimal("9.19")
COSTO_DELL_TC_ZSPACE = Decimal("15.26")
COSTO_HP_PA_X360 = Decimal("7.18")
COSTO_DELL_TC_LATITUDE = Decimal("12.00")


def _q2(val: object) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def main() -> None:
    for candidate in (
        _RAIZ_BACKEND / ".env",
        _RAIZ_BACKEND / ".env.local",
        _RAIZ_BACKEND.parent / ".env.local",
        _RAIZ_BACKEND.parent / ".env",
    ):
        if not os.getenv("DATABASE_URL") and candidate.exists():
            load_dotenv(candidate)

    if not os.getenv("DATABASE_URL"):
        raise SystemExit("ERROR: DATABASE_URL no está definido en el entorno.")

    import app.main  # noqa: F401
    from app.base_datos import SesionLocal
    from app.modelos import RolUsuario, Sucursal, Usuario
    from app.modelos_contabilidad import AsientoContable, AsientoDetalle, PlanCuenta
    from app.modelos_finanzas import InstrumentoFinanciero
    from app.modelos_logistica import Equipo, EstadoEquipo, HistorialCostoEquipo, StockComponentePonderado
    from app.rutas.contabilidad import obtener_balance_general
    from app.servicios.contabilidad import crear_asiento_contable
    from app.servicios.subalmacenes_servicio import ingresar_componente_ponderado

    bd = SesionLocal()
    try:
        ya_existe = (
            bd.query(AsientoContable)
            .filter(
                AsientoContable.origen_tipo == ORIGEN_TIPO_ASIENTO,
                AsientoContable.origen_id == REFERENCIA_ASIENTO,
            )
            .first()
        )
        if ya_existe is not None:
            print(f"IDEMPOTENCIA: El asiento {REFERENCIA_ASIENTO} ya existe (id={ya_existe.id}). No se aplicaron cambios.")
            return

        suc_infot = (
            bd.query(Sucursal)
            .filter(Sucursal.nombre.ilike("%V30%"))
            .order_by(Sucursal.id.asc())
            .first()
        )
        suc_alfa = (
            bd.query(Sucursal)
            .filter(Sucursal.nombre.ilike("%T38%"))
            .order_by(Sucursal.id.asc())
            .first()
        )
        if suc_infot is None or suc_alfa is None:
            raise SystemExit("ERROR: No se encontraron las sucursales INFOT (V30-V31) y/o ALFA (T38).")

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

        # 1. Identificar y reclasificar los 89 equipos cuyo cargador ya estaba sumado en 1.1.03
        eqs_infot = bd.query(Equipo).filter(Equipo.ubicacion_id == suc_infot.id).all()
        eqs_alfa = bd.query(Equipo).filter(Equipo.ubicacion_id == suc_alfa.id).all()

        reclasificar: list[tuple[Equipo, Decimal, str]] = []

        infot_11e = [e for e in eqs_infot if "YOGA 11E" in (e.modelo or "").upper()]
        alfa_11e = [e for e in eqs_alfa if "YOGA 11E" in (e.modelo or "").upper()]
        if len(infot_11e) != 37 or len(alfa_11e) != 47:
            raise SystemExit(
                f"ERROR: Conteo inesperado de Yoga 11E (INFOT={len(infot_11e)}, esperado 37; ALFA={len(alfa_11e)}, esperado 47)."
            )

        for e in infot_11e:
            reclasificar.append((e, COSTO_LENOVO_11E, "CHG-LPC"))
        for e in alfa_11e:
            reclasificar.append((e, COSTO_LENOVO_11E, "CHG-LPC"))

        especiales = [
            ("MP1CYXZ0", suc_infot.id, COSTO_LENOVO_370, "CHG-LPC"),
            ("MP1DK1HJ", suc_alfa.id, COSTO_LENOVO_370, "CHG-LPC"),
            ("MP1CYXZK", suc_alfa.id, COSTO_LENOVO_370, "CHG-LPC"),
            ("ZK68480140", suc_infot.id, COSTO_DELL_TC_ZSPACE, "CHG-DTC"),
            ("5CG932631X", suc_infot.id, COSTO_HP_PA_X360, "CHG-HPA"),
        ]
        for ser, suc_id, monto, sku in especiales:
            eq = bd.query(Equipo).filter(Equipo.serial == ser, Equipo.ubicacion_id == suc_id).first()
            if eq is None:
                raise SystemExit(f"ERROR: No se encontró el equipo {ser} en ubicacion_id={suc_id}.")
            reclasificar.append((eq, monto, sku))

        total_reclasificado = Decimal("0.00")
        for eq, monto, sku in reclasificar:
            nuevo_costo = _q2(_q2(eq.costo_final_usd) - monto)
            if nuevo_costo <= Decimal("0.00"):
                raise SystemExit(f"ERROR: Costo resultante inválido para {eq.serial}: {nuevo_costo}")
            eq.costo_prep_usd = Decimal("0.00")
            eq.costo_componentes_usd = Decimal("0.00")
            eq.primer_costo_usd = nuevo_costo
            eq.costo_final_usd = nuevo_costo
            eq.valor_remanente_usd = nuevo_costo
            eq.incluye_cargador = False
            bd.add(
                HistorialCostoEquipo(
                    equipo_id=eq.id,
                    evento="RECLASIFICACION_CARGADOR_COMPONENTE",
                    descripcion=f"Separación de cargador {sku} (${monto:.2f}) hacia Inventario de Componentes (1.1.05).",
                    sku_componente=sku,
                    cantidad=1,
                    monto_delta_usd=_q2(-monto),
                    costo_resultante_usd=nuevo_costo,
                    sub_almacen_destino=eq.sub_almacen,
                    referencia=REFERENCIA_ASIENTO,
                    usuario_id=admin_id,
                )
            )
            total_reclasificado += monto

        total_reclasificado = _q2(total_reclasificado)
        if total_reclasificado != Decimal("966.45"):
            raise SystemExit(f"ERROR: Total reclasificado esperado $966.45, calculado ${total_reclasificado:.2f}")

        # 2. Ingresar los 91 cargadores como Componentes (StockComponentePonderado + MovimientoInventario)
        # INFOT (40 cargadores = $435.30)
        ingresar_componente_ponderado(
            bd,
            sku="CHG-LPC",
            nombre="Cargador Lenovo Punta Cuadrada",
            categoria="CARGADOR",
            cantidad=37,
            costo_total_entrada_usd=_q2(Decimal("37") * COSTO_LENOVO_11E),
            sucursal_id=suc_infot.id,
            referencia=REFERENCIA_ASIENTO,
            motivo="Apertura INFOT: 37 cargadores Lenovo Punta Cuadrada Yoga 11E (Ord. 26-15312-13995 @ $10.91)",
            usuario_id=admin_id,
        )
        ingresar_componente_ponderado(
            bd,
            sku="CHG-LPC",
            nombre="Cargador Lenovo Punta Cuadrada",
            categoria="CARGADOR",
            cantidad=1,
            costo_total_entrada_usd=COSTO_LENOVO_370,
            sucursal_id=suc_infot.id,
            referencia=REFERENCIA_ASIENTO,
            motivo="Apertura INFOT: 1 cargador Lenovo Punta Cuadrada 65W Yoga 370 MP1CYXZ0 (Ord. 01-15181-30166 @ $9.19)",
            usuario_id=admin_id,
        )
        ingresar_componente_ponderado(
            bd,
            sku="CHG-DTC",
            nombre="Cargador Dell Tipo C (USB-C)",
            categoria="CARGADOR",
            cantidad=1,
            costo_total_entrada_usd=COSTO_DELL_TC_ZSPACE,
            sucursal_id=suc_infot.id,
            referencia=REFERENCIA_ASIENTO,
            motivo="Apertura INFOT: 1 cargador Dell Tipo C 65W Z-Space ZK68480140 (Ord. 24-15143-35950 @ $15.26)",
            usuario_id=admin_id,
        )
        ingresar_componente_ponderado(
            bd,
            sku="CHG-HPA",
            nombre="Cargador HP Punta Azul",
            categoria="CARGADOR",
            cantidad=1,
            costo_total_entrada_usd=COSTO_HP_PA_X360,
            sucursal_id=suc_infot.id,
            referencia=REFERENCIA_ASIENTO,
            motivo="Apertura INFOT: 1 cargador HP Punta Azul 65W HP x360 5CG932631X (Ord. 01-15181-30165 @ $7.18)",
            usuario_id=admin_id,
        )

        # ALFA (51 cargadores = $555.15)
        ingresar_componente_ponderado(
            bd,
            sku="CHG-LPC",
            nombre="Cargador Lenovo Punta Cuadrada",
            categoria="CARGADOR",
            cantidad=47,
            costo_total_entrada_usd=_q2(Decimal("47") * COSTO_LENOVO_11E),
            sucursal_id=suc_alfa.id,
            referencia=REFERENCIA_ASIENTO,
            motivo="Apertura ALFA: 47 cargadores Lenovo Punta Cuadrada Yoga 11E (Ord. 26-15312-13995 @ $10.91)",
            usuario_id=admin_id,
        )
        ingresar_componente_ponderado(
            bd,
            sku="CHG-LPC",
            nombre="Cargador Lenovo Punta Cuadrada",
            categoria="CARGADOR",
            cantidad=2,
            costo_total_entrada_usd=_q2(Decimal("2") * COSTO_LENOVO_370),
            sucursal_id=suc_alfa.id,
            referencia=REFERENCIA_ASIENTO,
            motivo="Apertura ALFA: 2 cargadores Lenovo Punta Cuadrada 65W Yoga 370 MP1DK1HJ/MP1CYXZK (Ord. 01-15181-30166 @ $9.19)",
            usuario_id=admin_id,
        )
        monto_apertura_nueva = _q2(Decimal("2") * COSTO_DELL_TC_LATITUDE)
        ingresar_componente_ponderado(
            bd,
            sku="CHG-DTC",
            nombre="Cargador Dell Tipo C (USB-C)",
            categoria="CARGADOR",
            cantidad=2,
            costo_total_entrada_usd=monto_apertura_nueva,
            sucursal_id=suc_alfa.id,
            referencia=REFERENCIA_ASIENTO,
            motivo="Apertura ALFA: 2 cargadores Dell Tipo C para Latitude 5310 (G0FJ303) y 5520 (8XFZ1B3) @ $12.00",
            usuario_id=admin_id,
        )

        total_componentes = _q2(total_reclasificado + monto_apertura_nueva)
        if total_componentes != Decimal("990.45"):
            raise SystemExit(f"ERROR: Total componentes esperado $990.45, calculado ${total_componentes:.2f}")

        # 3. Asiento contable cuadrado ($0.00):
        #    Débito  1.1.05 $990.45
        #    Crédito 1.1.03 $966.45 (reclasificación desde equipos)
        #    Crédito 3.1.01  $24.00 (apertura 2 Dell Tipo C ALFA)
        asiento = crear_asiento_contable(
            bd=bd,
            usuario=usuario_admin,
            fecha_op=FECHA_APERTURA,
            descripcion="Carga inicial de 91 cargadores como Componentes (INFOT: 40, ALFA: 51) con reclasificación 1.1.03 -> 1.1.05",
            origen_tipo=ORIGEN_TIPO_ASIENTO,
            origen_id=REFERENCIA_ASIENTO,
            lineas=[
                {
                    "cuenta_codigo": "1.1.05",
                    "debe_usd": total_componentes,
                    "haber_usd": Decimal("0.00"),
                    "nota": "Ingreso de 91 cargadores (87 Lenovo, 3 Dell Tipo C, 1 HP Punta Azul) a Inventario de Componentes",
                },
                {
                    "cuenta_codigo": "1.1.03",
                    "debe_usd": Decimal("0.00"),
                    "haber_usd": total_reclasificado,
                    "nota": "Reclasificación de 89 cargadores previamente incluidos en costo de equipos INFOT y ALFA",
                },
                {
                    "cuenta_codigo": "3.1.01",
                    "debe_usd": Decimal("0.00"),
                    "haber_usd": monto_apertura_nueva,
                    "nota": "Saldo de apertura por 2 cargadores Dell Tipo C (ALFA: Latitude 5310 y 5520)",
                },
            ],
        )

        bd.commit()

        # Verificación post-carga
        cajas_despues = {
            inst.id: _q2(inst.saldo_inicial)
            for inst in bd.query(InstrumentoFinanciero).order_by(InstrumentoFinanciero.id.asc()).all()
        }
        movs_caja_despues = (
            bd.query(func.count(AsientoDetalle.id)).filter(AsientoDetalle.cuenta_contable_id == cta_caja.id).scalar()
            if cta_caja
            else 0
        )
        assert cajas_antes == cajas_despues, "ALERTA: Se modificó un saldo en cajas/bancos."
        assert movs_caja_antes == movs_caja_despues, "ALERTA: Se tocó la cuenta 1.1.01."

        sum_infot = _q2(
            bd.query(func.coalesce(func.sum(Equipo.costo_final_usd), 0))
            .filter(Equipo.ubicacion_id == suc_infot.id, Equipo.estado == EstadoEquipo.LISTO.value)
            .scalar()
        )
        sum_alfa = _q2(
            bd.query(func.coalesce(func.sum(Equipo.costo_final_usd), 0))
            .filter(Equipo.ubicacion_id == suc_alfa.id, Equipo.estado == EstadoEquipo.LISTO.value)
            .scalar()
        )

        stocks = bd.query(StockComponentePonderado).order_by(StockComponentePonderado.sucursal_id, StockComponentePonderado.sku).all()
        balance = obtener_balance_general(_usuario=usuario_admin, bd=bd)
        act_t = float((balance.get("activos") or {}).get("total_usd", 0) or 0)
        pas_t = float((balance.get("pasivos") or {}).get("total_usd", 0) or 0)
        pat_t = float((balance.get("patrimonio") or {}).get("total_usd", 0) or 0)
        varianza = round(abs(act_t - (pas_t + pat_t)), 2)

        print("\n=== CARGA DE 91 CARGADORES COMPLETADA ===")
        print(f"Asiento contable: id={asiento.id} ref={REFERENCIA_ASIENTO} | 1.1.05=${total_componentes:.2f} | 1.1.03=-${total_reclasificado:.2f} | 3.1.01=${monto_apertura_nueva:.2f}")
        print(f"Costo equipos 1.1.03 -> INFOT: ${sum_infot:,.2f} | ALFA: ${sum_alfa:,.2f} | Total: ${sum_infot + sum_alfa:,.2f}")
        print("Stock Componentes (1.1.05):")
        for st in stocks:
            suc_nom = suc_infot.nombre if st.sucursal_id == suc_infot.id else (suc_alfa.nombre if st.sucursal_id == suc_alfa.id else str(st.sucursal_id))
            print(f"  - [{suc_nom}] {st.sku}: {st.cantidad} uds | Prom: ${Decimal(str(st.costo_promedio_usd)):.4f} | Total: ${Decimal(str(st.valor_total_usd)):.2f}")
        print(f"Movimientos en 1.1.01 (Cajas/Bancos): {movs_caja_antes} -> {movs_caja_despues} (INTACTAS)")
        print(f"Balance General: Activos=${act_t:,.2f} | Pasivos=${pas_t:,.2f} | Patrimonio=${pat_t:,.2f} | Diferencia=${varianza:.2f}")
    except Exception:
        bd.rollback()
        raise
    finally:
        bd.close()


if __name__ == "__main__":
    main()
