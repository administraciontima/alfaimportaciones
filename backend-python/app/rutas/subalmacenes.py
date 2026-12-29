from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.base_datos import obtener_bd
from app.modelos import RolUsuario, Usuario
from app.modelos_logistica import (
    ConfigSubAlmacenes,
    Equipo,
    EstadoEquipo,
    HistorialCostoEquipo,
    StockComponentePonderado,
    SubAlmacenGuaparo,
    TabuladorComponente,
)
from app.seguridad import ROLES_ADMINISTRATIVOS, obtener_usuario_actual, requerir_roles
from app.servicios.recepcion_masiva_servicio import (
    confirmar_recepcion_masiva_xlsx,
    generar_plantilla_recepcion_masiva_xlsx,
    listar_compras_pendientes_precarga,
    regularizar_serial_equipo,
    simular_recepcion_masiva_xlsx,
)
from app.servicios.subalmacenes_servicio import (
    CLAVE_TOPE_DESPIECE,
    calcular_despiece_con_tope,
    dar_baja_cementerio,
    ejecutar_semilla_subalmacenes,
    extraer_componente_cementerio,
    finalizar_preparacion_equipo,
    mover_equipo_subalmacen,
    obtener_almacen_guaparo,
    obtener_tope_despiece_pct,
    recepcionar_y_desarmar_equipo,
    resolver_sub_almacen_equipo,
)

enrutador = APIRouter(tags=["Sub-Almacenes Guaparo y Tabulador Componentes"])

ROLES_OPERATIVOS_ALMACEN = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.DIRECTOR,
    RolUsuario.ENCARGADO_ALMACEN,
    RolUsuario.LOGISTICA,
    RolUsuario.TECNICO,
    RolUsuario.LIDER,
)


def _puede_ver_costos(usuario: Usuario) -> bool:
    return usuario.rol in (RolUsuario.DIRECCION.value, RolUsuario.ADMINISTRACION.value)


class PiezaSkuEntrada(BaseModel):
    sku: str = Field(min_length=2, max_length=60)
    cantidad: int = Field(default=1, ge=1, le=50)


class TabuladorComponenteCrearEntrada(BaseModel):
    sku: str = Field(min_length=2, max_length=60)
    categoria: str = Field(min_length=2, max_length=40)
    nombre: str = Field(min_length=2, max_length=180)
    origen_tipico: str = Field(default="DESPIECE_RECEPCION", max_length=80)
    costo_usd: Decimal = Field(gt=0)


class TabuladorComponenteActualizarEntrada(BaseModel):
    categoria: str | None = Field(default=None, max_length=40)
    nombre: str | None = Field(default=None, max_length=180)
    origen_tipico: str | None = Field(default=None, max_length=80)
    costo_usd: Decimal | None = Field(default=None, gt=0)
    activo: bool | None = None


class TopeDespieceEntrada(BaseModel):
    tope_max_despiece_pct: Decimal = Field(gt=Decimal("0.05"), le=Decimal("0.95"))


class DespiecePreviewEntrada(BaseModel):
    costo_inicial_usd: Decimal = Field(gt=0)
    piezas: list[PiezaSkuEntrada] = Field(default_factory=list)


class RecepcionDesarmarEntrada(BaseModel):
    serial: str = Field(min_length=2, max_length=100)
    marca: str = Field(default="", max_length=100)
    modelo: str = Field(min_length=1, max_length=160)
    costo_inicial_usd: Decimal = Field(gt=0)
    skus_extraidos: list[PiezaSkuEntrada] = Field(default_factory=list)
    cuenta_origen_codigo: str = Field(default="1.1.06", max_length=20)
    origen_referencia: str = Field(default="", max_length=120)
    nota: str = Field(default="", max_length=500)
    sucursal_id: int | None = None
    equipo_existente_id: int | None = None


class FinalizarPreparacionEntrada(BaseModel):
    skus_instalados: list[PiezaSkuEntrada] = Field(default_factory=list)
    nota: str = Field(default="", max_length=500)
    procesador: str | None = None
    configuracion: str | None = None
    windows_os: str | None = None
    ram_detectada: str | None = None
    disco_detectado: str | None = None
    bateria_salud_real: str | None = None


class MoverSubAlmacenEntrada(BaseModel):
    destino_sub_almacen: str = Field(description="PREPARACION | INCIDENCIAS | CEMENTERIO")
    motivo: str = Field(default="", max_length=400)


class ExtraerCementerioEntrada(BaseModel):
    sku: str = Field(min_length=2, max_length=60)
    cantidad: int = Field(default=1, ge=1, le=20)
    destino_tipo: str = Field(description="COMPONENTES | PREPARACION | SERVICIO_TECNICO")
    equipo_destino_id: int | None = None
    orden_st_id: int | None = None
    nota: str = Field(default="", max_length=400)


class BajaCementerioEntrada(BaseModel):
    motivo: str = Field(min_length=3, max_length=400)


class RegularizarSerialEntrada(BaseModel):
    serial_real: str = Field(min_length=3, max_length=100)
    motivo: str = Field(default="", max_length=300)


def _serializar_equipo_sub(eq: Equipo, ver_costos: bool) -> dict[str, Any]:
    sub = resolver_sub_almacen_equipo(eq)
    base = float(eq.costo_base_usd or eq.primer_costo_usd or eq.costo_compra_usd or 0)
    prep = float(eq.costo_prep_usd or eq.costo_componentes_usd or 0)
    final = float(eq.costo_final_usd or (base + prep))
    rem = float(eq.valor_remanente_usd or 0)
    data: dict[str, Any] = {
        "id": eq.id,
        "serial": eq.serial,
        "serial_provisional": bool(eq.serial_provisional),
        "serial_provisional_anterior": eq.serial_provisional_anterior,
        "enciende_recepcion": bool(eq.enciende_recepcion),
        "lote_recepcion_codigo": eq.lote_recepcion_codigo,
        "marca": eq.marca,
        "modelo": eq.modelo,
        "procesador": eq.procesador,
        "configuracion": eq.configuracion,
        "estado": eq.estado,
        "sub_almacen": sub,
        "ubicacion_id": eq.ubicacion_id,
        "precio_promo_usd": float(eq.precio_promo_usd or 0),
        "nota": eq.nota,
    }
    if ver_costos:
        data.update(
            {
                "costo_compra_usd": float(eq.costo_compra_usd or 0),
                "costo_base_usd": base,
                "costo_prep_usd": prep,
                "costo_final_usd": final,
                "valor_remanente_usd": rem,
            }
        )
    return data


@enrutador.get("/api/subalmacenes/resumen")
def obtener_resumen_subalmacenes(
    sub_almacen: str | None = Query(default=None),
    buscar: str | None = Query(default=None),
    usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ejecutar_semilla_subalmacenes(bd)
    almacen = obtener_almacen_guaparo(bd)
    ver_costos = _puede_ver_costos(usuario)

    # 1. COMPONENTES (1.1.05)
    stocks_comp = (
        bd.query(StockComponentePonderado)
        .filter(StockComponentePonderado.sucursal_id == almacen.id, StockComponentePonderado.cantidad > 0)
        .order_by(StockComponentePonderado.sku.asc())
        .all()
    )
    comp_items = []
    comp_unidades = 0
    comp_valor = Decimal("0.00")
    for s in stocks_comp:
        if buscar and buscar.strip().lower() not in (s.sku.lower() + " " + (s.articulo.descripcion.lower() if s.articulo else "")):
            continue
        comp_unidades += int(s.cantidad)
        comp_valor += Decimal(str(s.valor_total_usd))
        item_c: dict[str, Any] = {
            "id": s.id,
            "sku": s.sku,
            "nombre": s.articulo.descripcion if s.articulo else s.sku,
            "categoria": s.articulo.categoria if s.articulo else "COMPONENTE",
            "cantidad": int(s.cantidad),
        }
        if ver_costos:
            item_c["costo_promedio_usd"] = round(float(s.costo_promedio_usd), 2)
            item_c["valor_total_usd"] = round(float(s.valor_total_usd), 2)
        comp_items.append(item_c)

    # 2. Equipos en ALM-01 (excluyendo VENDIDO y BAJA_CHATARRA)
    equipos_alm = (
        bd.query(Equipo)
        .filter(
            Equipo.ubicacion_id == almacen.id,
            Equipo.estado != EstadoEquipo.VENDIDO.value,
        )
        .order_by(Equipo.id.desc())
        .all()
    )

    grupos: dict[str, list[Equipo]] = {
        SubAlmacenGuaparo.PREPARACION.value: [],
        SubAlmacenGuaparo.PRODUCTO_TERMINADO.value: [],
        SubAlmacenGuaparo.INCIDENCIAS.value: [],
        SubAlmacenGuaparo.CEMENTERIO.value: [],
    }
    for eq in equipos_alm:
        sub = resolver_sub_almacen_equipo(eq)
        if sub == "BAJA_CHATARRA":
            continue
        if sub in grupos:
            grupos[sub].append(eq)

    def _valor_grupo(lista: list[Equipo], es_cem: bool = False) -> Decimal:
        tot = Decimal("0.00")
        for e in lista:
            if es_cem:
                tot += Decimal(str(e.valor_remanente_usd or 0))
            else:
                v = Decimal(str(e.costo_final_usd or 0))
                if v <= 0:
                    v = Decimal(str(e.costo_base_usd or e.costo_compra_usd or 0))
                tot += v
        return tot.quantize(Decimal("0.01"))

    from app.modelos_logistica import ComponenteDanado, EstadoComponenteDanado

    danados_act = (
        bd.query(ComponenteDanado)
        .filter(
            ComponenteDanado.descontado_stock.is_(True),
            ComponenteDanado.estado.notin_(
                [EstadoComponenteDanado.DESECHO_MERMA.value, EstadoComponenteDanado.RESUELTO_PROVEEDOR.value]
            ),
        )
        .all()
    )
    dan_unidades = sum((int(d.cantidad or 0) for d in danados_act), 0)
    dan_valor = sum((Decimal(str(d.costo_total_usd or 0)) for d in danados_act), Decimal("0.00")).quantize(Decimal("0.01"))

    tarjetas = [
        {
            "clave": SubAlmacenGuaparo.COMPONENTES.value,
            "nombre": "Componentes Sanos",
            "cuenta_contable": "1.1.05.01",
            "cantidad_registros": len(stocks_comp),
            "unidades": comp_unidades,
            "valor_usd": float(comp_valor) if ver_costos else None,
        },
        {
            "clave": SubAlmacenGuaparo.COMPONENTES_DANADOS.value,
            "nombre": "Componentes Dañados",
            "cuenta_contable": "1.1.05.02",
            "cantidad_registros": len(danados_act),
            "unidades": dan_unidades,
            "valor_usd": float(dan_valor) if ver_costos else None,
        },
        {
            "clave": SubAlmacenGuaparo.PREPARACION.value,
            "nombre": "Preparación",
            "cuenta_contable": "1.1.04",
            "cantidad_registros": len(grupos[SubAlmacenGuaparo.PREPARACION.value]),
            "unidades": len(grupos[SubAlmacenGuaparo.PREPARACION.value]),
            "valor_usd": float(_valor_grupo(grupos[SubAlmacenGuaparo.PREPARACION.value])) if ver_costos else None,
        },
        {
            "clave": SubAlmacenGuaparo.PRODUCTO_TERMINADO.value,
            "nombre": "Producto Terminado",
            "cuenta_contable": "1.1.03",
            "cantidad_registros": len(grupos[SubAlmacenGuaparo.PRODUCTO_TERMINADO.value]),
            "unidades": len(grupos[SubAlmacenGuaparo.PRODUCTO_TERMINADO.value]),
            "valor_usd": float(_valor_grupo(grupos[SubAlmacenGuaparo.PRODUCTO_TERMINADO.value])) if ver_costos else None,
        },
        {
            "clave": SubAlmacenGuaparo.INCIDENCIAS.value,
            "nombre": "Almacén de Incidencias",
            "cuenta_contable": "1.1.04",
            "cantidad_registros": len(grupos[SubAlmacenGuaparo.INCIDENCIAS.value]),
            "unidades": len(grupos[SubAlmacenGuaparo.INCIDENCIAS.value]),
            "valor_usd": float(_valor_grupo(grupos[SubAlmacenGuaparo.INCIDENCIAS.value])) if ver_costos else None,
        },
        {
            "clave": SubAlmacenGuaparo.CEMENTERIO.value,
            "nombre": "Cementerio (Donantes)",
            "cuenta_contable": "1.1.04",
            "cantidad_registros": len(grupos[SubAlmacenGuaparo.CEMENTERIO.value]),
            "unidades": len(grupos[SubAlmacenGuaparo.CEMENTERIO.value]),
            "valor_usd": float(_valor_grupo(grupos[SubAlmacenGuaparo.CEMENTERIO.value], es_cem=True)) if ver_costos else None,
        },
    ]

    sub_sel = (sub_almacen or SubAlmacenGuaparo.PREPARACION.value).strip().upper()
    equipos_resp: list[dict[str, Any]] = []
    if sub_sel in grupos:
        q = (buscar or "").strip().lower()
        for eq in grupos[sub_sel]:
            if q and q not in f"{eq.serial} {eq.marca} {eq.modelo}".lower():
                continue
            equipos_resp.append(_serializar_equipo_sub(eq, ver_costos))

    return {
        "almacen": {"id": almacen.id, "nombre": almacen.nombre},
        "tarjetas": tarjetas,
        "componentes": comp_items,
        "equipos": equipos_resp,
        "tope_max_despiece_pct": float(obtener_tope_despiece_pct(bd)),
    }


@enrutador.get("/api/subalmacenes/tabulador-componentes")
def listar_tabulador_componentes(
    solo_activos: bool = Query(default=False),
    usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ejecutar_semilla_subalmacenes(bd)
    q = bd.query(TabuladorComponente)
    if solo_activos:
        q = q.filter(TabuladorComponente.activo.is_(True))
    filas = q.order_by(TabuladorComponente.categoria.asc(), TabuladorComponente.sku.asc()).all()
    ver_costos = _puede_ver_costos(usuario)
    return {
        "tope_max_despiece_pct": float(obtener_tope_despiece_pct(bd)),
        "total": len(filas),
        "items": [
            {
                "id": f.id,
                "sku": f.sku,
                "categoria": f.categoria,
                "nombre": f.nombre,
                "origen_tipico": f.origen_tipico,
                "costo_usd": float(f.costo_usd) if ver_costos else None,
                "activo": f.activo,
            }
            for f in filas
        ],
    }


@enrutador.post("/api/subalmacenes/tabulador-componentes", status_code=status.HTTP_201_CREATED)
def crear_tabulador_componente(
    datos: TabuladorComponenteCrearEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    sku_norm = datos.sku.strip().upper()
    if bd.query(TabuladorComponente).filter(TabuladorComponente.sku == sku_norm).first():
        raise HTTPException(status_code=409, detail=f"Ya existe el SKU '{sku_norm}' en el Tabulador de Componentes.")
    nuevo = TabuladorComponente(
        sku=sku_norm,
        categoria=datos.categoria.strip().upper(),
        nombre=datos.nombre.strip(),
        origen_tipico=datos.origen_tipico.strip().upper(),
        costo_usd=datos.costo_usd,
        activo=True,
        updated_by=usuario.id,
    )
    bd.add(nuevo)
    bd.commit()
    bd.refresh(nuevo)
    return {
        "id": nuevo.id,
        "sku": nuevo.sku,
        "categoria": nuevo.categoria,
        "nombre": nuevo.nombre,
        "origen_tipico": nuevo.origen_tipico,
        "costo_usd": float(nuevo.costo_usd),
        "activo": nuevo.activo,
    }


@enrutador.put("/api/subalmacenes/tabulador-componentes/{item_id}")
def actualizar_tabulador_componente(
    item_id: int,
    datos: TabuladorComponenteActualizarEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    item = bd.query(TabuladorComponente).filter(TabuladorComponente.id == item_id).first()
    if item is None:
        raise HTTPException(status_code=404, detail="Componente no encontrado en el Tabulador.")
    if datos.categoria is not None:
        item.categoria = datos.categoria.strip().upper()
    if datos.nombre is not None:
        item.nombre = datos.nombre.strip()
    if datos.origen_tipico is not None:
        item.origen_tipico = datos.origen_tipico.strip().upper()
    if datos.costo_usd is not None:
        item.costo_usd = datos.costo_usd
    if datos.activo is not None:
        item.activo = datos.activo
    item.updated_by = usuario.id
    bd.commit()
    bd.refresh(item)
    return {
        "id": item.id,
        "sku": item.sku,
        "categoria": item.categoria,
        "nombre": item.nombre,
        "origen_tipico": item.origen_tipico,
        "costo_usd": float(item.costo_usd),
        "activo": item.activo,
    }


@enrutador.put("/api/subalmacenes/config/tope-despiece")
def actualizar_tope_despiece(
    datos: TopeDespieceEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ejecutar_semilla_subalmacenes(bd)
    cfg = bd.query(ConfigSubAlmacenes).filter(ConfigSubAlmacenes.clave == CLAVE_TOPE_DESPIECE).first()
    if cfg is None:
        cfg = ConfigSubAlmacenes(clave=CLAVE_TOPE_DESPIECE, valor_decimal=datos.tope_max_despiece_pct, updated_by=usuario.id)
        bd.add(cfg)
    else:
        cfg.valor_decimal = datos.tope_max_despiece_pct
        cfg.updated_by = usuario.id
    bd.commit()
    return {"clave": CLAVE_TOPE_DESPIECE, "tope_max_despiece_pct": float(cfg.valor_decimal)}


@enrutador.post("/api/subalmacenes/despiece-preview")
def preview_despiece(
    datos: DespiecePreviewEntrada,
    _usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ejecutar_semilla_subalmacenes(bd)
    piezas_eval = []
    for p in datos.piezas:
        tab = bd.query(TabuladorComponente).filter(TabuladorComponente.sku == p.sku.strip().upper(), TabuladorComponente.activo.is_(True)).first()
        if tab:
            piezas_eval.append(
                {
                    "sku": tab.sku,
                    "nombre": tab.nombre,
                    "categoria": tab.categoria,
                    "cantidad": p.cantidad,
                    "costo_tabulador_usd": tab.costo_usd,
                }
            )
    res = calcular_despiece_con_tope(datos.costo_inicial_usd, piezas_eval, tope_pct=obtener_tope_despiece_pct(bd))
    return {
        "costo_inicial_usd": float(res["costo_inicial_usd"]),
        "tope_max_despiece_pct": float(res["tope_max_despiece_pct"]),
        "tope_max_usd": float(res["tope_max_usd"]),
        "total_tabulador_bruto_usd": float(res["total_tabulador_bruto_usd"]),
        "prorrateado_por_tope": res["prorrateado_por_tope"],
        "total_extraido_usd": float(res["total_extraido_usd"]),
        "costo_base_equipo_usd": float(res["costo_base_equipo_usd"]),
        "piezas": [
            {
                "sku": x["sku"],
                "nombre": x["nombre"],
                "cantidad": x["cantidad"],
                "costo_asignado_unitario_usd": float(x["costo_asignado_unitario_usd"]),
                "costo_asignado_total_usd": float(x["costo_asignado_total_usd"]),
            }
            for x in res["piezas"]
        ],
    }


@enrutador.post("/api/recepcion/desarmar", status_code=status.HTTP_201_CREATED)
def endpoint_recepcion_desarmar(
    datos: RecepcionDesarmarEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ejecutar_semilla_subalmacenes(bd)
    res = recepcionar_y_desarmar_equipo(
        bd,
        serial=datos.serial,
        marca=datos.marca,
        modelo=datos.modelo,
        costo_inicial_usd=datos.costo_inicial_usd,
        skus_extraidos=[p.model_dump() for p in datos.skus_extraidos],
        cuenta_origen_codigo=datos.cuenta_origen_codigo,
        origen_referencia=datos.origen_referencia,
        nota=datos.nota,
        usuario=usuario,
        sucursal_id=datos.sucursal_id,
        equipo_existente_id=datos.equipo_existente_id,
    )
    bd.commit()
    eq = res["equipo"]
    calc = res["calculo"]
    return {
        "equipo_id": eq.id,
        "serial": eq.serial,
        "sub_almacen": eq.sub_almacen,
        "estado": eq.estado,
        "costo_inicial_usd": float(calc["costo_inicial_usd"]),
        "total_extraido_usd": float(calc["total_extraido_usd"]),
        "costo_base_usd": float(calc["costo_base_equipo_usd"]),
        "prorrateado_por_tope": calc["prorrateado_por_tope"],
        "piezas_extraidas": [
            {
                "sku": x["sku"],
                "nombre": x["nombre"],
                "cantidad": x["cantidad"],
                "costo_asignado_total_usd": float(x["costo_asignado_total_usd"]),
            }
            for x in calc["piezas"]
        ],
        "asiento_id": res["asiento_id"],
    }


@enrutador.post("/api/preparacion/{equipo_id}/finalizar")
def endpoint_finalizar_preparacion(
    equipo_id: int,
    datos: FinalizarPreparacionEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ejecutar_semilla_subalmacenes(bd)
    res = finalizar_preparacion_equipo(
        bd,
        equipo_id=equipo_id,
        skus_instalados=[p.model_dump() for p in datos.skus_instalados],
        nota=datos.nota,
        usuario=usuario,
        especificaciones={
            "procesador": datos.procesador,
            "configuracion": datos.configuracion,
            "windows_os": datos.windows_os,
            "ram_detectada": datos.ram_detectada,
            "disco_detectado": datos.disco_detectado,
            "bateria_salud_real": datos.bateria_salud_real,
        },
    )
    bd.commit()
    eq = res["equipo"]
    return {
        "equipo_id": eq.id,
        "serial": eq.serial,
        "sub_almacen": eq.sub_almacen,
        "estado": eq.estado,
        "costo_base_usd": float(res["costo_base_usd"]),
        "costo_prep_usd": float(res["costo_prep_usd"]),
        "costo_final_usd": float(res["costo_final_usd"]),
        "piezas_instaladas": [
            {"sku": x["sku"], "cantidad": x["cantidad"], "costo_usd": float(x["costo_usd"])}
            for x in res["piezas_instaladas"]
        ],
        "asiento_componentes_id": res["asiento_componentes_id"],
        "asiento_producto_terminado_id": res["asiento_producto_terminado_id"],
    }


@enrutador.post("/api/subalmacenes/equipos/{equipo_id}/mover")
def endpoint_mover_subalmacen(
    equipo_id: int,
    datos: MoverSubAlmacenEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if datos.destino_sub_almacen.strip().upper() == SubAlmacenGuaparo.CEMENTERIO.value:
        if usuario.rol not in (RolUsuario.DIRECCION.value, RolUsuario.ADMINISTRACION.value, RolUsuario.LIDER.value, RolUsuario.TECNICO.value):
            raise HTTPException(status_code=403, detail="Solo Administración, Dirección o Jefe de Taller pueden enviar equipos a Cementerio.")
    eq = mover_equipo_subalmacen(
        bd,
        equipo_id=equipo_id,
        destino_sub_almacen=datos.destino_sub_almacen,
        motivo=datos.motivo,
        usuario=usuario,
    )
    bd.commit()
    return _serializar_equipo_sub(eq, _puede_ver_costos(usuario))


@enrutador.get("/api/subalmacenes/equipos/{id_o_serial}/hoja-vida")
def obtener_hoja_vida_financiera(
    id_o_serial: str,
    usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if id_o_serial.isdigit():
        eq = bd.query(Equipo).filter(Equipo.id == int(id_o_serial)).first()
    else:
        eq = bd.query(Equipo).filter(Equipo.serial == id_o_serial.strip().upper()).first()
    if eq is None:
        raise HTTPException(status_code=404, detail="Equipo no encontrado.")

    ver_costos = _puede_ver_costos(usuario)
    eventos = (
        bd.query(HistorialCostoEquipo)
        .filter(HistorialCostoEquipo.equipo_id == eq.id)
        .order_by(HistorialCostoEquipo.id.asc())
        .all()
    )
    return {
        "equipo": _serializar_equipo_sub(eq, ver_costos),
        "eventos": [
            {
                "id": ev.id,
                "fecha": ev.fecha.isoformat() if ev.fecha else None,
                "evento": ev.evento,
                "descripcion": ev.descripcion,
                "sku_componente": ev.sku_componente,
                "cantidad": ev.cantidad,
                "monto_delta_usd": float(ev.monto_delta_usd) if ver_costos else None,
                "costo_resultante_usd": float(ev.costo_resultante_usd) if ver_costos else None,
                "sub_almacen_destino": ev.sub_almacen_destino,
                "referencia": ev.referencia,
                "usuario": ev.usuario.nombre if ev.usuario else None,
            }
            for ev in eventos
        ],
    }


@enrutador.get("/api/cementerio/donantes")
def listar_donantes_cementerio(
    usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ejecutar_semilla_subalmacenes(bd)
    ver_costos = _puede_ver_costos(usuario)
    donantes = (
        bd.query(Equipo)
        .filter(
            (Equipo.sub_almacen == SubAlmacenGuaparo.CEMENTERIO.value)
            | (Equipo.estado == EstadoEquipo.CEMENTERIO.value)
        )
        .order_by(Equipo.id.desc())
        .all()
    )
    resultado = []
    for eq in donantes:
        if eq.sub_almacen == "BAJA_CHATARRA":
            continue
        hist = (
            bd.query(HistorialCostoEquipo)
            .filter(
                HistorialCostoEquipo.equipo_id == eq.id,
                HistorialCostoEquipo.evento == "EXTRACCION_CEMENTERIO",
            )
            .order_by(HistorialCostoEquipo.id.desc())
            .all()
        )
        item = _serializar_equipo_sub(eq, ver_costos)
        item["extracciones"] = [
            {
                "id": h.id,
                "fecha": h.fecha.isoformat() if h.fecha else None,
                "sku": h.sku_componente,
                "cantidad": h.cantidad,
                "destino": h.sub_almacen_destino,
                "descripcion": h.descripcion,
                "monto_usd": abs(float(h.monto_delta_usd)) if ver_costos else None,
            }
            for h in hist
        ]
        resultado.append(item)
    return {"total": len(resultado), "donantes": resultado}


@enrutador.post("/api/cementerio/{equipo_id}/extraer-componente")
def endpoint_extraer_cementerio(
    equipo_id: int,
    datos: ExtraerCementerioEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ejecutar_semilla_subalmacenes(bd)
    res = extraer_componente_cementerio(
        bd,
        equipo_donante_id=equipo_id,
        sku=datos.sku,
        cantidad=datos.cantidad,
        destino_tipo=datos.destino_tipo,
        equipo_destino_id=datos.equipo_destino_id,
        orden_st_id=datos.orden_st_id,
        nota=datos.nota,
        usuario=usuario,
    )
    bd.commit()
    return {
        **res,
        "costo_extraido_usd": float(res["costo_extraido_usd"]),
        "valor_remanente_anterior_usd": float(res["valor_remanente_anterior_usd"]),
        "valor_remanente_nuevo_usd": float(res["valor_remanente_nuevo_usd"]),
    }


@enrutador.post("/api/cementerio/{equipo_id}/baja")
def endpoint_baja_cementerio(
    equipo_id: int,
    datos: BajaCementerioEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    res = dar_baja_cementerio(bd, equipo_id=equipo_id, motivo=datos.motivo, usuario=usuario)
    bd.commit()
    return {
        **res,
        "merma_contabilizada_usd": float(res["merma_contabilizada_usd"]),
    }


@enrutador.get("/api/recepcion/masiva/compras-pendientes")
def endpoint_listar_compras_pendientes_precarga(
    _usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Devuelve compras y lotes en tránsito pendientes para precarga rápida de la plantilla Excel."""
    items = listar_compras_pendientes_precarga(bd)
    return {"total": len(items), "items": items}


@enrutador.get("/api/recepcion/masiva/plantilla")
def endpoint_descargar_plantilla_recepcion_masiva(
    compra_id: int | None = Query(default=None),
    orden_compra_ref: str | None = Query(default=None),
    cantidad_recibir: int | None = Query(default=None, ge=1, le=2000),
    guia_courier: str | None = Query(default=None),
    flete_total_usd: Decimal | None = Query(default=None, ge=Decimal("0")),
    sku_ram_default: str | None = Query(default=None),
    sku_disco_default: str | None = Query(default=None),
    sku_cargador_default: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """Descarga Plantilla_Recepcion_Masiva_Alfa.xlsx (vacía o precargada desde compra/lote con flete prorrateado)."""
    contenido = generar_plantilla_recepcion_masiva_xlsx(
        bd,
        compra_id=compra_id,
        orden_compra_ref=orden_compra_ref,
        cantidad_recibir=cantidad_recibir,
        guia_courier=guia_courier,
        flete_total_usd=flete_total_usd,
        sku_ram_default=sku_ram_default,
        sku_disco_default=sku_disco_default,
        sku_cargador_default=sku_cargador_default,
    )
    sufijo = f"_{orden_compra_ref.strip()}" if orden_compra_ref else (f"_Compra{compra_id}" if compra_id else "")
    return Response(
        content=contenido,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="Plantilla_Recepcion_Masiva_Alfa{sufijo}.xlsx"'
        },
    )


@enrutador.post("/api/recepcion/masiva/simular")
async def endpoint_simular_recepcion_masiva(
    archivo: UploadFile = File(...),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Auditoría Dry-Run sin escribir en base de datos."""
    contenido = await archivo.read()
    return simular_recepcion_masiva_xlsx(bd, contenido)


@enrutador.post("/api/recepcion/masiva/confirmar", status_code=status.HTTP_201_CREATED)
async def endpoint_confirmar_recepcion_masiva(
    archivo: UploadFile = File(...),
    usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Ejecuta la carga masiva de recepción en una sola transacción atómica (todo o nada)."""
    contenido = await archivo.read()
    return confirmar_recepcion_masiva_xlsx(bd, contenido_bytes=contenido, usuario=usuario)


@enrutador.patch("/api/equipos/{equipo_id}/regularizar-serial")
@enrutador.patch("/api/equipos/{equipo_id}/asignar-serial-real")
def endpoint_regularizar_serial(
    equipo_id: int,
    datos: RegularizarSerialEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_OPERATIVOS_ALMACEN)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Reemplaza el serial provisional (PROV-...) por el serial real definitivo con auditoría."""
    return regularizar_serial_equipo(
        bd,
        equipo_id=equipo_id,
        serial_real=datos.serial_real,
        motivo=datos.motivo,
        usuario=usuario,
    )
