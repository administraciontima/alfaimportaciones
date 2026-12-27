"use client";

import React, { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Loader2, PackagePlus, Plus, Trash2, X } from "lucide-react";
import { ErrorApi, solicitarApi } from "@/servicios/api";

export interface EquipoResumenSeleccion {
  id: number;
  serial: string;
  marca?: string;
  modelo?: string;
}

interface TabuladorCompItem {
  id: number;
  sku: string;
  categoria: string;
  nombre: string;
  activo: boolean;
}

interface LineaRepuestoForm {
  categoria: string;
  sku_componente: string;
  descripcion_repuesto: string;
  cantidad: number;
  prioridad: "ALTA" | "MEDIA" | "BAJA";
  observaciones: string;
}

interface Props {
  abierto: boolean;
  alCerrar: () => void;
  origen: "LOGISTICA" | "TALLER";
  equiposSeleccionados: EquipoResumenSeleccion[];
  alCompletar?: (resumen: {
    creados: number;
    duplicados_omitidos: number;
    equipos_procesados: number;
  }) => void;
}

const CATEGORIAS = [
  { valor: "BATERIA", etiqueta: "Batería" },
  { valor: "RAM", etiqueta: "Memoria RAM" },
  { valor: "DISCO", etiqueta: "Disco SSD / M.2" },
  { valor: "PANTALLA", etiqueta: "Pantalla" },
  { valor: "CARGADOR", etiqueta: "Cargador" },
  { valor: "TECLADO", etiqueta: "Teclado" },
  { valor: "FLEX", etiqueta: "Flex / Cable" },
  { valor: "OTRO", etiqueta: "Otro Repuesto" },
];

function lineaInicial(): LineaRepuestoForm {
  return {
    categoria: "BATERIA",
    sku_componente: "",
    descripcion_repuesto: "",
    cantidad: 1,
    prioridad: "ALTA",
    observaciones: "",
  };
}

export default function ModalSolicitarRepuestoLote({
  abierto,
  alCerrar,
  origen,
  equiposSeleccionados,
  alCompletar,
}: Props) {
  const [lineas, setLineas] = useState<LineaRepuestoForm[]>([lineaInicial()]);
  const [tabulador, setTabulador] = useState<TabuladorCompItem[]>([]);
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!abierto) return;
    setError(null);
    setLineas([lineaInicial()]);
    void solicitarApi<{ items: TabuladorCompItem[] }>(
      "/api/subalmacenes/tabulador-componentes?solo_activos=true"
    )
      .then((res) => setTabulador(res.items || []))
      .catch(() => setTabulador([]));
  }, [abierto]);

  if (!abierto) return null;

  const actualizarLinea = <K extends keyof LineaRepuestoForm>(
    idx: number,
    campo: K,
    valor: LineaRepuestoForm[K]
  ) => {
    setLineas((prev) =>
      prev.map((l, i) => (i === idx ? { ...l, [campo]: valor } : l))
    );
  };

  const seleccionarSkuCatalogo = (idx: number, sku: string) => {
    const item = tabulador.find((t) => t.sku === sku);
    if (!item) {
      actualizarLinea(idx, "sku_componente", sku);
      return;
    }
    const catMap: Record<string, string> = {
      BATERIA: "BATERIA",
      BATERIAS: "BATERIA",
      RAM: "RAM",
      MEMORIA: "RAM",
      DISCO: "DISCO",
      SSD: "DISCO",
      ALMACENAMIENTO: "DISCO",
      PANTALLA: "PANTALLA",
      CARGADOR: "CARGADOR",
      TECLADO: "TECLADO",
      FLEX: "FLEX",
    };
    const catNorm = catMap[(item.categoria || "").toUpperCase()] || "OTRO";
    setLineas((prev) =>
      prev.map((l, i) =>
        i === idx
          ? {
              ...l,
              sku_componente: item.sku,
              descripcion_repuesto: item.nombre,
              categoria: catNorm,
            }
          : l
      )
    );
  };

  const enviar = async (e: React.FormEvent) => {
    e.preventDefault();
    if (equiposSeleccionados.length === 0) {
      setError("Debes seleccionar al menos un equipo.");
      return;
    }
    const validas = lineas.filter((l) => l.descripcion_repuesto.trim().length >= 2);
    if (validas.length === 0) {
      setError("Indica al menos un repuesto con descripción.");
      return;
    }

    setGuardando(true);
    setError(null);
    try {
      const resp = await solicitarApi<{
        creados: number;
        duplicados_omitidos: number;
        equipos_procesados: number;
      }>("/api/almacen/repuestos-requeridos/lote", {
        method: "POST",
        body: JSON.stringify({
          equipo_ids: equiposSeleccionados.map((eq) => eq.id),
          origen,
          repuestos: validas.map((l) => ({
            categoria: l.categoria,
            sku_componente: l.sku_componente.trim().toUpperCase() || null,
            descripcion_repuesto: l.descripcion_repuesto.trim(),
            cantidad: Number(l.cantidad) || 1,
            prioridad: l.prioridad,
            observaciones: l.observaciones.trim(),
          })),
        }),
      });
      alCompletar?.(resp);
      alCerrar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar el requerimiento de repuestos."
      );
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4">
      <div className="w-full max-w-3xl max-h-[90vh] flex flex-col overflow-hidden rounded-2xl bg-white shadow-2xl">
        <div className="flex items-center justify-between bg-[#003566] px-5 py-4 text-white">
          <div className="flex items-center gap-2.5">
            <PackagePlus className="h-5 w-5 text-sky-300" />
            <div>
              <h3 className="text-base font-bold">
                Solicitar Repuesto en Lote ({equiposSeleccionados.length} equipo
                {equiposSeleccionados.length === 1 ? "" : "s"})
              </h3>
              <p className="text-xs text-sky-200">
                Origen: {origen} · Se asignará a cada serial evitando duplicados pendientes.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={alCerrar}
            className="rounded-lg p-1.5 text-sky-200 hover:bg-white/10 hover:text-white cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={enviar} className="flex-1 overflow-y-auto p-5 space-y-4">
          {error && (
            <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-700">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {/* Resumen de equipos marcados */}
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <p className="text-[11px] font-bold uppercase tracking-wide text-slate-500 mb-1.5">
              Equipos seleccionados ({equiposSeleccionados.length})
            </p>
            <div className="flex flex-wrap gap-1.5 max-h-24 overflow-y-auto">
              {equiposSeleccionados.map((eq) => (
                <span
                  key={eq.id}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2 py-0.5 text-[11px] font-mono text-[#001D3D]"
                >
                  <b>{eq.serial}</b>
                  {eq.modelo ? (
                    <span className="font-sans text-slate-500">· {eq.modelo}</span>
                  ) : null}
                </span>
              ))}
            </div>
          </div>

          {/* Líneas de repuestos */}
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <h4 className="text-xs font-bold uppercase tracking-wide text-slate-600">
                Repuestos a asignar por cada equipo
              </h4>
              <button
                type="button"
                onClick={() => setLineas((prev) => [...prev, lineaInicial()])}
                className="inline-flex items-center gap-1 rounded-lg border border-[#003566]/30 bg-[#EDF3FA] px-2.5 py-1 text-xs font-bold text-[#003566] hover:bg-[#003566] hover:text-white cursor-pointer"
              >
                <Plus className="h-3.5 w-3.5" /> Agregar otro repuesto
              </button>
            </div>

            {lineas.map((linea, idx) => (
              <div
                key={idx}
                className="rounded-xl border border-slate-200 p-3.5 space-y-3 bg-white"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-[#003566]">
                    Repuesto #{idx + 1}
                  </span>
                  {lineas.length > 1 && (
                    <button
                      type="button"
                      onClick={() =>
                        setLineas((prev) => prev.filter((_, i) => i !== idx))
                      }
                      className="inline-flex items-center gap-1 text-xs text-red-600 hover:underline cursor-pointer"
                    >
                      <Trash2 className="h-3.5 w-3.5" /> Quitar
                    </button>
                  )}
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                      Categoría *
                    </label>
                    <select
                      value={linea.categoria}
                      onChange={(e) =>
                        actualizarLinea(idx, "categoria", e.target.value)
                      }
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs bg-white"
                    >
                      {CATEGORIAS.map((c) => (
                        <option key={c.valor} value={c.valor}>
                          {c.etiqueta}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                      SKU Catálogo (opcional)
                    </label>
                    <select
                      value={
                        tabulador.some((t) => t.sku === linea.sku_componente)
                          ? linea.sku_componente
                          : ""
                      }
                      onChange={(e) => seleccionarSkuCatalogo(idx, e.target.value)}
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs bg-white"
                    >
                      <option value="">— Elegir del catálogo o escribir abajo —</option>
                      {tabulador.map((t) => (
                        <option key={t.id} value={t.sku}>
                          {t.sku} · {t.nombre}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                      SKU manual (ej. BAT-DELL-GJKNX)
                    </label>
                    <input
                      type="text"
                      value={linea.sku_componente}
                      onChange={(e) =>
                        actualizarLinea(
                          idx,
                          "sku_componente",
                          e.target.value.toUpperCase()
                        )
                      }
                      placeholder="Opcional para cruce con stock"
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs font-mono"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-6 gap-3">
                  <div className="sm:col-span-3">
                    <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                      Descripción del Repuesto *
                    </label>
                    <input
                      type="text"
                      required
                      value={linea.descripcion_repuesto}
                      onChange={(e) =>
                        actualizarLinea(idx, "descripcion_repuesto", e.target.value)
                      }
                      placeholder="Ej. Batería Dell GJKNX 68Wh para Latitude 5480/5490"
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs"
                    />
                  </div>

                  <div className="sm:col-span-1">
                    <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                      Cant. c/u
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={20}
                      value={linea.cantidad}
                      onChange={(e) =>
                        actualizarLinea(
                          idx,
                          "cantidad",
                          Math.max(1, Number(e.target.value) || 1)
                        )
                      }
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs text-center"
                    />
                  </div>

                  <div className="sm:col-span-2">
                    <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                      Prioridad
                    </label>
                    <select
                      value={linea.prioridad}
                      onChange={(e) =>
                        actualizarLinea(
                          idx,
                          "prioridad",
                          e.target.value as "ALTA" | "MEDIA" | "BAJA"
                        )
                      }
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs bg-white"
                    >
                      <option value="ALTA">ALTA (Urgente)</option>
                      <option value="MEDIA">MEDIA</option>
                      <option value="BAJA">BAJA</option>
                    </select>
                  </div>
                </div>

                <div>
                  <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                    Observaciones (opcional)
                  </label>
                  <input
                    type="text"
                    value={linea.observaciones}
                    onChange={(e) =>
                      actualizarLinea(idx, "observaciones", e.target.value)
                    }
                    placeholder="Ej. Batería inflada o con menos de 30% de salud"
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs"
                  />
                </div>
              </div>
            ))}
          </div>

          <div className="flex items-center justify-end gap-2 pt-3 border-t border-slate-200">
            <button
              type="button"
              onClick={alCerrar}
              className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={guardando}
              className="inline-flex items-center gap-2 rounded-xl bg-[#003566] px-4 py-2 text-xs font-bold text-white hover:bg-[#001D3D] disabled:opacity-50 cursor-pointer"
            >
              {guardando ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <CheckCircle2 className="h-3.5 w-3.5" />
              )}
              Asignar a {equiposSeleccionados.length} equipo
              {equiposSeleccionados.length === 1 ? "" : "s"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
