"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowRight,
  Box,
  CheckCircle2,
  Cpu,
  FileSpreadsheet,
  History,
  KeyRound,
  Package,
  PackagePlus,
  Plus,
  RefreshCw,
  Search,
  Settings,
  ShoppingCart,
  Skull,
  Trash2,
  Wrench,
  X,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { ErrorApi, solicitarApi } from "@/servicios/api";
import ModalCargaMasivaRecepcion from "@/components/ModalCargaMasivaRecepcion";
import ModalSolicitarRepuestoLote from "@/components/ModalSolicitarRepuestoLote";
import PanelRequisicionCompraRepuestos from "@/components/PanelRequisicionCompraRepuestos";

interface TarjetaSub {
  clave: string;
  nombre: string;
  cuenta_contable: string;
  cantidad_registros: number;
  unidades: number;
  valor_usd: number | null;
}

interface ComponenteStock {
  id: number;
  sku: string;
  nombre: string;
  categoria: string;
  cantidad: number;
  costo_promedio_usd?: number;
  valor_total_usd?: number;
}

interface EquipoSub {
  id: number;
  serial: string;
  serial_provisional?: boolean;
  serial_provisional_anterior?: string | null;
  enciende_recepcion?: boolean;
  lote_recepcion_codigo?: string | null;
  marca: string;
  modelo: string;
  procesador: string;
  configuracion: string;
  estado: string;
  sub_almacen: string;
  precio_promo_usd: number;
  nota: string;
  costo_compra_usd?: number;
  costo_base_usd?: number;
  costo_prep_usd?: number;
  costo_final_usd?: number;
  valor_remanente_usd?: number;
  extracciones?: {
    id: number;
    fecha: string | null;
    sku: string | null;
    cantidad: number;
    destino: string | null;
    descripcion: string;
    monto_usd: number | null;
  }[];
}

interface TabuladorCompItem {
  id: number;
  sku: string;
  categoria: string;
  nombre: string;
  costo_usd: number | null;
  activo: boolean;
}

interface DespiecePreview {
  costo_inicial_usd: number;
  tope_max_despiece_pct: number;
  tope_max_usd: number;
  total_tabulador_bruto_usd: number;
  prorrateado_por_tope: boolean;
  total_extraido_usd: number;
  costo_base_equipo_usd: number;
}

interface HojaVidaResp {
  equipo: EquipoSub;
  eventos: {
    id: number;
    fecha: string | null;
    evento: string;
    descripcion: string;
    sku_componente: string | null;
    cantidad: number;
    monto_delta_usd: number | null;
    costo_resultante_usd: number | null;
    sub_almacen_destino: string | null;
    referencia: string;
    usuario: string | null;
  }[];
}

const fmtUsd = (v: number | null | undefined) =>
  v === null || v === undefined ? "—" : `$${Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export default function PaginaSubAlmacenesGuaparo() {
  const { usuario } = usarSesion();
  const esAdmin = usuario?.rol === "DIRECCION" || usuario?.rol === "ADMINISTRACION";

  const [tabActiva, setTabActiva] = useState<string>("PREPARACION");
  const [buscar, setBuscar] = useState("");
  const [filtroModelo, setFiltroModelo] = useState("");
  const [filtroEstadoEq, setFiltroEstadoEq] = useState("");
  const [soloPendientesSerializar, setSoloPendientesSerializar] = useState(false);
  const [seleccionadosIds, setSeleccionadosIds] = useState<number[]>([]);
  const [modalRepuestoLote, setModalRepuestoLote] = useState(false);
  const [almacenNombre, setAlmacenNombre] = useState("Almacén Guaparo Norte");
  const [tarjetas, setTarjetas] = useState<TarjetaSub[]>([]);
  const [componentes, setComponentes] = useState<ComponenteStock[]>([]);
  const [equipos, setEquipos] = useState<EquipoSub[]>([]);
  const [donantes, setDonantes] = useState<EquipoSub[]>([]);
  const [modalCargaMasiva, setModalCargaMasiva] = useState(false);
  const [filtroCatDesarme, setFiltroCatDesarme] = useState<string>("TODOS");
  const [buscarCompDesarme, setBuscarCompDesarme] = useState<string>("");
  const [eqRegularizar, setEqRegularizar] = useState<EquipoSub | null>(null);
  const [serialRealInput, setSerialRealInput] = useState("");
  const [motivoRegularizar, setMotivoRegularizar] = useState("");
  const [tabulador, setTabulador] = useState<TabuladorCompItem[]>([]);
  const [topePct, setTopePct] = useState(0.7);
  const [cargando, setCargando] = useState(true);
  const [mensaje, setMensaje] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Modal Recepción + Desarme Rápido
  const [modalDesarme, setModalDesarme] = useState(false);
  const [dSerial, setDSerial] = useState("");
  const [dMarca, setDMarca] = useState("");
  const [dModelo, setDModelo] = useState("");
  const [dCosto, setDCosto] = useState("");
  const [dCuenta, setDCuenta] = useState("1.1.06");
  const [dRef, setDRef] = useState("");
  const [dSkus, setDSkus] = useState<string[]>([]);
  const [preview, setPreview] = useState<DespiecePreview | null>(null);
  const [guardandoDesarme, setGuardandoDesarme] = useState(false);

  // Modal Finalizar Preparación
  const [eqFinalizar, setEqFinalizar] = useState<EquipoSub | null>(null);
  const [skusInstalar, setSkusInstalar] = useState<string[]>([]);
  const [notaPrep, setNotaPrep] = useState("");

  // Modal Extraer Cementerio
  const [eqDonante, setEqDonante] = useState<EquipoSub | null>(null);
  const [cemSku, setCemSku] = useState("");
  const [cemDestino, setCemDestino] = useState<"COMPONENTES" | "PREPARACION" | "SERVICIO_TECNICO">("COMPONENTES");
  const [cemEqDestinoId, setCemEqDestinoId] = useState("");
  const [cemOrdenStId, setCemOrdenStId] = useState("");
  const [cemNota, setCemNota] = useState("");

  // Modal Hoja de Vida Financiera
  const [hojaVida, setHojaVida] = useState<HojaVidaResp | null>(null);

  const cargarTodo = useCallback(async () => {
    if (tabActiva === "REQUISICION_COMPRA") {
      setCargando(false);
      return;
    }
    setCargando(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ sub_almacen: tabActiva });
      if (buscar.trim()) qs.set("buscar", buscar.trim());
      const [res, tabRes] = await Promise.all([
        solicitarApi<{
          almacen: { id: number; nombre: string };
          tarjetas: TarjetaSub[];
          componentes: ComponenteStock[];
          equipos: EquipoSub[];
          tope_max_despiece_pct: number;
        }>(`/api/subalmacenes/resumen?${qs.toString()}`),
        solicitarApi<{ items: TabuladorCompItem[]; tope_max_despiece_pct: number }>(
          "/api/subalmacenes/tabulador-componentes?solo_activos=true"
        ),
      ]);
      setAlmacenNombre(res.almacen?.nombre || "Almacén Guaparo Norte");
      setTarjetas(res.tarjetas || []);
      setComponentes(res.componentes || []);
      setEquipos(res.equipos || []);
      setTabulador(tabRes.items || []);
      setTopePct(res.tope_max_despiece_pct || 0.7);

      if (tabActiva === "CEMENTERIO") {
        const cem = await solicitarApi<{ donantes: EquipoSub[] }>("/api/cementerio/donantes");
        setDonantes(cem.donantes || []);
      }
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cargando sub-almacenes.");
    } finally {
      setCargando(false);
    }
  }, [tabActiva, buscar]);

  useEffect(() => {
    setSeleccionadosIds([]);
    setFiltroModelo("");
    setFiltroEstadoEq("");
    setSoloPendientesSerializar(false);
    void cargarTodo();
  }, [cargarTodo, tabActiva]);

  const modelosUnicos = useMemo(
    () =>
      Array.from(
        new Set(equipos.map((e) => `${e.marca} ${e.modelo}`.trim()).filter(Boolean))
      ).sort(),
    [equipos]
  );

  const estadosUnicos = useMemo(
    () => Array.from(new Set(equipos.map((e) => e.estado).filter(Boolean))).sort(),
    [equipos]
  );

  const conteoPendientesSerializar = useMemo(
    () => equipos.filter((eq) => Boolean(eq.serial_provisional)).length,
    [equipos]
  );

  const equiposFiltrados = useMemo(() => {
    return equipos.filter((eq) => {
      const modeloComp = `${eq.marca} ${eq.modelo}`.trim();
      if (filtroModelo && modeloComp !== filtroModelo) return false;
      if (filtroEstadoEq && eq.estado !== filtroEstadoEq) return false;
      if (soloPendientesSerializar && !eq.serial_provisional) return false;
      return true;
    });
  }, [equipos, filtroModelo, filtroEstadoEq, soloPendientesSerializar]);

  const toggleSeleccionEq = (id: number) => {
    setSeleccionadosIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  const toggleTodosEq = () => {
    const idsVisibles = equiposFiltrados.map((e) => e.id);
    if (seleccionadosIds.length === idsVisibles.length && idsVisibles.length > 0) {
      setSeleccionadosIds([]);
    } else {
      setSeleccionadosIds(idsVisibles);
    }
  };

  // Preview en vivo del despiece
  useEffect(() => {
    const costoNum = Number(dCosto);
    if (!modalDesarme || !Number.isFinite(costoNum) || costoNum <= 0) {
      setPreview(null);
      return;
    }
    const timer = setTimeout(async () => {
      try {
        const res = await solicitarApi<DespiecePreview>("/api/subalmacenes/despiece-preview", {
          method: "POST",
          body: JSON.stringify({
            costo_inicial_usd: costoNum,
            piezas: dSkus.map((sku) => ({ sku, cantidad: 1 })),
          }),
        });
        setPreview(res);
      } catch {
        setPreview(null);
      }
    }, 200);
    return () => clearTimeout(timer);
  }, [modalDesarme, dCosto, dSkus]);

  const toggleSkuDesarme = (sku: string) => {
    setDSkus((prev) => (prev.includes(sku) ? prev.filter((s) => s !== sku) : [...prev, sku]));
  };

  const ejecutarDesarme = async (e: React.FormEvent) => {
    e.preventDefault();
    setGuardandoDesarme(true);
    setError(null);
    try {
      const resp = await solicitarApi<{
        serial: string;
        total_extraido_usd: number;
        costo_base_usd: number;
      }>("/api/recepcion/desarmar", {
        method: "POST",
        body: JSON.stringify({
          serial: dSerial.trim().toUpperCase(),
          marca: dMarca.trim(),
          modelo: dModelo.trim(),
          costo_inicial_usd: Number(dCosto),
          skus_extraidos: dSkus.map((sku) => ({ sku, cantidad: 1 })),
          cuenta_origen_codigo: dCuenta,
          origen_referencia: dRef.trim(),
        }),
      });
      setMensaje(
        `Serial ${resp.serial} recepcionado: Extraído ${fmtUsd(resp.total_extraido_usd)} a COMPONENTES · Equipo base ${fmtUsd(resp.costo_base_usd)} en PREPARACIÓN.`
      );
      setModalDesarme(false);
      setDSerial("");
      setDMarca("");
      setDModelo("");
      setDCosto("");
      setDRef("");
      setDSkus([]);
      await cargarTodo();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo completar la recepción con desarme.");
    } finally {
      setGuardandoDesarme(false);
    }
  };

  const ejecutarFinalizarPrep = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!eqFinalizar) return;
    setError(null);
    try {
      const resp = await solicitarApi<{ serial: string; costo_final_usd: number }>(
        `/api/preparacion/${eqFinalizar.id}/finalizar`,
        {
          method: "POST",
          body: JSON.stringify({
            skus_instalados: skusInstalar.map((sku) => ({ sku, cantidad: 1 })),
            nota: notaPrep,
          }),
        }
      );
      setMensaje(`Serial ${resp.serial} finalizado en PRODUCTO TERMINADO (Costo final ${fmtUsd(resp.costo_final_usd)}).`);
      setEqFinalizar(null);
      setSkusInstalar([]);
      setNotaPrep("");
      await cargarTodo();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo finalizar la preparación.");
    }
  };

  const moverEquipo = async (eq: EquipoSub, destino: string) => {
    const motivo = window.prompt(`Motivo para mover ${eq.serial} hacia ${destino}:`, "") || "";
    try {
      await solicitarApi(`/api/subalmacenes/equipos/${eq.id}/mover`, {
        method: "POST",
        body: JSON.stringify({ destino_sub_almacen: destino, motivo }),
      });
      setMensaje(`Equipo ${eq.serial} movido a ${destino}.`);
      await cargarTodo();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo mover el equipo.");
    }
  };

  const ejecutarExtraccionCementerio = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!eqDonante || !cemSku) return;
    setError(null);
    try {
      const resp = await solicitarApi<{ costo_extraido_usd: number; valor_remanente_nuevo_usd: number }>(
        `/api/cementerio/${eqDonante.id}/extraer-componente`,
        {
          method: "POST",
          body: JSON.stringify({
            sku: cemSku,
            cantidad: 1,
            destino_tipo: cemDestino,
            equipo_destino_id: cemDestino === "PREPARACION" ? Number(cemEqDestinoId) : null,
            orden_st_id: cemDestino === "SERVICIO_TECNICO" ? Number(cemOrdenStId) : null,
            nota: cemNota,
          }),
        }
      );
      setMensaje(
        `Pieza ${cemSku} extraída (${fmtUsd(resp.costo_extraido_usd)}) hacia ${cemDestino}. Remanente del donante: ${fmtUsd(resp.valor_remanente_nuevo_usd)}.`
      );
      setEqDonante(null);
      setCemSku("");
      setCemEqDestinoId("");
      setCemOrdenStId("");
      setCemNota("");
      await cargarTodo();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error al extraer pieza del cementerio.");
    }
  };

  const darBajaDonante = async (eq: EquipoSub) => {
    const motivo = window.prompt(`Motivo de baja definitiva por chatarra para ${eq.serial}:`, "Sin piezas aprovechables");
    if (!motivo || motivo.trim().length < 3) return;
    try {
      const resp = await solicitarApi<{ merma_contabilizada_usd: number }>(`/api/cementerio/${eq.id}/baja`, {
        method: "POST",
        body: JSON.stringify({ motivo }),
      });
      setMensaje(`Baja por chatarra registrada para ${eq.serial}. Merma contabilizada: ${fmtUsd(resp.merma_contabilizada_usd)}.`);
      await cargarTodo();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo dar de baja el donante.");
    }
  };

  const abrirHojaVida = async (id: number) => {
    try {
      const resp = await solicitarApi<HojaVidaResp>(`/api/subalmacenes/equipos/${id}/hoja-vida`);
      setHojaVida(resp);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo cargar la hoja de vida financiera.");
    }
  };

  const ejecutarRegularizacionSerial = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!eqRegularizar || !serialRealInput.trim()) return;
    setError(null);
    try {
      const resp = await solicitarApi<{ serial_anterior: string; serial_real: string }>(
        `/api/equipos/${eqRegularizar.id}/asignar-serial-real`,
        {
          method: "PATCH",
          body: JSON.stringify({
            serial_real: serialRealInput.trim().toUpperCase(),
            motivo: motivoRegularizar.trim(),
          }),
        }
      );
      setMensaje(`Serial regularizado: ${resp.serial_anterior} → ${resp.serial_real}.`);
      setEqRegularizar(null);
      setSerialRealInput("");
      setMotivoRegularizar("");
      await cargarTodo();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo regularizar el serial.");
    }
  };

  const iconoTarjeta = (clave: string) => {
    if (clave === "COMPONENTES") return <Cpu className="w-4 h-4" />;
    if (clave === "PREPARACION") return <Wrench className="w-4 h-4" />;
    if (clave === "PRODUCTO_TERMINADO") return <CheckCircle2 className="w-4 h-4" />;
    if (clave === "INCIDENCIAS") return <AlertTriangle className="w-4 h-4" />;
    return <Skull className="w-4 h-4" />;
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-[#EDF3FA] text-[#003566] text-xs font-bold">
            <Box className="w-3.5 h-3.5" /> ALM-01 · {almacenNombre}
          </span>
          <h1 className="text-2xl font-black text-[#000814] mt-1">
            Sub-Almacenes Guaparo (Flujo de 5 Zonas)
          </h1>
          <p className="text-sm text-slate-500">
            Componentes (1.1.05), Preparación (1.1.04), Producto Terminado (1.1.03), Almacén de Incidencias y Cementerio de Donantes.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setTabActiva("REQUISICION_COMPRA")}
            className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-bold cursor-pointer ${
              tabActiva === "REQUISICION_COMPRA"
                ? "bg-amber-600 text-white shadow-sm"
                : "border border-amber-300 bg-amber-50 hover:bg-amber-100 text-amber-900"
            }`}
          >
            <ShoppingCart className="w-4 h-4" /> Requisición de Compras (Repuestos)
          </button>
          <button
            type="button"
            onClick={() => setModalCargaMasiva(true)}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
          >
            <FileSpreadsheet className="w-4 h-4" /> Carga Masiva de Recepción
          </button>
          <button
            type="button"
            onClick={() => setModalDesarme(true)}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold cursor-pointer"
          >
            <Plus className="w-4 h-4" /> Recepción + Desarme Rápido
          </button>
          {esAdmin && (
            <Link
              href="/dashboard/tabulador-componentes"
              className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 text-xs font-bold"
            >
              <Settings className="w-4 h-4" /> Tabulador Componentes (Tope {Math.round(topePct * 100)}%)
            </Link>
          )}
          <button
            type="button"
            onClick={() => void cargarTodo()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-slate-600 text-xs font-semibold cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" /> Actualizar
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 flex items-center justify-between">
          <span>{error}</span>
          <button onClick={() => setError(null)} className="font-bold">×</button>
        </div>
      )}
      {mensaje && (
        <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 flex items-center justify-between">
          <span>{mensaje}</span>
          <button onClick={() => setMensaje(null)} className="font-bold">×</button>
        </div>
      )}

      {/* 5 Tarjetas / Pestañas */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
        {tarjetas.map((t) => {
          const activa = tabActiva === t.clave;
          return (
            <button
              key={t.clave}
              type="button"
              onClick={() => setTabActiva(t.clave)}
              className={`text-left p-4 rounded-2xl border transition-all cursor-pointer ${
                activa
                  ? "bg-[#003566] text-white border-[#003566] shadow-md"
                  : "bg-white text-slate-900 border-slate-200 hover:border-[#003566]/40"
              }`}
            >
              <div className="flex items-center justify-between">
                <span className={`text-[11px] font-bold uppercase tracking-wide ${activa ? "text-sky-200" : "text-slate-500"}`}>
                  {t.cuenta_contable}
                </span>
                {iconoTarjeta(t.clave)}
              </div>
              <p className="text-sm font-black mt-1">{t.nombre}</p>
              <div className="mt-2 flex items-baseline justify-between tabular-nums">
                <span className="text-xl font-black">{t.unidades}</span>
                {esAdmin && (
                  <span className={`text-xs font-bold ${activa ? "text-emerald-300" : "text-emerald-700"}`}>
                    {fmtUsd(t.valor_usd)}
                  </span>
                )}
              </div>
            </button>
          );
        })}
      </div>

      {/* Buscador o Vista Requisición de Compras */}
      {tabActiva === "REQUISICION_COMPRA" ? (
        <div className="bg-white rounded-2xl border border-slate-200 p-5">
          <PanelRequisicionCompraRepuestos origenInicial="TODOS" />
        </div>
      ) : (
      <div className="bg-white rounded-2xl border border-slate-200 p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="relative flex-1 min-w-[220px]">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
            <input
              value={buscar}
              onChange={(e) => setBuscar(e.target.value)}
              placeholder="Buscar por serial, modelo o SKU..."
              className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-200 text-sm"
            />
          </div>
          {tabActiva !== "COMPONENTES" && tabActiva !== "CEMENTERIO" && (
            <>
              <select
                value={filtroModelo}
                onChange={(e) => setFiltroModelo(e.target.value)}
                className="px-3 py-2 rounded-xl border border-slate-200 bg-white text-xs font-semibold text-slate-700"
              >
                <option value="">Todos los modelos ({modelosUnicos.length})</option>
                {modelosUnicos.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
              <select
                value={filtroEstadoEq}
                onChange={(e) => setFiltroEstadoEq(e.target.value)}
                className="px-3 py-2 rounded-xl border border-slate-200 bg-white text-xs font-semibold text-slate-700"
              >
                <option value="">Todos los estados</option>
                {estadosUnicos.map((est) => (
                  <option key={est} value={est}>
                    {est}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={() => setSoloPendientesSerializar((prev) => !prev)}
                className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border text-xs font-bold cursor-pointer ${
                  soloPendientesSerializar
                    ? "bg-amber-600 text-white border-amber-600"
                    : "bg-amber-50 text-amber-900 border-amber-300 hover:bg-amber-100"
                }`}
              >
                <KeyRound className="w-3.5 h-3.5" />
                Pendientes de Serializar ({conteoPendientesSerializar})
              </button>
            </>
          )}
          <span className="text-xs font-semibold text-slate-500">
            Sub-almacén activo: <b className="text-[#003566]">{tabActiva}</b>
          </span>
        </div>

        {seleccionadosIds.length > 0 &&
          tabActiva !== "COMPONENTES" &&
          tabActiva !== "CEMENTERIO" && (
            <div className="sticky top-2 z-20 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 shadow-sm">
              <div className="flex items-center gap-2 text-xs font-bold text-amber-950">
                <span>{seleccionadosIds.length} equipo(s) marcado(s)</span>
                <button
                  type="button"
                  onClick={() => setSeleccionadosIds([])}
                  className="rounded-lg border border-amber-300 bg-white px-2 py-0.5 text-[11px] font-semibold text-amber-900 hover:bg-amber-100 cursor-pointer"
                >
                  Limpiar
                </button>
              </div>
              <button
                type="button"
                onClick={() => setModalRepuestoLote(true)}
                className="inline-flex items-center gap-1.5 rounded-xl bg-[#003566] px-4 py-2 text-xs font-bold text-white hover:bg-[#001D3D] shadow-xs cursor-pointer"
              >
                <PackagePlus className="w-4 h-4" />+ Solicitar Repuesto en Lote (
                {seleccionadosIds.length} equipos)
              </button>
            </div>
          )}

        {cargando ? (
          <p className="text-sm text-slate-500 py-8 text-center">Cargando inventario del sub-almacén...</p>
        ) : tabActiva === "COMPONENTES" ? (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-left text-slate-500 uppercase">
                  <th className="py-2 pr-3">SKU</th>
                  <th className="py-2 pr-3">Componente</th>
                  <th className="py-2 pr-3">Categoría</th>
                  <th className="py-2 pr-3 text-right">Stock</th>
                  {esAdmin && <th className="py-2 pr-3 text-right">Costo Promedio</th>}
                  {esAdmin && <th className="py-2 text-right">Valor Total (1.1.05)</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 tabular-nums">
                {componentes.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-8 text-center text-slate-400">
                      Sin componentes en stock en ALM-01. Usa "Recepción + Desarme Rápido" para extraer piezas.
                    </td>
                  </tr>
                ) : (
                  componentes.map((c) => (
                    <tr key={c.id} className="hover:bg-slate-50">
                      <td className="py-2.5 pr-3 font-mono font-bold text-[#003566]">{c.sku}</td>
                      <td className="py-2.5 pr-3 font-medium text-slate-800">{c.nombre}</td>
                      <td className="py-2.5 pr-3">{c.categoria}</td>
                      <td className="py-2.5 pr-3 text-right font-black">{c.cantidad}</td>
                      {esAdmin && <td className="py-2.5 pr-3 text-right">{fmtUsd(c.costo_promedio_usd)}</td>}
                      {esAdmin && <td className="py-2.5 text-right font-bold text-emerald-700">{fmtUsd(c.valor_total_usd)}</td>}
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        ) : tabActiva === "CEMENTERIO" ? (
          <div className="space-y-3">
            {donantes.length === 0 ? (
              <p className="py-8 text-center text-sm text-slate-400">No hay equipos donantes en Cementerio.</p>
            ) : (
              donantes.map((d) => (
                <div key={d.id} className="p-4 rounded-2xl border border-slate-200 bg-slate-50/70 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <span className="font-mono text-xs font-black text-[#003566]">{d.serial}</span>
                      {d.serial_provisional && (
                        <span className="ml-2 inline-flex items-center px-2 py-0.5 rounded-full bg-amber-200 text-amber-950 text-[10px] font-black">
                          SERIAL PROVISIONAL
                        </span>
                      )}
                      <span className="ml-2 text-sm font-bold text-slate-900">
                        {d.marca} {d.modelo}
                      </span>
                      {esAdmin && (
                        <span className="ml-3 inline-flex items-center px-2 py-0.5 rounded-full bg-amber-100 text-amber-900 text-xs font-bold tabular-nums">
                          Remanente: {fmtUsd(d.valor_remanente_usd)}
                        </span>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {d.serial_provisional && (
                        <button
                          type="button"
                          onClick={() => {
                            setEqRegularizar(d);
                            setSerialRealInput("");
                            setMotivoRegularizar("");
                          }}
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-600 text-white text-xs font-bold cursor-pointer"
                        >
                          <KeyRound className="w-3.5 h-3.5" /> Regularizar Serial Real
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => void abrirHojaVida(d.id)}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs font-semibold text-slate-700 cursor-pointer"
                      >
                        <History className="w-3.5 h-3.5" /> Hoja de Vida
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setEqDonante(d);
                          setCemSku(tabulador[0]?.sku || "");
                        }}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-[#003566] text-white text-xs font-bold cursor-pointer"
                      >
                        <Wrench className="w-3.5 h-3.5" /> Extraer Pieza
                      </button>
                      {esAdmin && (
                        <button
                          type="button"
                          onClick={() => void darBajaDonante(d)}
                          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-red-600 text-white text-xs font-bold cursor-pointer"
                        >
                          <Trash2 className="w-3.5 h-3.5" /> Dar de Baja (Chatarra)
                        </button>
                      )}
                    </div>
                  </div>
                  {d.extracciones && d.extracciones.length > 0 && (
                    <div className="pt-2 border-t border-slate-200 text-xs text-slate-600 space-y-1">
                      <p className="font-bold text-slate-700">Historial de piezas extraídas:</p>
                      {d.extracciones.map((ex) => (
                        <div key={ex.id} className="flex items-center justify-between">
                          <span>
                            • <b>{ex.sku}</b> (×{ex.cantidad}) → <b>{ex.destino}</b> — {ex.descripcion}
                          </span>
                          {esAdmin && <span className="font-mono font-bold">-{fmtUsd(ex.monto_usd)}</span>}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-left text-slate-500 uppercase">
                  <th className="py-2 pr-2 w-8">
                    <input
                      type="checkbox"
                      checked={
                        equiposFiltrados.length > 0 &&
                        seleccionadosIds.length === equiposFiltrados.length
                      }
                      onChange={toggleTodosEq}
                    />
                  </th>
                  <th className="py-2 pr-3">Serial</th>
                  <th className="py-2 pr-3">Equipo</th>
                  <th className="py-2 pr-3">Estado</th>
                  {esAdmin && <th className="py-2 pr-3 text-right">Costo Base</th>}
                  {esAdmin && <th className="py-2 pr-3 text-right">Costo Prep.</th>}
                  {esAdmin && <th className="py-2 pr-3 text-right">Costo Final</th>}
                  <th className="py-2 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 tabular-nums">
                {equiposFiltrados.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="py-8 text-center text-slate-400">
                      No hay equipos en este sub-almacén.
                    </td>
                  </tr>
                ) : (
                  equiposFiltrados.map((eq) => (
                    <tr key={eq.id} className="hover:bg-slate-50">
                      <td className="py-2.5 pr-2">
                        <input
                          type="checkbox"
                          checked={seleccionadosIds.includes(eq.id)}
                          onChange={() => toggleSeleccionEq(eq.id)}
                        />
                      </td>
                      <td className="py-2.5 pr-3 font-mono font-bold text-[#003566]">
                        <div>{eq.serial}</div>
                        {eq.serial_provisional && (
                          <span className="inline-flex items-center mt-0.5 px-1.5 py-0.5 rounded bg-amber-200 text-amber-950 text-[9px] font-black">
                            SERIAL PROVISIONAL
                          </span>
                        )}
                      </td>
                      <td className="py-2.5 pr-3">
                        <div className="font-bold text-slate-900">
                          {eq.marca} {eq.modelo}
                        </div>
                        {eq.configuracion && <div className="text-[11px] text-slate-500">{eq.configuracion}</div>}
                      </td>
                      <td className="py-2.5 pr-3">
                        <span className="px-2 py-0.5 rounded-full bg-[#EDF3FA] text-[#003566] font-bold text-[10px]">
                          {eq.estado}
                        </span>
                      </td>
                      {esAdmin && <td className="py-2.5 pr-3 text-right">{fmtUsd(eq.costo_base_usd)}</td>}
                      {esAdmin && <td className="py-2.5 pr-3 text-right">{fmtUsd(eq.costo_prep_usd)}</td>}
                      {esAdmin && <td className="py-2.5 pr-3 text-right font-bold text-emerald-700">{fmtUsd(eq.costo_final_usd)}</td>}
                      <td className="py-2.5 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          {eq.serial_provisional && (
                            <button
                              type="button"
                              onClick={() => {
                                setEqRegularizar(eq);
                                setSerialRealInput("");
                                setMotivoRegularizar("");
                              }}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-amber-500 hover:bg-amber-600 text-white font-bold cursor-pointer"
                            >
                              <KeyRound className="w-3 h-3" /> Asignar Serial Real
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => void abrirHojaVida(eq.id)}
                            className="px-2 py-1 rounded-lg border border-slate-200 hover:bg-slate-100 text-slate-700 font-semibold cursor-pointer"
                            title="Ver Hoja de Vida Financiera"
                          >
                            <History className="w-3.5 h-3.5" />
                          </button>
                          {tabActiva === "PREPARACION" && (
                            <>
                              <button
                                type="button"
                                onClick={() => setEqFinalizar(eq)}
                                className="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer"
                              >
                                Finalizar
                              </button>
                              <button
                                type="button"
                                onClick={() => void moverEquipo(eq, "INCIDENCIAS")}
                                className="px-2.5 py-1 rounded-lg bg-amber-100 hover:bg-amber-200 text-amber-900 font-bold cursor-pointer"
                              >
                                Incidencias
                              </button>
                            </>
                          )}
                          {tabActiva === "PRODUCTO_TERMINADO" && (
                            <button
                              type="button"
                              onClick={() => void moverEquipo(eq, "INCIDENCIAS")}
                              className="px-2.5 py-1 rounded-lg bg-amber-100 hover:bg-amber-200 text-amber-900 font-bold cursor-pointer"
                            >
                              A Incidencias
                            </button>
                          )}
                          {tabActiva === "INCIDENCIAS" && (
                            <>
                              <button
                                type="button"
                                onClick={() => setEqDonante(eq)}
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer"
                              >
                                <Wrench className="w-3 h-3" /> Extraer Pieza
                              </button>
                              <button
                                type="button"
                                onClick={() => void moverEquipo(eq, "PREPARACION")}
                                className="px-2.5 py-1 rounded-lg bg-[#EDF3FA] text-[#003566] font-bold cursor-pointer"
                              >
                                A Preparación
                              </button>
                              <button
                                type="button"
                                onClick={() => void moverEquipo(eq, "CEMENTERIO")}
                                className="px-2.5 py-1 rounded-lg bg-slate-800 text-white font-bold cursor-pointer"
                              >
                                A Cementerio
                              </button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>
      )}

      {/* Modal Recepción con Desarme Rápido */}
      {modalDesarme && (
        <div className="fixed inset-0 z-50 bg-slate-900/60 flex items-center justify-center p-4">
          <form
            onSubmit={ejecutarDesarme}
            className="bg-white rounded-2xl border border-slate-200 shadow-2xl w-full max-w-3xl max-h-[92vh] overflow-y-auto p-6 space-y-4"
          >
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-black text-[#003566]">Recepción con Desarme Rápido (ALM-01)</h2>
              <button type="button" onClick={() => setModalDesarme(false)} className="p-1 text-slate-500">
                <X className="w-5 h-5" />
              </button>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
              <div>
                <label className="font-bold text-slate-700">Serial *</label>
                <input required value={dSerial} onChange={(e) => setDSerial(e.target.value)} className="w-full mt-1 px-3 py-2 rounded-xl border border-slate-300 uppercase" placeholder="EJ: SN-T495-001" />
              </div>
              <div>
                <label className="font-bold text-slate-700">Costo Inicial (USD) *</label>
                <input required type="number" step="0.01" min="1" value={dCosto} onChange={(e) => setDCosto(e.target.value)} className="w-full mt-1 px-3 py-2 rounded-xl border border-slate-300" placeholder="100.00" />
              </div>
              <div>
                <label className="font-bold text-slate-700">Marca</label>
                <input value={dMarca} onChange={(e) => setDMarca(e.target.value)} className="w-full mt-1 px-3 py-2 rounded-xl border border-slate-300" placeholder="Lenovo / Dell / HP" />
              </div>
              <div>
                <label className="font-bold text-slate-700">Modelo *</label>
                <input required value={dModelo} onChange={(e) => setDModelo(e.target.value)} className="w-full mt-1 px-3 py-2 rounded-xl border border-slate-300" placeholder="ThinkPad T495" />
              </div>
              <div>
                <label className="font-bold text-slate-700">Cuenta Origen</label>
                <select value={dCuenta} onChange={(e) => setDCuenta(e.target.value)} className="w-full mt-1 px-3 py-2 rounded-xl border border-slate-300">
                  <option value="1.1.06">1.1.06 — Inventario en Tránsito</option>
                  <option value="3.1.01">3.1.01 — Compra Histórica / Apertura (sin salida caja)</option>
                  <option value="2.1.01">2.1.01 — Cuentas por Pagar Proveedores</option>
                </select>
              </div>
              <div>
                <label className="font-bold text-slate-700">Referencia / Lote</label>
                <input value={dRef} onChange={(e) => setDRef(e.target.value)} className="w-full mt-1 px-3 py-2 rounded-xl border border-slate-300" placeholder="2026-041" />
              </div>
            </div>

            <div className="space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs font-bold text-slate-700">
                  Componentes Extraídos hacia Sub-Almacén COMPONENTES (1.1.05):
                </p>
                {dSkus.length > 0 && (
                  <span className="px-2 py-0.5 rounded-full bg-[#EDF3FA] text-[#003566] text-[11px] font-black">
                    {dSkus.length} seleccionado{dSkus.length > 1 ? "s" : ""}
                  </span>
                )}
              </div>

              {/* Buscador + pestañas de categoría para identificar rápido cada componente */}
              <div className="flex flex-wrap items-center gap-1.5">
                {["TODOS", "RAM", "DISCO", "CARGADOR", "PANTALLA", "TECLADO"].map((cat) => (
                  <button
                    key={cat}
                    type="button"
                    onClick={() => setFiltroCatDesarme(cat)}
                    className={`px-2.5 py-1 rounded-lg text-[11px] font-bold cursor-pointer border ${
                      filtroCatDesarme === cat
                        ? "bg-[#003566] text-white border-[#003566]"
                        : "bg-white text-slate-600 border-slate-200 hover:bg-slate-50"
                    }`}
                  >
                    {cat === "TODOS"
                      ? "Todos"
                      : cat === "DISCO"
                        ? "Discos (SSD/HDD)"
                        : cat === "CARGADOR"
                          ? "Cargadores"
                          : cat === "PANTALLA"
                            ? "Pantallas"
                            : cat === "TECLADO"
                              ? "Teclados"
                              : "RAM"}
                  </button>
                ))}
                <div className="relative flex-1 min-w-[160px]">
                  <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={buscarCompDesarme}
                    onChange={(e) => setBuscarCompDesarme(e.target.value)}
                    placeholder="Buscar Dell, HP, DDR4, SSD 256, Tipo C..."
                    className="w-full pl-8 pr-2.5 py-1 rounded-lg border border-slate-300 text-xs bg-white"
                  />
                </div>
              </div>

              {/* Chips de seleccionados */}
              {dSkus.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {dSkus.map((skuSel) => {
                    const obj = tabulador.find((t) => t.sku === skuSel);
                    return (
                      <span
                        key={skuSel}
                        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[#EDF3FA] border border-[#003566]/30 text-[11px] font-bold text-[#003566]"
                      >
                        <span>{obj ? obj.nombre : skuSel}</span>
                        <span className="font-mono text-[10px] opacity-75">({skuSel})</span>
                        <button
                          type="button"
                          onClick={() => toggleSkuDesarme(skuSel)}
                          className="hover:text-red-600 cursor-pointer font-black"
                        >
                          ×
                        </button>
                      </span>
                    );
                  })}
                </div>
              )}

              {/* Lista detallada agrupada por categoría con Nombre + SKU */}
              <div className="max-h-64 overflow-y-auto p-2.5 rounded-xl border border-slate-200 bg-slate-50 space-y-3">
                {(() => {
                  const q = buscarCompDesarme.trim().toLowerCase();
                  const ordenCats = ["RAM", "DISCO", "CARGADOR", "PANTALLA", "TECLADO"];
                  const filtrados = tabulador.filter((item) => {
                    const catMatch =
                      filtroCatDesarme === "TODOS" ||
                      (item.categoria || "").toUpperCase() === filtroCatDesarme;
                    const txtMatch =
                      !q ||
                      item.sku.toLowerCase().includes(q) ||
                      item.nombre.toLowerCase().includes(q) ||
                      (item.categoria || "").toLowerCase().includes(q);
                    return catMatch && txtMatch;
                  });
                  if (filtrados.length === 0) {
                    return (
                      <p className="text-xs text-slate-400 text-center py-4">
                        No hay componentes que coincidan con la búsqueda.
                      </p>
                    );
                  }
                  const catsPresentes = Array.from(
                    new Set(filtrados.map((i) => (i.categoria || "OTROS").toUpperCase()))
                  ).sort((a, b) => {
                    const ia = ordenCats.indexOf(a);
                    const ib = ordenCats.indexOf(b);
                    return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
                  });

                  const tituloCat: Record<string, string> = {
                    RAM: "Memorias RAM",
                    DISCO: "Discos de Almacenamiento (SSD / HDD)",
                    CARGADOR: "Cargadores (por Marca y Punta)",
                    PANTALLA: "Pantallas",
                    TECLADO: "Teclados",
                  };

                  return catsPresentes.map((cat) => (
                    <div key={cat} className="space-y-1.5">
                      <p className="text-[10px] font-black uppercase tracking-wider text-slate-500 px-1">
                        {tituloCat[cat] || cat}
                      </p>
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                        {filtrados
                          .filter((i) => (i.categoria || "OTROS").toUpperCase() === cat)
                          .map((item) => {
                            const sel = dSkus.includes(item.sku);
                            return (
                              <label
                                key={item.id}
                                className={`flex items-start justify-between gap-2 px-2.5 py-2 rounded-xl text-xs cursor-pointer border transition-colors ${
                                  sel
                                    ? "bg-[#EDF3FA] border-[#003566] text-[#003566]"
                                    : "bg-white border-slate-200 hover:border-slate-300"
                                }`}
                              >
                                <span className="flex items-start gap-2 min-w-0">
                                  <input
                                    type="checkbox"
                                    className="mt-0.5 shrink-0"
                                    checked={sel}
                                    onChange={() => toggleSkuDesarme(item.sku)}
                                  />
                                  <span className="min-w-0">
                                    <span className="block font-bold text-slate-900 leading-tight">
                                      {item.nombre}
                                    </span>
                                    <span className="inline-block mt-0.5 px-1.5 py-0.2 rounded bg-slate-100 text-slate-600 font-mono text-[10px] font-semibold">
                                      {item.sku}
                                    </span>
                                  </span>
                                </span>
                                {esAdmin && (
                                  <span className="tabular-nums font-black text-emerald-700 shrink-0">
                                    {fmtUsd(item.costo_usd)}
                                  </span>
                                )}
                              </label>
                            );
                          })}
                      </div>
                    </div>
                  ));
                })()}
              </div>
            </div>

            {preview && (
              <div className="p-3.5 rounded-xl bg-[#EDF3FA] border border-[#003566]/30 text-xs space-y-1 tabular-nums">
                <div className="flex justify-between">
                  <span>Costo Inicial Equipo:</span>
                  <b>{fmtUsd(preview.costo_inicial_usd)}</b>
                </div>
                <div className="flex justify-between text-emerald-700">
                  <span>− Extraído a COMPONENTES (1.1.05):</span>
                  <b>{fmtUsd(preview.total_extraido_usd)}</b>
                </div>
                <div className="flex justify-between text-[#003566] text-sm font-black border-t border-[#003566]/20 pt-1">
                  <span>= Costo Neto Equipo Base (PREPARACIÓN 1.1.04):</span>
                  <span>{fmtUsd(preview.costo_base_equipo_usd)}</span>
                </div>
                {preview.prorrateado_por_tope && (
                  <p className="text-amber-800 font-bold pt-1">
                    ⚠ Tope máximo ({Math.round(preview.tope_max_despiece_pct * 100)}%) aplicado: se prorrateó el extraído de{" "}
                    {fmtUsd(preview.total_tabulador_bruto_usd)} a {fmtUsd(preview.tope_max_usd)}.
                  </p>
                )}
              </div>
            )}

            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setModalDesarme(false)} className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold">
                Cancelar
              </button>
              <button type="submit" disabled={guardandoDesarme} className="px-5 py-2 rounded-xl bg-[#003566] text-white text-xs font-bold cursor-pointer">
                {guardandoDesarme ? "Procesando..." : "Confirmar Recepción y Desarme"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Modal Finalizar Preparación */}
      {eqFinalizar && (
        <div className="fixed inset-0 z-50 bg-slate-900/60 flex items-center justify-center p-4">
          <form onSubmit={ejecutarFinalizarPrep} className="bg-white rounded-2xl border border-slate-200 shadow-2xl w-full max-w-lg p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-black text-[#003566]">
                Finalizar Preparación → Producto Terminado ({eqFinalizar.serial})
              </h2>
              <button type="button" onClick={() => setEqFinalizar(null)}>
                <X className="w-5 h-5 text-slate-500" />
              </button>
            </div>
            <p className="text-xs text-slate-500">
              Selecciona los componentes instalados desde el sub-almacén <b>COMPONENTES</b> (se descontarán al Costo Promedio Ponderado y reclasificarán a 1.1.03):
            </p>
            <div className="max-h-48 overflow-y-auto space-y-1.5 border border-slate-200 rounded-xl p-2 bg-slate-50">
              {componentes.length === 0 ? (
                <p className="text-xs text-slate-400 p-2">No hay stock en COMPONENTES (puedes finalizar sin piezas adicionales).</p>
              ) : (
                componentes.map((c) => {
                  const sel = skusInstalar.includes(c.sku);
                  return (
                    <label key={c.id} className="flex items-center justify-between px-2 py-1.5 bg-white rounded-lg border border-slate-200 text-xs cursor-pointer">
                      <span className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={sel}
                          onChange={() =>
                            setSkusInstalar((prev) => (prev.includes(c.sku) ? prev.filter((x) => x !== c.sku) : [...prev, c.sku]))
                          }
                        />
                        <b>{c.sku}</b> — {c.nombre} (Stock: {c.cantidad})
                      </span>
                      {esAdmin && <span className="font-mono">{fmtUsd(c.costo_promedio_usd)}</span>}
                    </label>
                  );
                })
              )}
            </div>
            <input
              value={notaPrep}
              onChange={(e) => setNotaPrep(e.target.value)}
              placeholder="Observaciones de control de calidad / Windows..."
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
            />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setEqFinalizar(null)} className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold">
                Cancelar
              </button>
              <button type="submit" className="px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer">
                Cerrar Costo y Pasar a Producto Terminado
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Modal Extraer Pieza de Cementerio */}
      {eqDonante && (
        <div className="fixed inset-0 z-50 bg-slate-900/60 flex items-center justify-center p-4">
          <form onSubmit={ejecutarExtraccionCementerio} className="bg-white rounded-2xl border border-slate-200 shadow-2xl w-full max-w-lg p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-black text-[#003566]">Extraer Pieza ({eqDonante.serial})</h2>
              <button type="button" onClick={() => setEqDonante(null)}>
                <X className="w-5 h-5 text-slate-500" />
              </button>
            </div>
            <div className="space-y-3 text-xs">
              <div>
                <label className="font-bold text-slate-700">Pieza / SKU del Tabulador *</label>
                <select required value={cemSku} onChange={(e) => setCemSku(e.target.value)} className="w-full mt-1 px-3 py-2 rounded-xl border border-slate-300">
                  {tabulador.map((t) => (
                    <option key={t.id} value={t.sku}>
                      {t.sku} — {t.nombre} {esAdmin && t.costo_usd !== null ? `($${t.costo_usd.toFixed(2)})` : ""}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="font-bold text-slate-700">Destino de la Pieza *</label>
                <select
                  value={cemDestino}
                  onChange={(e) => setCemDestino(e.target.value as "COMPONENTES" | "PREPARACION" | "SERVICIO_TECNICO")}
                  className="w-full mt-1 px-3 py-2 rounded-xl border border-slate-300"
                >
                  <option value="COMPONENTES">Sub-Almacén COMPONENTES (1.1.04 → 1.1.05)</option>
                  <option value="PREPARACION">Directo a un equipo en PREPARACIÓN</option>
                  <option value="SERVICIO_TECNICO">Directo a una orden de Servicio Técnico</option>
                </select>
              </div>
              {cemDestino === "PREPARACION" && (
                <div>
                  <label className="font-bold text-slate-700">ID del Equipo Destino en Preparación *</label>
                  <input required type="number" value={cemEqDestinoId} onChange={(e) => setCemEqDestinoId(e.target.value)} className="w-full mt-1 px-3 py-2 rounded-xl border border-slate-300" placeholder="Ej: 45" />
                </div>
              )}
              {cemDestino === "SERVICIO_TECNICO" && (
                <div>
                  <label className="font-bold text-slate-700">ID de la Orden / Caso de Servicio Técnico *</label>
                  <input required type="number" value={cemOrdenStId} onChange={(e) => setCemOrdenStId(e.target.value)} className="w-full mt-1 px-3 py-2 rounded-xl border border-slate-300" placeholder="Ej: 12" />
                </div>
              )}
              <div>
                <label className="font-bold text-slate-700">Nota</label>
                <input value={cemNota} onChange={(e) => setCemNota(e.target.value)} className="w-full mt-1 px-3 py-2 rounded-xl border border-slate-300" placeholder="Observaciones..." />
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setEqDonante(null)} className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold">
                Cancelar
              </button>
              <button type="submit" className="px-4 py-2 rounded-xl bg-[#003566] text-white text-xs font-bold cursor-pointer">
                Confirmar Extracción
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Modal Hoja de Vida Financiera del Serial */}
      {hojaVida && (
        <div className="fixed inset-0 z-50 bg-slate-900/60 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl border border-slate-200 shadow-2xl w-full max-w-2xl max-h-[85vh] overflow-y-auto p-6 space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-lg font-black text-[#003566]">
                  Hoja de Vida Financiera — {hojaVida.equipo.serial}
                </h2>
                <p className="text-xs text-slate-500">
                  {hojaVida.equipo.marca} {hojaVida.equipo.modelo} · Sub-Almacén: <b>{hojaVida.equipo.sub_almacen}</b>
                </p>
              </div>
              <button type="button" onClick={() => setHojaVida(null)}>
                <X className="w-5 h-5 text-slate-500" />
              </button>
            </div>

            {esAdmin && (
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs tabular-nums">
                <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                  <p className="text-slate-500">Costo Compra</p>
                  <p className="text-sm font-black">{fmtUsd(hojaVida.equipo.costo_compra_usd)}</p>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                  <p className="text-slate-500">Costo Base</p>
                  <p className="text-sm font-black">{fmtUsd(hojaVida.equipo.costo_base_usd)}</p>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                  <p className="text-slate-500">Prep. / Piezas</p>
                  <p className="text-sm font-black">{fmtUsd(hojaVida.equipo.costo_prep_usd)}</p>
                </div>
                <div className="p-3 rounded-xl bg-[#EDF3FA] border border-[#003566]/30">
                  <p className="text-[#003566] font-bold">Costo Final</p>
                  <p className="text-sm font-black text-[#003566]">{fmtUsd(hojaVida.equipo.costo_final_usd)}</p>
                </div>
              </div>
            )}

            <div className="space-y-2">
              {hojaVida.eventos.length === 0 ? (
                <p className="text-xs text-slate-400 text-center py-6">Sin eventos financieros registrados aún para este serial.</p>
              ) : (
                hojaVida.eventos.map((ev) => (
                  <div key={ev.id} className="p-3 rounded-xl border border-slate-200 bg-slate-50/70 flex items-start justify-between gap-3 text-xs">
                    <div>
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[#EDF3FA] text-[#003566] font-bold text-[10px]">
                        <Package className="w-3 h-3" /> {ev.evento}
                      </span>
                      {ev.sub_almacen_destino && (
                        <span className="ml-1.5 inline-flex items-center gap-0.5 text-[10px] font-semibold text-slate-500">
                          <ArrowRight className="w-3 h-3" /> {ev.sub_almacen_destino}
                        </span>
                      )}
                      <p className="text-slate-800 font-medium mt-1">{ev.descripcion}</p>
                      <p className="text-[10px] text-slate-400 mt-0.5">
                        {ev.fecha ? new Date(ev.fecha).toLocaleString("es-VE") : ""} {ev.usuario ? `· ${ev.usuario}` : ""}
                      </p>
                    </div>
                    {esAdmin && (
                      <div className="text-right tabular-nums shrink-0">
                        <p className={`font-black ${(ev.monto_delta_usd || 0) < 0 ? "text-amber-700" : "text-emerald-700"}`}>
                          {(ev.monto_delta_usd || 0) > 0 ? "+" : ""}
                          {fmtUsd(ev.monto_delta_usd)}
                        </p>
                        <p className="text-[10px] text-slate-500">Acum: {fmtUsd(ev.costo_resultante_usd)}</p>
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {/* Modal Carga Masiva de Recepción (Dry-Run + Confirmar) */}
      {modalCargaMasiva && (
        <ModalCargaMasivaRecepcion
          esAdmin={esAdmin}
          onClose={() => setModalCargaMasiva(false)}
          onSuccess={(msg) => {
            setMensaje(msg);
            void cargarTodo();
          }}
        />
      )}

      {/* Modal Regularizar Serial Real */}
      {eqRegularizar && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <form
            onSubmit={ejecutarRegularizacionSerial}
            className="bg-white rounded-2xl w-full max-w-md p-6 space-y-4 shadow-2xl"
          >
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div>
                <h3 className="text-base font-black text-[#000814] flex items-center gap-2">
                  <KeyRound className="w-4 h-4 text-amber-600" />
                  Regularizar Serial Real
                </h3>
                <p className="text-xs text-slate-500">
                  Actual: <b className="font-mono text-amber-800">{eqRegularizar.serial}</b> — {eqRegularizar.marca} {eqRegularizar.modelo}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setEqRegularizar(null)}
                className="text-slate-400 hover:text-slate-600 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="space-y-3 text-xs">
              <div>
                <label className="block font-bold text-slate-700 mb-1">Serial Real Definitivo (escanear o escribir) *</label>
                <input
                  type="text"
                  required
                  autoFocus
                  value={serialRealInput}
                  onChange={(e) => setSerialRealInput(e.target.value)}
                  placeholder="Ej. PF3X9K2M"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 font-mono uppercase focus:outline-none focus:ring-2 focus:ring-amber-500"
                />
              </div>
              <div>
                <label className="block font-bold text-slate-700 mb-1">Observación (opcional)</label>
                <input
                  type="text"
                  value={motivoRegularizar}
                  onChange={(e) => setMotivoRegularizar(e.target.value)}
                  placeholder="Ej. Obtenido desde BIOS al encender"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 focus:outline-none focus:ring-2 focus:ring-amber-500"
                />
              </div>
            </div>

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
              <button
                type="button"
                onClick={() => setEqRegularizar(null)}
                className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-bold text-slate-600 cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="submit"
                className="px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-bold cursor-pointer"
              >
                Guardar Serial Real
              </button>
            </div>
          </form>
        </div>
      )}

      <ModalSolicitarRepuestoLote
        abierto={modalRepuestoLote}
        alCerrar={() => setModalRepuestoLote(false)}
        origen={tabActiva === "INCIDENCIAS" ? "TALLER" : "LOGISTICA"}
        equiposSeleccionados={equiposFiltrados
          .filter((e) => seleccionadosIds.includes(e.id))
          .map((e) => ({
            id: e.id,
            serial: e.serial,
            marca: e.marca,
            modelo: e.modelo,
          }))}
        alCompletar={(res) => {
          setMensaje(
            `Requerimientos asignados: ${res.creados} nuevo(s) en ${res.equipos_procesados} equipo(s)` +
              (res.duplicados_omitidos > 0
                ? ` (${res.duplicados_omitidos} duplicado(s) omitido(s)).`
                : ".")
          );
          setSeleccionadosIds([]);
        }}
      />
    </div>
  );
}
