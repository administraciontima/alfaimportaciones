from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.base_datos import obtener_bd
from app.modelos import RolUsuario, Usuario
from app.modelos_admin import AuditLog
from app.modelos_logistica import (
    Equipo,
    TabuladorPrecioAdicional,
    TabuladorPrecioCPU,
)
from app.seguridad import obtener_usuario_actual, requerir_roles
from app.servicios.tabulador_precios import (
    ESTADOS_DISPONIBLES_RECALCULO,
    calcular_precio_tabulador,
    ejecutar_semilla_tabulador,
    evaluar_alerta_costo_equipo,
    recalcular_precio_equipo_desde_tabulador,
)

enrutador = APIRouter(prefix="/api", tags=["Tabulador de Precios 2026"])


def _r2(val: Decimal | float | int | None) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _buscar_equipo(bd: Session, id_o_serial: str) -> Equipo:
    val = (id_o_serial or "").strip()
    eq = None
    if val.isdigit():
        eq = bd.query(Equipo).filter(Equipo.id == int(val)).first()
    if eq is None:
        eq = bd.query(Equipo).filter(Equipo.serial == val.upper()).first()
    if eq is None:
        raise HTTPException(status_code=404, detail="Equipo no encontrado.")
    return eq


def _recalcular_equipos_disponibles(bd: Session) -> dict[str, int]:
    equipos = (
        bd.query(Equipo)
        .filter(
            Equipo.estado.in_(list(ESTADOS_DISPONIBLES_RECALCULO)),
            Equipo.marca_cpu.isnot(None),
            Equipo.familia_cpu.isnot(None),
        )
        .all()
    )
    actualizados = 0
    preservados_manual = 0
    for eq in equipos:
        if bool(eq.precio_personalizado):
            # Actualiza solo la referencia precio_tabulador_usd y alerta, sin tocar precio_promo_usd manual
            recalcular_precio_equipo_desde_tabulador(bd, eq)
            preservados_manual += 1
        else:
            recalcular_precio_equipo_desde_tabulador(bd, eq)
            actualizados += 1
    return {"actualizados": actualizados, "preservados_manual": preservados_manual}


class ActualizarCpuEntrada(BaseModel):
    precio_base_usd: Decimal = Field(ge=Decimal("0"))
    ejemplos: str | None = Field(default=None, max_length=255)
    equivalente_intel: str | None = Field(default=None, max_length=80)
    activo: bool | None = None
    recalcular_inventario: bool = True


class ActualizarAdicionalesEntrada(BaseModel):
    valores: dict[str, Decimal]
    recalcular_inventario: bool = True


class AjusteMasivoEntrada(BaseModel):
    tipo_ajuste: Literal["PORCENTAJE", "MONTO_USD"] = "PORCENTAJE"
    valor: Decimal
    marca_cpu: Literal["TODAS", "INTEL", "AMD"] = "TODAS"
    motivo: str = Field(default="", max_length=300)


class CalcularTabuladorEntrada(BaseModel):
    marca_cpu: str | None = None
    familia_cpu: str | None = None
    generacion_cpu: str | None = None
    ram_gb: int | None = 8
    tipo_ram: str | None = None
    ssd_gb: int | None = 128
    pantalla_pulgadas: str | None = '14"'
    es_serie_h: bool = False
    es_tactil: bool = False
    tiene_grafica_dedicada: bool = False
    texto_procesador: str | None = None


class PrecioManualEntrada(BaseModel):
    precio_venta_usd: Decimal = Field(gt=Decimal("0"))
    motivo: str = Field(min_length=3, max_length=500)
    alcance: Literal["SOLO_SERIAL", "LOTE_MISMO_MODELO"] = "SOLO_SERIAL"


@enrutador.get("/tabulador-precios")
def obtener_tabulador_precios(
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ejecutar_semilla_tabulador(bd)
    cpus = (
        bd.query(TabuladorPrecioCPU)
        .order_by(TabuladorPrecioCPU.id.asc())
        .all()
    )
    adicionales = (
        bd.query(TabuladorPrecioAdicional)
        .order_by(TabuladorPrecioAdicional.id.asc())
        .all()
    )
    return {
        "cpus": [
            {
                "id": c.id,
                "marca_cpu": c.marca_cpu,
                "familia": c.familia,
                "generacion_serie": c.generacion_serie,
                "pantalla_base": c.pantalla_base,
                "equivalente_intel": c.equivalente_intel,
                "ejemplos": c.ejemplos,
                "precio_base_usd": float(c.precio_base_usd),
                "activo": bool(c.activo),
                "updated_at": c.updated_at.isoformat() if c.updated_at else None,
            }
            for c in cpus
        ],
        "adicionales": [
            {
                "id": a.id,
                "clave": a.clave,
                "etiqueta": a.etiqueta,
                "categoria": a.categoria,
                "valor": float(a.valor),
                "updated_at": a.updated_at.isoformat() if a.updated_at else None,
            }
            for a in adicionales
        ],
        "adicionales_map": {a.clave: float(a.valor) for a in adicionales},
    }


@enrutador.post("/tabulador-precios/calcular")
def preview_calculo_tabulador(
    datos: CalcularTabuladorEntrada,
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return calcular_precio_tabulador(
        bd,
        marca_cpu=datos.marca_cpu,
        familia_cpu=datos.familia_cpu,
        generacion_cpu=datos.generacion_cpu,
        ram_gb=datos.ram_gb,
        tipo_ram=datos.tipo_ram,
        ssd_gb=datos.ssd_gb,
        pantalla_pulgadas=datos.pantalla_pulgadas,
        es_serie_h=datos.es_serie_h,
        es_tactil=datos.es_tactil,
        tiene_grafica_dedicada=datos.tiene_grafica_dedicada,
        texto_procesador=datos.texto_procesador,
    )


@enrutador.put("/tabulador-precios/cpu/{cpu_id}")
def actualizar_cpu_tabulador(
    cpu_id: int,
    datos: ActualizarCpuEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION.value)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ejecutar_semilla_tabulador(bd)
    cpu = bd.query(TabuladorPrecioCPU).filter(TabuladorPrecioCPU.id == cpu_id).first()
    if cpu is None:
        raise HTTPException(status_code=404, detail="Fila de CPU no encontrada en el tabulador.")

    anterior = {"precio_base_usd": float(cpu.precio_base_usd), "activo": bool(cpu.activo)}
    cpu.precio_base_usd = _r2(datos.precio_base_usd)
    if datos.ejemplos is not None:
        cpu.ejemplos = datos.ejemplos.strip()
    if datos.equivalente_intel is not None:
        cpu.equivalente_intel = datos.equivalente_intel.strip()
    if datos.activo is not None:
        cpu.activo = bool(datos.activo)

    res_recalc = _recalcular_equipos_disponibles(bd) if datos.recalcular_inventario else {"actualizados": 0, "preservados_manual": 0}
    bd.add(
        AuditLog(
            usuario_id=usuario_actual.id,
            usuario_nombre=usuario_actual.nombre,
            rol=usuario_actual.rol,
            modulo="TABULADOR_PRECIOS",
            accion="EDITAR_TABULADOR_CPU",
            entidad_id=str(cpu.id),
            datos_anteriores_json=json.dumps(anterior, ensure_ascii=False),
            datos_nuevos_json=json.dumps(
                {"precio_base_usd": float(cpu.precio_base_usd), **res_recalc},
                ensure_ascii=False,
            ),
        )
    )
    bd.commit()
    return {
        "id": cpu.id,
        "marca_cpu": cpu.marca_cpu,
        "familia": cpu.familia,
        "generacion_serie": cpu.generacion_serie,
        "precio_base_usd": float(cpu.precio_base_usd),
        **res_recalc,
    }


@enrutador.put("/tabulador-precios/adicionales")
def actualizar_adicionales_tabulador(
    datos: ActualizarAdicionalesEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION.value)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ejecutar_semilla_tabulador(bd)
    anteriores: dict[str, float] = {}
    nuevos: dict[str, float] = {}
    for clave, valor in datos.valores.items():
        fila = bd.query(TabuladorPrecioAdicional).filter(TabuladorPrecioAdicional.clave == clave).first()
        if fila is None:
            continue
        anteriores[clave] = float(fila.valor)
        fila.valor = _r2(max(Decimal("0.00"), Decimal(str(valor))))
        nuevos[clave] = float(fila.valor)

    res_recalc = _recalcular_equipos_disponibles(bd) if datos.recalcular_inventario else {"actualizados": 0, "preservados_manual": 0}
    bd.add(
        AuditLog(
            usuario_id=usuario_actual.id,
            usuario_nombre=usuario_actual.nombre,
            rol=usuario_actual.rol,
            modulo="TABULADOR_PRECIOS",
            accion="EDITAR_ADICIONALES_TABULADOR",
            entidad_id="adicionales",
            datos_anteriores_json=json.dumps(anteriores, ensure_ascii=False),
            datos_nuevos_json=json.dumps({**nuevos, **res_recalc}, ensure_ascii=False),
        )
    )
    bd.commit()
    return {"actualizados_adicionales": len(nuevos), "valores": nuevos, **res_recalc}


@enrutador.post("/tabulador-precios/ajuste-porcentual")
def ajuste_masivo_tabulador(
    datos: AjusteMasivoEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION.value)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Ajuste masivo del Tabulador 2026 en modo PORCENTAJE (%) o MONTO_USD ($ fijo), preservando precios manuales."""
    ejecutar_semilla_tabulador(bd)
    consulta = bd.query(TabuladorPrecioCPU).filter(TabuladorPrecioCPU.activo.is_(True))
    if datos.marca_cpu != "TODAS":
        consulta = consulta.filter(TabuladorPrecioCPU.marca_cpu == datos.marca_cpu)
    filas = consulta.all()

    valor = Decimal(str(datos.valor))
    if datos.tipo_ajuste == "PORCENTAJE":
        factor = Decimal("1") + (valor / Decimal("100"))
        for f in filas:
            nuevo = _r2(Decimal(f.precio_base_usd) * factor)
            f.precio_base_usd = max(Decimal("0.00"), nuevo)
        accion = "AJUSTE_PORCENTUAL_TABULADOR"
    else:
        for f in filas:
            nuevo = _r2(Decimal(f.precio_base_usd) + valor)
            f.precio_base_usd = max(Decimal("0.00"), nuevo)
        accion = "AJUSTE_MONTO_USD_TABULADOR"

    res_recalc = _recalcular_equipos_disponibles(bd)
    bd.add(
        AuditLog(
            usuario_id=usuario_actual.id,
            usuario_nombre=usuario_actual.nombre,
            rol=usuario_actual.rol,
            modulo="TABULADOR_PRECIOS",
            accion=accion,
            entidad_id=datos.marca_cpu,
            datos_nuevos_json=json.dumps(
                {
                    "tipo_ajuste": datos.tipo_ajuste,
                    "valor": float(valor),
                    "marca_cpu": datos.marca_cpu,
                    "filas_cpu_ajustadas": len(filas),
                    "motivo": datos.motivo.strip(),
                    **res_recalc,
                },
                ensure_ascii=False,
            ),
        )
    )
    bd.commit()
    return {
        "tipo_ajuste": datos.tipo_ajuste,
        "valor": float(valor),
        "marca_cpu": datos.marca_cpu,
        "filas_cpu_ajustadas": len(filas),
        "equipos_recalculados": res_recalc["actualizados"],
        "equipos_manuales_preservados": res_recalc["preservados_manual"],
    }


@enrutador.patch("/inventario/equipos/{id_o_serial}/precio-manual")
def fijar_precio_manual_equipo(
    id_o_serial: str,
    datos: PrecioManualEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION.value)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Fija un precio manual (candado) para 1 serial o todos los disponibles del mismo modelo en la misma compra."""
    equipo = _buscar_equipo(bd, id_o_serial)
    nuevo_precio = _r2(datos.precio_venta_usd)
    motivo = datos.motivo.strip()

    objetivos: list[Equipo] = [equipo]
    if datos.alcance == "LOTE_MISMO_MODELO" and equipo.compra_id is not None and (equipo.modelo or "").strip():
        hermanos = (
            bd.query(Equipo)
            .filter(
                Equipo.compra_id == equipo.compra_id,
                Equipo.modelo == equipo.modelo,
                Equipo.estado.in_(list(ESTADOS_DISPONIBLES_RECALCULO)),
            )
            .all()
        )
        if hermanos:
            objetivos = hermanos

    afectados: list[dict[str, Any]] = []
    for eq in objetivos:
        anterior = {
            "serial": eq.serial,
            "precio_promo_usd": float(eq.precio_promo_usd or 0),
            "precio_personalizado": bool(eq.precio_personalizado),
        }
        eq.precio_promo_usd = nuevo_precio
        eq.precio_personalizado = True
        eq.motivo_precio_personalizado = motivo
        alerta = evaluar_alerta_costo_equipo(bd, eq, nuevo_precio)
        eq.alerta_margen_bajo = bool(alerta["alerta_margen_bajo"])
        afectados.append(
            {
                "id": eq.id,
                "serial": eq.serial,
                "precio_promo_usd": float(eq.precio_promo_usd),
                "alerta_margen_bajo": bool(eq.alerta_margen_bajo),
                "nivel_alerta": alerta["nivel_alerta"],
            }
        )
        bd.add(
            AuditLog(
                usuario_id=usuario_actual.id,
                usuario_nombre=usuario_actual.nombre,
                rol=usuario_actual.rol,
                modulo="INVENTARIO",
                accion="CAMBIO_PRECIO_MANUAL",
                entidad_id=str(eq.id),
                datos_anteriores_json=json.dumps(anterior, ensure_ascii=False),
                datos_nuevos_json=json.dumps(
                    {
                        "serial": eq.serial,
                        "precio_promo_usd": float(nuevo_precio),
                        "precio_personalizado": True,
                        "motivo": motivo,
                        "alcance": datos.alcance,
                    },
                    ensure_ascii=False,
                ),
            )
        )

    bd.commit()
    return {
        "equipo_id": equipo.id,
        "serial": equipo.serial,
        "alcance": datos.alcance,
        "precio_promo_usd": float(nuevo_precio),
        "precio_personalizado": True,
        "motivo_precio_personalizado": motivo,
        "total_afectados": len(afectados),
        "afectados": afectados,
    }


@enrutador.post("/inventario/equipos/{id_o_serial}/restaurar-precio-tabulador")
def restaurar_precio_tabulador_equipo(
    id_o_serial: str,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION.value)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Quita el candado de precio manual y restaura el precio calculado por el Tabulador 2026."""
    equipo = _buscar_equipo(bd, id_o_serial)
    anterior = {
        "precio_promo_usd": float(equipo.precio_promo_usd or 0),
        "precio_personalizado": bool(equipo.precio_personalizado),
        "motivo_precio_personalizado": equipo.motivo_precio_personalizado,
    }
    equipo.precio_personalizado = False
    equipo.motivo_precio_personalizado = None
    res = recalcular_precio_equipo_desde_tabulador(bd, equipo)
    bd.add(
        AuditLog(
            usuario_id=usuario_actual.id,
            usuario_nombre=usuario_actual.nombre,
            rol=usuario_actual.rol,
            modulo="INVENTARIO",
            accion="RESTAURAR_PRECIO_TABULADOR",
            entidad_id=str(equipo.id),
            datos_anteriores_json=json.dumps(anterior, ensure_ascii=False),
            datos_nuevos_json=json.dumps(
                {
                    "precio_promo_usd": float(equipo.precio_promo_usd or 0),
                    "precio_tabulador_usd": float(equipo.precio_tabulador_usd) if equipo.precio_tabulador_usd is not None else None,
                    "precio_personalizado": False,
                },
                ensure_ascii=False,
            ),
        )
    )
    bd.commit()
    return {
        "equipo_id": equipo.id,
        "serial": equipo.serial,
        "precio_promo_usd": float(equipo.precio_promo_usd or 0),
        "precio_tabulador_usd": float(equipo.precio_tabulador_usd) if equipo.precio_tabulador_usd is not None else None,
        "precio_personalizado": False,
        "alerta": res["alerta"],
    }
