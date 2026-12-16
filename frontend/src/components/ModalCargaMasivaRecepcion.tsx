"use client";

import React, { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Printer,
  Upload,
  X,
} from "lucide-react";
import { URL_BASE_API, obtenerToken } from "@/servicios/api";

interface ErrorFila {
  hoja: string;
  fila: number;
  campo: string;
  mensaje: string;
}

interface ResumenSim {
  total_equipos: number;
  equipos_serial_real: number;
  equipos_serial_provisional: number;
  equipos_por_destino: Record<string, number>;
  total_componentes_directos_filas: number;
  total_componentes_directos_unidades: number;
  costo_inicial_equipos_usd: number;
  costo_componentes_directos_usd: number;
  costo_inicial_total_usd: number;
  total_1105_componentes_usd: number;
  total_1104_equipos_base_usd: number;
  diferencia_cuadre_usd: number;
  cuadrado: boolean;
}

interface EquipoPreview {
  fila: number;
  serial_sugerido: string;
  serial_provisional: boolean;
  estado_serial: string;
  marca: string;
  modelo: string;
  enciende: boolean;
  tipo_origen: string;
  destino_sub_almacen: string;
  costo_inicial_usd: number;
  total_extraido_usd: number;
  costo_base_usd: number;
  tope_aplicado: boolean;
}

interface ResumenSku {
  sku: string;
  nombre: string;
  categoria: string;
  cantidad: number;
  costo_total_usd: number;
  costo_promedio_lote_usd: number;
}

interface SimulacionResp {
  valido: boolean;
  tope_max_despiece_pct: number;
  errores: ErrorFila[];
  advertencias: string[];
  resumen: ResumenSim;
  resumen_skus_componentes: ResumenSku[];
  equipos_preview: EquipoPreview[];
}

interface EquipoProvisionalCreado {
  id: number;
  serial: string;
  marca: string;
  modelo: string;
  destino_sub_almacen: string;
  lote_recepcion_codigo: string;
}

interface ConfirmacionResp {
  ok: boolean;
  lote_codigo: string;
  asiento_id: number;
  resumen: ResumenSim;
  equipos_creados: EquipoProvisionalCreado[];
  equipos_provisionales: EquipoProvisionalCreado[];
}

const fmtUsd = (v: number | null | undefined) =>
  v === null || v === undefined
    ? "—"
    : `$${Number(v).toLocaleString("en-US", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      })}`;

export default function ModalCargaMasivaRecepcion({
  esAdmin,
  onClose,
  onSuccess,
}: {
  esAdmin: boolean;
  onClose: () => void;
  onSuccess: (msg: string) => void;
}) {
  const [archivo, setArchivo] = useState<File | null>(null);
  const [cargando, setCargando] = useState(false);
  const [confirmando, setConfirmando] = useState(false);
  const [errorGeneral, setErrorGeneral] = useState<string | null>(null);
  const [simulacion, setSimulacion] = useState<SimulacionResp | null>(null);
  const [confirmado, setConfirmado] = useState<ConfirmacionResp | null>(null);

  const descargarPlantilla = async () => {
    setErrorGeneral(null);
    try {
      const token = obtenerToken();
      const resp = await fetch(`${URL_BASE_API}/api/recepcion/masiva/plantilla`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!resp.ok) {
        throw new Error(`No se pudo descargar la plantilla (${resp.status})`);
      }
      const blob = await resp.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "Plantilla_Recepcion_Masiva_Alfa.xlsx";
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setErrorGeneral(err instanceof Error ? err.message : "Error descargando plantilla.");
    }
  };

  const ejecutarSimulacion = async (fileToSim: File) => {
    setCargando(true);
    setErrorGeneral(null);
    setSimulacion(null);
    setConfirmado(null);
    try {
      const token = obtenerToken();
      const fd = new FormData();
      fd.append("archivo", fileToSim);
      const resp = await fetch(`${URL_BASE_API}/api/recepcion/masiva/simular`, {
        method: "POST",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        body: fd,
      });
      const data = await resp.json();
      if (!resp.ok) {
        const det = typeof data?.detail === "string" ? data.detail : data?.detail?.mensaje || "Error en simulación.";
        throw new Error(det);
      }
      setSimulacion(data as SimulacionResp);
    } catch (err) {
      setErrorGeneral(err instanceof Error ? err.message : "Error ejecutando simulación Dry-Run.");
    } finally {
      setCargando(false);
    }
  };

  const confirmarCarga = async () => {
    if (!archivo || !simulacion?.valido) return;
    setConfirmando(true);
    setErrorGeneral(null);
    try {
      const token = obtenerToken();
      const fd = new FormData();
      fd.append("archivo", archivo);
      const resp = await fetch(`${URL_BASE_API}/api/recepcion/masiva/confirmar`, {
        method: "POST",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        body: fd,
      });
      const data = await resp.json();
      if (!resp.ok) {
        const det = typeof data?.detail === "string" ? data.detail : data?.detail?.mensaje || "Error al confirmar carga.";
        throw new Error(det);
      }
      const res = data as ConfirmacionResp;
      setConfirmado(res);
      onSuccess(
        `Lote ${res.lote_codigo} confirmado: ${res.equipos_creados.length} equipo(s) (${res.equipos_provisionales.length} provisionales). Asiento #${res.asiento_id} cuadrado en $0.00.`
      );
    } catch (err) {
      setErrorGeneral(err instanceof Error ? err.message : "Error confirmando carga masiva.");
    } finally {
      setConfirmando(false);
    }
  };

  const imprimirEtiquetasProvisionales = () => {
    if (!confirmado || confirmado.equipos_provisionales.length === 0) return;
    const win = window.open("", "_blank", "width=420,height=600");
    if (!win) return;
    const htmlEtiquetas = confirmado.equipos_provisionales
      .map(
        (eq) => `
        <div class="label">
          <div class="top">
            <span>ALFA · ALM-01</span>
            <span class="badge">SERIAL PROVISIONAL</span>
          </div>
          <div class="model">${(eq.marca || "").toUpperCase()} ${(eq.modelo || "").toUpperCase()}</div>
          <div class="sn">${eq.serial}</div>
          <div class="meta">Lote: ${eq.lote_recepcion_codigo} · ${eq.destino_sub_almacen}</div>
          <div class="foot">Regularizar al encender en Preparación</div>
        </div>`
      )
      .join("");
    win.document.write(`<!doctype html>
      <html>
        <head>
          <meta charset="utf-8" />
          <title>Etiquetas Provisionales ${confirmado.lote_codigo}</title>
          <style>
            @page { size: 50mm 30mm; margin: 0; }
            body { margin: 0; font-family: Arial, Helvetica, sans-serif; }
            .label {
              width: 50mm; height: 30mm; box-sizing: border-box; padding: 2mm 2.5mm;
              page-break-after: always; display: flex; flex-direction: column; justify-content: space-between;
              border: 0.2mm dashed #cbd5e1;
            }
            .top { display: flex; justify-content: space-between; align-items: center; font-size: 6.5pt; font-weight: 800; color: #0b2a59; }
            .badge { background: #fef08a; color: #854d0e; padding: 0.5mm 1.5mm; border-radius: 1mm; font-size: 6pt; }
            .model { font-size: 7.5pt; font-weight: 700; color: #0f172a; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
            .sn { font-family: "Courier New", monospace; font-size: 10.5pt; font-weight: 900; letter-spacing: 0.3px; text-align: center; border: 1px solid #0f172a; padding: 1mm; }
            .meta { font-size: 6pt; color: #475569; text-align: center; }
            .foot { font-size: 5.5pt; color: #64748b; text-align: center; font-style: italic; }
          </style>
        </head>
        <body>${htmlEtiquetas}<script>window.onload = () => window.print();</script></body>
      </html>`);
    win.document.close();
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl w-full max-w-4xl max-h-[92vh] overflow-y-auto p-6 space-y-5 shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-100 pb-3">
          <div>
            <h3 className="text-lg font-black text-[#000814] flex items-center gap-2">
              <FileSpreadsheet className="w-5 h-5 text-[#003566]" />
              Carga Masiva de Recepción con Auditoría (Dry-Run)
            </h3>
            <p className="text-xs text-slate-500">
              Paso 1: Descarga la plantilla y audita tu Excel sin tocar la BD · Paso 2: Confirma en transacción atómica (Cuadre $0.00).
            </p>
          </div>
          <button type="button" onClick={onClose} className="text-slate-400 hover:text-slate-600 cursor-pointer">
            <X className="w-5 h-5" />
          </button>
        </div>

        {errorGeneral && (
          <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
            {errorGeneral}
          </div>
        )}

        {/* Paso 1: Descargar plantilla y subir Excel */}
        {!confirmado && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 bg-slate-50 p-4 rounded-xl border border-slate-200">
            <div className="space-y-2">
              <p className="text-xs font-bold text-slate-700">1. Descargar Plantilla Actualizada</p>
              <p className="text-[11px] text-slate-500">
                Incluye las pestañas <b>Recepcion_Equipos</b>, <b>Componentes_Directos</b> y el <b>Catalogo_Tabulador</b> en vivo.
              </p>
              <button
                type="button"
                onClick={() => void descargarPlantilla()}
                className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border border-[#003566] text-[#003566] hover:bg-[#EDF3FA] text-xs font-bold cursor-pointer"
              >
                <Download className="w-4 h-4" /> Descargar Plantilla Excel (.xlsx)
              </button>
            </div>
            <div className="space-y-2">
              <p className="text-xs font-bold text-slate-700">2. Subir Excel para Auditoría (Dry-Run)</p>
              <label className="flex items-center justify-center gap-2 px-4 py-3 rounded-xl border-2 border-dashed border-slate-300 bg-white hover:border-[#003566] cursor-pointer text-xs font-semibold text-slate-700">
                <Upload className="w-4 h-4 text-[#003566]" />
                <span>{archivo ? archivo.name : "Seleccionar archivo .xlsx"}</span>
                <input
                  type="file"
                  accept=".xlsx"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0] || null;
                    setArchivo(f);
                    if (f) void ejecutarSimulacion(f);
                  }}
                />
              </label>
              {cargando && <p className="text-xs text-[#003566] font-semibold">Auditando archivo fila por fila...</p>}
            </div>
          </div>
        )}

        {/* Resultado de Simulación (Dry-Run) */}
        {simulacion && !confirmado && (
          <div className="space-y-4">
            {/* Tarjetas resumen */}
            <div className="grid grid-cols-2 md:grid-cols-5 gap-2.5">
              <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                <p className="text-[10px] font-bold text-slate-500 uppercase">Total Equipos</p>
                <p className="text-xl font-black text-[#000814] tabular-nums">{simulacion.resumen.total_equipos}</p>
                <p className="text-[10px] text-slate-500">Reales: {simulacion.resumen.equipos_serial_real}</p>
              </div>
              <div className="p-3 rounded-xl bg-amber-50 border border-amber-200">
                <p className="text-[10px] font-bold text-amber-800 uppercase">Serial Provisional</p>
                <p className="text-xl font-black text-amber-900 tabular-nums">{simulacion.resumen.equipos_serial_provisional}</p>
                <p className="text-[10px] text-amber-700">Código PROV-...</p>
              </div>
              <div className="p-3 rounded-xl bg-blue-50 border border-blue-200">
                <p className="text-[10px] font-bold text-[#003566] uppercase">Total 1.1.05</p>
                <p className="text-lg font-black text-[#003566] tabular-nums">
                  {esAdmin ? fmtUsd(simulacion.resumen.total_1105_componentes_usd) : `${simulacion.resumen_skus_componentes.reduce((a, b) => a + b.cantidad, 0)} uds`}
                </p>
                <p className="text-[10px] text-slate-500">Componentes</p>
              </div>
              <div className="p-3 rounded-xl bg-indigo-50 border border-indigo-200">
                <p className="text-[10px] font-bold text-indigo-800 uppercase">Total 1.1.04</p>
                <p className="text-lg font-black text-indigo-900 tabular-nums">
                  {esAdmin ? fmtUsd(simulacion.resumen.total_1104_equipos_base_usd) : `${simulacion.resumen.total_equipos} eq`}
                </p>
                <p className="text-[10px] text-slate-500">Equipos Base</p>
              </div>
              <div className={`p-3 rounded-xl border ${simulacion.resumen.cuadrado ? "bg-emerald-50 border-emerald-200" : "bg-red-50 border-red-200"}`}>
                <p className="text-[10px] font-bold text-emerald-800 uppercase">Cuadre Contable</p>
                <p className="text-lg font-black text-emerald-900 tabular-nums">
                  {fmtUsd(simulacion.resumen.diferencia_cuadre_usd)}
                </p>
                <p className="text-[10px] text-emerald-700">{simulacion.resumen.cuadrado ? "Cuadrado" : "Revisar"}</p>
              </div>
            </div>

            {/* Errores bloqueantes */}
            {simulacion.errores.length > 0 && (
              <div className="p-4 rounded-xl bg-red-50 border border-red-300 space-y-2">
                <p className="text-xs font-black text-red-800 flex items-center gap-1.5">
                  <AlertTriangle className="w-4 h-4" />
                  Se detectaron {simulacion.errores.length} error(es). Corrige el Excel y vuelve a subirlo para habilitar la confirmación:
                </p>
                <div className="max-h-44 overflow-y-auto">
                  <table className="w-full text-xs text-red-900">
                    <thead>
                      <tr className="border-b border-red-200 text-left">
                        <th className="py-1 pr-2">Hoja</th>
                        <th className="py-1 pr-2">Fila</th>
                        <th className="py-1 pr-2">Campo</th>
                        <th className="py-1">Detalle</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-red-100">
                      {simulacion.errores.map((e, i) => (
                        <tr key={i}>
                          <td className="py-1 pr-2 font-mono">{e.hoja}</td>
                          <td className="py-1 pr-2 font-bold">{e.fila}</td>
                          <td className="py-1 pr-2 font-semibold">{e.campo}</td>
                          <td className="py-1">{e.mensaje}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {/* Advertencias */}
            {simulacion.advertencias.length > 0 && (
              <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900 space-y-1">
                {simulacion.advertencias.map((adv, idx) => (
                  <p key={idx}>• {adv}</p>
                ))}
              </div>
            )}

            {/* Vista previa de equipos */}
            {simulacion.equipos_preview.length > 0 && (
              <div className="border border-slate-200 rounded-xl overflow-hidden">
                <div className="px-3 py-2 bg-slate-50 border-b border-slate-200 text-xs font-bold text-slate-700">
                  Vista Previa de Equipos ({simulacion.equipos_preview.length})
                </div>
                <div className="max-h-48 overflow-y-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-slate-200 text-left text-slate-500 bg-white sticky top-0">
                        <th className="py-1.5 px-2">Fila</th>
                        <th className="py-1.5 px-2">Serial</th>
                        <th className="py-1.5 px-2">Equipo</th>
                        <th className="py-1.5 px-2">Destino</th>
                        <th className="py-1.5 px-2">Origen</th>
                        {esAdmin && <th className="py-1.5 px-2 text-right">Inicial</th>}
                        {esAdmin && <th className="py-1.5 px-2 text-right">Extraído</th>}
                        {esAdmin && <th className="py-1.5 px-2 text-right">Base</th>}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 tabular-nums">
                      {simulacion.equipos_preview.map((eq) => (
                        <tr key={eq.fila}>
                          <td className="py-1.5 px-2 text-slate-400">{eq.fila}</td>
                          <td className="py-1.5 px-2 font-mono font-bold text-[#003566]">
                            {eq.serial_sugerido}
                            {eq.serial_provisional && (
                              <span className="ml-1.5 px-1.5 py-0.5 rounded bg-amber-100 text-amber-900 text-[9px] font-black">
                                PROVISIONAL
                              </span>
                            )}
                          </td>
                          <td className="py-1.5 px-2">
                            {eq.marca} {eq.modelo}
                            {!eq.enciende && (
                              <span className="ml-1 px-1 py-0.5 rounded bg-red-100 text-red-700 text-[9px] font-bold">
                                NO ENCIENDE
                              </span>
                            )}
                          </td>
                          <td className="py-1.5 px-2 font-semibold">{eq.destino_sub_almacen}</td>
                          <td className="py-1.5 px-2 text-slate-500">{eq.tipo_origen}</td>
                          {esAdmin && <td className="py-1.5 px-2 text-right">{fmtUsd(eq.costo_inicial_usd)}</td>}
                          {esAdmin && (
                            <td className="py-1.5 px-2 text-right text-blue-700">
                              -{fmtUsd(eq.total_extraido_usd)}
                              {eq.tope_aplicado && <span className="ml-1 text-[9px] text-amber-700 font-bold">(Tope)</span>}
                            </td>
                          )}
                          {esAdmin && <td className="py-1.5 px-2 text-right font-bold text-emerald-700">{fmtUsd(eq.costo_base_usd)}</td>}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {/* Botones de acción Paso 2 */}
            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
              <button
                type="button"
                onClick={onClose}
                className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-bold text-slate-600 cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={!simulacion.valido || confirmando}
                onClick={() => void confirmarCarga()}
                className="inline-flex items-center gap-2 px-5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:bg-slate-300 disabled:cursor-not-allowed text-white text-xs font-bold cursor-pointer"
              >
                <CheckCircle2 className="w-4 h-4" />
                {confirmando ? "Confirmando lote atómico..." : "Confirmar Carga Atómica"}
              </button>
            </div>
          </div>
        )}

        {/* Paso 2 Completado: Éxito + Botón Imprimir Etiquetas Provisionales */}
        {confirmado && (
          <div className="p-5 rounded-2xl bg-emerald-50 border border-emerald-200 space-y-4">
            <div className="flex items-center gap-2 text-emerald-900">
              <CheckCircle2 className="w-6 h-6 text-emerald-600" />
              <div>
                <h4 className="text-base font-black">Lote {confirmado.lote_codigo} Cargado Exitosamente</h4>
                <p className="text-xs text-emerald-800">
                  Se registraron <b>{confirmado.equipos_creados.length}</b> equipo(s) ({confirmado.equipos_provisionales.length} con serial provisional) · Asiento contable #{confirmado.asiento_id} cuadrado en $0.00.
                </p>
              </div>
            </div>

            {confirmado.equipos_provisionales.length > 0 && (
              <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 flex flex-wrap items-center justify-between gap-3">
                <div className="text-xs text-amber-900">
                  <b>{confirmado.equipos_provisionales.length} laptop(s) recibieron serial provisional (PROV-...):</b>
                  <div className="font-mono text-[11px] mt-1">
                    {confirmado.equipos_provisionales.map((e) => e.serial).join(" · ")}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={imprimirEtiquetasProvisionales}
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-bold cursor-pointer"
                >
                  <Printer className="w-4 h-4" /> Imprimir Etiquetas de Seriales Provisionales
                </button>
              </div>
            )}

            <div className="flex justify-end">
              <button
                type="button"
                onClick={onClose}
                className="px-5 py-2 rounded-xl bg-[#003566] text-white text-xs font-bold cursor-pointer"
              >
                Cerrar y Ver Sub-Almacenes
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
