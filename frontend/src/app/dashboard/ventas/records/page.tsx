"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  Award,
  Check,
  Copy,
  Download,
  Eye,
  Filter,
  Laptop,
  MessageSquare,
  RefreshCw,
  ShieldCheck,
  Store,
  Trophy,
  Users,
  X,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { usarAutoRefresco } from "@/lib/autoSync";
import { tienePermisoModulo } from "@/lib/permisos";
import { ErrorApi, descargarPdfApi, solicitarApi } from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";

interface EquipoDetalleRecord {
  venta_id: number;
  numero_venta: string;
  fecha: string;
  sucursal: string;
  origen_venta: "LEAD" | "PASILLO";
  serial: string;
  marca: string;
  modelo: string;
  configuracion: string;
  precio_usd: number;
  cliente: string;
}

interface AsesorRecord {
  posicion: number;
  asesor_id: number;
  asesor_nombre: string;
  rol: string;
  activo: boolean;
  sucursal_id: number | null;
  sucursal: string;
  equipos_vendidos: number;
  equipos_lead: number;
  equipos_pasillo: number;
  monto_equipos_usd: number;
  componentes_accesorios_vendidos: number;
  devoluciones_equipos: number;
  equipos_detalle: EquipoDetalleRecord[];
}

interface SucursalResumen {
  sucursal_id: number;
  sucursal_nombre: string;
  equipos_vendidos: number;
  equipos_lead: number;
  equipos_pasillo: number;
  monto_equipos_usd: number;
}

interface RecordsRespuesta {
  fecha_desde: string;
  fecha_hasta: string;
  sucursal_id: number | null;
  canal: "TODOS" | "LEAD" | "PASILLO";
  regla_conteo: string;
  solo_vista_personal: boolean;
  resumen_global: {
    total_equipos_vendidos: number;
    total_equipos_lead: number;
    total_equipos_pasillo: number;
    total_monto_equipos_usd: number;
    total_componentes_accesorios: number;
    total_devoluciones_equipos: number;
    por_sucursal: SucursalResumen[];
    top_asesor: {
      asesor_id: number;
      asesor_nombre: string;
      equipos_vendidos: number;
      equipos_lead: number;
      equipos_pasillo: number;
      sucursal: string;
    } | null;
  };
  asesores: AsesorRecord[];
}

type PresetFecha = "HOY" | "SEMANA" | "MES" | "MES_ANTERIOR" | "PERSONALIZADO";

function isoFecha(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function calcularRangoPreset(preset: PresetFecha): { desde: string; hasta: string } {
  const hoy = new Date();
  if (preset === "HOY") {
    const s = isoFecha(hoy);
    return { desde: s, hasta: s };
  }
  if (preset === "SEMANA") {
    const day = hoy.getDay();
    const diffLunes = day === 0 ? 6 : day - 1;
    const lunes = new Date(hoy);
    lunes.setDate(hoy.getDate() - diffLunes);
    return { desde: isoFecha(lunes), hasta: isoFecha(hoy) };
  }
  if (preset === "MES_ANTERIOR") {
    const inicioMesAnt = new Date(hoy.getFullYear(), hoy.getMonth() - 1, 1);
    const finMesAnt = new Date(hoy.getFullYear(), hoy.getMonth(), 0);
    return { desde: isoFecha(inicioMesAnt), hasta: isoFecha(finMesAnt) };
  }
  // MES (default)
  const inicioMes = new Date(hoy.getFullYear(), hoy.getMonth(), 1);
  return { desde: isoFecha(inicioMes), hasta: isoFecha(hoy) };
}

function fmtUsd(v: number): string {
  return `$${Number(v || 0).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export default function PaginaRecordsEquiposAsesores() {
  const { usuario } = usarSesion();
  const tieneAcceso = tienePermisoModulo(
    usuario?.permisos_efectivos,
    "panel_lider",
    ["DIRECCION", "ADMINISTRACION", "LIDER_VENTAS", "LIDER", "DIRECTOR"].includes(
      usuario?.rol || ""
    )
  );

  const rangoInicial = calcularRangoPreset("MES");
  const [preset, setPreset] = useState<PresetFecha>("MES");
  const [fechaDesde, setFechaDesde] = useState(rangoInicial.desde);
  const [fechaHasta, setFechaHasta] = useState(rangoInicial.hasta);
  const [sucursalId, setSucursalId] = useState("");
  const [canal, setCanal] = useState<"TODOS" | "LEAD" | "PASILLO">("TODOS");
  const [incluirInactivos, setIncluirInactivos] = useState(false);

  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [datos, setDatos] = useState<RecordsRespuesta | null>(null);
  const [cargando, setCargando] = useState(true);
  const [exportando, setExportando] = useState(false);
  const [copiadoWa, setCopiadoWa] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [asesorDetalle, setAsesorDetalle] = useState<AsesorRecord | null>(null);

  const construirParams = useCallback(() => {
    const p = new URLSearchParams();
    if (fechaDesde) p.set("fecha_desde", fechaDesde);
    if (fechaHasta) p.set("fecha_hasta", fechaHasta);
    if (sucursalId) p.set("sucursal_id", sucursalId);
    if (canal && canal !== "TODOS") p.set("canal", canal);
    if (incluirInactivos) p.set("incluir_inactivos", "true");
    return p.toString();
  }, [fechaDesde, fechaHasta, sucursalId, canal, incluirInactivos]);

  const cargarDatos = useCallback(async () => {
    if (!tieneAcceso) return;
    setCargando(true);
    setError(null);
    try {
      const qs = construirParams();
      const [respRecords, respSucs] = await Promise.all([
        solicitarApi<RecordsRespuesta>(`/api/ventas/records-asesores${qs ? `?${qs}` : ""}`),
        sucursales.length > 0
          ? Promise.resolve(sucursales)
          : solicitarApi<Sucursal[]>("/api/sucursales").catch(() => []),
      ]);
      setDatos(respRecords);
      if (sucursales.length === 0 && Array.isArray(respSucs)) {
        setSucursales(respSucs.filter((s) => s.estado === "ACTIVA"));
      }
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar la Tabla de Récords de Equipos."
      );
    } finally {
      setCargando(false);
    }
  }, [tieneAcceso, construirParams, sucursales]);

  useEffect(() => {
    void cargarDatos();
  }, [cargarDatos]);

  usarAutoRefresco(cargarDatos, { deshabilitado: !tieneAcceso });

  const aplicarPreset = (nuevo: PresetFecha) => {
    setPreset(nuevo);
    if (nuevo !== "PERSONALIZADO") {
      const r = calcularRangoPreset(nuevo);
      setFechaDesde(r.desde);
      setFechaHasta(r.hasta);
    }
  };

  const exportarExcel = async () => {
    setExportando(true);
    setError(null);
    try {
      const qs = construirParams();
      await descargarPdfApi(
        `/api/ventas/records-asesores/excel${qs ? `?${qs}` : ""}`,
        `records_equipos_asesores_${fechaDesde}_${fechaHasta}.xlsx`
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo exportar el archivo Excel."
      );
    } finally {
      setExportando(false);
    }
  };

  const copiarResumenWhatsApp = async () => {
    if (!datos) return;
    const rg = datos.resumen_global;
    const medallas = ["🥇", "🥈", "🥉"];
    const lineas: string[] = [
      `🏆 *TABLA DE RÉCORDS — EQUIPOS VENDIDOS*`,
      `📅 Período: *${datos.fecha_desde}* al *${datos.fecha_hasta}*`,
      `💻 _Conteo exclusivo de equipos (sin componentes ni accesorios)_`,
      ``,
      `📊 *RESUMEN GLOBAL:*`,
      `• Total Equipos: *${rg.total_equipos_vendidos}* (Leads: ${rg.total_equipos_lead} | Pasillo: ${rg.total_equipos_pasillo})`,
    ];
    for (const s of rg.por_sucursal) {
      if (s.equipos_vendidos > 0 || !sucursalId) {
        lineas.push(`• ${s.sucursal_nombre}: *${s.equipos_vendidos} equipos*`);
      }
    }
    lineas.push(``, `🏅 *RANKING POR ASESOR:*`);
    const conVentas = datos.asesores.filter((a) => a.equipos_vendidos > 0);
    if (conVentas.length === 0) {
      lineas.push(`_Sin equipos vendidos en el período seleccionado._`);
    } else {
      conVentas.forEach((a, idx) => {
        const icono = idx < 3 ? medallas[idx] : `${idx + 1}.`;
        lineas.push(
          `${icono} *${a.asesor_nombre}* — *${a.equipos_vendidos} eq.* (Lead: ${a.equipos_lead} | Pasillo: ${a.equipos_pasillo})`
        );
      });
    }
    const texto = lineas.join("\n");
    try {
      await navigator.clipboard.writeText(texto);
      setCopiadoWa(true);
      setTimeout(() => setCopiadoWa(false), 2500);
    } catch {
      setError("No se pudo copiar al portapapeles.");
    }
  };

  if (!tieneAcceso) {
    return (
      <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center space-y-2">
        <ShieldCheck className="w-10 h-10 text-red-500 mx-auto" />
        <h2 className="text-lg font-black text-slate-900">Acceso restringido</h2>
        <p className="text-sm text-slate-500">
          La Tabla de Récords de Equipos está disponible para Líder de Ventas, Administración y Dirección.
        </p>
      </div>
    );
  }

  const rg = datos?.resumen_global;

  return (
    <div className="space-y-6">
      {/* Encabezado */}
      <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-black text-[#001D3D] flex items-center gap-2">
              <Trophy className="w-7 h-7 text-amber-500" />
              Tabla de Récords — Equipos por Asesor
            </h1>
          </div>
          <div className="inline-flex items-center gap-1.5 rounded-full bg-blue-50 border border-blue-200 px-3 py-1 text-xs font-bold text-[#003566]">
            <Laptop className="w-3.5 h-3.5" />
            Conteo exclusivo de equipos (excluye RAM, discos, cargadores, componentes y accesorios)
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void copiarResumenWhatsApp()}
            disabled={!datos}
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-bold text-white hover:bg-emerald-700 disabled:opacity-50 cursor-pointer"
          >
            {copiadoWa ? (
              <>
                <Check className="w-4 h-4" />
                ¡Copiado para WhatsApp!
              </>
            ) : (
              <>
                <Copy className="w-4 h-4" />
                Copiar Resumen WhatsApp
              </>
            )}
          </button>
          <button
            type="button"
            onClick={() => void exportarExcel()}
            disabled={exportando || !datos}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#003566] px-4 py-2 text-xs font-bold text-white hover:bg-[#001D3D] disabled:opacity-50 cursor-pointer"
          >
            <Download className="w-4 h-4" />
            {exportando ? "Exportando..." : "Exportar a Excel"}
          </button>
          <button
            type="button"
            onClick={() => void cargarDatos()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer"
          >
            <RefreshCw className={`w-4 h-4 ${cargando ? "animate-spin" : ""}`} />
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Filtros rápidos */}
      <div className="bg-white rounded-2xl border border-slate-200 p-4 space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1 text-xs font-bold text-slate-500 mr-1">
            <Filter className="w-3.5 h-3.5" /> Período:
          </span>
          {(
            [
              ["HOY", "Hoy"],
              ["SEMANA", "Esta Semana"],
              ["MES", "Este Mes"],
              ["MES_ANTERIOR", "Mes Anterior"],
              ["PERSONALIZADO", "Rango Personalizado"],
            ] as [PresetFecha, string][]
          ).map(([clave, label]) => (
            <button
              key={clave}
              type="button"
              onClick={() => aplicarPreset(clave)}
              className={`rounded-xl px-3 py-1.5 text-xs font-bold transition cursor-pointer ${
                preset === clave
                  ? "bg-[#003566] text-white"
                  : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 pt-1">
          <div>
            <label className="block text-[11px] font-bold text-slate-500 mb-1">Desde</label>
            <input
              type="date"
              value={fechaDesde}
              onChange={(e) => {
                setPreset("PERSONALIZADO");
                setFechaDesde(e.target.value);
              }}
              className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-semibold"
            />
          </div>
          <div>
            <label className="block text-[11px] font-bold text-slate-500 mb-1">Hasta</label>
            <input
              type="date"
              value={fechaHasta}
              onChange={(e) => {
                setPreset("PERSONALIZADO");
                setFechaHasta(e.target.value);
              }}
              className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-semibold"
            />
          </div>
          <div>
            <label className="block text-[11px] font-bold text-slate-500 mb-1">Sucursal</label>
            <select
              value={sucursalId}
              onChange={(e) => setSucursalId(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold"
            >
              <option value="">Todas las sucursales</option>
              {sucursales.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.nombre}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-bold text-slate-500 mb-1">Canal</label>
            <select
              value={canal}
              onChange={(e) => setCanal(e.target.value as "TODOS" | "LEAD" | "PASILLO")}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold"
            >
              <option value="TODOS">Todos (Lead + Pasillo)</option>
              <option value="LEAD">Solo Leads (Online / Pre-Nota)</option>
              <option value="PASILLO">Solo Pasillo (Tienda)</option>
            </select>
          </div>
          <div className="flex items-end pb-1">
            <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-600 cursor-pointer">
              <input
                type="checkbox"
                checked={incluirInactivos}
                onChange={(e) => setIncluirInactivos(e.target.checked)}
                className="rounded border-slate-300"
              />
              Incluir inactivos
            </label>
          </div>
        </div>
      </div>

      {/* Tarjetas KPI */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white rounded-2xl border border-slate-200 p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase text-slate-500">
              Total Equipos Vendidos
            </span>
            <Laptop className="w-5 h-5 text-[#003566]" />
          </div>
          <p className="text-3xl font-black text-[#001D3D] mt-2">
            {rg ? rg.total_equipos_vendidos : "—"}
          </p>
          <p className="text-xs text-slate-500 mt-1">
            Facturación equipos: <b>{rg ? fmtUsd(rg.total_monto_equipos_usd) : "—"}</b>
          </p>
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase text-slate-500">
              Equipos por Leads
            </span>
            <MessageSquare className="w-5 h-5 text-emerald-600" />
          </div>
          <p className="text-3xl font-black text-emerald-700 mt-2">
            {rg ? rg.total_equipos_lead : "—"}
          </p>
          <p className="text-xs text-slate-500 mt-1">Online / Pre-Notas (8%)</p>
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase text-slate-500">
              Equipos por Pasillo
            </span>
            <Store className="w-5 h-5 text-blue-600" />
          </div>
          <p className="text-3xl font-black text-blue-700 mt-2">
            {rg ? rg.total_equipos_pasillo : "—"}
          </p>
          <p className="text-xs text-slate-500 mt-1">Tienda física (5%)</p>
        </div>

        <div className="bg-gradient-to-br from-amber-50 to-white rounded-2xl border border-amber-200 p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase text-amber-800">
              Líder del Período
            </span>
            <Award className="w-5 h-5 text-amber-500" />
          </div>
          <p className="text-lg font-black text-slate-900 mt-2 truncate">
            {rg?.top_asesor ? rg.top_asesor.asesor_nombre : "Sin ventas aún"}
          </p>
          <p className="text-xs font-bold text-amber-700 mt-1">
            {rg?.top_asesor
              ? `${rg.top_asesor.equipos_vendidos} equipo(s) · ${rg.top_asesor.sucursal}`
              : "—"}
          </p>
        </div>
      </div>

      {/* Desglose por Sucursal */}
      {rg && rg.por_sucursal.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {rg.por_sucursal.map((s) => (
            <div
              key={s.sucursal_id}
              className="bg-white rounded-xl border border-slate-200 px-4 py-3 flex items-center justify-between"
            >
              <div>
                <p className="text-xs font-bold text-slate-500">{s.sucursal_nombre}</p>
                <p className="text-xs text-slate-400">
                  Lead: {s.equipos_lead} · Pasillo: {s.equipos_pasillo}
                </p>
              </div>
              <div className="text-right">
                <span className="inline-flex items-center rounded-lg bg-[#EDF3FA] px-2.5 py-1 text-sm font-black text-[#003566]">
                  {s.equipos_vendidos} eq.
                </span>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Tabla de Récords */}
      <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-black text-[#001D3D] flex items-center gap-2">
            <Users className="w-4 h-4 text-[#003566]" />
            Ranking de Asesores ({datos?.asesores.length ?? 0})
          </h2>
          {rg && (
            <span className="text-[11px] text-slate-500">
              Componentes/Accesorios (aparte): <b>{rg.total_componentes_accesorios}</b> · Devoluciones/Anuladas descontadas: <b>{rg.total_devoluciones_equipos}</b>
            </span>
          )}
        </div>

        {cargando ? (
          <div className="p-6 space-y-3">
            {[1, 2, 3, 4].map((i) => (
              <div key={i} className="h-12 rounded-xl bg-slate-100 animate-pulse" />
            ))}
          </div>
        ) : !datos || datos.asesores.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            No se encontraron asesores para los filtros seleccionados.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3 text-center w-16">#</th>
                  <th className="px-4 py-3">Asesor</th>
                  <th className="px-4 py-3 text-center">Equipos Vendidos</th>
                  <th className="px-4 py-3 text-center">Equipos Lead</th>
                  <th className="px-4 py-3 text-center">Equipos Pasillo</th>
                  <th className="px-4 py-3 text-right">Monto Equipos</th>
                  <th className="px-4 py-3">Sucursal</th>
                  <th className="px-4 py-3 text-center text-slate-400">Comp. / Dev.</th>
                  <th className="px-4 py-3 text-right">Detalle</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {datos.asesores.map((a) => {
                  const badgePos =
                    a.posicion === 1 && a.equipos_vendidos > 0
                      ? "bg-amber-100 text-amber-800 border-amber-300"
                      : a.posicion === 2 && a.equipos_vendidos > 0
                      ? "bg-slate-200 text-slate-800 border-slate-300"
                      : a.posicion === 3 && a.equipos_vendidos > 0
                      ? "bg-orange-100 text-orange-800 border-orange-300"
                      : "bg-slate-50 text-slate-500 border-slate-200";
                  return (
                    <tr key={a.asesor_id} className="hover:bg-slate-50">
                      <td className="px-4 py-3 text-center">
                        <span
                          className={`inline-flex items-center justify-center w-7 h-7 rounded-full border text-xs font-black ${badgePos}`}
                        >
                          {a.posicion}
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        <p className="font-bold text-slate-900">{a.asesor_nombre}</p>
                        <p className="text-[11px] text-slate-400">{a.rol}</p>
                      </td>
                      <td className="px-4 py-3 text-center">
                        <span
                          className={`inline-flex items-center gap-1 rounded-full px-3 py-1 text-sm font-black ${
                            a.equipos_vendidos > 0
                              ? "bg-[#003566] text-white"
                              : "bg-slate-100 text-slate-400"
                          }`}
                        >
                          <Laptop className="w-3.5 h-3.5" />
                          {a.equipos_vendidos}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-center font-bold text-emerald-700">
                        {a.equipos_lead}
                      </td>
                      <td className="px-4 py-3 text-center font-bold text-blue-700">
                        {a.equipos_pasillo}
                      </td>
                      <td className="px-4 py-3 text-right font-semibold text-slate-700">
                        {fmtUsd(a.monto_equipos_usd)}
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-600">{a.sucursal}</td>
                      <td className="px-4 py-3 text-center text-[11px] text-slate-400">
                        <span title="Componentes/accesorios vendidos aparte (no suman al récord)">
                          +{a.componentes_accesorios_vendidos} comp.
                        </span>
                        {a.devoluciones_equipos > 0 && (
                          <span
                            className="ml-1.5 text-red-500 font-bold"
                            title="Equipos devueltos o anulados (ya descontados)"
                          >
                            (-{a.devoluciones_equipos} dev.)
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <button
                          type="button"
                          onClick={() => setAsesorDetalle(a)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-bold text-slate-700 hover:bg-slate-100 cursor-pointer"
                        >
                          <Eye className="w-3.5 h-3.5" />
                          Auditar ({a.equipos_detalle.length})
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Modal de Auditoría por Serial */}
      {asesorDetalle && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          onClick={() => setAsesorDetalle(null)}
        >
          <div
            className="bg-white rounded-2xl shadow-2xl max-w-4xl w-full max-h-[85vh] flex flex-col overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-6 py-4 border-b border-slate-200 flex items-center justify-between">
              <div>
                <h3 className="text-lg font-black text-[#001D3D]">
                  Auditoría de Equipos — {asesorDetalle.asesor_nombre}
                </h3>
                <p className="text-xs text-slate-500">
                  <b>{asesorDetalle.equipos_vendidos} equipo(s)</b> contabilizados (Lead:{" "}
                  {asesorDetalle.equipos_lead} · Pasillo: {asesorDetalle.equipos_pasillo}) ·{" "}
                  {fmtUsd(asesorDetalle.monto_equipos_usd)}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setAsesorDetalle(null)}
                className="p-2 rounded-xl hover:bg-slate-100 text-slate-500 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-5 overflow-y-auto flex-1">
              {asesorDetalle.equipos_detalle.length === 0 ? (
                <p className="text-sm text-slate-500 text-center py-8">
                  Este asesor no tiene equipos principales contabilizados en el período seleccionado.
                  {asesorDetalle.componentes_accesorios_vendidos > 0 && (
                    <span className="block mt-1 text-xs text-slate-400">
                      (Vendió {asesorDetalle.componentes_accesorios_vendidos} componente(s)/accesorio(s), excluidos del récord de equipos).
                    </span>
                  )}
                </p>
              ) : (
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 border-b border-slate-200 uppercase text-slate-500">
                    <tr>
                      <th className="px-3 py-2">Nota</th>
                      <th className="px-3 py-2">Fecha</th>
                      <th className="px-3 py-2">Serial</th>
                      <th className="px-3 py-2">Equipo</th>
                      <th className="px-3 py-2">Canal</th>
                      <th className="px-3 py-2">Sucursal</th>
                      <th className="px-3 py-2">Cliente</th>
                      <th className="px-3 py-2 text-right">Precio</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {asesorDetalle.equipos_detalle.map((eq, i) => (
                      <tr key={`${eq.venta_id}-${eq.serial}-${i}`} className="hover:bg-slate-50">
                        <td className="px-3 py-2 font-mono font-bold text-[#003566]">
                          {eq.numero_venta}
                        </td>
                        <td className="px-3 py-2 text-slate-600">{eq.fecha}</td>
                        <td className="px-3 py-2 font-mono font-bold text-slate-900">
                          {eq.serial}
                        </td>
                        <td className="px-3 py-2">
                          <p className="font-bold text-slate-800">
                            {eq.marca} {eq.modelo}
                          </p>
                          {eq.configuracion && (
                            <p className="text-[10px] text-slate-500">{eq.configuracion}</p>
                          )}
                        </td>
                        <td className="px-3 py-2">
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                              eq.origen_venta === "LEAD"
                                ? "bg-emerald-50 text-emerald-700"
                                : "bg-blue-50 text-blue-700"
                            }`}
                          >
                            {eq.origen_venta}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-slate-600">{eq.sucursal}</td>
                        <td className="px-3 py-2 text-slate-600">{eq.cliente}</td>
                        <td className="px-3 py-2 text-right font-bold text-slate-800">
                          {fmtUsd(eq.precio_usd)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
