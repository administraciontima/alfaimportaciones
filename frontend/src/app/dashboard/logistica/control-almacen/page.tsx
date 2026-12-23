"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  Check,
  CheckCircle2,
  ClipboardList,
  Copy,
  Download,
  FileText,
  PackageX,
  Plus,
  RefreshCw,
  RotateCcw,
  Trash2,
  Wrench,
  XCircle,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { usarAutoRefresco } from "@/lib/autoSync";
import {
  ErrorApi,
  abrirPdfEnPestanaApi,
  descargarPdfApi,
  solicitarApi,
} from "@/servicios/api";

interface RequisicionItem {
  id: number;
  equipo_id: number;
  serial: string;
  equipo_modelo: string;
  sku_componente: string;
  cantidad: number;
  costo_unitario_usd: number;
  subtotal_usd: number;
  estado_item: string;
  motivo_resolucion: string;
  devolucion_confirmada_en: string | null;
}

interface Requisicion {
  id: number;
  codigo: string;
  tecnico_id: number;
  tecnico_nombre: string;
  responsable_almacen_id: number | null;
  responsable_almacen_nombre: string | null;
  estado: string;
  observaciones: string;
  motivo_rechazo: string;
  created_at: string | null;
  despachada_en: string | null;
  total_items: number;
  total_costo_usd: number;
  items: RequisicionItem[];
}

interface DanadoItem {
  id: number;
  codigo: string;
  sku: string;
  descripcion: string;
  cantidad: number;
  origen: string;
  estado: string;
  motivo_falla: string;
  observacion_resolucion: string;
  serial_equipo: string;
  costo_unitario_usd: number;
  costo_total_usd: number;
  registrado_por: string | null;
  fecha_registro: string | null;
}

interface DanadosResp {
  cuenta_contable: string;
  unidades_cuarentena: number;
  valor_cuarentena_usd: number;
  items: DanadoItem[];
}

interface ReporteDiario {
  fecha: string;
  responsable: string;
  recepciones_compras: {
    total_laptops: number;
    total_piezas_extraidas: number;
    lotes: { lote: string; cantidad_laptops: number; piezas_extraidas: number }[];
  };
  devoluciones_tienda: {
    traslado: string;
    origen: string;
    serial: string;
    modelo: string;
    motivo: string;
  }[];
  movimientos_componentes: {
    despachados: {
      requisicion: string;
      tecnico: string;
      serial: string;
      sku: string;
      cantidad: number;
      costo_unitario_usd: number;
      estado_item: string;
    }[];
    devueltos_sanos: {
      requisicion: string;
      tecnico: string;
      serial: string;
      sku: string;
      cantidad: number;
      costo_unitario_usd: number;
    }[];
  };
  equipos_preparados: {
    equipo_id: number;
    serial: string;
    marca: string;
    modelo: string;
    costo_final_usd: number;
  }[];
  incidencias_cementerio: {
    equipo_id: number;
    serial: string;
    modelo: string;
    destino: string;
    motivo: string;
  }[];
  componentes_danados: {
    codigo: string;
    sku: string;
    descripcion: string;
    cantidad: number;
    costo_total_usd: number;
    serial_origen: string;
    motivo: string;
  }[];
  texto_whatsapp: string;
}

interface EquipoSub {
  id: number;
  serial: string;
  modelo: string;
  sub_almacen?: string;
}

interface StockSano {
  sku: string;
  nombre: string;
  cantidad: number;
}

function fmtUsd(v: number): string {
  return `$${Number(v || 0).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function hoyIso(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(
    d.getDate()
  ).padStart(2, "0")}`;
}

export default function PaginaControlInternoAlmacen() {
  const { usuario } = usarSesion();
  const rol = usuario?.rol || "";
  const esAprobador = ["ENCARGADO_ALMACEN", "DIRECCION", "ADMINISTRACION", "DIRECTOR"].includes(rol);
  const esBajaMerma = ["DIRECCION", "ADMINISTRACION", "DIRECTOR"].includes(rol);

  const [tab, setTab] = useState<"REQUISICIONES" | "DANADOS" | "REPORTE">("REQUISICIONES");
  const [reqs, setReqs] = useState<Requisicion[]>([]);
  const [danados, setDanados] = useState<DanadosResp | null>(null);
  const [reporte, setReporte] = useState<ReporteDiario | null>(null);
  const [equiposPrep, setEquiposPrep] = useState<EquipoSub[]>([]);
  const [componentesSanos, setComponentesSanos] = useState<StockSano[]>([]);

  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Formulario Nueva Requisición
  const [reqObs, setReqObs] = useState("");
  const [reqLineas, setReqLineas] = useState<
    Array<{ serial: string; sku_componente: string; cantidad: string }>
  >([{ serial: "", sku_componente: "", cantidad: "1" }]);
  const [creandoReq, setCreandoReq] = useState(false);

  // Formulario Reportar Dañado
  const [danOrigen, setDanOrigen] = useState<"ESTANTE" | "MESA" | "GARANTIA">("MESA");
  const [danSerial, setDanSerial] = useState("");
  const [danSku, setDanSku] = useState("");
  const [danCant, setDanCant] = useState("1");
  const [danMotivo, setDanMotivo] = useState("");
  const [reportandoDan, setReportandoDan] = useState(false);

  // Reporte Diario
  const [fechaRep, setFechaRep] = useState(hoyIso());
  const [copiadoWa, setCopiadoWa] = useState(false);

  const cargarTodo = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const [rReqs, rDan, rRep, rSubPrep, rSubInc, rSubTerm] = await Promise.all([
        solicitarApi<Requisicion[]>("/api/almacen/requisiciones"),
        solicitarApi<DanadosResp>("/api/almacen/componentes-danados"),
        solicitarApi<ReporteDiario>(`/api/almacen/reporte-diario?fecha=${fechaRep}`),
        solicitarApi<{ equipos: EquipoSub[]; componentes: StockSano[] }>(
          "/api/subalmacenes/resumen?sub_almacen=PREPARACION"
        ).catch(() => ({ equipos: [], componentes: [] })),
        solicitarApi<{ equipos: EquipoSub[] }>(
          "/api/subalmacenes/resumen?sub_almacen=INCIDENCIAS"
        ).catch(() => ({ equipos: [] })),
        solicitarApi<{ equipos: EquipoSub[] }>(
          "/api/subalmacenes/resumen?sub_almacen=PRODUCTO_TERMINADO"
        ).catch(() => ({ equipos: [] })),
      ]);
      setReqs(rReqs);
      setDanados(rDan);
      setReporte(rRep);
      setEquiposPrep([
        ...(rSubPrep.equipos || []),
        ...(rSubInc.equipos || []),
        ...(rSubTerm.equipos || []),
      ]);
      setComponentesSanos(rSubPrep.componentes || []);
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "Error cargando Control Interno ALM-01."
      );
    } finally {
      setCargando(false);
    }
  }, [fechaRep]);

  useEffect(() => {
    void cargarTodo();
  }, [cargarTodo]);

  usarAutoRefresco(cargarTodo);

  const crearRequisicion = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setExito(null);
    const items = reqLineas
      .filter((l) => l.serial.trim() && l.sku_componente.trim())
      .map((l) => ({
        serial: l.serial.trim().toUpperCase(),
        sku_componente: l.sku_componente.trim().toUpperCase(),
        cantidad: Math.max(1, Number(l.cantidad) || 1),
      }));
    if (items.length === 0) {
      setError("Agrega al menos un serial y un SKU de componente.");
      return;
    }
    setCreandoReq(true);
    try {
      const r = await solicitarApi<Requisicion>("/api/almacen/requisiciones", {
        method: "POST",
        body: JSON.stringify({ observaciones: reqObs.trim(), items }),
      });
      setExito(`Requisición ${r.codigo} creada en estado PENDIENTE_APROBACION.`);
      setReqObs("");
      setReqLineas([{ serial: "", sku_componente: "", cantidad: "1" }]);
      await cargarTodo();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo crear la requisición.");
    } finally {
      setCreandoReq(false);
    }
  };

  const aprobarReq = async (req: Requisicion) => {
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/almacen/requisiciones/${req.id}/aprobar`, { method: "POST" });
      setExito(`Requisición ${req.codigo} aprobada y despachada (1.1.05.01 → 1.1.04).`);
      await cargarTodo();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error aprobando requisición.");
    }
  };

  const rechazarReq = async (req: Requisicion) => {
    const motivo = window.prompt(`Motivo de rechazo para ${req.codigo}:`, "");
    if (!motivo || motivo.trim().length < 3) return;
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/almacen/requisiciones/${req.id}/rechazar`, {
        method: "POST",
        body: JSON.stringify({ motivo: motivo.trim() }),
      });
      setExito(`Requisición ${req.codigo} rechazada.`);
      await cargarTodo();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error rechazando requisición.");
    }
  };

  const devolverItem = async (req: Requisicion, item: RequisicionItem, confirmar: boolean) => {
    const motivo = window.prompt(
      confirmar
        ? `Confirmar recepción física sana de ${item.sku_componente} (${item.serial}):`
        : `Motivo de devolución sana de ${item.sku_componente} (${item.serial}):`,
      "Equipo falló en pruebas — componente sano"
    );
    if (!motivo || motivo.trim().length < 3) return;
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/almacen/requisiciones/${req.id}/devolver-items`, {
        method: "POST",
        body: JSON.stringify({
          item_ids: [item.id],
          motivo: motivo.trim(),
          confirmar_recepcion: confirmar,
        }),
      });
      setExito(
        confirmar
          ? `Recepción física confirmada: ${item.sku_componente} regresó a COMPONENTES (1.1.05.01).`
          : `Devolución solicitada para ${item.sku_componente} (esperando confirmación del Encargado de Almacén).`
      );
      await cargarTodo();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo procesar la devolución.");
    }
  };

  const reportarDanado = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setExito(null);
    setReportandoDan(true);
    try {
      const r = await solicitarApi<DanadoItem>("/api/almacen/componentes-danados/reportar", {
        method: "POST",
        body: JSON.stringify({
          origen: danOrigen,
          serial:
            danOrigen === "MESA" || (danOrigen === "GARANTIA" && danSerial.trim())
              ? danSerial.trim().toUpperCase()
              : null,
          sku_componente: danSku.trim().toUpperCase(),
          cantidad: Math.max(1, Number(danCant) || 1),
          motivo: danMotivo.trim(),
        }),
      });
      setExito(`Componente ${r.codigo} enviado a COMPONENTES_DANADOS (1.1.05.02).`);
      setDanSerial("");
      setDanSku("");
      setDanCant("1");
      setDanMotivo("");
      await cargarTodo();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error reportando componente dañado.");
    } finally {
      setReportandoDan(false);
    }
  };

  const darDeBajaMerma = async (item: DanadoItem) => {
    const motivo = window.prompt(
      `Motivo de baja definitiva a Merma (7.3.02) para ${item.codigo} (${item.sku} — ${fmtUsd(item.costo_total_usd)}):`,
      "Componente irreparable — desecho"
    );
    if (!motivo || motivo.trim().length < 3) return;
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/almacen/componentes-danados/${item.id}/dar-de-baja`, {
        method: "POST",
        body: JSON.stringify({ motivo: motivo.trim() }),
      });
      setExito(`Baja ejecutada: ${item.codigo} llevado a Merma 7.3.02.`);
      await cargarTodo();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo ejecutar la baja.");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-black text-[#001D3D] flex items-center gap-2">
            <ClipboardList className="w-7 h-7 text-[#003566]" />
            Control Interno Almacén Guaparo (ALM-01)
          </h1>
          <p className="text-xs text-slate-500">
            Requisiciones casadas por serial con doble control · 6to Sub-Almacén Componentes Dañados (1.1.05.02) · Reporte Diario Automático.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void cargarTodo()}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer self-start"
        >
          <RefreshCw className={`w-4 h-4 ${cargando ? "animate-spin" : ""}`} />
          Actualizar
        </button>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 p-3.5 text-sm text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3.5 text-sm text-emerald-700">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {/* Pestañas */}
      <div className="flex flex-wrap gap-2">
        {(
          [
            ["REQUISICIONES", "1. Requisiciones por Serial", ClipboardList],
            ["DANADOS", "2. Componentes Dañados (1.1.05.02)", PackageX],
            ["REPORTE", "3. Reporte Diario Técnico", Wrench],
          ] as const
        ).map(([clave, titulo, Icono]) => (
          <button
            key={clave}
            type="button"
            onClick={() => setTab(clave)}
            className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-bold cursor-pointer ${
              tab === clave
                ? "bg-[#003566] text-white"
                : "bg-white border border-slate-200 text-slate-700 hover:bg-slate-50"
            }`}
          >
            <Icono className="w-4 h-4" />
            {titulo}
          </button>
        ))}
      </div>

      {/* TAB 1: REQUISICIONES */}
      {tab === "REQUISICIONES" && (
        <div className="space-y-6">
          <form
            onSubmit={crearRequisicion}
            className="bg-white rounded-2xl border border-slate-200 p-5 space-y-4"
          >
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-black text-[#001D3D]">
                Nueva Solicitud de Componentes (Casada por Serial)
              </h2>
              <button
                type="button"
                onClick={() =>
                  setReqLineas((p) => [...p, { serial: "", sku_componente: "", cantidad: "1" }])
                }
                className="inline-flex items-center gap-1 rounded-lg bg-[#EDF3FA] px-3 py-1 text-xs font-bold text-[#003566] cursor-pointer"
              >
                <Plus className="w-3.5 h-3.5" /> Agregar línea
              </button>
            </div>

            <div className="space-y-2">
              {reqLineas.map((lin, idx) => (
                <div key={idx} className="grid grid-cols-1 md:grid-cols-12 gap-2 items-center">
                  <div className="md:col-span-5">
                    <input
                      list="lista-seriales-prep"
                      value={lin.serial}
                      onChange={(e) =>
                        setReqLineas((prev) =>
                          prev.map((x, i) => (i === idx ? { ...x, serial: e.target.value } : x))
                        )
                      }
                      placeholder="Serial (Preparación / Incidencias / Listo)"
                      className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-mono"
                    />
                  </div>
                  <div className="md:col-span-5">
                    <input
                      list="lista-skus-sanos"
                      value={lin.sku_componente}
                      onChange={(e) =>
                        setReqLineas((prev) =>
                          prev.map((x, i) =>
                            i === idx ? { ...x, sku_componente: e.target.value } : x
                          )
                        )
                      }
                      placeholder="SKU Componente sano (ej. RAM-DDR4-8G)"
                      className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-mono"
                    />
                  </div>
                  <div className="md:col-span-1">
                    <input
                      type="number"
                      min={1}
                      max={20}
                      value={lin.cantidad}
                      onChange={(e) =>
                        setReqLineas((prev) =>
                          prev.map((x, i) => (i === idx ? { ...x, cantidad: e.target.value } : x))
                        )
                      }
                      className="w-full rounded-xl border border-slate-300 px-2 py-2 text-xs text-center"
                    />
                  </div>
                  <div className="md:col-span-1 text-right">
                    {reqLineas.length > 1 && (
                      <button
                        type="button"
                        onClick={() => setReqLineas((p) => p.filter((_, i) => i !== idx))}
                        className="p-2 text-red-500 hover:bg-red-50 rounded-lg cursor-pointer"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    )}
                  </div>
                </div>
              ))}
              <datalist id="lista-seriales-prep">
                {equiposPrep.map((e) => (
                  <option key={e.id} value={e.serial}>
                    {e.modelo}
                  </option>
                ))}
              </datalist>
              <datalist id="lista-skus-sanos">
                {componentesSanos.map((c) => (
                  <option key={c.sku} value={c.sku}>
                    {c.nombre} (Stock: {c.cantidad})
                  </option>
                ))}
              </datalist>
            </div>

            <div className="flex flex-col sm:flex-row gap-3">
              <input
                type="text"
                value={reqObs}
                onChange={(e) => setReqObs(e.target.value)}
                placeholder="Observaciones de la requisición (opcional)"
                className="flex-1 rounded-xl border border-slate-300 px-3 py-2 text-xs"
              />
              <button
                type="submit"
                disabled={creandoReq}
                className="rounded-xl bg-[#003566] hover:bg-[#001D3D] px-5 py-2 text-xs font-black text-white disabled:opacity-50 cursor-pointer"
              >
                {creandoReq ? "Enviando..." : "Enviar a Aprobación"}
              </button>
            </div>
          </form>

          {/* Listado de Requisiciones */}
          <div className="space-y-3">
            {reqs.length === 0 ? (
              <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
                No hay requisiciones registradas todavía.
              </div>
            ) : (
              reqs.map((r) => (
                <div
                  key={r.id}
                  className="bg-white rounded-2xl border border-slate-200 p-4 space-y-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono font-black text-sm text-[#003566]">
                        {r.codigo}
                      </span>
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[11px] font-black ${
                          r.estado === "APROBADA_DESPACHADA"
                            ? "bg-emerald-50 text-emerald-700"
                            : r.estado === "RECHAZADA"
                            ? "bg-red-50 text-red-700"
                            : "bg-amber-50 text-amber-800"
                        }`}
                      >
                        {r.estado}
                      </span>
                      <span className="text-xs text-slate-500">
                        Solicitó: <b>{r.tecnico_nombre}</b>
                        {r.responsable_almacen_nombre && (
                          <> · Aprobó: <b>{r.responsable_almacen_nombre}</b></>
                        )}
                      </span>
                    </div>

                    {esAprobador && r.estado === "PENDIENTE_APROBACION" && (
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => void aprobarReq(r)}
                          className="inline-flex items-center gap-1 rounded-xl bg-emerald-600 hover:bg-emerald-700 px-3 py-1.5 text-xs font-bold text-white cursor-pointer"
                        >
                          <CheckCircle2 className="w-3.5 h-3.5" /> Aprobar y Despachar
                        </button>
                        <button
                          type="button"
                          onClick={() => void rechazarReq(r)}
                          className="inline-flex items-center gap-1 rounded-xl border border-red-300 bg-red-50 hover:bg-red-600 hover:text-white px-3 py-1.5 text-xs font-bold text-red-700 cursor-pointer"
                        >
                          <XCircle className="w-3.5 h-3.5" /> Rechazar
                        </button>
                      </div>
                    )}
                  </div>

                  <div className="overflow-x-auto">
                    <table className="w-full text-xs text-left">
                      <thead className="bg-slate-50 text-slate-500 uppercase">
                        <tr>
                          <th className="px-3 py-2">Serial</th>
                          <th className="px-3 py-2">SKU</th>
                          <th className="px-3 py-2 text-center">Cant.</th>
                          <th className="px-3 py-2 text-right">Costo Unit.</th>
                          <th className="px-3 py-2">Estado Ítem</th>
                          <th className="px-3 py-2 text-right">Acciones</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {r.items.map((it) => (
                          <tr key={it.id}>
                            <td className="px-3 py-2 font-mono font-bold text-slate-800">
                              {it.serial}
                            </td>
                            <td className="px-3 py-2 font-mono text-[#003566] font-bold">
                              {it.sku_componente}
                            </td>
                            <td className="px-3 py-2 text-center">{it.cantidad}</td>
                            <td className="px-3 py-2 text-right">
                              {fmtUsd(it.costo_unitario_usd)}
                            </td>
                            <td className="px-3 py-2 font-semibold">{it.estado_item}</td>
                            <td className="px-3 py-2 text-right space-x-1">
                              {r.estado === "APROBADA_DESPACHADA" &&
                                it.estado_item === "INSTALADO" && (
                                  <button
                                    type="button"
                                    onClick={() => void devolverItem(r, it, false)}
                                    className="inline-flex items-center gap-1 rounded-lg border border-amber-300 bg-amber-50 px-2 py-1 text-[11px] font-bold text-amber-800 cursor-pointer"
                                  >
                                    <RotateCcw className="w-3 h-3" /> Devolver Sano
                                  </button>
                                )}
                              {esAprobador &&
                                (it.estado_item === "DEVOLUCION_PENDIENTE" ||
                                  (r.estado === "APROBADA_DESPACHADA" &&
                                    it.estado_item === "INSTALADO")) && (
                                  <button
                                    type="button"
                                    onClick={() => void devolverItem(r, it, true)}
                                    className="inline-flex items-center gap-1 rounded-lg bg-[#003566] px-2 py-1 text-[11px] font-bold text-white cursor-pointer"
                                  >
                                    <Check className="w-3 h-3" /> Confirmar Recepción
                                  </button>
                                )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {/* TAB 2: COMPONENTES DAÑADOS */}
      {tab === "DANADOS" && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="bg-red-50 border border-red-200 rounded-2xl p-5">
              <p className="text-xs font-bold uppercase text-red-700">
                Sub-Almacén COMPONENTES_DANADOS (Cuenta 1.1.05.02)
              </p>
              <p className="text-3xl font-black text-red-900 mt-1">
                {danados ? fmtUsd(danados.valor_cuarentena_usd) : "—"}
              </p>
              <p className="text-xs text-red-700 mt-1">
                {danados?.unidades_cuarentena ?? 0} unidad(es) en cuarentena (bloqueadas para instalación y aisladas del Costo Promedio de piezas sanas).
              </p>
            </div>

            <form
              onSubmit={reportarDanado}
              className="bg-white border border-slate-200 rounded-2xl p-4 space-y-3"
            >
              <h3 className="text-sm font-black text-[#001D3D] flex items-center gap-1.5">
                <AlertTriangle className="w-4 h-4 text-red-600" />
                Reportar Componente Dañado
              </h3>
              <div className="grid grid-cols-2 gap-2">
                <select
                  value={danOrigen}
                  onChange={(e) =>
                    setDanOrigen(e.target.value as "ESTANTE" | "MESA" | "GARANTIA")
                  }
                  className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-bold"
                >
                  <option value="MESA">En Mesa (casado a Serial · 1.1.04 → 1.1.05.02)</option>
                  <option value="ESTANTE">En Estante (Stock Sano · 1.1.05.01 → 1.1.05.02)</option>
                  <option value="GARANTIA">Devolución por Garantía (Cliente · $0.00 sin descontar stock)</option>
                </select>
                <input
                  list="lista-skus-sanos"
                  required
                  value={danSku}
                  onChange={(e) => setDanSku(e.target.value)}
                  placeholder="SKU (ej. RAM-DDR4-8G)"
                  className="rounded-xl border border-slate-300 px-3 py-2 text-xs font-mono"
                />
              </div>
              <div className="grid grid-cols-3 gap-2">
                {(danOrigen === "MESA" || danOrigen === "GARANTIA") && (
                  <input
                    list="lista-seriales-prep"
                    required={danOrigen === "MESA"}
                    value={danSerial}
                    onChange={(e) => setDanSerial(e.target.value)}
                    placeholder={
                      danOrigen === "GARANTIA"
                        ? "Serial equipo / Nota garantía (opcional)"
                        : "Serial equipo"
                    }
                    className="col-span-2 rounded-xl border border-slate-300 px-3 py-2 text-xs font-mono"
                  />
                )}
                <input
                  type="number"
                  min={1}
                  value={danCant}
                  onChange={(e) => setDanCant(e.target.value)}
                  className="rounded-xl border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
              <div className="flex gap-2">
                <input
                  type="text"
                  required
                  value={danMotivo}
                  onChange={(e) => setDanMotivo(e.target.value)}
                  placeholder="Motivo de falla (obligatorio)"
                  className="flex-1 rounded-xl border border-slate-300 px-3 py-2 text-xs"
                />
                <button
                  type="submit"
                  disabled={reportandoDan}
                  className="rounded-xl bg-red-600 hover:bg-red-700 px-4 py-2 text-xs font-black text-white cursor-pointer"
                >
                  {reportandoDan ? "Enviando..." : "Enviar a Cuarentena"}
                </button>
              </div>
            </form>
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 border-b border-slate-200 uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Código</th>
                  <th className="px-4 py-3">SKU / Descripción</th>
                  <th className="px-4 py-3">Serial Origen</th>
                  <th className="px-4 py-3 text-center">Cant.</th>
                  <th className="px-4 py-3 text-right">Costo Total</th>
                  <th className="px-4 py-3">Estado</th>
                  <th className="px-4 py-3">Motivo</th>
                  <th className="px-4 py-3 text-right">Merma</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {(danados?.items || []).map((d) => (
                  <tr key={d.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3 font-mono font-bold text-[#003566]">{d.codigo}</td>
                    <td className="px-4 py-3">
                      <p className="font-mono font-bold">{d.sku}</p>
                      <p className="text-[11px] text-slate-500">{d.descripcion}</p>
                    </td>
                    <td className="px-4 py-3 font-mono">{d.serial_equipo || "ESTANTE"}</td>
                    <td className="px-4 py-3 text-center font-bold">{d.cantidad}</td>
                    <td className="px-4 py-3 text-right font-bold">{fmtUsd(d.costo_total_usd)}</td>
                    <td className="px-4 py-3 font-semibold">{d.estado}</td>
                    <td className="px-4 py-3 text-slate-600">{d.motivo_falla}</td>
                    <td className="px-4 py-3 text-right">
                      {esBajaMerma && d.estado !== "DESECHO_MERMA" && (
                        <button
                          type="button"
                          onClick={() => void darDeBajaMerma(d)}
                          className="rounded-lg bg-red-600 hover:bg-red-700 px-2.5 py-1 text-[11px] font-bold text-white cursor-pointer"
                        >
                          Dar de Baja (7.3.02)
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* TAB 3: REPORTE DIARIO DEL TÉCNICO */}
      {tab === "REPORTE" && (
        <div className="space-y-4">
          <div className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <label className="text-xs font-bold text-slate-600">Fecha:</label>
              <input
                type="date"
                value={fechaRep}
                onChange={(e) => setFechaRep(e.target.value)}
                className="rounded-xl border border-slate-300 px-3 py-1.5 text-xs font-semibold"
              />
              <button
                type="button"
                onClick={() => void cargarTodo()}
                className="rounded-xl bg-[#003566] px-3.5 py-1.5 text-xs font-bold text-white cursor-pointer"
              >
                Generar Reporte Diario
              </button>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={!reporte}
                onClick={async () => {
                  if (!reporte) return;
                  await navigator.clipboard.writeText(reporte.texto_whatsapp);
                  setCopiadoWa(true);
                  setTimeout(() => setCopiadoWa(false), 2500);
                }}
                className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 px-3.5 py-1.5 text-xs font-bold text-white cursor-pointer"
              >
                {copiadoWa ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                {copiadoWa ? "¡Copiado!" : "Copiar WhatsApp"}
              </button>
              <button
                type="button"
                onClick={() =>
                  void descargarPdfApi(
                    `/api/almacen/reporte-diario/excel?fecha=${fechaRep}`,
                    `reporte_diario_alm01_${fechaRep}.xlsx`
                  )
                }
                className="inline-flex items-center gap-1.5 rounded-xl border border-[#003566]/30 bg-white px-3.5 py-1.5 text-xs font-bold text-[#003566] hover:bg-[#003566] hover:text-white cursor-pointer"
              >
                <Download className="w-3.5 h-3.5" /> Excel
              </button>
              <button
                type="button"
                onClick={() =>
                  void abrirPdfEnPestanaApi(`/api/almacen/reporte-diario/pdf?fecha=${fechaRep}`)
                }
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-bold text-slate-700 hover:bg-slate-100 cursor-pointer"
              >
                <FileText className="w-3.5 h-3.5" /> PDF
              </button>
            </div>
          </div>

          {reporte && (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
              <div className="bg-white rounded-2xl border border-slate-200 p-4">
                <p className="text-xs font-bold uppercase text-slate-500">1. Recepciones Compras</p>
                <p className="text-2xl font-black text-[#001D3D] mt-1">
                  {reporte.recepciones_compras.total_laptops} laptops
                </p>
                <p className="text-xs text-slate-500">
                  {reporte.recepciones_compras.total_piezas_extraidas} piezas extraídas a COMPONENTES
                </p>
              </div>
              <div className="bg-white rounded-2xl border border-slate-200 p-4">
                <p className="text-xs font-bold uppercase text-slate-500">2. Devoluciones Tienda</p>
                <p className="text-2xl font-black text-[#001D3D] mt-1">
                  {reporte.devoluciones_tienda.length} equipos
                </p>
                <p className="text-xs text-slate-500">Retornos desde Local T38 / V30-V31</p>
              </div>
              <div className="bg-white rounded-2xl border border-slate-200 p-4">
                <p className="text-xs font-bold uppercase text-slate-500">3. Movimientos Componentes</p>
                <p className="text-2xl font-black text-[#003566] mt-1">
                  {reporte.movimientos_componentes.despachados.length} desp. /{" "}
                  {reporte.movimientos_componentes.devueltos_sanos.length} dev.
                </p>
                <p className="text-xs text-slate-500">Requisiciones aprobadas y devoluciones sanas</p>
              </div>
              <div className="bg-emerald-50 rounded-2xl border border-emerald-200 p-4">
                <p className="text-xs font-bold uppercase text-emerald-700">4. Equipos Preparados</p>
                <p className="text-2xl font-black text-emerald-900 mt-1">
                  {reporte.equipos_preparados.length} listos
                </p>
                <p className="text-xs text-emerald-700">En Producto Terminado para despacho</p>
              </div>
              <div className="bg-amber-50 rounded-2xl border border-amber-200 p-4">
                <p className="text-xs font-bold uppercase text-amber-800">5. Incidencias / Cementerio</p>
                <p className="text-2xl font-black text-amber-950 mt-1">
                  {reporte.incidencias_cementerio.length} equipos
                </p>
                <p className="text-xs text-amber-800">Derivados en la jornada</p>
              </div>
              <div className="bg-red-50 rounded-2xl border border-red-200 p-4">
                <p className="text-xs font-bold uppercase text-red-700">6. Componentes Dañados</p>
                <p className="text-2xl font-black text-red-900 mt-1">
                  {reporte.componentes_danados.length} reportes
                </p>
                <p className="text-xs text-red-700">Enviados a Cuarentena 1.1.05.02</p>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
