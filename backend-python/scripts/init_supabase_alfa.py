"""Inicialización limpia de Alfa Importaciones en Supabase PostgreSQL (Transaction Pooler 6543).

Uso:
  set DATABASE_URL=postgresql://postgres.<ref>:<pass>@aws-0-....pooler.supabase.com:6543/postgres
  python scripts/init_supabase_alfa.py
"""
from __future__ import annotations

from decimal import Decimal
import os
import sys
from pathlib import Path

_RAIZ_BACKEND = Path(__file__).resolve().parent.parent
if str(_RAIZ_BACKEND) not in sys.path:
    sys.path.insert(0, str(_RAIZ_BACKEND))


def main() -> None:
    db_url = os.getenv("DATABASE_URL", "").strip()
    if not db_url:
        raise SystemExit("ERROR: Debes definir la variable de entorno DATABASE_URL apuntando al nuevo Supabase.")

    # Importar app.main registra todos los modelos ORM y trae asegurar_columnas_compatibles
    from app.base_datos import Base, SesionLocal, motor
    from app.main import asegurar_columnas_compatibles
    from app.modelos import EquipoVenta, RolUsuario, Sucursal, Usuario
    from app.modelos_contabilidad import PlanCuenta
    from app.modelos_finanzas import InstrumentoFinanciero
    from app.rutas.contabilidad import obtener_balance_general
    from app.seguridad import generar_hash_clave
    from app.semilla import ejecutar_semilla
    from app.semilla_contabilidad import ejecutar_semilla_contabilidad
    from app.semilla_finanzas import ejecutar_semilla_finanzas
    from app.servicios.instrumentos import es_instrumento_liquido

    print("1. Creando tablas y ejecutando migraciones seguras en Supabase...")
    Base.metadata.create_all(bind=motor)
    asegurar_columnas_compatibles()

    bd = SesionLocal()
    try:
        print("2. Cargando estructura base limpia ($0.00): Sedes, Plan de Cuentas, Equipos de Venta y 21 Cajas/Bancos...")
        ejecutar_semilla(bd)
        ejecutar_semilla_contabilidad(bd)
        ejecutar_semilla_finanzas(bd)

        # Asegurar Equipos de Venta (Equipo 1 y Equipo 2)
        for nom_eq in ("Equipo 1", "Equipo 2"):
            if bd.query(EquipoVenta).filter(EquipoVenta.nombre == nom_eq).first() is None:
                bd.add(
                    EquipoVenta(
                        nombre=nom_eq,
                        meta_mensual_usd=Decimal("10000.00"),
                        meta_diaria_usd=Decimal("400.00"),
                        activo=True,
                    )
                )
        bd.commit()

        # Asegurar personal clave con reglas oficiales vigentes de Alfa (sin Manuel Gonzalez)
        sede_t38 = bd.query(Sucursal).filter(Sucursal.nombre.ilike("%T38%")).first() or bd.query(Sucursal).first()
        sede_id = sede_t38.id if sede_t38 else None

        personal_base = [
            {
                "nombre": "Jonas Hurtado",
                "usuario": "Jonas Hurtado",
                "correo": "yonashurtado@gmail.com",
                "rol": RolUsuario.LIDER_VENTAS.value,
                "tiene_acceso": True,
                "comision_pasillo_pct": Decimal("5.00"),
                "comision_leads_pct": Decimal("8.00"),
                "comision_liderazgo_pct": Decimal("0.0200"),
            },
            {
                "nombre": "Michelle Bizamon",
                "usuario": "Michelle Bizamon",
                "correo": None,
                "rol": RolUsuario.ENCARGADO_TIENDA.value,
                "tiene_acceso": True,
                "comision_pasillo_pct": Decimal("5.00"),
                "comision_leads_pct": Decimal("8.00"),
                "comision_liderazgo_pct": Decimal("0.0000"),
            },
            {
                "nombre": "Miguel Arévalo",
                "usuario": None,
                "correo": None,
                "rol": RolUsuario.ENCARGADO_TIENDA.value,
                "tiene_acceso": False,
                "comision_pasillo_pct": Decimal("5.00"),
                "comision_leads_pct": Decimal("8.00"),
                "comision_liderazgo_pct": Decimal("0.0000"),
            },
        ]
        for p in personal_base:
            u = bd.query(Usuario).filter(Usuario.nombre.ilike(p["nombre"])).first()
            if u is None:
                u = Usuario(
                    nombre=p["nombre"],
                    usuario=p["usuario"],
                    correo=p["correo"],
                    clave_hash=generar_hash_clave("Alfa2026*") if p["tiene_acceso"] else None,
                    rol=p["rol"],
                    tiene_acceso=p["tiene_acceso"],
                    debe_cambiar_clave=bool(p["tiene_acceso"]),
                    sucursal_id=sede_id,
                    comision_pasillo_pct=p["comision_pasillo_pct"],
                    comision_leads_pct=p["comision_leads_pct"],
                    comision_liderazgo_pct=p["comision_liderazgo_pct"],
                    activo=True,
                )
                bd.add(u)
            else:
                u.rol = p["rol"]
                u.comision_pasillo_pct = p["comision_pasillo_pct"]
                u.comision_leads_pct = p["comision_leads_pct"]
                u.comision_liderazgo_pct = p["comision_liderazgo_pct"]
                u.activo = True
        bd.commit()

        # Verificación final
        sedes = bd.query(Sucursal).all()
        cuentas = bd.query(PlanCuenta).count()
        equipos_v = bd.query(EquipoVenta).count()
        insts = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.activo.is_(True)).all()
        liquidos = [i for i in insts if es_instrumento_liquido(i)]
        bal = obtener_balance_general(_usuario=None, bd=bd)
        act_t = float((bal.get("activos") or {}).get("total_usd", 0) or 0)
        pas_t = float((bal.get("pasivos") or {}).get("total_usd", 0) or 0)
        pat_t = float((bal.get("patrimonio") or {}).get("total_usd", 0) or 0)
        varianza = abs(act_t - (pas_t + pat_t))

        print("=== INICIALIZACIÓN SUPABASE ALFA COMPLETADA ===")
        print(f"  Sedes creadas: {len(sedes)} ({', '.join(s.nombre for s in sedes)})")
        print(f"  Plan de cuentas: {cuentas} cuentas")
        print(f"  Equipos de venta: {equipos_v}")
        print(f"  Cajas y bancos activos líquidos: {len(liquidos)} (USD={sum(1 for i in liquidos if i.moneda=='USD')}, BS={sum(1 for i in liquidos if i.moneda=='BS')})")
        print(f"  Balance General varianza: ${varianza:.2f}")
        assert len(liquidos) == 21, f"Se esperaban 21 cajas/bancos líquidos, hay {len(liquidos)}"
        assert varianza <= 0.01, f"Balance General descuadrado: {bal}"
        print("SUPABASE_ALFA_READY_OK")
    finally:
        bd.close()


if __name__ == "__main__":
    main()
