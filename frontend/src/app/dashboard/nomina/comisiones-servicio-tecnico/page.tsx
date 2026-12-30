"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  Calendar,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Copy,
  FileDown,
  FileSpreadsheet,
  Search,
  Wallet,
  Wrench,
  X,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { copiarTextoPortapapeles } from "@/lib/whatsapp";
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

interface ResumenQuincenaST {
  total_a_pagar_usd: number;
  total_tecnicos_usd: number;
  total_asesores_usd: number;
  cantidad_ordenes_liquidadas: number;
  cantidad_empleados: number;
}

interface EmpleadoComisionST {
  empleado_id: number;
  nombre: string;
  rol: "TECNICO" | "ASESOR" | string;
  sucursal: string;
  ordenes_atendidas: number;
  base_comisionable_usd: number;
  porcentaje_aplicado: number;
  total_comision_usd: number;
  pendiente_usd: number;
  pagado_usd: number;
  estado_pago: "PENDIENTE_PAGO" | "PAGADA" | "PARCIAL" | string;
}

interface DetalleOrdenST {
  origen_tipo: string;
  origen_id: number;
  codigo_os: string;
  fecha_cierre: string;
  cliente: string;
  equipo: string;
  sucursal_id: number | null;
  sucursal: string;
  empleado_id: number;
  empleado_nombre: string;
  rol: "TECNICO" | "ASESOR" | string;
  monto_cobrado_cliente_usd?: number;
  monto_servicio_usd: number;
  costo_repuestos_usd: number;
  base_precio_promo_usd?: number;
  base_neta_usd: number;
  es_promo_referencial?: boolean;
  porcentaje: number;
  comision_usd: number;
  estado_pago: string;
  fecha_pago: string | null;
  codigo_lote: string | null;
  referencia_pago: string | null;
}

interface ReporteComisionesST {
  fecha_desde: string;
  fecha_hasta: string;
  rol: string;
  estado_pago: string;
  resumen_quincena: ResumenQuincenaST;
  por_empleado: EmpleadoComisionST[];
  detalle_ordenes: DetalleOrdenST[];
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
    return {
      desde: isoDate(new Date(y, m, 1)),
      hasta: isoDate(new Date(y, m, 15)),
    };
  }
  if (modo === "q2") {
    return {
      desde: isoDate(new Date(y, m, 16)),
      hasta: isoDate(new Date(y, m + 1, 0)),
    };
  }
  // Quincena anterior
  if (hoy.getDate() <= 15) {
    return {
      desde: isoDate(new Date(y, m - 1, 16)),
      hasta: isoDate(new Date(y, m, 0)),
    };
  }
  return {
    desde: isoDate(new Date(y, m, 1)),
    hasta: isoDate(new Date(y, m, 15)),
  };
}

export default function PaginaComisionesServicioTecnico() {
  const { usuario } = usarSesion();
  const puedeGestionar = Boolean(
    usuario &&
      (esRolAdministrativo(usuario.rol) ||
        ["DIRECTOR", "GERENCIA"].includes(String(usuario.rol)))
  );

  const hoy = useMemo(() => new Date(), []);
  const modoInicial: "q1" | "q2" = hoy.getDate() <= 15 ? "q1" : "q2";
  const rangoInicial = useMemo(
    () => obtenerRangoQuincena(modoInicial),
    [modoInicial]
  );

  const [atajo, setAtajo] = useState<"q1" | "q2" | "anterior" | "custom">(
    modoInicial
  );
  const [fechaDesde, setFechaDesde] = useState(rangoInicial.desde);
  const [fechaHasta, setFechaHasta] = useState(rangoInicial.hasta);
  const [rolFiltro, setRolFiltro] = useState<"TODOS" | "TECNICO" | "ASESOR">(
    "TODOS"
  );
  const [empleadoId, setEmpleadoId] = useState("");
  const [busquedaEmp, setBusquedaEmp] = useState("");
  const [sucursalId, setSucursalId] = useState("");
  const [estadoPago, setEstadoPago] = useState<
    "PENDIENTE_PAGO" | "PAGADA" | "TODAS"
  >("PENDIENTE_PAGO");

  const [personalLista, setPersonalLista] = useState<UsuarioOperativo[]>([]);
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [instrumentos, setInstrumentos] = useState<InstrumentoSimple[]>([]);

  const [reporte, setReporte] = useState<ReporteComisionesST | null>(null);
  const [expandidos, setExpandidos] = useState<Record<string, boolean>>({});
  const [cargando, setCargando] = useState(true);
  const [exportando, setExportando] = useState(false);
  const [copiadoWa, setCopiadoWa] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Modal Registrar Pago de Quincena
  const [modalPago, setModalPago] = useState(false);
  const [pagoEmpObjetivo, setPagoEmpObjetivo] =
    useState<EmpleadoComisionST | null>(null);
  const [cajaOrigenId, setCajaOrigenId] = useState("");
  const [fechaPago, setFechaPago] = useState(isoDate(new Date()));
  const [referenciaPago, setReferenciaPago] = useState("");
  const [obsPago, setObsPago] = useState("");
  const [registrandoPago, setRegistrandoPago] = useState(false);

  useEffect(() => {
    Promise.all([
      solicitarApi<UsuarioOperativo[]>("/api/usuarios/operativos").catch(() => []),
      solicitarApi<Sucursal[]>("/api/sucursales").catch(() => []),
      solicitarApi<InstrumentoSimple[]>("/api/finanzas/instrumentos").catch(() => []),
    ]).then(([per, suc, inst]) => {
      setPersonalLista(per);
      setSucursales(suc);
      const liquidos = inst.filter((i) => esInstrumentoLiquido(i));
      setInstrumentos(liquidos);
      if (liquidos.length > 0) {
        setCajaOrigenId(String(liquidos[0].id));
      }
    });
  }, []);

  const cargarReporte = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const params = new URLSearchParams({
        fecha_desde: fechaDesde,
        fecha_hasta: fechaHasta,
        rol: rolFiltro,
        estado_pago: estadoPago,
      });
      if (empleadoId) params.set("empleado_id", empleadoId);
      if (sucursalId) params.set("sucursal_id", sucursalId);

      const res = await solicitarApi<ReporteComisionesST>(
        `/api/comisiones/servicio-tecnico/quincenal?${params.toString()}`
      );
      setReporte(res);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el reporte quincenal de servicio técnico."
      );
    } finally {
      setCargando(false);
    }
  }, [fechaDesde, fechaHasta, rolFiltro, empleadoId, sucursalId, estadoPago]);

  useEffect(() => {
    void cargarReporte();
  }, [cargarReporte]);

  const seleccionarQuincena = (modo: "q1" | "q2" | "anterior") => {
    const r = obtenerRangoQuincena(modo);
    setFechaDesde(r.desde);
    setFechaHasta(r.hasta);
    setAtajo(modo);
  };

  const empleadosFiltradosSelector = useMemo(() => {
    const q = busquedaEmp.trim().toLowerCase();
    return personalLista.filter((p) => {
      if (rolFiltro === "TECNICO" && p.rol !== "TECNICO") return false;
      if (
        rolFiltro === "ASESOR" &&
        !["ASESORA", "ENCARGADO_TIENDA", "LIDER", "LIDER_VENTAS"].includes(p.rol)
      ) {
        return false;
      }
      if (!q) return true;
      return `${p.nombre} ${p.rol}`.toLowerCase().includes(q);
    });
  }, [personalLista, rolFiltro, busquedaEmp]);

  const detallesPorClave = useMemo(() => {
    const mapa: Record<string, DetalleOrdenST[]> = {};
    for (const d of reporte?.detalle_ordenes ?? []) {
      const k = `${d.empleado_id}_${d.rol}`;
      if (!mapa[k]) mapa[k] = [];
      mapa[k].push(d);
    }
    return mapa;
  }, [reporte]);

  const descargarArchivo = async (formato: "excel" | "pdf") => {
    setExportando(true);
    setError(null);
    try {
      const params = new URLSearchParams({
        formato,
        fecha_desde: fechaDesde,
        fecha_hasta: fechaHasta,
        rol: rolFiltro,
        estado_pago: estadoPago,
      });
      if (empleadoId) params.set("empleado_id", empleadoId);
      if (sucursalId) params.set("sucursal_id", sucursalId);

      const ext = formato === "pdf" ? "pdf" : "xlsx";
      await descargarPdfApi(
        `/api/comisiones/servicio-tecnico/quincenal/exportar?${params.toString()}`,
        `Comisiones_Servicio_Tecnico_${fechaDesde}_a_${fechaHasta}.${ext}`
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : `No se pudo exportar el archivo ${formato.toUpperCase()}.`
      );
    } finally {
      setExportando(false);
    }
  };

  const copiarResumenWhatsApp = async () => {
    if (!reporte) return;
    const res = reporte.resumen_quincena;
    const lineas: string[] = [
      `*NÓMINA COMISIONES SERVICIO TÉCNICO*`,
      `Período: ${reporte.fecha_desde} al ${reporte.fecha_hasta} (${reporte.estado_pago})`,
      `• Total a Pagar: *$${res.total_a_pagar_usd.toFixed(2)}*`,
      `• Técnicos: $${res.total_tecnicos_usd.toFixed(2)} | Asesores: $${res.total_asesores_usd.toFixed(2)}`,
      `• Órdenes Liquidadas: ${res.cantidad_ordenes_liquidadas}`,
      "",
      "*DESGLOSE POR EMPLEADO:*",
    ];
    for (const e of reporte.por_empleado) {
      lineas.push(
        `- ${e.nombre} [${e.rol}]: ${e.ordenes_atendidas} órd. | Base $${e.base_comisionable_usd.toFixed(
          2
        )} (${e.porcentaje_aplicado}%) → *$${e.total_comision_usd.toFixed(2)}*`
      );
    }
    const ok = await copiarTextoPortapapeles(lineas.join("\n"));
    if (ok) {
      setCopiadoWa(true);
      setTimeout(() => setCopiadoWa(false), 2500);
    }
  };

  const abrirModalPago = (emp: EmpleadoComisionST | null) => {
    setPagoEmpObjetivo(emp);
    setReferenciaPago("");
    setObsPago("");
    setFechaPago(isoDate(new Date()));
    setModalPago(true);
  };

  const confirmarPagoQuincena = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setRegistrandoPago(true);
    setError(null);
    setExito(null);
    try {
      const payload: Record<string, unknown> = {
        fecha_desde: fechaDesde,
        fecha_hasta: fechaHasta,
        rol: pagoEmpObjetivo ? pagoEmpObjetivo.rol : rolFiltro,
        fecha_pago: fechaPago,
        referencia: referenciaPago.trim(),
        observaciones: obsPago.trim(),
      };
      if (pagoEmpObjetivo) {
        payload.empleado_id = pagoEmpObjetivo.empleado_id;
      } else if (empleadoId) {
        payload.empleado_id = Number(empleadoId);
      }
      if (sucursalId) payload.sucursal_id = Number(sucursalId);
      if (cajaOrigenId) payload.caja_origen_id = Number(cajaOrigenId);

      const resp = await solicitarApi<{
        codigo_lote: string;
        monto_total_usd: number;
        cantidad_lineas_pagadas: number;
      }>("/api/comisiones/servicio-tecnico/marcar-pagadas", {
        method: "POST",
        body: JSON.stringify(payload),
      });

      setModalPago(false);
      setExito(
        `Pago ${resp.codigo_lote} registrado correctamente por ${formatearUsd(
          resp.monto_total_usd
        )} (${resp.cantidad_lineas_pagadas} orden(es)). Balance cuadrado en $0.00.`
      );
      await cargarReporte();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar el pago de comisiones."
      );
    } finally {
      setRegistrandoPago(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Cabecera */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-black text-[#000814] flex items-center gap-2">
            <Wrench className="w-6 h-6 text-[#003566]" />
            Comisiones Quincenales de Servicio Técnico
          </h2>
          <p className="text-sm text-slate-500">
            Auditoría y pago quincenal para Técnicos y Asesores.{" "}
            <span className="font-semibold text-[#003566]">
              Todas las comisiones de ventas y servicio técnico se liquidan sobre Precio Promo.
            </span>
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={exportando}
            onClick={() => void descargarArchivo("excel")}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-60 text-white text-xs font-bold cursor-pointer"
          >
            <FileSpreadsheet className="w-4 h-4" />
            Descargar Excel
          </button>
          <button
            type="button"
            disabled={exportando}
            onClick={() => void descargarArchivo("pdf")}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] disabled:opacity-60 text-white text-xs font-bold cursor-pointer"
          >
            <FileDown className="w-4 h-4" />
            Descargar PDF (Firma Nómina)
          </button>
          <button
            type="button"
            onClick={() => void copiarResumenWhatsApp()}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-emerald-300 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 text-xs font-bold cursor-pointer"
          >
            {copiadoWa ? (
              <Check className="w-4 h-4" />
            ) : (
              <Copy className="w-4 h-4" />
            )}
            {copiadoWa ? "¡Copiado!" : "Copiar Resumen WhatsApp"}
          </button>
          {puedeGestionar &&
            reporte &&
            reporte.resumen_quincena.total_a_pagar_usd > 0 &&
            estadoPago !== "PAGADA" && (
              <button
                type="button"
                onClick={() => abrirModalPago(null)}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-bold cursor-pointer"
              >
                <Wallet className="w-4 h-4" />
                Registrar Pago de Quincena
              </button>
            )}
        </div>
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

      {/* Selectores rápidos de Quincena y Filtros */}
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
            ).map(([clave, etiqueta]) => (
              <button
                key={clave}
                type="button"
                onClick={() => seleccionarQuincena(clave)}
                className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
                  atajo === clave
                    ? "bg-[#003566] text-white"
                    : "bg-slate-100 text-slate-700 hover:bg-[#EDF3FA]"
                }`}
              >
                {etiqueta}
              </button>
            ))}
            <button
              type="button"
              onClick={() => setAtajo("custom")}
              className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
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
                ["PENDIENTE_PAGO", "Pendientes de Pago"],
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

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-3">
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
              Rol
            </label>
            <select
              value={rolFiltro}
              onChange={(e) => {
                setRolFiltro(e.target.value as "TODOS" | "TECNICO" | "ASESOR");
                setEmpleadoId("");
              }}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-semibold bg-white"
            >
              <option value="TODOS">Todos (Técnicos y Asesores)</option>
              <option value="TECNICO">Solo Técnicos</option>
              <option value="ASESOR">Solo Asesores</option>
            </select>
          </div>
          {puedeGestionar && (
            <div className="lg:col-span-2 space-y-1">
              <label className="block text-[11px] font-bold uppercase text-slate-500">
                Empleado
              </label>
              <div className="flex gap-2">
                <div className="relative w-28 shrink-0 hidden sm:block">
                  <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={busquedaEmp}
                    onChange={(e) => setBusquedaEmp(e.target.value)}
                    placeholder="Buscar..."
                    className="w-full pl-8 pr-2 py-2 rounded-xl border border-slate-300 text-xs bg-white"
                  />
                </div>
                <select
                  value={empleadoId}
                  onChange={(e) => setEmpleadoId(e.target.value)}
                  className="flex-1 min-w-0 px-3 py-2 rounded-xl border border-slate-300 text-xs font-semibold bg-white"
                >
                  <option value="">Todos los empleados</option>
                  {empleadosFiltradosSelector.map((p) => (
                    <option key={p.id} value={String(p.id)}>
                      {p.nombre} ({p.rol})
                    </option>
                  ))}
                </select>
              </div>
            </div>
          )}
          <div>
            <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
              Sucursal
            </label>
            <select
              value={sucursalId}
              onChange={(e) => setSucursalId(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-semibold bg-white"
            >
              <option value="">Todas</option>
              {sucursales.map((s) => (
                <option key={s.id} value={String(s.id)}>
                  {s.nombre}
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>

      {/* Tarjetas KPI */}
      {reporte && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="bg-gradient-to-br from-[#003566] to-[#001D3D] p-5 rounded-2xl text-white">
            <p className="text-xs font-bold uppercase text-sky-200">
              Total a Pagar Quincena (USD)
            </p>
            <p className="text-2xl font-black mt-1">
              {formatearUsd(reporte.resumen_quincena.total_a_pagar_usd)}
            </p>
          </div>
          <div className="bg-white p-5 rounded-2xl border border-slate-200 border-t-2 border-t-sky-600">
            <p className="text-xs font-bold uppercase text-sky-700">
              Total Técnicos (USD)
            </p>
            <p className="text-2xl font-black text-slate-900 mt-1">
              {formatearUsd(reporte.resumen_quincena.total_tecnicos_usd)}
            </p>
          </div>
          <div className="bg-white p-5 rounded-2xl border border-slate-200 border-t-2 border-t-emerald-600">
            <p className="text-xs font-bold uppercase text-emerald-700">
              Total Asesores (USD)
            </p>
            <p className="text-2xl font-black text-slate-900 mt-1">
              {formatearUsd(reporte.resumen_quincena.total_asesores_usd)}
            </p>
          </div>
          <div className="bg-white p-5 rounded-2xl border border-slate-200 border-t-2 border-t-amber-500">
            <p className="text-xs font-bold uppercase text-slate-500">
              Órdenes Liquidadas
            </p>
            <p className="text-2xl font-black text-slate-900 mt-1">
              {reporte.resumen_quincena.cantidad_ordenes_liquidadas}
            </p>
          </div>
        </div>
      )}

      {/* Tabla Consolidada por Empleado */}
      <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-200 flex items-center justify-between">
          <span className="font-bold text-sm text-[#000814]">
            Consolidado por Empleado (Nómina Quincenal)
          </span>
          <span className="text-xs text-slate-500">
            {reporte?.por_empleado.length ?? 0} registro(s)
          </span>
        </div>

        {cargando ? (
          <div className="p-6 space-y-3">
            {[1, 2, 3].map((i) => (
              <div
                key={i}
                className="h-12 rounded-xl bg-slate-100 animate-pulse"
              />
            ))}
          </div>
        ) : !reporte || reporte.por_empleado.length === 0 ? (
          <p className="p-10 text-center text-sm text-slate-500">
            No hay comisiones de servicio técnico para los filtros
            seleccionados.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-3 py-3 w-8" />
                  <th className="px-4 py-3">Empleado</th>
                  <th className="px-4 py-3">Rol</th>
                  <th className="px-4 py-3">Sucursal</th>
                  <th className="px-4 py-3 text-center">Órdenes</th>
                  <th className="px-4 py-3 text-right">Base Precio Promo ($)</th>
                  <th className="px-4 py-3 text-right">Comisión a Pagar ($)</th>
                  <th className="px-4 py-3">Estado</th>
                  <th className="px-4 py-3 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {reporte.por_empleado.map((emp) => {
                  const clave = `${emp.empleado_id}_${emp.rol}`;
                  const abierto = Boolean(expandidos[clave]);
                  const ordenes = detallesPorClave[clave] ?? [];
                  return (
                    <React.Fragment key={clave}>
                      <tr className="hover:bg-slate-50">
                        <td className="px-3 py-3 text-slate-400">
                          <button
                            type="button"
                            onClick={() =>
                              setExpandidos((prev) => ({
                                ...prev,
                                [clave]: !prev[clave],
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
                        <td className="px-4 py-3 font-bold text-[#000814]">
                          {emp.nombre}
                        </td>
                        <td className="px-4 py-3">
                          <span
                            className={`px-2 py-0.5 rounded-full text-[11px] font-bold ${
                              emp.rol === "TECNICO"
                                ? "bg-sky-100 text-sky-800"
                                : "bg-emerald-100 text-emerald-800"
                            }`}
                          >
                            {emp.rol === "TECNICO"
                              ? `TÉCNICO (${emp.porcentaje_aplicado}%)`
                              : `ASESOR (${emp.porcentaje_aplicado}%)`}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-xs text-slate-600">
                          {emp.sucursal}
                        </td>
                        <td className="px-4 py-3 text-center font-bold">
                          {emp.ordenes_atendidas}
                        </td>
                        <td className="px-4 py-3 text-right font-semibold text-slate-700">
                          {formatearUsd(emp.base_comisionable_usd)}
                        </td>
                        <td className="px-4 py-3 text-right font-black text-emerald-700">
                          {formatearUsd(emp.total_comision_usd)}
                        </td>
                        <td className="px-4 py-3">
                          <span
                            className={`px-2 py-0.5 rounded-full text-[11px] font-bold ${
                              emp.estado_pago === "PAGADA"
                                ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                                : "bg-amber-50 text-amber-800 border border-amber-200"
                            }`}
                          >
                            {emp.estado_pago === "PAGADA"
                              ? "PAGADA"
                              : "PENDIENTE"}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right whitespace-nowrap space-x-1.5">
                          <button
                            type="button"
                            onClick={() =>
                              setExpandidos((prev) => ({
                                ...prev,
                                [clave]: !prev[clave],
                              }))
                            }
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:border-[#003566] text-[#003566] text-xs font-bold cursor-pointer"
                          >
                            Ver Detalle
                          </button>
                          {puedeGestionar && emp.pendiente_usd > 0 && (
                            <button
                              type="button"
                              onClick={() => abrirModalPago(emp)}
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold cursor-pointer"
                            >
                              <Wallet className="w-3.5 h-3.5" />
                              Pagar
                            </button>
                          )}
                        </td>
                      </tr>

                      {abierto && (
                        <tr className="bg-slate-50/80">
                          <td colSpan={9} className="px-6 py-4">
                            <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
                              <table className="w-full text-xs text-left">
                                <thead className="bg-[#EDF3FA]/70 text-[11px] uppercase text-[#001D3D]">
                                  <tr>
                                    <th className="px-3 py-2">Código OS</th>
                                    <th className="px-3 py-2">Fecha Cierre</th>
                                    <th className="px-3 py-2">Cliente</th>
                                    <th className="px-3 py-2">Equipo / Servicio</th>
                                    <th className="px-3 py-2 text-right">
                                      Monto Cobrado ($)
                                    </th>
                                    <th className="px-3 py-2 text-right">
                                      Repuestos ($)
                                    </th>
                                    <th className="px-3 py-2 text-right">
                                      Base Precio Promo ($)
                                    </th>
                                    <th className="px-3 py-2 text-right">% Comisión</th>
                                    <th className="px-3 py-2 text-right">
                                      Comisión a Pagar ($)
                                    </th>
                                    <th className="px-3 py-2">Estado</th>
                                  </tr>
                                </thead>
                                <tbody className="divide-y divide-slate-100">
                                  {ordenes.map((o) => (
                                    <tr
                                      key={`${o.origen_tipo}_${o.origen_id}_${o.empleado_id}_${o.rol}`}
                                    >
                                      <td className="px-3 py-2 font-mono font-bold text-[#000814]">
                                        {o.codigo_os}
                                      </td>
                                      <td className="px-3 py-2 text-slate-600">
                                        {o.fecha_cierre}
                                      </td>
                                      <td className="px-3 py-2 text-slate-700">
                                        {o.cliente}
                                      </td>
                                      <td className="px-3 py-2 text-slate-700 max-w-xs truncate">
                                        {o.equipo}
                                      </td>
                                      <td className="px-3 py-2 text-right text-slate-500">
                                        {formatearUsd(
                                          o.monto_cobrado_cliente_usd ??
                                            o.monto_servicio_usd
                                        )}
                                      </td>
                                      <td className="px-3 py-2 text-right text-slate-500">
                                        {formatearUsd(o.costo_repuestos_usd)}
                                      </td>
                                      <td className="px-3 py-2 text-right font-semibold text-[#003566]">
                                        {formatearUsd(
                                          o.base_precio_promo_usd ??
                                            o.base_neta_usd
                                        )}
                                        {o.es_promo_referencial && (
                                          <span className="ml-1 text-[10px] font-normal text-amber-700">
                                            (Ref.)
                                          </span>
                                        )}
                                      </td>
                                      <td className="px-3 py-2 text-right">
                                        {o.porcentaje}%
                                      </td>
                                      <td className="px-3 py-2 text-right font-black text-emerald-700">
                                        {formatearUsd(o.comision_usd)}
                                      </td>
                                      <td className="px-3 py-2">
                                        <span
                                          className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                            o.estado_pago === "PAGADA"
                                              ? "bg-emerald-50 text-emerald-700"
                                              : "bg-amber-50 text-amber-800"
                                          }`}
                                        >
                                          {o.estado_pago}
                                        </span>
                                      </td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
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

      {/* Modal Registrar Pago */}
      {modalPago && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-black text-[#000814]">
                Registrar Pago de Comisiones ST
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
              {pagoEmpObjetivo
                ? `Se marcarán como PAGADAS las comisiones pendientes de ${pagoEmpObjetivo.nombre} (${pagoEmpObjetivo.rol}) por ${formatearUsd(
                    pagoEmpObjetivo.pendiente_usd
                  )} del ${fechaDesde} al ${fechaHasta}.`
                : `Se marcarán como PAGADAS todas las comisiones pendientes filtradas del ${fechaDesde} al ${fechaHasta}.`}
            </p>
            <form onSubmit={confirmarPagoQuincena} className="space-y-3">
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
                  Referencia Bancaria / Recibo
                </label>
                <input
                  type="text"
                  value={referenciaPago}
                  onChange={(e) => setReferenciaPago(e.target.value)}
                  placeholder="Ej. ZELLE-88412 o REC-001"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Observaciones (opcional)
                </label>
                <textarea
                  rows={2}
                  value={obsPago}
                  onChange={(e) => setObsPago(e.target.value)}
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
                  disabled={registrandoPago}
                  className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-60 text-white text-xs font-bold cursor-pointer"
                >
                  {registrandoPago ? "Registrando..." : "Confirmar Pago"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
