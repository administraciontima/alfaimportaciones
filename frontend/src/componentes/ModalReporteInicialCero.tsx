"use client";

import React, { useMemo, useState } from "react";
import { CheckCircle2, Copy, FileSpreadsheet, Percent, X } from "lucide-react";
import { copiarTextoPortapapeles } from "@/lib/whatsapp";
import { formatearUsd } from "@/servicios/api";
import type { VentaResumen } from "@/tipos/finanzas";

export interface FilaInicialCero {
  venta: VentaResumen;
  modalidad: "CASHEA_0" | "CREDITO_0";
  etiquetaModalidad: string;
  montoFinanciadoUsd: number;
  equiposResumen: string;
}

export function extraerVentasInicialCero(ventas: VentaResumen[]): FilaInicialCero[] {
  const resultado: FilaInicialCero[] = [];
  for (const v of ventas) {
    const est = (v.estado || "").toUpperCase();
    if (est === "ANULADA" || est === "CANCELADA") continue;

    const pagosActivos = (v.pagos || []).filter((p) => !p.anulado);
    const pagosCashea = pagosActivos.filter((p) =>
      (p.instrumento || "").toLowerCase().includes("cashea")
    );
    const pagosNoCashea = pagosActivos.filter(
      (p) => !(p.instrumento || "").toLowerCase().includes("cashea")
    );
    const totalCashea = pagosCashea.reduce(
      (acc, p) => acc + Number(p.usd_nominal || 0),
      0
    );
    const esCashea = Boolean(v.es_cashea) || totalCashea > 0;
    const totalReg = Number(v.total_regular_usd || 0);
    const totalPromo = Number(v.total_promo_usd || 0);

    const equiposResumen = (v.detalles || [])
      .map((d) => {
        const desc = (d.descripcion_completa || d.descripcion || "Ítem").trim();
        return `${d.cantidad}x ${desc}${d.serial ? ` [${d.serial}]` : ""}`;
      })
      .join(" + ");

    if (esCashea) {
      const inicialUsd = Math.max(0, totalReg - totalCashea);
      const sinPagoInicial = pagosNoCashea.length === 0 || inicialUsd <= 0.05;
      if (sinPagoInicial && totalReg > 0) {
        resultado.push({
          venta: v,
          modalidad: "CASHEA_0",
          etiquetaModalidad: "Cashea · Inicial 0%",
          montoFinanciadoUsd: totalCashea > 0 ? totalCashea : totalReg,
          equiposResumen,
        });
      }
    } else if (est === "CON_SALDO") {
      const cubierto = pagosActivos.reduce(
        (acc, p) => acc + Number(p.cubre_promo_usd || 0),
        0
      );
      if (cubierto <= 0.05 && totalPromo > 0) {
        resultado.push({
          venta: v,
          modalidad: "CREDITO_0",
          etiquetaModalidad: "Crédito · Inicial 0%",
          montoFinanciadoUsd: totalPromo,
          equiposResumen,
        });
      }
    }
  }
  return resultado;
}

function hoyIso(): string {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function inicioSemanaIso(): string {
  const d = new Date();
  const day = d.getDay();
  const diff = d.getDate() - day + (day === 0 ? -6 : 1);
  const lunes = new Date(d.getFullYear(), d.getMonth(), diff);
  return `${lunes.getFullYear()}-${String(lunes.getMonth() + 1).padStart(2, "0")}-${String(lunes.getDate()).padStart(2, "0")}`;
}

function inicioMesIso(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-01`;
}

interface Props {
  abierto: boolean;
  onCerrar: () => void;
  ventas: VentaResumen[];
}

export default function ModalReporteInicialCero({ abierto, onCerrar, ventas }: Props) {
  const [rangoRapido, setRangoRapido] = useState<"TODAS" | "HOY" | "SEMANA" | "MES" | "CUSTOM">("TODAS");
  const [fechaDesde, setFechaDesde] = useState("");
  const [fechaHasta, setFechaHasta] = useState("");
  const [sucursalFiltro, setSucursalFiltro] = useState("TODAS");
  const [copiado, setCopiado] = useState(false);

  const todasInicialCero = useMemo(() => extraerVentasInicialCero(ventas), [ventas]);

  const sucursalesDisponibles = useMemo(() => {
    const set = new Set<string>();
    for (const f of todasInicialCero) {
      if (f.venta.sucursal) set.add(f.venta.sucursal);
    }
    return Array.from(set).sort();
  }, [todasInicialCero]);

  const filasFiltradas = useMemo(() => {
    let desde = fechaDesde;
    let hasta = fechaHasta;
    if (rangoRapido === "HOY") {
      desde = hoyIso();
      hasta = hoyIso();
    } else if (rangoRapido === "SEMANA") {
      desde = inicioSemanaIso();
      hasta = hoyIso();
    } else if (rangoRapido === "MES") {
      desde = inicioMesIso();
      hasta = hoyIso();
    } else if (rangoRapido === "TODAS") {
      desde = "";
      hasta = "";
    }

    return todasInicialCero.filter((f) => {
      const fechaV = (f.venta.fecha || "").slice(0, 10);
      if (desde && fechaV < desde) return false;
      if (hasta && fechaV > hasta) return false;
      if (sucursalFiltro !== "TODAS" && (f.venta.sucursal || "") !== sucursalFiltro) {
        return false;
      }
      return true;
    });
  }, [todasInicialCero, rangoRapido, fechaDesde, fechaHasta, sucursalFiltro]);

  const kpis = useMemo(() => {
    let casheaCant = 0;
    let casheaUsd = 0;
    let creditoCant = 0;
    let creditoUsd = 0;
    for (const f of filasFiltradas) {
      if (f.modalidad === "CASHEA_0") {
        casheaCant += 1;
        casheaUsd += f.montoFinanciadoUsd;
      } else {
        creditoCant += 1;
        creditoUsd += f.montoFinanciadoUsd;
      }
    }
    return {
      totalCant: filasFiltradas.length,
      totalUsd: casheaUsd + creditoUsd,
      casheaCant,
      casheaUsd,
      creditoCant,
      creditoUsd,
    };
  }, [filasFiltradas]);

  if (!abierto) return null;

  const generarTextoWhatsApp = (): string => {
    const etiquetaPeriodo =
      rangoRapido === "HOY"
        ? `Hoy (${hoyIso()})`
        : rangoRapido === "SEMANA"
        ? `Esta semana (${inicioSemanaIso()} al ${hoyIso()})`
        : rangoRapido === "MES"
        ? `Este mes (${inicioMesIso()} al ${hoyIso()})`
        : rangoRapido === "CUSTOM"
        ? `${fechaDesde || "Inicio"} al ${fechaHasta || "Hoy"}`
        : "Histórico completo";

    const lineas: string[] = [
      `📊 *REPORTE DE VENTAS CON INICIAL 0% — ALFA DIGITAL STORE*`,
      `📅 Período: *${etiquetaPeriodo}*`,
      `🏪 Sucursal: *${sucursalFiltro === "TODAS" ? "Todas" : sucursalFiltro}*`,
      "",
      `📌 *Resumen:*`,
      `• Total ventas Inicial 0%: *${kpis.totalCant}* — *${formatearUsd(kpis.totalUsd)}*`,
      `• Cashea (Inicial 0%): *${kpis.casheaCant}* (${formatearUsd(kpis.casheaUsd)})`,
      `• Crédito (Inicial 0%): *${kpis.creditoCant}* (${formatearUsd(kpis.creditoUsd)})`,
      "",
      `🧾 *Detalle:*`,
    ];

    if (filasFiltradas.length === 0) {
      lineas.push("_No se registraron ventas con inicial 0% en este período._");
    } else {
      for (const f of filasFiltradas) {
        const v = f.venta;
        const ordenTxt = v.numero_orden_cashea ? ` · Orden Cashea: ${v.numero_orden_cashea}` : "";
        lineas.push(
          `• *${v.numero_venta}* (${v.fecha}) · ${v.sucursal || "Tienda"} · ${f.etiquetaModalidad}${ordenTxt}`
        );
        lineas.push(
          `  👤 ${v.cliente}${v.cliente_rif ? ` (${v.cliente_rif})` : ""} · 🤝 ${v.asesor || "Tienda"}`
        );
        lineas.push(
          `  💻 ${f.equiposResumen} — *${formatearUsd(f.montoFinanciadoUsd)}*`
        );
      }
    }

    return lineas.join("\n");
  };

  const copiarReporteWa = async () => {
    await copiarTextoPortapapeles(generarTextoWhatsApp());
    setCopiado(true);
    setTimeout(() => setCopiado(false), 2500);
  };

  const descargarCsv = () => {
    const headers = [
      "Fecha",
      "Nro Nota",
      "Sucursal",
      "Modalidad",
      "Orden Cashea",
      "Cliente",
      "Cedula/RIF",
      "Telefono",
      "Asesor",
      "Origen",
      "Equipos / Items",
      "Monto Financiado USD",
    ];
    const esc = (val: string | number | null | undefined) =>
      `"${String(val ?? "").replace(/"/g, '""')}"`;

    const rows = filasFiltradas.map((f) => [
      f.venta.fecha,
      f.venta.numero_venta,
      f.venta.sucursal || "",
      f.etiquetaModalidad,
      f.venta.numero_orden_cashea || "",
      f.venta.cliente,
      f.venta.cliente_rif || "",
      f.venta.cliente_telefono || "",
      f.venta.asesor || "",
      f.venta.origen_venta || "PASILLO",
      f.equiposResumen,
      f.montoFinanciadoUsd.toFixed(2),
    ]);

    const csv = "\uFEFF" + [headers, ...rows].map((r) => r.map(esc).join(",")).join("\r\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `Reporte_Ventas_Inicial_Cero_${hoyIso()}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4">
      <div className="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-5xl max-h-[90vh] flex flex-col overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between gap-3 px-5 py-4 bg-gradient-to-r from-[#4C1D95] to-[#6D28D9] text-white">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-white/15 flex items-center justify-center">
              <Percent className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-base font-black leading-tight">
                Reporte de Ventas con Inicial 0%
              </h3>
              <p className="text-xs text-purple-100">
                Ventas por Cashea o Crédito donde el cliente canceló $0.00 de inicial
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onCerrar}
            className="p-1.5 rounded-lg hover:bg-white/15 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Filtros y KPIs */}
        <div className="p-5 space-y-4 border-b border-slate-200 bg-slate-50/70">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-1.5">
              {(
                [
                  ["TODAS", "Todas"],
                  ["HOY", "Hoy"],
                  ["SEMANA", "Esta Semana"],
                  ["MES", "Este Mes"],
                  ["CUSTOM", "Rango"],
                ] as const
              ).map(([clave, label]) => (
                <button
                  key={clave}
                  type="button"
                  onClick={() => setRangoRapido(clave)}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold cursor-pointer transition ${
                    rangoRapido === clave
                      ? "bg-[#6D28D9] text-white"
                      : "bg-white text-slate-700 border border-slate-200 hover:bg-slate-100"
                  }`}
                >
                  {label}
                </button>
              ))}
              {rangoRapido === "CUSTOM" && (
                <div className="flex items-center gap-1.5 ml-1">
                  <input
                    type="date"
                    value={fechaDesde}
                    onChange={(e) => setFechaDesde(e.target.value)}
                    className="px-2 py-1 rounded-lg border border-slate-300 text-xs bg-white"
                  />
                  <span className="text-xs text-slate-400">a</span>
                  <input
                    type="date"
                    value={fechaHasta}
                    onChange={(e) => setFechaHasta(e.target.value)}
                    className="px-2 py-1 rounded-lg border border-slate-300 text-xs bg-white"
                  />
                </div>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <select
                value={sucursalFiltro}
                onChange={(e) => setSucursalFiltro(e.target.value)}
                className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-semibold bg-white"
              >
                <option value="TODAS">Todas las sucursales</option>
                {sucursalesDisponibles.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>

              <button
                type="button"
                onClick={() => void copiarReporteWa()}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
              >
                {copiado ? (
                  <CheckCircle2 className="w-3.5 h-3.5" />
                ) : (
                  <Copy className="w-3.5 h-3.5" />
                )}
                {copiado ? "¡Copiado!" : "Copiar para WhatsApp"}
              </button>

              <button
                type="button"
                onClick={descargarCsv}
                disabled={filasFiltradas.length === 0}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold cursor-pointer disabled:opacity-40"
              >
                <FileSpreadsheet className="w-3.5 h-3.5" />
                Descargar Excel
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="rounded-xl bg-white border border-purple-200 p-3">
              <p className="text-[11px] font-bold uppercase text-purple-700">
                Total Ventas Inicial 0%
              </p>
              <p className="text-xl font-black text-slate-900 mt-0.5">
                {kpis.totalCant}{" "}
                <span className="text-sm font-bold text-purple-700">
                  ({formatearUsd(kpis.totalUsd)})
                </span>
              </p>
            </div>
            <div className="rounded-xl bg-white border border-slate-200 p-3">
              <p className="text-[11px] font-bold uppercase text-slate-500">
                Cashea · Inicial 0%
              </p>
              <p className="text-xl font-black text-slate-900 mt-0.5">
                {kpis.casheaCant}{" "}
                <span className="text-sm font-bold text-slate-600">
                  ({formatearUsd(kpis.casheaUsd)})
                </span>
              </p>
            </div>
            <div className="rounded-xl bg-white border border-slate-200 p-3">
              <p className="text-[11px] font-bold uppercase text-slate-500">
                Crédito · Inicial 0%
              </p>
              <p className="text-xl font-black text-slate-900 mt-0.5">
                {kpis.creditoCant}{" "}
                <span className="text-sm font-bold text-slate-600">
                  ({formatearUsd(kpis.creditoUsd)})
                </span>
              </p>
            </div>
          </div>
        </div>

        {/* Tabla */}
        <div className="flex-1 overflow-auto p-5">
          {filasFiltradas.length === 0 ? (
            <div className="text-center py-12 text-slate-400 text-sm">
              No se encontraron ventas con inicial 0% para el filtro seleccionado.
            </div>
          ) : (
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500 uppercase text-[11px]">
                  <th className="py-2 pr-3">Fecha / Nota</th>
                  <th className="py-2 pr-3">Sucursal</th>
                  <th className="py-2 pr-3">Cliente</th>
                  <th className="py-2 pr-3">Asesor</th>
                  <th className="py-2 pr-3">Equipos / Ítems</th>
                  <th className="py-2 pr-3">Modalidad</th>
                  <th className="py-2 text-right">Financiado USD</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filasFiltradas.map((f) => (
                  <tr key={f.venta.id} className="hover:bg-purple-50/40">
                    <td className="py-2.5 pr-3 whitespace-nowrap">
                      <div className="font-black text-slate-900">{f.venta.numero_venta}</div>
                      <div className="text-[11px] text-slate-500">{f.venta.fecha}</div>
                    </td>
                    <td className="py-2.5 pr-3 whitespace-nowrap text-slate-700 font-semibold">
                      {f.venta.sucursal || "—"}
                    </td>
                    <td className="py-2.5 pr-3">
                      <div className="font-bold text-slate-900">{f.venta.cliente}</div>
                      <div className="text-[11px] text-slate-500">
                        {[f.venta.cliente_rif, f.venta.cliente_telefono]
                          .filter(Boolean)
                          .join(" · ") || "—"}
                      </div>
                    </td>
                    <td className="py-2.5 pr-3 whitespace-nowrap text-slate-700">
                      {f.venta.asesor || "Tienda"}
                    </td>
                    <td className="py-2.5 pr-3 max-w-xs text-slate-700">
                      {f.equiposResumen}
                    </td>
                    <td className="py-2.5 pr-3 whitespace-nowrap">
                      <span
                        className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-bold ${
                          f.modalidad === "CASHEA_0"
                            ? "bg-purple-100 text-purple-800"
                            : "bg-amber-100 text-amber-800"
                        }`}
                      >
                        {f.etiquetaModalidad}
                      </span>
                      {f.venta.numero_orden_cashea && (
                        <div className="text-[10px] text-slate-500 mt-0.5">
                          Orden: {f.venta.numero_orden_cashea}
                        </div>
                      )}
                    </td>
                    <td className="py-2.5 text-right whitespace-nowrap font-black text-slate-900">
                      {formatearUsd(f.montoFinanciadoUsd)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}
