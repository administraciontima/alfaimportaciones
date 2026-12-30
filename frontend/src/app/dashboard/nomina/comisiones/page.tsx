"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  Calendar,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  FileSpreadsheet,
  Users,
  Wallet,
  Wrench,
  X,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import {
  descargarPdfApi,
  ErrorApi,
  esInstrumentoLiquido,
  esRolAdministrativo,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";
import type { UsuarioOperativo } from "@/tipos/finanzas";

interface FilaAsesor {
  asesor_id: number;
  nombre: string;
  sucursal: string;
  operaciones: number;
  comision_ventas_usd: number;
  comision_servicio_tecnico_usd: number;
  total_a_pagar_usd: number;
  pendiente_usd: number;
  pagado_usd: number;
  estado_pago: string;
}

interface FilaTecnico {
  tecnico_id: number;
  nombre: string;
  sucursal: string;
  operaciones: number;
  comision_servicio_tecnico_usd: number;
  comision_preparacion_usd: number;
  comision_ventas_usd: number;
  total_a_pagar_usd: number;
  pendiente_usd: number;
  pagado_usd: number;
  estado_pago: string;
}

interface DetalleQuincena {
  origen_tipo: string;
  origen_id: number;
  tipo: "VENTA" | "SERVICIO_TECNICO" | "PREPARACION" | string;
  fecha: string;
  codigo: string;
  cliente_equipo: string;
  sucursal: string;
  empleado_id: number;
  empleado_nombre: string;
  monto_cobrado_usd: number;
  base_precio_promo_usd: number;
  es_promo_referencial?: boolean;
  porcentaje: number;
  comision_usd: number;
  estado_pago: string;
}

interface RespuestaAsesores {
  fecha_desde: string;
  fecha_hasta: string;
  nota_regla_promo: string;
  resumen: {
    total_a_pagar_usd: number;
    subtotal_ventas_usd: number;
    subtotal_servicio_tecnico_usd: number;
    cantidad_operaciones: number;
    cantidad_asesores: number;
  };
  por_asesor: FilaAsesor[];
  detalle: DetalleQuincena[];
}

interface RespuestaTecnicos {
  fecha_desde: string;
  fecha_hasta: string;
  nota_regla_promo: string;
  tarifa_preparacion_usd?: number;
  equipos_con_tarifa_cero?: number;
  advertencias?: string[];
  resumen: {
    total_a_pagar_usd: number;
    subtotal_servicio_tecnico_usd: number;
    subtotal_preparacion_usd: number;
    subtotal_ventas_usd: number;
    cantidad_operaciones: number;
    cantidad_tecnicos: number;
  };
  por_tecnico: FilaTecnico[];
  detalle: DetalleQuincena[];
}

interface InstrumentoSimple {
  id: number;
  nombre: string;
  moneda: string;
  activo?: boolean;
  es_liquido?: boolean;
  activo_tesoreria?: boolean;
}

function isoDate(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function obtenerRangoQuincena(
  modo: "q1" | "q2" | "anterior"
): { desde: string; hasta: string } {
  const hoy = new Date();
  const y = hoy.getFullYear();
  const m = hoy.getMonth();
  if (modo === "q1") {
    return { desde: isoDate(new Date(y, m, 1)), hasta: isoDate(new Date(y, m, 15)) };
  }
  if (modo === "q2") {
    return { desde: isoDate(new Date(y, m, 16)), hasta: isoDate(new Date(y, m + 1, 0)) };
  }
  if (hoy.getDate() <= 15) {
    return { desde: isoDate(new Date(y, m - 1, 16)), hasta: isoDate(new Date(y, m, 0)) };
  }
  return { desde: isoDate(new Date(y, m, 1)), hasta: isoDate(new Date(y, m, 15)) };
}

export default function PaginaComisionesQuincenalesUnificadas() {
  const { usuario } = usarSesion();
  const esAdminODirector = Boolean(
    usuario &&
      (esRolAdministrativo(usuario.rol) ||
        ["DIRECTOR", "ADMIN"].includes(String(usuario.rol)))
  );

  const hoy = useMemo(() => new Date(), []);
  const modoIni: "q1" | "q2" = hoy.getDate() <= 15 ? "q1" : "q2";
  const rangoIni = useMemo(() => obtenerRangoQuincena(modoIni), [modoIni]);

  const [tab, setTab] = useState<"ASESORES" | "TECNICOS">("ASESORES");
  const [atajo, setAtajo] = useState<"q1" | "q2" | "anterior" | "custom">(modoIni);
  const [fechaDesde, setFechaDesde] = useState(rangoIni.desde);
  const [fechaHasta, setFechaHasta] = useState(rangoIni.hasta);
  const [estadoPago, setEstadoPago] = useState<"PENDIENTE_PAGO" | "PAGADA" | "TODAS">("PENDIENTE_PAGO");
  const [sucursalId, setSucursalId] = useState("");
  const [asesorId, setAsesorId] = useState("");
  const [tecnicoId, setTecnicoId] = useState("");

  const [personal, setPersonal] = useState<UsuarioOperativo[]>([]);
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [instrumentos, setInstrumentos] = useState<InstrumentoSimple[]>([]);

  const [repAsesores, setRepAsesores] = useState<RespuestaAsesores | null>(null);
  const [repTecnicos, setRepTecnicos] = useState<RespuestaTecnicos | null>(null);
  const [expandidos, setExpandidos] = useState<Record<number, boolean>>({});
  const [cargando, setCargando] = useState(true);
  const [descargando, setDescargando] = useState(false);
  const [tarifaPrepInput, setTarifaPrepInput] = useState("1.00");
  const [guardandoTarifa, setGuardandoTarifa] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Modal liquidar pago
  const [modalPago, setModalPago] = useState(false);
  const [empObjetivo, setEmpObjetivo] = useState<{ id: number; nombre: string; monto: number } | null>(null);
  const [cajaOrigenId, setCajaOrigenId] = useState("");
  const [fechaPago, setFechaPago] = useState(isoDate(new Date()));
  const [referencia, setReferencia] = useState("");
  const [observaciones, setObservaciones] = useState("");
  const [pagando, setPagando] = useState(false);

  useEffect(() => {
    Promise.all([
      solicitarApi<UsuarioOperativo[]>("/api/usuarios/operativos").catch(() => []),
      solicitarApi<Sucursal[]>("/api/sucursales").catch(() => []),
      solicitarApi<InstrumentoSimple[]>("/api/finanzas/instrumentos").catch(() => []),
    ]).then(([per, suc, inst]) => {
      setPersonal(per);
      setSucursales(suc);
      const liq = inst.filter((i) => esInstrumentoLiquido(i));
      setInstrumentos(liq);
      if (liq.length > 0) setCajaOrigenId(String(liq[0].id));
    });
  }, []);

  const cargarDatos = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const params = new URLSearchParams({
        fecha_desde: fechaDesde,
        fecha_hasta: fechaHasta,
        estado_pago: estadoPago,
      });
      if (sucursalId) params.set("sucursal_id", sucursalId);

      if (tab === "ASESORES") {
        if (asesorId) params.set("asesor_id", asesorId);
        const res = await solicitarApi<RespuestaAsesores>(
          `/api/comisiones/quincenal/asesores?${params.toString()}`
        );
        setRepAsesores(res);
      } else {
        if (tecnicoId) params.set("tecnico_id", tecnicoId);
        const res = await solicitarApi<RespuestaTecnicos>(
          `/api/comisiones/quincenal/tecnicos?${params.toString()}`
        );
        setRepTecnicos(res);
        if (typeof res.tarifa_preparacion_usd === "number") {
          setTarifaPrepInput(res.tarifa_preparacion_usd.toFixed(2));
        }
      }
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el reporte quincenal de comisiones."
      );
    } finally {
      setCargando(false);
    }
  }, [tab, fechaDesde, fechaHasta, estadoPago, sucursalId, asesorId, tecnicoId]);

  useEffect(() => {
    void cargarDatos();
  }, [cargarDatos]);

  const seleccionarQuincena = (modo: "q1" | "q2" | "anterior") => {
    const r = obtenerRangoQuincena(modo);
    setFechaDesde(r.desde);
    setFechaHasta(r.hasta);
    setAtajo(modo);
  };

  const asesoresOpciones = useMemo(
    () => personal.filter((p) => p.rol !== "TECNICO"),
    [personal]
  );
  const tecnicosOpciones = useMemo(
    () => personal.filter((p) => p.rol === "TECNICO"),
    [personal]
  );

  const detallePorEmpleado = useMemo(() => {
    const lista =
      tab === "ASESORES"
        ? repAsesores?.detalle ?? []
        : repTecnicos?.detalle ?? [];
    const mapa: Record<number, DetalleQuincena[]> = {};
    for (const d of lista) {
      if (!mapa[d.empleado_id]) mapa[d.empleado_id] = [];
      mapa[d.empleado_id].push(d);
    }
    return mapa;
  }, [tab, repAsesores, repTecnicos]);

  const guardarTarifaPreparacion = async () => {
    const val = Number(tarifaPrepInput);
    if (Number.isNaN(val) || val < 0) {
      setError("Ingresa una tarifa por preparación válida (>= 0).");
      return;
    }
    setGuardandoTarifa(true);
    setError(null);
    setExito(null);
    try {
      await solicitarApi("/api/comisiones/quincenal/tarifa-preparacion", {
        method: "PUT",
        body: JSON.stringify({ tarifa_preparacion_usd: val }),
      });
      setExito(`Tarifa por preparación actualizada a ${formatearUsd(val)}.`);
      await cargarDatos();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo actualizar la tarifa por preparación."
      );
    } finally {
      setGuardandoTarifa(false);
    }
  };

  const descargarExcel = async () => {
    setDescargando(true);
    setError(null);
    try {
      const params = new URLSearchParams({
        tipo: tab,
        fecha_desde: fechaDesde,
        fecha_hasta: fechaHasta,
        estado_pago: estadoPago,
      });
      const empId = tab === "ASESORES" ? asesorId : tecnicoId;
      if (empId) params.set("empleado_id", empId);
      if (sucursalId) params.set("sucursal_id", sucursalId);

      await descargarPdfApi(
        `/api/comisiones/quincenal/exportar-excel?${params.toString()}`,
        `Comisiones_Quincenal_${tab}_${fechaDesde}_a_${fechaHasta}.xlsx`
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo descargar el Excel de comisiones."
      );
    } finally {
      setDescargando(false);
    }
  };

  const abrirModalPago = (emp: { id: number; nombre: string; monto: number } | null) => {
    setEmpObjetivo(emp);
    setReferencia("");
    setObservaciones("");
    setFechaPago(isoDate(new Date()));
    setModalPago(true);
  };

  const confirmarPago = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setPagando(true);
    setError(null);
    setExito(null);
    try {
      const payload: Record<string, unknown> = {
        tipo: tab,
        fecha_desde: fechaDesde,
        fecha_hasta: fechaHasta,
        fecha_pago: fechaPago,
        referencia: referencia.trim(),
        observaciones: observaciones.trim(),
      };
      if (empObjetivo) {
        payload.empleado_id = empObjetivo.id;
      } else {
        const empSel = tab === "ASESORES" ? asesorId : tecnicoId;
        if (empSel) payload.empleado_id = Number(empSel);
      }
      if (sucursalId) payload.sucursal_id = Number(sucursalId);
      if (cajaOrigenId) payload.caja_origen_id = Number(cajaOrigenId);

      const resp = await solicitarApi<{
        codigo_lote: string;
        monto_total_usd: number;
        cantidad_operaciones_pagadas: number;
      }>("/api/comisiones/quincenal/marcar-pagadas", {
        method: "POST",
        body: JSON.stringify(payload),
      });

      setModalPago(false);
      setExito(
        `Liquidación ${resp.codigo_lote} registrada por ${formatearUsd(
          resp.monto_total_usd
        )} (${resp.cantidad_operaciones_pagadas} operación(es)). Balance cuadrado en $0.00.`
      );
      await cargarDatos();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar el pago de comisiones."
      );
    } finally {
      setPagando(false);
    }
  };

  const totalActual =
    tab === "ASESORES"
      ? repAsesores?.resumen.total_a_pagar_usd ?? 0
      : repTecnicos?.resumen.total_a_pagar_usd ?? 0;

  return (
    <div className="space-y-6">
      {/* Cabecera */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-black text-[#000814]">
            Comisiones Quincenales (Asesores y Técnicos)
          </h2>
          <p className="text-sm text-slate-500">
            <span className="font-semibold text-[#003566]">
              Todas las comisiones de ventas y servicio técnico se liquidan sobre Precio Promo.
            </span>
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={descargando}
            onClick={() => void descargarExcel()}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-60 text-white text-xs font-bold cursor-pointer"
          >
            <FileSpreadsheet className="w-4 h-4" />
            Descargar Excel ({tab === "ASESORES" ? "Asesores" : "Técnicos"})
          </button>

          {esAdminODirector && totalActual > 0 && estadoPago !== "PAGADA" && (
            <button
              type="button"
              onClick={() => abrirModalPago(null)}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold cursor-pointer"
            >
              <Wallet className="w-4 h-4" />
              Marcar Quincena Pagada
            </button>
          )}
        </div>
      </div>

      {/* 2 Pestañas Principales: Asesores | Técnicos */}
      <div className="flex gap-2 border-b border-slate-200 pb-2">
        <button
          type="button"
          onClick={() => {
            setTab("ASESORES");
            setExpandidos({});
          }}
          className={`inline-flex items-center gap-2 px-5 py-2.5 rounded-xl text-sm font-bold cursor-pointer transition-colors ${
            tab === "ASESORES"
              ? "bg-[#003566] text-white shadow-xs"
              : "bg-white border border-slate-200 text-slate-700 hover:bg-slate-50"
          }`}
        >
          <Users className="w-4 h-4" />
          Asesores
        </button>
        <button
          type="button"
          onClick={() => {
            setTab("TECNICOS");
            setExpandidos({});
          }}
          className={`inline-flex items-center gap-2 px-5 py-2.5 rounded-xl text-sm font-bold cursor-pointer transition-colors ${
            tab === "TECNICOS"
              ? "bg-[#003566] text-white shadow-xs"
              : "bg-white border border-slate-200 text-slate-700 hover:bg-slate-50"
          }`}
        >
          <Wrench className="w-4 h-4" />
          Técnicos
        </button>
      </div>

      {error && (
        <div className="flex items-center gap-2.5 p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2.5 p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-sm text-emerald-700">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {/* Selector rápido de Quincena + Filtros */}
      <div className="bg-white rounded-2xl border border-slate-200 p-4 space-y-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-xs font-bold text-slate-500 mr-1 inline-flex items-center gap-1">
              <Calendar className="w-3.5 h-3.5 text-[#003566]" />
              Quincena:
            </span>
            {(
              [
                ["q1", "1ra Quincena (1-15)"],
                ["q2", "2da Quincena (16-Fin)"],
                ["anterior", "Quincena Anterior"],
              ] as const
            ).map(([k, lbl]) => (
              <button
                key={k}
                type="button"
                onClick={() => seleccionarQuincena(k)}
                className={`px-3 py-1.5 rounded-lg text-xs font-bold cursor-pointer ${
                  atajo === k
                    ? "bg-[#003566] text-white"
                    : "bg-slate-100 text-slate-700 hover:bg-[#EDF3FA]"
                }`}
              >
                {lbl}
              </button>
            ))}
            <button
              type="button"
              onClick={() => setAtajo("custom")}
              className={`px-3 py-1.5 rounded-lg text-xs font-bold cursor-pointer ${
                atajo === "custom"
                  ? "bg-[#003566] text-white"
                  : "bg-slate-100 text-slate-700 hover:bg-[#EDF3FA]"
              }`}
            >
              Rango Personalizado
            </button>
          </div>

          <div className="inline-flex rounded-xl bg-slate-100 p-1 border border-slate-200">
            {(
              [
                ["PENDIENTE_PAGO", "Pendientes"],
                ["PAGADA", "Pagadas"],
                ["TODAS", "Todas"],
              ] as const
            ).map(([est, lbl]) => (
              <button
                key={est}
                type="button"
                onClick={() => setEstadoPago(est)}
                className={`px-3 py-1 rounded-lg text-xs font-bold cursor-pointer ${
                  estadoPago === est
                    ? est === "PENDIENTE_PAGO"
                      ? "bg-amber-500 text-white"
                      : est === "PAGADA"
                      ? "bg-emerald-600 text-white"
                      : "bg-[#003566] text-white"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                {lbl}
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          <div>
            <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
              Desde
            </label>
            <input
              type="date"
              value={fechaDesde}
              onChange={(e) => {
                setFechaDesde(e.target.value);
                setAtajo("custom");
              }}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-semibold bg-white"
            />
          </div>
          <div>
            <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
              Hasta
            </label>
            <input
              type="date"
              value={fechaHasta}
              onChange={(e) => {
                setFechaHasta(e.target.value);
                setAtajo("custom");
              }}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-semibold bg-white"
            />
          </div>
          <div>
            <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
              {tab === "ASESORES" ? "Filtrar por Asesor" : "Filtrar por Técnico"}
            </label>
            {tab === "ASESORES" ? (
              <select
                value={asesorId}
                onChange={(e) => setAsesorId(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-semibold bg-white"
              >
                <option value="">Todos los asesores</option>
                {asesoresOpciones.map((p) => (
                  <option key={p.id} value={String(p.id)}>
                    {p.nombre} ({p.rol})
                  </option>
                ))}
              </select>
            ) : (
              <select
                value={tecnicoId}
                onChange={(e) => setTecnicoId(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-semibold bg-white"
              >
                <option value="">Todos los técnicos</option>
                {tecnicosOpciones.map((p) => (
                  <option key={p.id} value={String(p.id)}>
                    {p.nombre}
                  </option>
                ))}
              </select>
            )}
          </div>
          <div>
            <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
              Sucursal
            </label>
            <select
              value={sucursalId}
              onChange={(e) => setSucursalId(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-semibold bg-white"
            >
              <option value="">Todas las sucursales</option>
              {sucursales.map((s) => (
                <option key={s.id} value={String(s.id)}>
                  {s.nombre}
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>

      {/* KPIs */}
      {tab === "ASESORES" && repAsesores && (
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div className="bg-gradient-to-br from-[#003566] to-[#001D3D] p-5 rounded-2xl text-white">
            <p className="text-xs font-bold uppercase text-sky-200">
              Total a Pagar Asesores
            </p>
            <p className="text-2xl font-black mt-1">
              {formatearUsd(repAsesores.resumen.total_a_pagar_usd)}
            </p>
          </div>
          <div className="bg-white p-5 rounded-2xl border border-slate-200">
            <p className="text-xs font-bold uppercase text-slate-500">
              Comisión Ventas (Precio Promo)
            </p>
            <p className="text-2xl font-black text-slate-900 mt-1">
              {formatearUsd(repAsesores.resumen.subtotal_ventas_usd)}
            </p>
          </div>
          <div className="bg-white p-5 rounded-2xl border border-slate-200">
            <p className="text-xs font-bold uppercase text-slate-500">
              Comisión Servicio Técnico
            </p>
            <p className="text-2xl font-black text-sky-700 mt-1">
              {formatearUsd(repAsesores.resumen.subtotal_servicio_tecnico_usd)}
            </p>
          </div>
        </div>
      )}

      {tab === "TECNICOS" && repTecnicos && (
        <>
          {esAdminODirector && (
            <div className="bg-white rounded-2xl border border-slate-200 px-4 py-3 flex flex-wrap items-center justify-between gap-3">
              <div className="text-xs text-slate-600">
                <span className="font-bold text-[#000814]">
                  Tarifa por Preparación de Equipo (USD):
                </span>{" "}
                se aplica a cada laptop finalizada a Producto Terminado sin tarifa fija previa.
              </div>
              <div className="flex items-center gap-2">
                <input
                  type="number"
                  step="0.25"
                  min="0"
                  value={tarifaPrepInput}
                  onChange={(e) => setTarifaPrepInput(e.target.value)}
                  className="w-24 px-3 py-1.5 rounded-xl border border-slate-300 text-xs font-bold text-right bg-white"
                />
                <button
                  type="button"
                  disabled={guardandoTarifa}
                  onClick={() => void guardarTarifaPreparacion()}
                  className="px-3 py-1.5 rounded-xl bg-[#003566] hover:bg-[#001D3D] disabled:opacity-60 text-white text-xs font-bold cursor-pointer"
                >
                  {guardandoTarifa ? "Guardando..." : "Guardar Tarifa"}
                </button>
              </div>
            </div>
          )}

          {repTecnicos.advertencias && repTecnicos.advertencias.length > 0 && (
            <div className="flex items-start gap-2.5 p-4 rounded-xl bg-amber-50 border border-amber-300 text-sm text-amber-900">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5 text-amber-700" />
              <div className="space-y-1">
                {repTecnicos.advertencias.map((adv, idx) => (
                  <p key={idx} className="font-semibold text-xs">
                    {adv}
                  </p>
                ))}
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="bg-gradient-to-br from-[#003566] to-[#001D3D] p-5 rounded-2xl text-white">
            <p className="text-xs font-bold uppercase text-sky-200">
              Total a Pagar Técnicos
            </p>
            <p className="text-2xl font-black mt-1">
              {formatearUsd(repTecnicos.resumen.total_a_pagar_usd)}
            </p>
          </div>
          <div className="bg-white p-5 rounded-2xl border border-slate-200">
            <p className="text-xs font-bold uppercase text-sky-700">
              Servicio Técnico (50% Promo)
            </p>
            <p className="text-2xl font-black text-slate-900 mt-1">
              {formatearUsd(repTecnicos.resumen.subtotal_servicio_tecnico_usd)}
            </p>
          </div>
          <div className="bg-white p-5 rounded-2xl border border-slate-200">
            <p className="text-xs font-bold uppercase text-amber-700">
              Preparación de Equipos
            </p>
            <p className="text-2xl font-black text-slate-900 mt-1">
              {formatearUsd(repTecnicos.resumen.subtotal_preparacion_usd)}
            </p>
          </div>
          <div className="bg-white p-5 rounded-2xl border border-slate-200">
            <p className="text-xs font-bold uppercase text-emerald-700">
              Ventas Cerradas (Promo)
            </p>
            <p className="text-2xl font-black text-slate-900 mt-1">
              {formatearUsd(repTecnicos.resumen.subtotal_ventas_usd)}
            </p>
          </div>
          </div>
        </>
      )}

      {/* Tabla Consolidada */}
      <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
        {cargando ? (
          <div className="p-6 space-y-3">
            {[1, 2, 3].map((i) => (
              <div key={i} className="h-12 rounded-xl bg-slate-100 animate-pulse" />
            ))}
          </div>
        ) : tab === "ASESORES" ? (
          !repAsesores || repAsesores.por_asesor.length === 0 ? (
            <p className="p-10 text-center text-sm text-slate-500">
              No hay comisiones de asesores para los filtros seleccionados.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left">
                <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                  <tr>
                    <th className="px-3 py-3 w-8" />
                    <th className="px-4 py-3">Asesor</th>
                    <th className="px-4 py-3 text-right">Comisión Ventas ($)</th>
                    <th className="px-4 py-3 text-right">Comisión Serv. Técnico ($)</th>
                    <th className="px-4 py-3 text-right">Total a Pagar ($)</th>
                    <th className="px-4 py-3">Estado</th>
                    <th className="px-4 py-3 text-right">Acciones</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {repAsesores.por_asesor.map((a) => {
                    const abierto = Boolean(expandidos[a.asesor_id]);
                    const dets = detallePorEmpleado[a.asesor_id] ?? [];
                    return (
                      <React.Fragment key={a.asesor_id}>
                        <tr className="hover:bg-slate-50">
                          <td className="px-3 py-3 text-slate-400">
                            <button
                              type="button"
                              onClick={() =>
                                setExpandidos((p) => ({
                                  ...p,
                                  [a.asesor_id]: !p[a.asesor_id],
                                }))
                              }
                              className="cursor-pointer"
                            >
                              {abierto ? (
                                <ChevronDown className="w-4 h-4 text-[#003566]" />
                              ) : (
                                <ChevronRight className="w-4 h-4" />
                              )}
                            </button>
                          </td>
                          <td className="px-4 py-3">
                            <p className="font-bold text-[#000814]">{a.nombre}</p>
                            <p className="text-[11px] text-slate-500">
                              {a.sucursal} · {a.operaciones} op.
                            </p>
                          </td>
                          <td className="px-4 py-3 text-right font-semibold">
                            {formatearUsd(a.comision_ventas_usd)}
                          </td>
                          <td className="px-4 py-3 text-right font-semibold text-sky-700">
                            {formatearUsd(a.comision_servicio_tecnico_usd)}
                          </td>
                          <td className="px-4 py-3 text-right font-black text-emerald-700">
                            {formatearUsd(a.total_a_pagar_usd)}
                          </td>
                          <td className="px-4 py-3">
                            <span
                              className={`px-2 py-0.5 rounded-full text-[11px] font-bold ${
                                a.estado_pago === "PAGADA"
                                  ? "bg-emerald-50 text-emerald-700"
                                  : "bg-amber-50 text-amber-800"
                              }`}
                            >
                              {a.estado_pago === "PAGADA" ? "PAGADA" : "PENDIENTE"}
                            </span>
                          </td>
                          <td className="px-4 py-3 text-right space-x-1.5 whitespace-nowrap">
                            <button
                              type="button"
                              onClick={() =>
                                setExpandidos((p) => ({
                                  ...p,
                                  [a.asesor_id]: !p[a.asesor_id],
                                }))
                              }
                              className="px-2.5 py-1.5 rounded-lg border border-slate-200 text-[#003566] text-xs font-bold cursor-pointer hover:border-[#003566]"
                            >
                              Ver Detalle
                            </button>
                            {esAdminODirector && a.pendiente_usd > 0 && (
                              <button
                                type="button"
                                onClick={() =>
                                  abrirModalPago({
                                    id: a.asesor_id,
                                    nombre: a.nombre,
                                    monto: a.pendiente_usd,
                                  })
                                }
                                className="px-2.5 py-1.5 rounded-lg bg-[#003566] text-white text-xs font-bold cursor-pointer hover:bg-[#001D3D]"
                              >
                                Pagar
                              </button>
                            )}
                          </td>
                        </tr>
                        {abierto && (
                          <tr className="bg-slate-50/80">
                            <td colSpan={7} className="px-6 py-4">
                              <TablaDetalleOperaciones filas={dets} />
                            </td>
                          </tr>
                        )}
                      </React.Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )
        ) : !repTecnicos || repTecnicos.por_tecnico.length === 0 ? (
          <p className="p-10 text-center text-sm text-slate-500">
            No hay comisiones de técnicos para los filtros seleccionados.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-3 py-3 w-8" />
                  <th className="px-4 py-3">Técnico</th>
                  <th className="px-4 py-3 text-right">Servicio Técnico ($)</th>
                  <th className="px-4 py-3 text-right">Preparación ($)</th>
                  <th className="px-4 py-3 text-right">Ventas ($)</th>
                  <th className="px-4 py-3 text-right">Total a Pagar ($)</th>
                  <th className="px-4 py-3">Estado</th>
                  <th className="px-4 py-3 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {repTecnicos.por_tecnico.map((t) => {
                  const abierto = Boolean(expandidos[t.tecnico_id]);
                  const dets = detallePorEmpleado[t.tecnico_id] ?? [];
                  return (
                    <React.Fragment key={t.tecnico_id}>
                      <tr className="hover:bg-slate-50">
                        <td className="px-3 py-3 text-slate-400">
                          <button
                            type="button"
                            onClick={() =>
                              setExpandidos((p) => ({
                                ...p,
                                [t.tecnico_id]: !p[t.tecnico_id],
                              }))
                            }
                            className="cursor-pointer"
                          >
                            {abierto ? (
                              <ChevronDown className="w-4 h-4 text-[#003566]" />
                            ) : (
                              <ChevronRight className="w-4 h-4" />
                            )}
                          </button>
                        </td>
                        <td className="px-4 py-3">
                          <p className="font-bold text-[#000814]">{t.nombre}</p>
                          <p className="text-[11px] text-slate-500">
                            {t.sucursal} · {t.operaciones} op.
                          </p>
                        </td>
                        <td className="px-4 py-3 text-right font-semibold text-sky-700">
                          {formatearUsd(t.comision_servicio_tecnico_usd)}
                        </td>
                        <td className="px-4 py-3 text-right font-semibold text-amber-700">
                          {formatearUsd(t.comision_preparacion_usd)}
                        </td>
                        <td className="px-4 py-3 text-right font-semibold text-slate-700">
                          {formatearUsd(t.comision_ventas_usd)}
                        </td>
                        <td className="px-4 py-3 text-right font-black text-emerald-700">
                          {formatearUsd(t.total_a_pagar_usd)}
                        </td>
                        <td className="px-4 py-3">
                          <span
                            className={`px-2 py-0.5 rounded-full text-[11px] font-bold ${
                              t.estado_pago === "PAGADA"
                                ? "bg-emerald-50 text-emerald-700"
                                : "bg-amber-50 text-amber-800"
                            }`}
                          >
                            {t.estado_pago === "PAGADA" ? "PAGADA" : "PENDIENTE"}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right space-x-1.5 whitespace-nowrap">
                          <button
                            type="button"
                            onClick={() =>
                              setExpandidos((p) => ({
                                ...p,
                                [t.tecnico_id]: !p[t.tecnico_id],
                              }))
                            }
                            className="px-2.5 py-1.5 rounded-lg border border-slate-200 text-[#003566] text-xs font-bold cursor-pointer hover:border-[#003566]"
                          >
                            Ver Detalle
                          </button>
                          {esAdminODirector && t.pendiente_usd > 0 && (
                            <button
                              type="button"
                              onClick={() =>
                                abrirModalPago({
                                  id: t.tecnico_id,
                                  nombre: t.nombre,
                                  monto: t.pendiente_usd,
                                })
                              }
                              className="px-2.5 py-1.5 rounded-lg bg-[#003566] text-white text-xs font-bold cursor-pointer hover:bg-[#001D3D]"
                            >
                              Pagar
                            </button>
                          )}
                        </td>
                      </tr>
                      {abierto && (
                        <tr className="bg-slate-50/80">
                          <td colSpan={8} className="px-6 py-4">
                            <TablaDetalleOperaciones filas={dets} />
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Modal Pago */}
      {modalPago && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-black text-[#000814]">
                Registrar Pago Quincenal ({tab})
              </h3>
              <button
                type="button"
                onClick={() => setModalPago(false)}
                className="p-1 text-slate-400 hover:text-slate-700 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
            <p className="text-xs text-slate-600">
              {empObjetivo
                ? `Se marcarán como PAGADAS las comisiones pendientes de ${empObjetivo.nombre} por ${formatearUsd(
                    empObjetivo.monto
                  )} del ${fechaDesde} al ${fechaHasta}.`
                : `Se marcarán como PAGADAS todas las comisiones pendientes de ${tab} filtradas del ${fechaDesde} al ${fechaHasta}.`}
            </p>
            <form onSubmit={confirmarPago} className="space-y-3">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Caja / Banco de Origen
                </label>
                <select
                  required
                  value={cajaOrigenId}
                  onChange={(e) => setCajaOrigenId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                >
                  {instrumentos.map((i) => (
                    <option key={i.id} value={String(i.id)}>
                      {i.nombre} ({i.moneda})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Fecha de Pago
                </label>
                <input
                  type="date"
                  required
                  value={fechaPago}
                  onChange={(e) => setFechaPago(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Referencia
                </label>
                <input
                  type="text"
                  value={referencia}
                  onChange={(e) => setReferencia(e.target.value)}
                  placeholder="Ej. ZELLE-00412"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Observaciones (opcional)
                </label>
                <textarea
                  rows={2}
                  value={observaciones}
                  onChange={(e) => setObservaciones(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setModalPago(false)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold text-slate-700 cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={pagando}
                  className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-60 text-white text-xs font-bold cursor-pointer"
                >
                  {pagando ? "Registrando..." : "Confirmar Pago"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

function TablaDetalleOperaciones({ filas }: { filas: DetalleQuincena[] }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
      <table className="w-full text-xs text-left">
        <thead className="bg-[#EDF3FA]/70 text-[11px] uppercase text-[#001D3D]">
          <tr>
            <th className="px-3 py-2">Fecha</th>
            <th className="px-3 py-2">Concepto</th>
            <th className="px-3 py-2">Nota / Orden / Serial</th>
            <th className="px-3 py-2">Cliente / Equipo</th>
            <th className="px-3 py-2 text-right">Cobrado ($)</th>
            <th className="px-3 py-2 text-right">Base Promo ($)</th>
            <th className="px-3 py-2 text-right">%</th>
            <th className="px-3 py-2 text-right">Comisión ($)</th>
            <th className="px-3 py-2">Estado</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {filas.map((d) => (
            <tr key={`${d.origen_tipo}_${d.origen_id}_${d.empleado_id}_${d.tipo}`}>
              <td className="px-3 py-2 text-slate-600 whitespace-nowrap">{d.fecha}</td>
              <td className="px-3 py-2">
                <span
                  className={`px-1.5 py-0.5 rounded font-bold text-[10px] ${
                    d.tipo === "SERVICIO_TECNICO"
                      ? "bg-sky-100 text-sky-800"
                      : d.tipo === "PREPARACION"
                      ? "bg-amber-100 text-amber-800"
                      : "bg-emerald-100 text-emerald-800"
                  }`}
                >
                  {d.tipo}
                </span>
              </td>
              <td className="px-3 py-2 font-mono font-bold text-[#000814]">
                {d.codigo}
              </td>
              <td className="px-3 py-2 text-slate-700 max-w-xs truncate">
                {d.cliente_equipo}
              </td>
              <td className="px-3 py-2 text-right text-slate-500">
                {formatearUsd(d.monto_cobrado_usd)}
              </td>
              <td className="px-3 py-2 text-right font-semibold text-[#003566]">
                {formatearUsd(d.base_precio_promo_usd)}
              </td>
              <td className="px-3 py-2 text-right">{d.porcentaje}%</td>
              <td className="px-3 py-2 text-right font-black text-emerald-700">
                {formatearUsd(d.comision_usd)}
              </td>
              <td className="px-3 py-2">
                <span
                  className={`px-1.5 py-0.5 rounded-full text-[10px] font-bold ${
                    d.estado_pago === "PAGADA"
                      ? "bg-emerald-50 text-emerald-700"
                      : "bg-amber-50 text-amber-800"
                  }`}
                >
                  {d.estado_pago}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
