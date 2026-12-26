from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, Usuario
from app.modelos_logistica import (
    ComponenteDanado,
    Equipo,
    EstadoComponenteDanado,
    MovimientoInventario,
    OrigenComponenteDanado,
    TipoMovimientoInventario,
)
def sanear_respuesta_costos(data, _rol=None): return data
from app.rutas.logistica import calcular_stock_componente
from app.rutas.tasas import obtener_fecha_hoy
from app.rutas.ventas import generar_correlativo_corto, obtener_precio_y_costo_articulo
from app.seguridad import obtener_usuario_actual, puede_ver_costos
from app.rutas.administracion import registrar_auditoria as _reg_aud_base
def registrar_auditoria(bd, usuario, modulo, accion, entidad_id, detalle_anterior=None, detalle_nuevo=None):
    _reg_aud_base(bd, usuario, modulo, accion, entidad_id, detalle_anterior or {}, detalle_nuevo or {})

enrutador = APIRouter(prefix="/api/inventario/componentes-danados", tags=["Componentes Dañados"])

ROLES_GESTION_DANADOS: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.LOGISTICA.value,
    RolUsuario.DIRECTOR.value,
    RolUsuario.ENCARGADO_ALMACEN.value,
    RolUsuario.ENCARGADO_TIENDA.value,
    RolUsuario.LIDER.value,
    RolUsuario.LIDER_VENTAS.value,
    RolUsuario.TECNICO.value,
)

ORIGENES_VALIDOS = {e.value for e in OrigenComponenteDanado}
ESTADOS_VALIDOS = {e.value for e in EstadoComponenteDanado}


class ComponenteDanadoCrearEntrada(BaseModel):
    articulo_id: int | None = None
    descripcion: str = Field(default="", max_length=255)
    sucursal_id: int | None = None
    cantidad: int = Field(default=1, ge=1, le=500)
    origen: str = Field(default=OrigenComponenteDanado.STOCK_DANADO.value)
    estado: str = Field(default=EstadoComponenteDanado.PENDIENTE_REVISION.value)
    motivo_falla: str = Field(min_length=3, max_length=500)
    serial_equipo: str = Field(default="", max_length=100)
    documento_ref: str = Field(default="", max_length=80)
    descontar_stock: bool = False
    costo_unitario_usd: Decimal | None = Field(default=None, ge=Decimal("0"))


class ComponenteDanadoActualizarEntrada(BaseModel):
    estado: str | None = None
    observacion_resolucion: str | None = Field(default=None, max_length=500)
    motivo_falla: str | None = Field(default=None, max_length=500)


def _redondear_usd(valor: Decimal | float | int | None) -> float:
    d = Decimal(str(valor or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return float(d)


def _serializar_danado(item: ComponenteDanado, incluir_costos: bool) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": item.id,
        "codigo": item.codigo,
        "articulo_id": item.articulo_id,
        "descripcion": item.descripcion,
        "sku": item.sku,
        "sucursal_id": item.sucursal_id,
        "sucursal_nombre": item.sucursal.nombre if item.sucursal else f"Sucursal #{item.sucursal_id}",
        "cantidad": item.cantidad,
        "origen": item.origen,
        "estado": item.estado,
        "motivo_falla": item.motivo_falla,
        "observacion_resolucion": item.observacion_resolucion,
        "equipo_id": item.equipo_id,
        "serial_equipo": item.serial_equipo,
        "devolucion_id": item.devolucion_id,
        "documento_ref": item.documento_ref,
        "descontado_stock": bool(item.descontado_stock),
        "registrado_por": item.registrado_por.nombre if item.registrado_por else None,
        "actualizado_por": item.actualizado_por.nombre if item.actualizado_por else None,
        "fecha_registro": item.fecha_registro.isoformat() if item.fecha_registro else None,
        "creado_en": item.creado_en.isoformat() if item.creado_en else None,
        "actualizado_en": item.actualizado_en.isoformat() if item.actualizado_en else None,
    }
    if incluir_costos:
        data["costo_unitario_usd"] = _redondear_usd(item.costo_unitario_usd)
        data["costo_total_usd"] = _redondear_usd(item.costo_total_usd)
    return data


def registrar_componente_danado_interno(
    bd: Session,
    *,
    usuario_id: int,
    sucursal_id: int,
    descripcion: str,
    cantidad: int = 1,
    origen: str = OrigenComponenteDanado.GARANTIA.value,
    estado: str = EstadoComponenteDanado.PENDIENTE_REVISION.value,
    motivo_falla: str = "",
    articulo_id: int | None = None,
    sku: str = "",
    equipo_id: int | None = None,
    serial_equipo: str = "",
    devolucion_id: int | None = None,
    documento_ref: str = "",
    descontado_stock: bool = False,
    costo_unitario_usd: Decimal | None = None,
) -> ComponenteDanado:
    """Crea un registro de ComponenteDanado (usable desde Garantías, Taller o Inventario)."""
    fecha_hoy = obtener_fecha_hoy()
    codigo = generar_correlativo_corto(bd, ComponenteDanado, ComponenteDanado.codigo, "DAN")

    desc_final = (descripcion or "").strip()
    sku_final = (sku or "").strip()
    costo_unit = costo_unitario_usd

    if articulo_id is not None:
        art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == articulo_id).first()
        if art is not None:
            if not desc_final:
                desc_final = art.descripcion
            if not sku_final:
                sku_final = art.sku or ""
            if costo_unit is None:
                _, _, costo_ref = obtener_precio_y_costo_articulo(bd, art.id, fecha_hoy)
                costo_unit = Decimal(str(costo_ref or 0))

    if not desc_final:
        desc_final = "Componente / Accesorio Dañado"

    costo_unit_dec = Decimal(str(costo_unit or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    costo_tot_dec = (costo_unit_dec * Decimal(int(cantidad))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    registro = ComponenteDanado(
        codigo=codigo,
        articulo_id=articulo_id,
        descripcion=desc_final,
        sku=sku_final,
        sucursal_id=sucursal_id,
        cantidad=int(cantidad),
        origen=origen if origen in ORIGENES_VALIDOS else OrigenComponenteDanado.STOCK_DANADO.value,
        estado=estado if estado in ESTADOS_VALIDOS else EstadoComponenteDanado.PENDIENTE_REVISION.value,
        motivo_falla=(motivo_falla or "").strip(),
        observacion_resolucion="",
        equipo_id=equipo_id,
        serial_equipo=(serial_equipo or "").strip().upper(),
        devolucion_id=devolucion_id,
        documento_ref=(documento_ref or "").strip(),
        descontado_stock=bool(descontado_stock),
        costo_unitario_usd=costo_unit_dec,
        costo_total_usd=costo_tot_dec,
        registrado_por_id=usuario_id,
        fecha_registro=fecha_hoy,
    )
    bd.add(registro)
    bd.flush()
    return registro


@enrutador.get("")
def listar_componentes_danados(
    origen: str | None = Query(default=None),
    estado: str | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    buscar: str | None = Query(default=None),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    q = (
        bd.query(ComponenteDanado)
        .options(
            joinedload(ComponenteDanado.sucursal),
            joinedload(ComponenteDanado.registrado_por),
            joinedload(ComponenteDanado.actualizado_por),
        )
        .order_by(ComponenteDanado.id.desc())
    )
    if origen and origen in ORIGENES_VALIDOS:
        q = q.filter(ComponenteDanado.origen == origen)
    if estado and estado in ESTADOS_VALIDOS:
        q = q.filter(ComponenteDanado.estado == estado)
    if sucursal_id is not None:
        q = q.filter(ComponenteDanado.sucursal_id == sucursal_id)
    if buscar and buscar.strip():
        pat = f"%{buscar.strip()}%"
        q = q.filter(
            or_(
                ComponenteDanado.codigo.ilike(pat),
                ComponenteDanado.descripcion.ilike(pat),
                ComponenteDanado.sku.ilike(pat),
                ComponenteDanado.serial_equipo.ilike(pat),
                ComponenteDanado.documento_ref.ilike(pat),
                ComponenteDanado.motivo_falla.ilike(pat),
            )
        )

    filas = q.limit(300).all()
    incluir_costos = puede_ver_costos(usuario_actual.rol)

    por_estado: dict[str, int] = {e.value: 0 for e in EstadoComponenteDanado}
    por_origen: dict[str, int] = {o.value: 0 for o in OrigenComponenteDanado}
    total_unidades = 0
    costo_total = Decimal("0")

    for f in filas:
        total_unidades += int(f.cantidad or 0)
        por_estado[f.estado] = por_estado.get(f.estado, 0) + int(f.cantidad or 0)
        por_origen[f.origen] = por_origen.get(f.origen, 0) + int(f.cantidad or 0)
        if f.estado != EstadoComponenteDanado.RESUELTO_PROVEEDOR.value:
            costo_total += Decimal(str(f.costo_total_usd or 0))

    resumen: dict[str, Any] = {
        "total_registros": len(filas),
        "total_unidades": total_unidades,
        "por_estado": por_estado,
        "por_origen": por_origen,
    }
    if incluir_costos:
        resumen["costo_total_activo_usd"] = _redondear_usd(costo_total)

    respuesta = {
        "resumen": resumen,
        "items": [_serializar_danado(f, incluir_costos) for f in filas],
    }
    return sanear_respuesta_costos(respuesta, usuario_actual.rol)


@enrutador.post("", status_code=status.HTTP_201_CREATED)
def crear_componente_danado(
    datos: ComponenteDanadoCrearEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if datos.origen not in ORIGENES_VALIDOS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Origen inválido. Usa: {', '.join(sorted(ORIGENES_VALIDOS))}.",
        )
    if datos.estado not in ESTADOS_VALIDOS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Estado inválido. Usa: {', '.join(sorted(ESTADOS_VALIDOS))}.",
        )

    sucursal_id = datos.sucursal_id or usuario_actual.sucursal_id
    if not sucursal_id:
        primera_suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
        if not primera_suc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Debe especificar una sucursal.")
        sucursal_id = primera_suc.id

    articulo: CatalogoArticulo | None = None
    if datos.articulo_id is not None:
        articulo = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == datos.articulo_id).first()
        if articulo is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artículo de catálogo no encontrado.")
    elif not datos.descripcion.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Debes seleccionar un componente del catálogo o escribir una descripción.",
        )

    equipo_id: int | None = None
    serial_norm = datos.serial_equipo.strip().upper()
    if serial_norm:
        eq = bd.query(Equipo).filter(Equipo.serial == serial_norm).first()
        if eq is not None:
            equipo_id = eq.id

    # Si se descuenta de stock, validar disponibilidad
    descontado = False
    costo_manual = datos.costo_unitario_usd if puede_ver_costos(usuario_actual.rol) else None

    if datos.descontar_stock and articulo is not None:
        stock_disp = calcular_stock_componente(bd, articulo.id, sucursal_id)
        if stock_disp < datos.cantidad:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Stock insuficiente de '{articulo.descripcion}' en esta sucursal (disponible: {stock_disp}).",
            )
        descontado = True

    registro = registrar_componente_danado_interno(
        bd,
        usuario_id=usuario_actual.id,
        sucursal_id=sucursal_id,
        descripcion=datos.descripcion.strip() or (articulo.descripcion if articulo else ""),
        cantidad=datos.cantidad,
        origen=datos.origen,
        estado=datos.estado,
        motivo_falla=datos.motivo_falla,
        articulo_id=articulo.id if articulo else None,
        sku=articulo.sku if articulo else "",
        equipo_id=equipo_id,
        serial_equipo=serial_norm,
        documento_ref=datos.documento_ref,
        descontado_stock=descontado,
        costo_unitario_usd=costo_manual,
    )

    if descontado and articulo is not None:
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.BAJA.value,
                articulo_id=articulo.id,
                equipo_id=equipo_id,
                sucursal_id=sucursal_id,
                cantidad=-datos.cantidad,
                costo_unitario_usd=registro.costo_unitario_usd,
                documento_ref=registro.codigo,
                motivo=f"Baja a Componentes Dañados ({registro.codigo}): {datos.motivo_falla.strip()}",
                usuario_id=usuario_actual.id,
            )
        )

    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="INVENTARIO",
        accion="COMPONENTE_DANADO_CREAR",
        entidad_id=registro.id,
        detalle_nuevo={
            "codigo": registro.codigo,
            "descripcion": registro.descripcion,
            "cantidad": registro.cantidad,
            "origen": registro.origen,
            "estado": registro.estado,
        },
    )
    bd.commit()
    bd.refresh(registro)
    item = (
        bd.query(ComponenteDanado)
        .options(
            joinedload(ComponenteDanado.sucursal),
            joinedload(ComponenteDanado.registrado_por),
            joinedload(ComponenteDanado.actualizado_por),
        )
        .filter(ComponenteDanado.id == registro.id)
        .first()
    )
    incluir_costos = puede_ver_costos(usuario_actual.rol)
    return sanear_respuesta_costos(_serializar_danado(item or registro, incluir_costos), usuario_actual.rol)


@enrutador.patch("/{danado_id}")
def actualizar_componente_danado(
    danado_id: int,
    datos: ComponenteDanadoActualizarEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if usuario_actual.rol not in ROLES_GESTION_DANADOS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo Dirección, Administración o Logística pueden cambiar el estado/destino de un componente dañado.",
        )

    registro = (
        bd.query(ComponenteDanado)
        .options(
            joinedload(ComponenteDanado.sucursal),
            joinedload(ComponenteDanado.registrado_por),
            joinedload(ComponenteDanado.actualizado_por),
        )
        .filter(ComponenteDanado.id == danado_id)
        .first()
    )
    if registro is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Registro no encontrado.")

    estado_anterior = registro.estado
    if datos.estado is not None:
        if datos.estado not in ESTADOS_VALIDOS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Estado inválido. Usa: {', '.join(sorted(ESTADOS_VALIDOS))}.",
            )
        registro.estado = datos.estado

    if datos.observacion_resolucion is not None:
        registro.observacion_resolucion = datos.observacion_resolucion.strip()
    if datos.motivo_falla is not None and datos.motivo_falla.strip():
        registro.motivo_falla = datos.motivo_falla.strip()

    registro.actualizado_por_id = usuario_actual.id
    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="INVENTARIO",
        accion="COMPONENTE_DANADO_ACTUALIZAR",
        entidad_id=registro.id,
        detalle_anterior={"estado": estado_anterior},
        detalle_nuevo={
            "codigo": registro.codigo,
            "estado": registro.estado,
            "observacion_resolucion": registro.observacion_resolucion,
        },
    )
    bd.commit()
    bd.refresh(registro)
    incluir_costos = puede_ver_costos(usuario_actual.rol)
    return sanear_respuesta_costos(_serializar_danado(registro, incluir_costos), usuario_actual.rol)


@enrutador.delete("/{danado_id}")
def eliminar_componente_danado(
    danado_id: int,
    revertir_stock: bool = Query(default=False),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if usuario_actual.rol not in (RolUsuario.DIRECCION.value, RolUsuario.ADMINISTRACION.value):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo Dirección o Administración pueden eliminar registros de componentes dañados.",
        )

    registro = bd.query(ComponenteDanado).filter(ComponenteDanado.id == danado_id).first()
    if registro is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Registro no encontrado.")

    if revertir_stock and registro.descontado_stock and registro.articulo_id is not None:
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                articulo_id=registro.articulo_id,
                equipo_id=registro.equipo_id,
                sucursal_id=registro.sucursal_id,
                cantidad=registro.cantidad,
                costo_unitario_usd=registro.costo_unitario_usd,
                documento_ref=registro.codigo,
                motivo=f"Reversión por eliminación de componente dañado ({registro.codigo})",
                usuario_id=usuario_actual.id,
            )
        )

    codigo = registro.codigo
    bd.delete(registro)
    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="INVENTARIO",
        accion="COMPONENTE_DANADO_ELIMINAR",
        entidad_id=danado_id,
        detalle_anterior={"codigo": codigo, "revertir_stock": revertir_stock},
    )
    bd.commit()
    return {"ok": True, "codigo": codigo}



class ComponenteDanadoTrasladoEntrada(BaseModel):
    sucursal_destino_id: int | None = None
    motivo: str = Field(default="", max_length=300)


class ComponenteDanadoReemplazoTiendaEntrada(BaseModel):
    sucursal_id: int | None = None
    articulo_id: int
    cantidad: int = Field(default=1, ge=1, le=50)
    motivo_falla: str = Field(min_length=3, max_length=500)
    serial_equipo: str = Field(default="", max_length=100)
    origen: str = Field(default=OrigenComponenteDanado.STOCK_DANADO.value)


ROLES_OPERACION_TIENDA_DANADOS: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.DIRECTOR.value,
    RolUsuario.LOGISTICA.value,
    RolUsuario.ENCARGADO_ALMACEN.value,
    RolUsuario.ENCARGADO_TIENDA.value,
    RolUsuario.LIDER.value,
    RolUsuario.LIDER_VENTAS.value,
    RolUsuario.ASESORA.value,
    RolUsuario.TECNICO.value,
)


@enrutador.post("/reemplazar-en-tienda", status_code=status.HTTP_201_CREATED)
def reemplazar_componente_en_tienda(
    datos: ComponenteDanadoReemplazoTiendaEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Reemplaza un componente dañado en tienda (ALFA / INFOT / Guaparo):
    1) Descuenta el componente sano del stock de esa sucursal (Kardex + Stock Ponderado).
    2) Registra el componente dañado en Cuarentena/Dañados de la tienda (listo para trasladar a Guaparo).
    3) Registra asiento contable balanceado (1.1.05.02 vs 1.1.05.01) manteniendo Balance $0.00.
    """
    from app.modelos_contabilidad import AsientoContable, AsientoDetalle, PlanCuenta
    from app.modelos_logistica import StockComponentePonderado

    if usuario_actual.rol not in ROLES_OPERACION_TIENDA_DANADOS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tienes permiso para realizar cambios de componentes dañados.",
        )

    sucursal_id = datos.sucursal_id or usuario_actual.sucursal_id
    if sucursal_id is None:
        suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
        if suc is None:
            raise HTTPException(status_code=400, detail="No hay sucursales registradas.")
        sucursal_id = suc.id
    sucursal = bd.query(Sucursal).filter(Sucursal.id == sucursal_id).first()
    if sucursal is None:
        raise HTTPException(status_code=404, detail="La sucursal indicada no existe.")

    articulo = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == datos.articulo_id).first()
    if articulo is None:
        raise HTTPException(status_code=404, detail="El componente/artículo seleccionado no existe.")

    stock_disp = calcular_stock_componente(bd, articulo.id, sucursal_id)
    if stock_disp < datos.cantidad:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Stock insuficiente de '{articulo.sku}' en {sucursal.nombre} "
                f"(disponible: {stock_disp}, requerido: {datos.cantidad})."
            ),
        )

    equipo_id: int | None = None
    serial_norm = (datos.serial_equipo or "").strip().upper()
    if serial_norm:
        eq = bd.query(Equipo).filter(Equipo.serial == serial_norm).first()
        if eq is not None:
            equipo_id = eq.id

    fecha_hoy = obtener_fecha_hoy()
    st_pond = (
        bd.query(StockComponentePonderado)
        .filter(
            StockComponentePonderado.articulo_id == articulo.id,
            StockComponentePonderado.sucursal_id == sucursal_id,
            StockComponentePonderado.sub_almacen == "COMPONENTES",
        )
        .first()
    )
    if st_pond and Decimal(str(st_pond.costo_promedio_usd or 0)) > 0:
        costo_unit = Decimal(str(st_pond.costo_promedio_usd)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    else:
        _, _, costo_ref = obtener_precio_y_costo_articulo(bd, articulo.id, fecha_hoy)
        costo_unit = Decimal(str(costo_ref or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    registro = registrar_componente_danado_interno(
        bd,
        usuario_id=usuario_actual.id,
        sucursal_id=sucursal_id,
        descripcion=articulo.descripcion,
        cantidad=datos.cantidad,
        origen=datos.origen if datos.origen in ORIGENES_VALIDOS else OrigenComponenteDanado.STOCK_DANADO.value,
        estado=EstadoComponenteDanado.PENDIENTE_REVISION.value,
        motivo_falla=datos.motivo_falla,
        articulo_id=articulo.id,
        sku=articulo.sku or "",
        equipo_id=equipo_id,
        serial_equipo=serial_norm,
        documento_ref=f"CAMBIO-TIENDA-{sucursal.id}",
        descontado_stock=True,
        costo_unitario_usd=costo_unit,
    )

    # 1) Descontar componente sano del Kardex de la tienda
    bd.add(
        MovimientoInventario(
            tipo=TipoMovimientoInventario.AJUSTE_NEGATIVO.value,
            articulo_id=articulo.id,
            equipo_id=equipo_id,
            sucursal_id=sucursal_id,
            cantidad=-int(datos.cantidad),
            costo_unitario_usd=costo_unit,
            documento_ref=registro.codigo,
            motivo=(
                f"Cambio de componente dañado en {sucursal.nombre} ({registro.codigo})"
                + (f" · Serial {serial_norm}" if serial_norm else "")
            ),
            usuario_id=usuario_actual.id,
        )
    )

    # 2) Sincronizar StockComponentePonderado de la tienda
    if st_pond is not None:
        nueva_cant = max(0, int(st_pond.cantidad or 0) - int(datos.cantidad))
        st_pond.cantidad = nueva_cant
        st_pond.valor_total_usd = (
            Decimal(nueva_cant) * Decimal(str(st_pond.costo_promedio_usd or costo_unit))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    # 3) Asiento contable balanceado (1.1.05.02 Dañados vs 1.1.05.01 Componentes)
    costo_total = (costo_unit * Decimal(int(datos.cantidad))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if costo_total > Decimal("0.00"):
        cta_debe = (
            bd.query(PlanCuenta)
            .filter(PlanCuenta.codigo.in_(["1.1.05.02", "5.1.02", "5.1.01"]))
            .order_by(PlanCuenta.codigo.asc())
            .first()
        )
        cta_haber = (
            bd.query(PlanCuenta)
            .filter(PlanCuenta.codigo.in_(["1.1.05.01", "1.1.05"]))
            .order_by(PlanCuenta.codigo.desc())
            .first()
        )
        if cta_debe is not None and cta_haber is not None:
            asiento = AsientoContable(
                fecha=fecha_hoy,
                descripcion=(
                    f"Cambio componente dañado en {sucursal.nombre}: {articulo.sku} x{datos.cantidad} ({registro.codigo})"
                )[:255],
                origen_tipo="COMPONENTE_DANADO",
                origen_id=str(registro.id),
                estado="CONTABILIZADO",
                creado_por=usuario_actual.nombre,
            )
            bd.add(asiento)
            bd.flush()
            bd.add(
                AsientoDetalle(
                    asiento_id=asiento.id,
                    cuenta_contable_id=cta_debe.id,
                    debe_usd=costo_total,
                    haber_usd=Decimal("0.00"),
                    moneda_origen="USD",
                    monto_origen=costo_total,
                    nota=f"Ingreso componente dañado {articulo.sku} ({registro.codigo})",
                )
            )
            bd.add(
                AsientoDetalle(
                    asiento_id=asiento.id,
                    cuenta_contable_id=cta_haber.id,
                    debe_usd=Decimal("0.00"),
                    haber_usd=costo_total,
                    moneda_origen="USD",
                    monto_origen=costo_total,
                    nota=f"Salida componente sano {articulo.sku} en {sucursal.nombre}",
                )
            )

    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="INVENTARIO",
        accion="COMPONENTE_DANADO_REEMPLAZO_TIENDA",
        entidad_id=registro.id,
        detalle_nuevo={
            "codigo": registro.codigo,
            "sku": articulo.sku,
            "cantidad": datos.cantidad,
            "sucursal": sucursal.nombre,
            "serial_equipo": serial_norm,
        },
    )
    bd.commit()
    registro_ref = (
        bd.query(ComponenteDanado)
        .options(
            joinedload(ComponenteDanado.sucursal),
            joinedload(ComponenteDanado.registrado_por),
            joinedload(ComponenteDanado.actualizado_por),
        )
        .filter(ComponenteDanado.id == registro.id)
        .first()
    )
    incluir_costos = puede_ver_costos(usuario_actual.rol)
    return sanear_respuesta_costos(_serializar_danado(registro_ref or registro, incluir_costos), usuario_actual.rol)


@enrutador.post("/{danado_id}/trasladar")
def trasladar_componente_danado(
    danado_id: int,
    datos: ComponenteDanadoTrasladoEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Traslada un componente dañado desde su sede actual (ej. ALFA o INFOT) hacia Almacén Guaparo Norte u otra sede."""
    if usuario_actual.rol not in ROLES_OPERACION_TIENDA_DANADOS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tienes permiso para trasladar componentes dañados.",
        )

    registro = (
        bd.query(ComponenteDanado)
        .options(
            joinedload(ComponenteDanado.sucursal),
            joinedload(ComponenteDanado.registrado_por),
            joinedload(ComponenteDanado.actualizado_por),
        )
        .filter(ComponenteDanado.id == danado_id)
        .first()
    )
    if registro is None:
        raise HTTPException(status_code=404, detail="Registro de componente dañado no encontrado.")

    destino: Sucursal | None = None
    if datos.sucursal_destino_id is not None:
        destino = bd.query(Sucursal).filter(Sucursal.id == datos.sucursal_destino_id).first()
    else:
        destino = (
            bd.query(Sucursal)
            .filter(
                or_(
                    Sucursal.nombre.ilike("%Guaparo%"),
                    Sucursal.nombre.ilike("%Almac%"),
                    Sucursal.nombre.ilike("%Dep%"),
                )
            )
            .order_by(Sucursal.id.asc())
            .first()
        )
    if destino is None:
        raise HTTPException(status_code=404, detail="Almacén de destino no encontrado.")
    if destino.id == registro.sucursal_id:
        raise HTTPException(
            status_code=400,
            detail=f"El componente '{registro.codigo}' ya se encuentra en '{destino.nombre}'.",
        )

    origen_id_prev = registro.sucursal_id
    origen_nombre = registro.sucursal.nombre if registro.sucursal else f"Sucursal #{registro.sucursal_id}"
    hoy_str = obtener_fecha_hoy().isoformat()
    traza = (
        f"[{hoy_str}] Trasladado: {origen_nombre} → {destino.nombre}"
        + (f" ({datos.motivo.strip()})" if datos.motivo.strip() else "")
    )
    registro.sucursal_id = destino.id
    registro.observacion_resolucion = (
        f"{registro.observacion_resolucion} | {traza}".strip(" |")
        if registro.observacion_resolucion
        else traza
    )
    registro.actualizado_por_id = usuario_actual.id

    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="INVENTARIO",
        accion="COMPONENTE_DANADO_TRASLADO",
        entidad_id=registro.id,
        detalle_anterior={"sucursal_id": origen_id_prev, "sucursal_origen": origen_nombre},
        detalle_nuevo={"codigo": registro.codigo, "sucursal_destino_id": destino.id, "sucursal_destino": destino.nombre},
    )
    bd.commit()
    registro_ref = (
        bd.query(ComponenteDanado)
        .options(
            joinedload(ComponenteDanado.sucursal),
            joinedload(ComponenteDanado.registrado_por),
            joinedload(ComponenteDanado.actualizado_por),
        )
        .filter(ComponenteDanado.id == registro.id)
        .first()
    )
    incluir_costos = puede_ver_costos(usuario_actual.rol)
    return sanear_respuesta_costos(_serializar_danado(registro_ref or registro, incluir_costos), usuario_actual.rol)
