"use client";

import React, { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Cpu, Plus, Save, ShieldAlert } from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { ErrorApi, solicitarApi } from "@/servicios/api";

interface TabuladorCompItem {
  id: number;
  sku: string;
  categoria: string;
  nombre: string;
  origen_tipico: string;
  costo_usd: number | null;
  activo: boolean;
}

export default function PaginaTabuladorComponentes() {
  const { usuario } = usarSesion();
  const esAdmin = usuario?.rol === "DIRECCION" || usuario?.rol === "ADMINISTRACION";

  const [items, setItems] = useState<TabuladorCompItem[]>([]);
  const [topePct, setTopePct] = useState("70");
  const [editCostos, setEditCostos] = useState<Record<number, string>>({});
  const [cargando, setCargando] = useState(true);
  const [mensaje, setMensaje] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Nuevo SKU
  const [nSku, setNSku] = useState("");
  const [nCat, setNCat] = useState("RAM");
  const [nNombre, setNNombre] = useState("");
  const [nCosto, setNCosto] = useState("");

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const res = await solicitarApi<{ items: TabuladorCompItem[]; tope_max_despiece_pct: number }>(
        "/api/subalmacenes/tabulador-componentes"
      );
      setItems(res.items || []);
      setTopePct(String(Math.round((res.tope_max_despiece_pct || 0.7) * 100)));
      const mapa: Record<number, string> = {};
      for (const it of res.items || []) {
        if (it.costo_usd !== null) mapa[it.id] = String(it.costo_usd);
      }
      setEditCostos(mapa);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo cargar el Tabulador de Componentes.");
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  if (!esAdmin) {
    return (
      <div className="p-8 rounded-2xl bg-red-50 border border-red-200 text-red-800 flex items-center gap-3">
        <ShieldAlert className="w-6 h-6 shrink-0" />
        <div>
          <h2 className="font-black">Acceso Restringido</h2>
          <p className="text-xs">Solo Dirección y Administración pueden gestionar el Tabulador de Costeo de Componentes.</p>
        </div>
      </div>
    );
  }

  const guardarTope = async () => {
    setError(null);
    const pctNum = Number(topePct) / 100;
    if (!Number.isFinite(pctNum) || pctNum <= 0.05 || pctNum > 0.95) {
      setError("El tope máximo de despiece debe estar entre 10% y 95%.");
      return;
    }
    try {
      await solicitarApi("/api/subalmacenes/config/tope-despiece", {
        method: "PUT",
        body: JSON.stringify({ tope_max_despiece_pct: pctNum }),
      });
      setMensaje(`Tope máximo de despiece actualizado a ${topePct}%.`);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo actualizar el tope.");
    }
  };

  const guardarCostoItem = async (item: TabuladorCompItem) => {
    const val = Number(editCostos[item.id]);
    if (!Number.isFinite(val) || val <= 0) {
      setError("Ingresa un costo válido mayor a 0.");
      return;
    }
    try {
      await solicitarApi(`/api/subalmacenes/tabulador-componentes/${item.id}`, {
        method: "PUT",
        body: JSON.stringify({ costo_usd: val }),
      });
      setMensaje(`SKU ${item.sku} actualizado a $${val.toFixed(2)}.`);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo actualizar el SKU.");
    }
  };

  const crearNuevoSku = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await solicitarApi("/api/subalmacenes/tabulador-componentes", {
        method: "POST",
        body: JSON.stringify({
          sku: nSku.trim().toUpperCase(),
          categoria: nCat,
          nombre: nNombre.trim(),
          costo_usd: Number(nCosto),
        }),
      });
      setMensaje(`SKU ${nSku.trim().toUpperCase()} creado en el Tabulador.`);
      setNSku("");
      setNNombre("");
      setNCosto("");
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo crear el SKU.");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-[#EDF3FA] text-[#003566] text-xs font-bold">
            <Cpu className="w-3.5 h-3.5" /> Costeo de Despiece y Cementerio
          </span>
          <h1 className="text-2xl font-black text-[#000814] mt-1">
            Tabulador de Componentes Extraídos ({items.length} SKUs)
          </h1>
          <p className="text-sm text-slate-500">
            Precios de referencia para desarme en recepción y deshuese de cementerio con regla contable de tope máximo.
          </p>
        </div>

        <div className="flex items-center gap-2 bg-white border border-slate-200 rounded-2xl p-3">
          <div className="text-xs">
            <p className="font-bold text-slate-700">Tope Máx. Despiece (%)</p>
            <p className="text-[11px] text-slate-400">Evita equipo base en $0.00</p>
          </div>
          <input
            type="number"
            min={10}
            max={95}
            value={topePct}
            onChange={(e) => setTopePct(e.target.value)}
            className="w-16 px-2 py-1.5 rounded-xl border border-slate-300 text-sm font-black text-center tabular-nums"
          />
          <button
            type="button"
            onClick={() => void guardarTope()}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-[#003566] text-white text-xs font-bold cursor-pointer"
          >
            <Save className="w-3.5 h-3.5" /> Guardar
          </button>
        </div>
      </div>

      {error && <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700">{error}</div>}
      {mensaje && (
        <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4" /> {mensaje}
        </div>
      )}

      {/* Alta rápida de nuevo SKU */}
      <form onSubmit={crearNuevoSku} className="bg-white rounded-2xl border border-slate-200 p-4 grid grid-cols-1 sm:grid-cols-5 gap-3 items-end text-xs">
        <div>
          <label className="font-bold text-slate-700">Nuevo SKU *</label>
          <input required value={nSku} onChange={(e) => setNSku(e.target.value)} placeholder="BAT-DELL-5490" className="w-full mt-1 px-3 py-2 rounded-xl border border-slate-300 uppercase" />
        </div>
        <div>
          <label className="font-bold text-slate-700">Categoría</label>
          <select value={nCat} onChange={(e) => setNCat(e.target.value)} className="w-full mt-1 px-3 py-2 rounded-xl border border-slate-300">
            <option value="RAM">RAM</option>
            <option value="DISCO">DISCO</option>
            <option value="CARGADOR">CARGADOR</option>
            <option value="PANTALLA">PANTALLA</option>
            <option value="TECLADO">TECLADO</option>
            <option value="OTRO">OTRO</option>
          </select>
        </div>
        <div className="sm:col-span-2">
          <label className="font-bold text-slate-700">Descripción *</label>
          <input required value={nNombre} onChange={(e) => setNNombre(e.target.value)} placeholder="Nombre del componente..." className="w-full mt-1 px-3 py-2 rounded-xl border border-slate-300" />
        </div>
        <div className="flex items-end gap-2">
          <div className="flex-1">
            <label className="font-bold text-slate-700">Costo USD *</label>
            <input required type="number" step="0.01" min="0.5" value={nCosto} onChange={(e) => setNCosto(e.target.value)} placeholder="15.00" className="w-full mt-1 px-3 py-2 rounded-xl border border-slate-300" />
          </div>
          <button type="submit" className="inline-flex items-center gap-1 px-3.5 py-2 rounded-xl bg-[#003566] text-white font-bold cursor-pointer">
            <Plus className="w-4 h-4" /> Agregar
          </button>
        </div>
      </form>

      {/* Tabla de los 27+ SKUs */}
      <div className="bg-white rounded-2xl border border-slate-200 p-4 overflow-x-auto">
        {cargando ? (
          <p className="text-sm text-slate-500 py-8 text-center">Cargando tabulador...</p>
        ) : (
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-left text-slate-500 uppercase">
                <th className="py-2 pr-3">SKU</th>
                <th className="py-2 pr-3">Categoría</th>
                <th className="py-2 pr-3">Nombre</th>
                <th className="py-2 pr-3">Origen Típico</th>
                <th className="py-2 pr-3 text-right">Costo Tabulador (USD)</th>
                <th className="py-2 text-right">Acción</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 tabular-nums">
              {items.map((it) => (
                <tr key={it.id} className="hover:bg-slate-50">
                  <td className="py-2 pr-3 font-mono font-bold text-[#003566]">{it.sku}</td>
                  <td className="py-2 pr-3 font-semibold">{it.categoria}</td>
                  <td className="py-2 pr-3 text-slate-800">{it.nombre}</td>
                  <td className="py-2 pr-3 text-slate-500">{it.origen_tipico}</td>
                  <td className="py-2 pr-3 text-right">
                    <input
                      type="number"
                      step="0.01"
                      value={editCostos[it.id] ?? ""}
                      onChange={(e) => setEditCostos((prev) => ({ ...prev, [it.id]: e.target.value }))}
                      className="w-24 px-2 py-1 rounded-lg border border-slate-300 text-right font-bold"
                    />
                  </td>
                  <td className="py-2 text-right">
                    <button
                      type="button"
                      onClick={() => void guardarCostoItem(it)}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#EDF3FA] hover:bg-[#003566] hover:text-white text-[#003566] font-bold cursor-pointer"
                    >
                      <Save className="w-3.5 h-3.5" /> Guardar
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
