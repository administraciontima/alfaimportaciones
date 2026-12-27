"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Copy,
  FileSpreadsheet,
  FileText,
  Loader2,
  PackageCheck,
  RefreshCw,
  ShoppingCart,
  Trash2,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { ErrorApi, obtenerToken, solicitarApi, URL_BASE_API } from "@/servicios/api";

interface SerialAfectado {
  requerimiento_id: number;
  equipo_id: number;
  serial: string;
  marca: string;
  modelo: string;
  cantidad: number;
  prioridad: string;
  origen: string;
  observaciones: string;
}

interface GrupoConsolidado {
  clave_grupo: string;
  sku_componente: string | null;
  categoria: string;
  descripcion_repuesto: string;
  cantidad_requerida: number;
  stock_disponible_guaparo: number;
  cantidad_a_comprar: number;
  prioridad_max: string;
  origenes: string[];
  requerimiento_ids: number[];
  total_equipos: number;
  seriales_afectados: SerialAfectado[];
  costo_unitario_ref_usd: number | null;
  subtotal_estimado_compra_usd: number | null;
}

interface ResumenConsolidado {
  total_items: number;
  total_unidades_requeridas: number;
  total_unidades_a_comprar: number;
  costo_estimado_usd: number | null;
}

interface RequisicionCompraItem {
  id: number;
  codigo: string;
  estado: string;
  total_items: number;
  total_unidades_requeridas: number;
  total_unidades_a_comprar: number;
  costo_estimado_usd: number | null;
  notas: string;
  creado_por_nombre: string | null;
  created_at: string | null;
}

interface Props {
  origenInicial?: "TODOS" | "LOGISTICA" | "TALLER";
}

const fmtUsd = (v: number | null | undefined) =>
  v === null || v === undefined
    ? "—"
    : `$${Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

const ESTADOS_RQC = [
  "BORRADOR",
  "ENVIADA_COMPRAS",
  "APROBADA",
  "RECIBIDA_PARCIAL",
  "CERRADA",
  "ANULADA",
];

export default function PanelRequisicionCompraRepuestos({
  origenInicial = "TODOS",
}: Props) {
  const { usuario } = usarSesion();
  const verCostos =
    usuario?.rol === "DIRECCION" ||
    usuario?.rol === "ADMINISTRACION" ||
    usuario?.rol === "DIRECTOR";

  const [origen, setOrigen] = useState<string>(origenInicial);
  const [categoria, setCategoria] = useState<string>("TODOS");
  const [modelo, setModelo] = useState<string>("");
  const [soloDeficit, setSoloDeficit] = useState<boolean>(false);

  const [grupos, setGrupos] = useState<GrupoConsolidado[]>([]);
  const [resumen, setResumen] = useState<ResumenConsolidado>({
    total_items: 0,
    total_unidades_requeridas: 0,
    total_unidades_a_comprar: 0,
    costo_estimado_usd: null,
  });
  const [rqcs, setRqcs] = useState<RequisicionCompraItem[]>([]);
  const [expandidos, setExpandidos] = useState<Record<string, boolean>>({});
  const [seleccionadosGrupos, setSeleccionadosGrupos] = useState<string[]>([]);

  const [cargando, setCargando] = useState<boolean>(true);
  const [procesando, setProcesando] = useState<boolean>(false);
  const [mensaje, setMensaje] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const cargarTodo = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ origen });
      if (categoria !== "TODOS") qs.set("categoria", categoria);
      if (modelo.trim()) qs.set("modelo", modelo.trim());
      if (soloDeficit) qs.set("solo_con_deficit", "true");

      const [consResp, rqcResp] = await Promise.all([
        solicitarApi<{ items: GrupoConsolidado[]; resumen: ResumenConsolidado }>(
          `/api/almacen/repuestos-requeridos/consolidado?${qs.toString()}`
        ),
        solicitarApi<RequisicionCompraItem[]>("/api/almacen/requisiciones-compra"),
      ]);
      setGrupos(consResp.items || []);
      setResumen(
        consResp.resumen || {
          total_items: 0,
          total_unidades_requeridas: 0,
          total_unidades_a_comprar: 0,
          costo_estimado_usd: null,
        }
      );
      setRqcs(rqcResp || []);
      setSeleccionadosGrupos([]);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el consolidado de repuestos."
      );
    } finally {
      setCargando(false);
    }
  }, [origen, categoria, modelo, soloDeficit]);

  useEffect(() => {
    void cargarTodo();
  }, [cargarTodo]);

  const toggleExpandir = (clave: string) => {
    setExpandidos((prev) => ({ ...prev, [clave]: !prev[clave] }));
  };

  const toggleGrupo = (clave: string) => {
    setSeleccionadosGrupos((prev) =>
      prev.includes(clave) ? prev.filter((c) => c !== clave) : [...prev, clave]
    );
  };

  const generarRqc = async () => {
    const notas =
      window.prompt(
        "Notas u observaciones para Compras/Proveedores (opcional):",
        ""
      ) ?? null;
    if (notas === null) return;

    const reqIds: number[] = [];
    if (seleccionadosGrupos.length > 0) {
      for (const g of grupos) {
        if (seleccionadosGrupos.includes(g.clave_grupo)) {
          reqIds.push(...g.requerimiento_ids);
        }
      }
    }

    setProcesando(true);
    setError(null);
    setMensaje(null);
    try {
      const resp = await solicitarApi<{
        codigo: string;
        total_unidades_a_comprar: number;
        requerimientos_vinculados: number;
      }>("/api/almacen/requisiciones-compra", {
        method: "POST",
        body: JSON.stringify({
          requerimiento_ids: reqIds.length > 0 ? reqIds : null,
          notas,
          estado: "ENVIADA_COMPRAS",
        }),
      });
      setMensaje(
        `Requisición de Compra ${resp.codigo} generada (${resp.total_unidades_a_comprar} unidades netas a comprar · ${resp.requerimientos_vinculados} requerimiento(s) vinculados). Balance General intacto ($0.00).`
      );
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo generar la Requisición de Compra."
      );
    } finally {
      setProcesando(false);
    }
  };

  const crearRequisicionInternaGuaparo = async (g: GrupoConsolidado) => {
    setProcesando(true);
    setError(null);
    setMensaje(null);
    try {
      const resp = await solicitarApi<{
        codigo_requisicion_interna: string;
        requerimientos_cubiertos: number;
      }>("/api/almacen/repuestos-requeridos/cubrir-con-stock", {
        method: "POST",
        body: JSON.stringify({
          requerimiento_ids: g.requerimiento_ids,
          observaciones: `Cobertura con stock ALM-01 para ${g.sku_componente || g.descripcion_repuesto}`,
        }),
      });
      setMensaje(
        `Requisición Interna ${resp.codigo_requisicion_interna} creada en ALM-01 Guaparo (${resp.requerimientos_cubiertos} equipo(s)). Pendiente de aprobación del Encargado de Almacén.`
      );
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo crear la Requisición Interna a Guaparo."
      );
    } finally {
      setProcesando(false);
    }
  };

  const cancelarRequerimiento = async (reqId: number, serial: string) => {
    if (!window.confirm(`¿Cancelar este requerimiento pendiente para el serial ${serial}?`)) {
      return;
    }
    try {
      await solicitarApi(`/api/almacen/repuestos-requeridos/${reqId}`, {
        method: "DELETE",
      });
      setMensaje(`Requerimiento de ${serial} cancelado.`);
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo cancelar el requerimiento."
      );
    }
  };

  const cambiarEstadoRqc = async (rqcId: number, nuevoEstado: string) => {
    setError(null);
    setMensaje(null);
    try {
      const resp = await solicitarApi<{ codigo: string; estado: string }>(
        `/api/almacen/requisiciones-compra/${rqcId}/estado`,
        {
          method: "PATCH",
          body: JSON.stringify({ estado: nuevoEstado }),
        }
      );
      setMensaje(`Requisición ${resp.codigo} actualizada a ${resp.estado}.`);
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo actualizar el estado."
      );
    }
  };

  const descargarArchivoRqc = async (
    rqcId: number,
    codigo: string,
    formato: "excel" | "pdf"
  ) => {
    setError(null);
    try {
      const token = obtenerToken();
      const resp = await fetch(
        `${URL_BASE_API}/api/almacen/requisiciones-compra/${rqcId}/exportar?formato=${formato}`,
        {
          headers: token ? { Authorization: `Bearer ${token}` } : {},
        }
      );
      if (!resp.ok) {
        throw new Error(`Error ${resp.status} al descargar ${formato.toUpperCase()}.`);
      }
      const blob = await resp.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${codigo}.${formato === "excel" ? "xlsx" : "pdf"}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "No se pudo descargar el documento."
      );
    }
  };

  const copiarListaWhatsApp = async () => {
    const lista = grupos.filter((g) => g.cantidad_a_comprar > 0);
    if (lista.length === 0) {
      setError("No hay ítems con déficit (Neto a Comprar > 0) para copiar.");
      return;
    }
    const lineasTexto = [
      "*REQUISICIÓN DE COMPRA DE REPUESTOS — ALFA IMPORTACIONES*",
      `Total ítems a comprar: ${lista.length} | Unidades netas: ${lista.reduce(
        (acc, it) => acc + it.cantidad_a_comprar,
        0
      )}`,
      "",
      ...lista.map((g, i) => {
        const modelosUnicos = Array.from(
          new Set(g.seriales_afectados.map((s) => `${s.marca} ${s.modelo}`.trim()).filter(Boolean))
        ).slice(0, 3);
        const skuTag = g.sku_componente ? `[${g.sku_componente}] ` : "";
        return `${i + 1}. *${g.cantidad_a_comprar}x* ${skuTag}${g.descripcion_repuesto} (${g.categoria}) — Req: ${g.cantidad_requerida} | Stock Guaparo: ${g.stock_disponible_guaparo}${
          modelosUnicos.length ? ` | Modelos: ${modelosUnicos.join(", ")}` : ""
        }`;
      }),
    ].join("\n");

    try {
      await navigator.clipboard.writeText(lineasTexto);
      setMensaje("Lista consolidada copiada al portapapeles en formato WhatsApp.");
    } catch {
      setError("No se pudo copiar al portapapeles automáticamente.");
    }
  };

  return (
    <div className="space-y-5">
      {/* Encabezado y Acciones 1-clic */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-black text-[#001D3D] flex items-center gap-2">
            <ShoppingCart className="h-5 w-5 text-[#003566]" />
            Requisición de Compras (Repuestos)
          </h2>
          <p className="text-xs text-slate-500">
            Consolidado en vivo con cruce contra stock sano en ALM-01 Componentes (excluye dañados). No altera el Balance General ($0.00).
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void copiarListaWhatsApp()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-300 bg-emerald-50 px-3 py-2 text-xs font-bold text-emerald-800 hover:bg-emerald-100 cursor-pointer"
          >
            <Copy className="h-3.5 w-3.5" /> Copiar Lista para WhatsApp
          </button>
          <button
            type="button"
            disabled={procesando || resumen.total_unidades_a_comprar === 0}
            onClick={() => void generarRqc()}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#003566] px-4 py-2 text-xs font-bold text-white hover:bg-[#001D3D] disabled:opacity-40 cursor-pointer"
          >
            {procesando ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <ShoppingCart className="h-3.5 w-3.5" />
            )}
            Generar Requisición de Compra (RQC)
          </button>
          <button
            type="button"
            onClick={() => void cargarTodo()}
            className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50 cursor-pointer"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center justify-between rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-700">
          <span className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" /> {error}
          </span>
          <button onClick={() => setError(null)} className="font-bold">×</button>
        </div>
      )}
      {mensaje && (
        <div className="flex items-center justify-between rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-800">
          <span className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 shrink-0" /> {mensaje}
          </span>
          <button onClick={() => setMensaje(null)} className="font-bold">×</button>
        </div>
      )}

      {/* KPIs */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
          <p className="text-[11px] font-bold uppercase text-slate-500">Repuestos Distintos</p>
          <p className="text-xl font-black text-[#001D3D] tabular-nums">{resumen.total_items}</p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
          <p className="text-[11px] font-bold uppercase text-slate-500">Unidades Requeridas</p>
          <p className="text-xl font-black text-slate-800 tabular-nums">{resumen.total_unidades_requeridas}</p>
        </div>
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-3">
          <p className="text-[11px] font-bold uppercase text-amber-800">Neto a Comprar</p>
          <p className="text-xl font-black text-amber-900 tabular-nums">{resumen.total_unidades_a_comprar}</p>
        </div>
        {verCostos && (
          <div className="rounded-xl border border-sky-200 bg-[#EDF3FA] p-3">
            <p className="text-[11px] font-bold uppercase text-[#003566]">Costo Ref. Estimado</p>
            <p className="text-xl font-black text-[#003566] tabular-nums">
              {fmtUsd(resumen.costo_estimado_usd)}
            </p>
          </div>
        )}
      </div>

      {/* Filtros */}
      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-slate-50/70 p-3">
        <select
          value={origen}
          onChange={(e) => setOrigen(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold"
        >
          <option value="TODOS">Origen: Todos</option>
          <option value="LOGISTICA">Solo Logística (ALM-01)</option>
          <option value="TALLER">Solo Taller (Incidencias)</option>
        </select>
        <select
          value={categoria}
          onChange={(e) => setCategoria(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold"
        >
          <option value="TODOS">Categoría: Todas</option>
          <option value="BATERIA">Batería</option>
          <option value="RAM">RAM</option>
          <option value="DISCO">Disco</option>
          <option value="PANTALLA">Pantalla</option>
          <option value="CARGADOR">Cargador</option>
          <option value="TECLADO">Teclado</option>
          <option value="FLEX">Flex</option>
          <option value="OTRO">Otro</option>
        </select>
        <input
          type="text"
          value={modelo}
          onChange={(e) => setModelo(e.target.value)}
          placeholder="Filtrar por modelo de laptop..."
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs min-w-[200px]"
        />
        <label className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-700 cursor-pointer ml-auto">
          <input
            type="checkbox"
            checked={soloDeficit}
            onChange={(e) => setSoloDeficit(e.target.checked)}
          />
          Solo con déficit (Neto a Comprar &gt; 0)
        </label>
      </div>

      {/* Tabla Consolidada */}
      <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
        {cargando ? (
          <div className="flex items-center justify-center gap-2 py-10 text-xs text-slate-500">
            <Loader2 className="h-4 w-4 animate-spin" /> Calculando consolidado y stock en Guaparo...
          </div>
        ) : grupos.length === 0 ? (
          <p className="py-10 text-center text-xs text-slate-400">
            No hay requerimientos de repuestos PENDIENTE con los filtros seleccionados.
          </p>
        ) : (
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 text-left text-[11px] uppercase text-slate-500">
                <th className="py-2.5 px-3 w-8"></th>
                <th className="py-2.5 px-3">Repuesto / SKU</th>
                <th className="py-2.5 px-3">Categoría</th>
                <th className="py-2.5 px-3">Equipos que lo piden</th>
                <th className="py-2.5 px-3 text-right">Requerido</th>
                <th className="py-2.5 px-3 text-right">En Stock Guaparo</th>
                <th className="py-2.5 px-3 text-right">Neto a Comprar</th>
                {verCostos && <th className="py-2.5 px-3 text-right">Est. Ref.</th>}
                <th className="py-2.5 px-3 text-right">Acción</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 tabular-nums">
              {grupos.map((g) => {
                const abierto = !!expandidos[g.clave_grupo];
                return (
                  <React.Fragment key={g.clave_grupo}>
                    <tr className="hover:bg-slate-50/80">
                      <td className="py-2.5 px-3">
                        <input
                          type="checkbox"
                          checked={seleccionadosGrupos.includes(g.clave_grupo)}
                          onChange={() => toggleGrupo(g.clave_grupo)}
                        />
                      </td>
                      <td className="py-2.5 px-3">
                        <div className="font-bold text-slate-900">
                          {g.descripcion_repuesto}
                        </div>
                        <div className="font-mono text-[11px] text-[#003566]">
                          {g.sku_componente || "SIN-SKU"}
                        </div>
                      </td>
                      <td className="py-2.5 px-3">
                        <span className="inline-block rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-bold text-slate-700">
                          {g.categoria}
                        </span>
                      </td>
                      <td className="py-2.5 px-3">
                        <button
                          type="button"
                          onClick={() => toggleExpandir(g.clave_grupo)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] font-bold text-[#003566] hover:bg-[#EDF3FA] cursor-pointer"
                        >
                          {abierto ? (
                            <ChevronDown className="h-3.5 w-3.5" />
                          ) : (
                            <ChevronRight className="h-3.5 w-3.5" />
                          )}
                          {g.total_equipos} equipo{g.total_equipos === 1 ? "" : "s"}
                        </button>
                      </td>
                      <td className="py-2.5 px-3 text-right font-bold text-slate-800">
                        {g.cantidad_requerida}
                      </td>
                      <td className="py-2.5 px-3 text-right font-bold text-emerald-700">
                        {g.stock_disponible_guaparo}
                      </td>
                      <td className="py-2.5 px-3 text-right">
                        <span
                          className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-black ${
                            g.cantidad_a_comprar > 0
                              ? "bg-amber-100 text-amber-900 border border-amber-300"
                              : "bg-emerald-100 text-emerald-800"
                          }`}
                        >
                          {g.cantidad_a_comprar}
                        </span>
                      </td>
                      {verCostos && (
                        <td className="py-2.5 px-3 text-right text-slate-600">
                          {fmtUsd(g.subtotal_estimado_compra_usd)}
                        </td>
                      )}
                      <td className="py-2.5 px-3 text-right">
                        {g.cantidad_a_comprar === 0 && g.sku_componente ? (
                          <button
                            type="button"
                            disabled={procesando}
                            onClick={() => void crearRequisicionInternaGuaparo(g)}
                            className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-emerald-700 cursor-pointer"
                          >
                            <PackageCheck className="h-3.5 w-3.5" />
                            Crear Requisición Interna a Guaparo
                          </button>
                        ) : (
                          <span className="text-[11px] font-semibold text-amber-800">
                            A compra ({g.cantidad_a_comprar})
                          </span>
                        )}
                      </td>
                    </tr>
                    {abierto && (
                      <tr className="bg-slate-50/90">
                        <td colSpan={verCostos ? 9 : 8} className="px-6 py-3">
                          <div className="space-y-1.5">
                            <p className="text-[11px] font-bold uppercase text-slate-500">
                              Seriales que requieren {g.sku_componente || g.descripcion_repuesto}:
                            </p>
                            <div className="grid grid-cols-1 md:grid-cols-2 gap-1.5">
                              {g.seriales_afectados.map((s) => (
                                <div
                                  key={s.requerimiento_id}
                                  className="flex items-center justify-between rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[11px]"
                                >
                                  <div>
                                    <span className="font-mono font-bold text-[#003566]">
                                      {s.serial}
                                    </span>{" "}
                                    <span className="text-slate-700">
                                      · {s.marca} {s.modelo}
                                    </span>{" "}
                                    <span className="text-slate-500">
                                      (×{s.cantidad} · {s.origen} · {s.prioridad})
                                    </span>
                                  </div>
                                  <button
                                    type="button"
                                    title="Cancelar requerimiento"
                                    onClick={() =>
                                      void cancelarRequerimiento(s.requerimiento_id, s.serial)
                                    }
                                    className="text-red-500 hover:text-red-700 cursor-pointer"
                                  >
                                    <Trash2 className="h-3.5 w-3.5" />
                                  </button>
                                </div>
                              ))}
                            </div>
                          </div>
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      {/* Historial de Documentos RQC */}
      <div className="space-y-2.5 pt-2">
        <h3 className="text-sm font-black text-[#001D3D]">
          Documentos de Requisición de Compra Generados (RQC)
        </h3>
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
          {rqcs.length === 0 ? (
            <p className="py-6 text-center text-xs text-slate-400">
              Aún no se han generado Requisiciones de Compra (RQC).
            </p>
          ) : (
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-left text-[11px] uppercase text-slate-500">
                  <th className="py-2.5 px-3">Código</th>
                  <th className="py-2.5 px-3">Fecha</th>
                  <th className="py-2.5 px-3">Estado</th>
                  <th className="py-2.5 px-3 text-right">Ítems</th>
                  <th className="py-2.5 px-3 text-right">Requerido</th>
                  <th className="py-2.5 px-3 text-right">Neto a Comprar</th>
                  {verCostos && <th className="py-2.5 px-3 text-right">Est. Ref. USD</th>}
                  <th className="py-2.5 px-3 text-right">Exportar</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 tabular-nums">
                {rqcs.map((r) => (
                  <tr key={r.id} className="hover:bg-slate-50">
                    <td className="py-2.5 px-3 font-mono font-bold text-[#003566]">
                      <div>{r.codigo}</div>
                      {r.notas && (
                        <div className="font-sans text-[10px] font-normal text-slate-500 truncate max-w-[200px]">
                          {r.notas}
                        </div>
                      )}
                    </td>
                    <td className="py-2.5 px-3 text-slate-600">
                      {r.created_at ? r.created_at.slice(0, 10) : "—"}
                    </td>
                    <td className="py-2.5 px-3">
                      <select
                        value={r.estado}
                        onChange={(e) => void cambiarEstadoRqc(r.id, e.target.value)}
                        className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-[11px] font-bold text-slate-700"
                      >
                        {ESTADOS_RQC.map((est) => (
                          <option key={est} value={est}>
                            {est}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td className="py-2.5 px-3 text-right">{r.total_items}</td>
                    <td className="py-2.5 px-3 text-right">{r.total_unidades_requeridas}</td>
                    <td className="py-2.5 px-3 text-right font-black text-amber-900">
                      {r.total_unidades_a_comprar}
                    </td>
                    {verCostos && (
                      <td className="py-2.5 px-3 text-right font-semibold">
                        {fmtUsd(r.costo_estimado_usd)}
                      </td>
                    )}
                    <td className="py-2.5 px-3 text-right whitespace-nowrap space-x-1.5">
                      <button
                        type="button"
                        onClick={() => void descargarArchivoRqc(r.id, r.codigo, "excel")}
                        className="inline-flex items-center gap-1 rounded-lg border border-emerald-300 bg-emerald-50 px-2.5 py-1 text-[11px] font-bold text-emerald-800 hover:bg-emerald-100 cursor-pointer"
                      >
                        <FileSpreadsheet className="h-3.5 w-3.5" /> Descargar Excel
                      </button>
                      <button
                        type="button"
                        onClick={() => void descargarArchivoRqc(r.id, r.codigo, "pdf")}
                        className="inline-flex items-center gap-1 rounded-lg border border-[#003566]/30 bg-[#EDF3FA] px-2.5 py-1 text-[11px] font-bold text-[#003566] hover:bg-[#003566] hover:text-white cursor-pointer"
                      >
                        <FileText className="h-3.5 w-3.5" /> Descargar PDF
                      </button>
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
