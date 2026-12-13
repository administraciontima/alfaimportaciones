"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  DollarSign,
  Percent,
  Save,
  Search,
  Sliders,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { ErrorApi, solicitarApi } from "@/servicios/api";

interface TabuladorCpuItem {
  id: number;
  marca_cpu: "INTEL" | "AMD";
  familia: string;
  generacion_serie: string;
  pantalla_base: string;
  equivalente_intel: string;
  ejemplos: string;
  precio_base_usd: number;
  activo: boolean;
}

interface TabuladorAdicionalItem {
  id: number;
  clave: string;
  etiqueta: string;
  categoria: string;
  valor: number;
}

interface TabuladorResp {
  cpus: TabuladorCpuItem[];
  adicionales: TabuladorAdicionalItem[];
}

export default function PaginaTabuladorPrecios() {
  const { usuario } = usarSesion();
  const esDireccion = usuario?.rol === "DIRECCION";

  const [cpus, setCpus] = useState<TabuladorCpuItem[]>([]);
  const [adicionales, setAdicionales] = useState<TabuladorAdicionalItem[]>([]);
  const [preciosEdit, setPreciosEdit] = useState<Record<number, string>>({});
  const [adicionalesEdit, setAdicionalesEdit] = useState<Record<string, string>>({});
  const [filtroMarca, setFiltroMarca] = useState<"TODAS" | "INTEL" | "AMD">("TODAS");
  const [busqueda, setBusqueda] = useState("");
  const [cargando, setCargando] = useState(true);
  const [guardandoId, setGuardandoId] = useState<number | null>(null);
  const [guardandoAd, setGuardandoAd] = useState(false);

  // Ajuste masivo (% o Monto Fijo USD)
  const [tipoAjuste, setTipoAjuste] = useState<"MONTO_USD" | "PORCENTAJE">("MONTO_USD");
  const [valorAjuste, setValorAjuste] = useState("10");
  const [marcaAjuste, setMarcaAjuste] = useState<"TODAS" | "INTEL" | "AMD">("TODAS");
  const [motivoAjuste, setMotivoAjuste] = useState("");
  const [aplicandoAjuste, setAplicandoAjuste] = useState(false);

  const [mensaje, setMensaje] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const data = await solicitarApi<TabuladorResp>("/api/tabulador-precios");
      setCpus(data.cpus || []);
      setAdicionales(data.adicionales || []);
      const pMap: Record<number, string> = {};
      for (const c of data.cpus || []) pMap[c.id] = String(c.precio_base_usd);
      setPreciosEdit(pMap);
      const aMap: Record<string, string> = {};
      for (const a of data.adicionales || []) aMap[a.clave] = String(a.valor);
      setAdicionalesEdit(aMap);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cargando el Tabulador 2026.");
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  if (!esDireccion) {
    return (
      <div className="rounded-2xl border border-red-200 bg-red-50 p-6 text-sm font-semibold text-red-700">
        Acceso restringido: solo el rol <strong>DIRECCIÓN</strong> puede administrar el Tabulador de Precios 2026.
      </div>
    );
  }

  const guardarFilaCpu = async (cpu: TabuladorCpuItem) => {
    setError(null);
    setMensaje(null);
    const val = Number(preciosEdit[cpu.id]);
    if (!Number.isFinite(val) || val < 0) {
      setError("Ingresa un precio USD válido mayor o igual a 0.");
      return;
    }
    setGuardandoId(cpu.id);
    try {
      const resp = await solicitarApi<{ actualizados: number; preservados_manual: number }>(
        `/api/tabulador-precios/cpu/${cpu.id}`,
        {
          method: "PUT",
          body: JSON.stringify({ precio_base_usd: val, recalcular_inventario: true }),
        }
      );
      setMensaje(
        `${cpu.marca_cpu} ${cpu.familia} (${cpu.generacion_serie}) actualizado a $${val.toFixed(
          2
        )}. Equipos recalculados: ${resp.actualizados} (manuales preservados: ${
          resp.preservados_manual
        }).`
      );
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo actualizar la fila.");
    } finally {
      setGuardandoId(null);
    }
  };

  const guardarAdicionales = async () => {
    setError(null);
    setMensaje(null);
    setGuardandoAd(true);
    try {
      const valores: Record<string, number> = {};
      for (const a of adicionales) {
        const n = Number(adicionalesEdit[a.clave]);
        if (Number.isFinite(n) && n >= 0) valores[a.clave] = n;
      }
      const resp = await solicitarApi<{ actualizados: number; preservados_manual: number }>(
        "/api/tabulador-precios/adicionales",
        {
          method: "PUT",
          body: JSON.stringify({ valores, recalcular_inventario: true }),
        }
      );
      setMensaje(
        `Adicionales y umbral guardados. Equipos recalculados: ${resp.actualizados} (manuales preservados: ${resp.preservados_manual}).`
      );
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudieron guardar los adicionales.");
    } finally {
      setGuardandoAd(false);
    }
  };

  const aplicarAjusteMasivo = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setMensaje(null);
    const val = Number(valorAjuste);
    if (!Number.isFinite(val) || val === 0) {
      setError("Indica un valor distinto de 0 (positivo para subir, negativo para bajar).");
      return;
    }
    setAplicandoAjuste(true);
    try {
      const resp = await solicitarApi<{
        filas_cpu_ajustadas: number;
        equipos_recalculados: number;
        equipos_manuales_preservados: number;
      }>("/api/tabulador-precios/ajuste-porcentual", {
        method: "POST",
        body: JSON.stringify({
          tipo_ajuste: tipoAjuste,
          valor: val,
          marca_cpu: marcaAjuste,
          motivo: motivoAjuste.trim(),
        }),
      });
      const desc =
        tipoAjuste === "MONTO_USD"
          ? `${val > 0 ? "+" : ""}$${val.toFixed(2)} USD`
          : `${val > 0 ? "+" : ""}${val}%`;
      setMensaje(
        `Ajuste masivo (${desc} en ${marcaAjuste}) aplicado a ${resp.filas_cpu_ajustadas} filas CPU. Equipos recalculados: ${resp.equipos_recalculados} · Manuales preservados: ${resp.equipos_manuales_preservados}.`
      );
      setMotivoAjuste("");
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo aplicar el ajuste masivo.");
    } finally {
      setAplicandoAjuste(false);
    }
  };

  const cpusFiltrados = cpus.filter((c) => {
    if (filtroMarca !== "TODAS" && c.marca_cpu !== filtroMarca) return false;
    if (busqueda.trim()) {
      const q = busqueda.toLowerCase();
      return (
        c.familia.toLowerCase().includes(q) ||
        c.generacion_serie.toLowerCase().includes(q) ||
        c.ejemplos.toLowerCase().includes(q) ||
        c.equivalente_intel.toLowerCase().includes(q)
      );
    }
    return true;
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-black text-[#001D3D] flex items-center gap-2">
            <Cpu className="w-6 h-6 text-[#003566]" />
            Tabulador de Precios 2026 (Intel &amp; AMD)
          </h1>
          <p className="text-xs text-slate-500 mt-0.5">
            Motor automático sobre base 8 GB RAM · 128 GB SSD · Pantalla 14&quot;. Los equipos con candado manual nunca se sobrescriben.
          </p>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full bg-[#EDF3FA] px-3 py-1 text-xs font-bold text-[#003566]">
          {cpus.length} filas CPU activas
        </span>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-semibold text-red-700">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {mensaje && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-800">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{mensaje}</span>
        </div>
      )}

      {/* Ajuste Masivo (% o Monto Fijo USD) */}
      <form
        onSubmit={aplicarAjusteMasivo}
        className="rounded-2xl border border-[#003566]/20 bg-[#EDF3FA]/60 p-5 space-y-4"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-black text-[#001D3D] flex items-center gap-2">
              <Sliders className="w-4 h-4 text-[#003566]" />
              Ajuste Masivo del Tabulador
            </h2>
            <p className="text-xs text-slate-600">
              Sube o baja todos los precios base por monto fijo en divisas (ej. +$10 / -$10) o por porcentaje (ej. +5%).
            </p>
          </div>
          <div className="inline-flex rounded-xl border border-slate-200 bg-white p-1">
            <button
              type="button"
              onClick={() => setTipoAjuste("MONTO_USD")}
              className={`inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                tipoAjuste === "MONTO_USD"
                  ? "bg-[#003566] text-white"
                  : "text-slate-600 hover:bg-slate-50"
              }`}
            >
              <DollarSign className="w-3.5 h-3.5" />
              Monto Fijo ($ USD)
            </button>
            <button
              type="button"
              onClick={() => setTipoAjuste("PORCENTAJE")}
              className={`inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                tipoAjuste === "PORCENTAJE"
                  ? "bg-[#003566] text-white"
                  : "text-slate-600 hover:bg-slate-50"
              }`}
            >
              <Percent className="w-3.5 h-3.5" />
              Porcentaje (%)
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-4 gap-3 items-end">
          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              {tipoAjuste === "MONTO_USD" ? "Monto USD (+ o -)" : "Porcentaje % (+ o -)"}
            </label>
            <input
              type="number"
              step="0.5"
              required
              value={valorAjuste}
              onChange={(e) => setValorAjuste(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm font-bold tabular-nums"
            />
          </div>
          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">Aplicar a</label>
            <select
              value={marcaAjuste}
              onChange={(e) => setMarcaAjuste(e.target.value as "TODAS" | "INTEL" | "AMD")}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm font-semibold"
            >
              <option value="TODAS">Todas (Intel y AMD)</option>
              <option value="INTEL">Solo Intel</option>
              <option value="AMD">Solo AMD Ryzen / Athlon</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">Motivo (auditoría)</label>
            <input
              type="text"
              value={motivoAjuste}
              onChange={(e) => setMotivoAjuste(e.target.value)}
              placeholder="Ej. Ajuste temporada / flete"
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm"
            />
          </div>
          <button
            type="submit"
            disabled={aplicandoAjuste}
            className="rounded-xl bg-[#003566] hover:bg-[#001D3D] px-4 py-2.5 text-xs font-bold text-white disabled:opacity-50 cursor-pointer"
          >
            {aplicandoAjuste ? "Aplicando..." : "Aplicar Ajuste Masivo"}
          </button>
        </div>
      </form>

      {/* Tabla Editable de Adicionales */}
      <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
        <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50 px-5 py-3.5">
          <h2 className="text-xs font-black uppercase tracking-wider text-[#003566]">
            Reglas de Adicionales (SSD, RAM, Pantalla, Extras y Umbral de Margen)
          </h2>
          <button
            type="button"
            disabled={guardandoAd}
            onClick={() => void guardarAdicionales()}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#003566] hover:bg-[#001D3D] px-3.5 py-2 text-xs font-bold text-white disabled:opacity-50"
          >
            <Save className="w-3.5 h-3.5" />
            {guardandoAd ? "Guardando..." : "Guardar Adicionales"}
          </button>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 p-4">
          {adicionales.map((a) => (
            <div
              key={a.clave}
              className="flex items-center justify-between gap-2 rounded-xl border border-slate-200 px-3 py-2.5"
            >
              <div>
                <div className="text-xs font-bold text-slate-800">{a.etiqueta}</div>
                <div className="text-[10px] font-mono text-slate-400">{a.clave}</div>
              </div>
              <input
                type="number"
                step="0.5"
                min="0"
                value={adicionalesEdit[a.clave] ?? ""}
                onChange={(e) =>
                  setAdicionalesEdit((prev) => ({ ...prev, [a.clave]: e.target.value }))
                }
                className="w-24 rounded-lg border border-slate-300 px-2.5 py-1.5 text-right text-sm font-bold text-[#001D3D] tabular-nums"
              />
            </div>
          ))}
        </div>
      </div>

      {/* Tabla Editable de CPUs Intel & AMD */}
      <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 bg-slate-50 px-5 py-3.5">
          <div className="flex items-center gap-2">
            {(["TODAS", "INTEL", "AMD"] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setFiltroMarca(m)}
                className={`rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                  filtroMarca === m
                    ? "bg-[#003566] text-white"
                    : "bg-white border border-slate-200 text-slate-600 hover:bg-slate-100"
                }`}
              >
                {m === "TODAS" ? "Todos (57)" : m}
              </button>
            ))}
          </div>
          <div className="relative w-full sm:w-72">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
              placeholder="Buscar Ryzen 5, i5, 11va, T495..."
              className="w-full rounded-xl border border-slate-300 bg-white pl-9 pr-3 py-1.5 text-xs"
            />
          </div>
        </div>

        {cargando ? (
          <div className="p-8 text-center text-xs text-slate-500">Cargando Tabulador 2026...</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-slate-500">
                <tr>
                  <th className="px-4 py-2.5">Marca</th>
                  <th className="px-4 py-2.5">Familia</th>
                  <th className="px-4 py-2.5">Gen / Serie</th>
                  <th className="px-4 py-2.5">Equivalente / Ejemplos</th>
                  <th className="px-4 py-2.5 text-right">Base USD (8GB/128GB)</th>
                  <th className="px-4 py-2.5 text-right">Acción</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {cpusFiltrados.map((c) => (
                  <tr key={c.id} className="hover:bg-slate-50">
                    <td className="px-4 py-2">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-black ${
                          c.marca_cpu === "INTEL"
                            ? "bg-blue-100 text-blue-800"
                            : "bg-rose-100 text-rose-800"
                        }`}
                      >
                        {c.marca_cpu}
                      </span>
                    </td>
                    <td className="px-4 py-2 font-bold text-slate-800">{c.familia}</td>
                    <td className="px-4 py-2 font-semibold text-[#003566]">{c.generacion_serie}</td>
                    <td className="px-4 py-2 text-slate-500">
                      <div className="font-medium text-slate-700">{c.equivalente_intel}</div>
                      <div className="text-[10px] text-slate-400">{c.ejemplos}</div>
                    </td>
                    <td className="px-4 py-2 text-right">
                      <input
                        type="number"
                        step="1"
                        min="0"
                        value={preciosEdit[c.id] ?? ""}
                        onChange={(e) =>
                          setPreciosEdit((prev) => ({ ...prev, [c.id]: e.target.value }))
                        }
                        className="w-24 rounded-lg border border-slate-300 px-2.5 py-1 text-right font-bold text-slate-900 tabular-nums"
                      />
                    </td>
                    <td className="px-4 py-2 text-right">
                      <button
                        type="button"
                        disabled={guardandoId === c.id}
                        onClick={() => void guardarFilaCpu(c)}
                        className="inline-flex items-center gap-1 rounded-lg bg-[#003566] hover:bg-[#001D3D] px-3 py-1.5 text-[11px] font-bold text-white disabled:opacity-50"
                      >
                        <Save className="w-3 h-3" />
                        {guardandoId === c.id ? "..." : "Guardar"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
