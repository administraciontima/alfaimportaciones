"use client";

import React, { useEffect, useState } from "react";
import { AlertTriangle, Lock, RotateCcw, Save, X } from "lucide-react";
import { solicitarApi } from "@/servicios/api";

export interface EquipoPrecioTarget {
  id: number;
  serial: string;
  modelo: string;
  compra_id?: number | null;
  precio_promo_usd: number;
  precio_tabulador_usd?: number | null;
  precio_personalizado?: boolean;
  motivo_precio_personalizado?: string | null;
  costo_total_usd?: number;
}

interface Props {
  equipo: EquipoPrecioTarget | null;
  alCerrar: () => void;
  alGuardar: () => Promise<void> | void;
}

export default function ModalEditarPrecioEquipo({ equipo, alCerrar, alGuardar }: Props) {
  const [precioUsd, setPrecioUsd] = useState("");
  const [motivo, setMotivo] = useState("");
  const [alcance, setAlcance] = useState<"SOLO_SERIAL" | "LOTE_MISMO_MODELO">("SOLO_SERIAL");
  const [guardando, setGuardando] = useState(false);
  const [restaurando, setRestaurando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!equipo) return;
    setPrecioUsd(String(equipo.precio_promo_usd || equipo.precio_tabulador_usd || ""));
    setMotivo(equipo.motivo_precio_personalizado || "");
    setAlcance("SOLO_SERIAL");
    setError(null);
  }, [equipo]);

  if (!equipo) return null;

  const precioNum = Number(precioUsd);
  const costoTotal = Number(equipo.costo_total_usd || 0);
  const tabulador = equipo.precio_tabulador_usd != null ? Number(equipo.precio_tabulador_usd) : null;
  const margenUsd = Number.isFinite(precioNum) && precioNum > 0 ? precioNum - costoTotal : 0;
  const margenPct =
    Number.isFinite(precioNum) && precioNum > 0 && costoTotal > 0
      ? ((precioNum - costoTotal) / precioNum) * 100
      : null;

  const manejarGuardar = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!Number.isFinite(precioNum) || precioNum <= 0) {
      setError("Indica un precio USD válido mayor a 0.");
      return;
    }
    if (motivo.trim().length < 3) {
      setError("El motivo del ajuste manual es obligatorio (mínimo 3 caracteres).");
      return;
    }
    setGuardando(true);
    try {
      await solicitarApi(`/api/inventario/equipos/${equipo.id}/precio-manual`, {
        method: "PATCH",
        body: JSON.stringify({
          precio_venta_usd: precioNum,
          motivo: motivo.trim(),
          alcance,
        }),
      });
      await alGuardar();
      alCerrar();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "No se pudo guardar el precio manual.");
    } finally {
      setGuardando(false);
    }
  };

  const manejarRestaurar = async () => {
    setError(null);
    setRestaurando(true);
    try {
      await solicitarApi(`/api/inventario/equipos/${equipo.id}/restaurar-precio-tabulador`, {
        method: "POST",
      });
      await alGuardar();
      alCerrar();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "No se pudo restaurar al Tabulador.");
    } finally {
      setRestaurando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
      <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between border-b border-slate-100 bg-[#EDF3FA] px-5 py-4">
          <div className="flex items-center gap-2">
            <Lock className="w-4 h-4 text-[#003566]" />
            <div>
              <h3 className="text-sm font-black text-[#001D3D]">
                Editar Precio Manual (Excepción)
              </h3>
              <p className="text-[11px] font-medium text-slate-600">
                {equipo.modelo} · S/N <span className="font-mono font-bold">{equipo.serial}</span>
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={alCerrar}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-white hover:text-slate-800"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={manejarGuardar} className="p-5 space-y-4">
          {error && (
            <div className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-xs font-semibold text-red-700">
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          <div className="grid grid-cols-3 gap-2.5 rounded-xl border border-slate-200 bg-slate-50 p-3 text-center tabular-nums">
            <div>
              <div className="text-[10px] font-bold uppercase text-slate-500">Tabulador 2026</div>
              <div className="text-sm font-black text-[#003566]">
                {tabulador !== null ? `$${tabulador.toFixed(2)}` : "N/A"}
              </div>
            </div>
            <div>
              <div className="text-[10px] font-bold uppercase text-slate-500">Costo Total</div>
              <div className="text-sm font-black text-slate-800">${costoTotal.toFixed(2)}</div>
            </div>
            <div>
              <div className="text-[10px] font-bold uppercase text-slate-500">Margen Est.</div>
              <div
                className={`text-sm font-black ${
                  margenPct === null
                    ? "text-slate-500"
                    : precioNum <= costoTotal
                    ? "text-red-600"
                    : margenPct < 15
                    ? "text-amber-600"
                    : "text-emerald-700"
                }`}
              >
                {margenPct !== null ? `$${margenUsd.toFixed(2)} (${margenPct.toFixed(1)}%)` : "—"}
              </div>
            </div>
          </div>

          <div className="space-y-1.5">
            <label className="block text-xs font-bold text-slate-700">
              Nuevo Precio de Venta (USD) *
            </label>
            <input
              type="number"
              step="0.01"
              min="1"
              required
              value={precioUsd}
              onChange={(e) => setPrecioUsd(e.target.value)}
              className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm font-bold text-slate-900 tabular-nums"
            />
          </div>

          <div className="space-y-1.5">
            <label className="block text-xs font-bold text-slate-700">
              Motivo de la excepción (auditado) *
            </label>
            <input
              type="text"
              required
              minLength={3}
              value={motivo}
              onChange={(e) => setMotivo(e.target.value)}
              placeholder="Ej. Detalle estético en tapa / Promo especial de lote"
              className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm text-slate-900"
            />
          </div>

          <div className="space-y-2">
            <label className="block text-xs font-bold text-slate-700">Alcance del cambio</label>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <label
                className={`flex items-center gap-2 rounded-xl border p-3 text-xs font-semibold cursor-pointer ${
                  alcance === "SOLO_SERIAL"
                    ? "border-[#003566] bg-[#EDF3FA] text-[#001D3D]"
                    : "border-slate-200 text-slate-600"
                }`}
              >
                <input
                  type="radio"
                  name="alcance"
                  checked={alcance === "SOLO_SERIAL"}
                  onChange={() => setAlcance("SOLO_SERIAL")}
                />
                Solo este serial
              </label>
              <label
                className={`flex items-center gap-2 rounded-xl border p-3 text-xs font-semibold cursor-pointer ${
                  alcance === "LOTE_MISMO_MODELO"
                    ? "border-[#003566] bg-[#EDF3FA] text-[#001D3D]"
                    : "border-slate-200 text-slate-600"
                } ${!equipo.compra_id ? "opacity-50 pointer-events-none" : ""}`}
              >
                <input
                  type="radio"
                  name="alcance"
                  disabled={!equipo.compra_id}
                  checked={alcance === "LOTE_MISMO_MODELO"}
                  onChange={() => setAlcance("LOTE_MISMO_MODELO")}
                />
                Todos los de este modelo en esta compra
              </label>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100">
            {equipo.precio_personalizado ? (
              <button
                type="button"
                disabled={restaurando}
                onClick={() => void manejarRestaurar()}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-bold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                {restaurando ? "Restaurando..." : "Restaurar al Tabulador"}
              </button>
            ) : (
              <span className="text-[11px] text-slate-400">
                Quedará protegido con candado manual
              </span>
            )}
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={alCerrar}
                className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-bold text-slate-600 hover:bg-slate-50"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={guardando}
                className="inline-flex items-center gap-1.5 rounded-xl bg-[#003566] hover:bg-[#001D3D] px-4 py-2 text-xs font-bold text-white disabled:opacity-50"
              >
                <Save className="w-3.5 h-3.5" />
                {guardando ? "Guardando..." : "Guardar Precio"}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
