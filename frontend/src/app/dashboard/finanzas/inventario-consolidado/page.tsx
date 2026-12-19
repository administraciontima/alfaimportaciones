"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  BarChart3,
  Boxes,
  CheckCircle2,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { usarAutoRefresco } from "@/lib/autoSync";
import { tienePermisoModulo } from "@/lib/permisos";
import { ErrorApi, solicitarApi } from "@/servicios/api";

interface BloqueItem {
  clave: string;
  nombre: string;
  cuenta_contable: string;
  unidades: number;
  valor_usd: number;
}

interface InventarioConsolidadoResp {
  fecha_corte: string;
  bloque_operativo: {
    titulo: string;
    subtotal_usd: number;
    total_unidades: number;
    items: BloqueItem[];
  };
  bloque_cuarentena: {
    titulo: string;
    subtotal_usd: number;
    total_unidades: number;
    items: BloqueItem[];
  };
  resumen_global: {
    total_inventario_usd: number;
    porcentaje_operativo: number;
    porcentaje_cuarentena: number;
    balance_cuadrado: boolean;
    diferencia_cuadre_usd: number;
  };
}

function fmtUsd(v: number): string {
  return `$${Number(v || 0).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export default function PaginaInventarioConsolidado() {
  const { usuario } = usarSesion();
  const tieneAcceso = tienePermisoModulo(
    usuario?.permisos_efectivos,
    "contabilidad",
    ["DIRECCION", "ADMINISTRACION", "DIRECTOR"].includes(usuario?.rol || "")
  );

  const [datos, setDatos] = useState<InventarioConsolidadoResp | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    if (!tieneAcceso) return;
    setCargando(true);
    setError(null);
    try {
      const resp = await solicitarApi<InventarioConsolidadoResp>(
        "/api/contabilidad/inventario-consolidado"
      );
      setDatos(resp);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el Inventario Consolidado."
      );
    } finally {
      setCargando(false);
    }
  }, [tieneAcceso]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar, { deshabilitado: !tieneAcceso });

  if (!tieneAcceso) {
    return (
      <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center space-y-2">
        <ShieldCheck className="w-10 h-10 text-red-500 mx-auto" />
        <h2 className="text-lg font-black text-slate-900">Acceso restringido</h2>
        <p className="text-sm text-slate-500">
          El Tablero Consolidado de Inventarios está reservado para Administración y Dirección.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-black text-[#001D3D] flex items-center gap-2">
            <BarChart3 className="w-7 h-7 text-[#003566]" />
            Tablero Consolidado de Inventarios
          </h1>
          <p className="text-xs text-slate-500">
            Valoración en tiempo real separando Inventario Operativo vs. Inventario en Cuarentena / Dañados (Balance cuadrado $0.00).
          </p>
        </div>
        <div className="flex items-center gap-2">
          {datos && (
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-black ${
                datos.resumen_global.balance_cuadrado
                  ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                  : "bg-red-50 text-red-700 border border-red-200"
              }`}
            >
              <CheckCircle2 className="w-3.5 h-3.5" />
              Balance {datos.resumen_global.balance_cuadrado ? "Cuadrado ($0.00)" : `Dif: ${fmtUsd(datos.resumen_global.diferencia_cuadre_usd)}`}
            </span>
          )}
          <button
            type="button"
            onClick={() => void cargar()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer"
          >
            <RefreshCw className={`w-4 h-4 ${cargando ? "animate-spin" : ""}`} />
            Actualizar
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {datos && (
        <>
          {/* Resumen Global */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div className="bg-white rounded-2xl border border-slate-200 p-5">
              <span className="text-xs font-bold uppercase text-slate-500">
                Inventario Total Consolidado
              </span>
              <p className="text-3xl font-black text-[#001D3D] mt-1">
                {fmtUsd(datos.resumen_global.total_inventario_usd)}
              </p>
              <p className="text-xs text-slate-400 mt-1">Fecha corte: {datos.fecha_corte}</p>
            </div>
            <div className="bg-emerald-50 rounded-2xl border border-emerald-200 p-5">
              <span className="text-xs font-bold uppercase text-emerald-800">
                Bloque 1 — Inventario Operativo ({datos.resumen_global.porcentaje_operativo}%)
              </span>
              <p className="text-3xl font-black text-emerald-950 mt-1">
                {fmtUsd(datos.bloque_operativo.subtotal_usd)}
              </p>
              <p className="text-xs text-emerald-700 mt-1">
                {datos.bloque_operativo.total_unidades} unidades disponibles / en proceso
              </p>
            </div>
            <div className="bg-red-50 rounded-2xl border border-red-200 p-5">
              <span className="text-xs font-bold uppercase text-red-800">
                Bloque 2 — Cuarentena / Dañados ({datos.resumen_global.porcentaje_cuarentena}%)
              </span>
              <p className="text-3xl font-black text-red-950 mt-1">
                {fmtUsd(datos.bloque_cuarentena.subtotal_usd)}
              </p>
              <p className="text-xs text-red-700 mt-1">
                {datos.bloque_cuarentena.total_unidades} unidades en Incidencias / Cementerio / Dañados
              </p>
            </div>
          </div>

          {/* Bloque 1: Operativo */}
          <div className="bg-white rounded-2xl border border-emerald-200 overflow-hidden">
            <div className="px-5 py-3.5 bg-emerald-50 border-b border-emerald-200 flex items-center justify-between">
              <h2 className="text-sm font-black text-emerald-950 flex items-center gap-2">
                <Boxes className="w-4 h-4 text-emerald-700" />
                Bloque 1 — {datos.bloque_operativo.titulo}
              </h2>
              <span className="text-sm font-black text-emerald-900">
                {fmtUsd(datos.bloque_operativo.subtotal_usd)}
              </span>
            </div>
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-5 py-3">Ubicación / Sub-Almacén</th>
                  <th className="px-5 py-3">Cuenta Contable</th>
                  <th className="px-5 py-3 text-center">Unidades</th>
                  <th className="px-5 py-3 text-right">Valoración USD</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {datos.bloque_operativo.items.map((it) => (
                  <tr key={it.clave} className="hover:bg-slate-50">
                    <td className="px-5 py-3 font-bold text-slate-800">{it.nombre}</td>
                    <td className="px-5 py-3 font-mono text-xs text-[#003566] font-bold">
                      {it.cuenta_contable}
                    </td>
                    <td className="px-5 py-3 text-center font-semibold">{it.unidades}</td>
                    <td className="px-5 py-3 text-right font-black text-slate-900">
                      {fmtUsd(it.valor_usd)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Bloque 2: Cuarentena / Dañados */}
          <div className="bg-white rounded-2xl border border-red-200 overflow-hidden">
            <div className="px-5 py-3.5 bg-red-50 border-b border-red-200 flex items-center justify-between">
              <h2 className="text-sm font-black text-red-950 flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 text-red-600" />
                Bloque 2 — {datos.bloque_cuarentena.titulo}
              </h2>
              <span className="text-sm font-black text-red-900">
                {fmtUsd(datos.bloque_cuarentena.subtotal_usd)}
              </span>
            </div>
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-5 py-3">Sub-Almacén en Cuarentena</th>
                  <th className="px-5 py-3">Cuenta Contable</th>
                  <th className="px-5 py-3 text-center">Unidades</th>
                  <th className="px-5 py-3 text-right">Valoración USD</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {datos.bloque_cuarentena.items.map((it) => (
                  <tr key={it.clave} className="hover:bg-slate-50">
                    <td className="px-5 py-3 font-bold text-slate-800">{it.nombre}</td>
                    <td className="px-5 py-3 font-mono text-xs text-red-700 font-bold">
                      {it.cuenta_contable}
                    </td>
                    <td className="px-5 py-3 text-center font-semibold">{it.unidades}</td>
                    <td className="px-5 py-3 text-right font-black text-red-900">
                      {fmtUsd(it.valor_usd)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
