"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import {
  AlertCircle,
  Calculator,
  Check,
  CheckCircle2,
  Copy,
  Cpu,
  FilePlus2,
  HardDrive,
  Laptop,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Store,
} from "lucide-react";
import { copiarTextoPortapapeles } from "@/lib/whatsapp";
import { ErrorApi, formatearBs, formatearUsd, solicitarApi } from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";

interface StockPorSede {
  sucursal_id: number;
  sucursal_nombre: string;
  nombre_corto: string;
  cantidad: number;
}

interface ModeloCotizador {
  grupo_id: number;
  marca: string;
  modelo: string;
  cpu: string;
  ram: string;
  disco: string;
  configuracion: string;
  precio_contado_usd: number;
  stock_total: number;
  stock_por_sede: StockPorSede[];
  sucursal_sugerida_id: number | null;
  sucursal_sugerida_nombre: string | null;
}

interface RespuestaModelos {
  total_modelos: number;
  total_unidades: number;
  modelos: ModeloCotizador[];
}

interface ExpansionItem {
  id: number;
  codigo: string;
  tipo: "RAM" | "DISCO";
  modalidad: "ADICIONAL" | "CAMBIO";
  etiqueta: string;
  descripcion: string;
  sku_componente_referencia?: string | null;
  precio_venta_usd: number;
  disponible: boolean;
  etiqueta_deposito?: string | null;
  orden_visual: number;
}

interface RespuestaExpansiones {
  ram: ExpansionItem[];
  disco: ExpansionItem[];
}

interface CalculoCotizacion {
  precio_base_usd: number;
  precio_expansion_ram_usd: number;
  precio_expansion_ssd_usd: number;
  etiqueta_expansion_ram: string | null;
  etiqueta_expansion_ssd: string | null;
  precio_total_contado_usd: number;
  tasa_bcv: number;
  porcentaje_recargo: number;
  precio_total_usd_bcv: number;
  precio_total_bs_ref: number;
  cashea: {
    precio_regular_usd: number;
    inicial_pct: number;
    inicial_usd: number;
    inicial_bs: number;
    financiado_usd: number;
    cuotas: number;
    monto_cuota_usd: number;
  } | null;
}

function badgeDepositoInformativo(etiqueta?: string | null) {
  if (!etiqueta) return null;
  if (etiqueta.toLowerCase().includes("en depósito")) {
    return {
      texto: etiqueta,
      clase: "bg-emerald-50 text-emerald-700 border-emerald-200",
    };
  }
  return {
    texto: etiqueta,
    clase: "bg-sky-50 text-sky-700 border-sky-200",
  };
}

export default function PaginaCotizadorStock() {
  const router = useRouter();
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [modelos, setModelos] = useState<ModeloCotizador[]>([]);
  const [totalUnidades, setTotalUnidades] = useState(0);
  const [expansiones, setExpansiones] = useState<RespuestaExpansiones>({
    ram: [],
    disco: [],
  });

  // Filtros
  const [q, setQ] = useState("");
  const [sucursalFiltro, setSucursalFiltro] = useState<string>("");
  const [ramFiltro, setRamFiltro] = useState<string>("");
  const [discoFiltro, setDiscoFiltro] = useState<string>("");
  const [precioMin, setPrecioMin] = useState<string>("");
  const [precioMax, setPrecioMax] = useState<string>("");

  // Selección y calculadora
  const [seleccionado, setSeleccionado] = useState<ModeloCotizador | null>(null);
  const [expRamId, setExpRamId] = useState<number | null>(null);
  const [expSsdId, setExpSsdId] = useState<number | null>(null);
  const [incluirCashea, setIncluirCashea] = useState<boolean>(false);
  const [calculo, setCalculo] = useState<CalculoCotizacion | null>(null);
  const [calculando, setCalculando] = useState<boolean>(false);

  const [cargando, setCargando] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [copiado, setCopiado] = useState<boolean>(false);

  const cargarDatos = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (q.trim()) params.set("q", q.trim());
      if (sucursalFiltro) params.set("sucursal_id", sucursalFiltro);
      if (ramFiltro) params.set("ram", ramFiltro);
      if (discoFiltro) params.set("disco", discoFiltro);
      if (precioMin.trim()) params.set("precio_min", precioMin.trim());
      if (precioMax.trim()) params.set("precio_max", precioMax.trim());
      const qs = params.toString() ? `?${params.toString()}` : "";

      const [resMod, resExp, resSuc] = await Promise.all([
        solicitarApi<RespuestaModelos>(`/api/ventas/cotizador/modelos-disponibles${qs}`),
        solicitarApi<RespuestaExpansiones>("/api/ventas/cotizador/expansiones"),
        solicitarApi<Sucursal[]>("/api/sucursales").catch(() => []),
      ]);
      setModelos(resMod.modelos || []);
      setTotalUnidades(resMod.total_unidades || 0);
      setExpansiones(resExp || { ram: [], disco: [] });
      if (Array.isArray(resSuc) && resSuc.length > 0) {
        setSucursales(resSuc);
      }
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el cotizador de stock."
      );
    } finally {
      setCargando(false);
    }
  }, [q, sucursalFiltro, ramFiltro, discoFiltro, precioMin, precioMax]);

  useEffect(() => {
    const t = setTimeout(() => {
      void cargarDatos();
    }, 220);
    return () => clearTimeout(t);
  }, [cargarDatos]);

  // Recalcular en vivo cuando cambia el modelo o las expansiones
  useEffect(() => {
    if (!seleccionado) {
      setCalculo(null);
      return;
    }
    let cancelado = false;
    setCalculando(true);
    void solicitarApi<CalculoCotizacion>("/api/ventas/cotizador/calcular", {
      method: "POST",
      body: JSON.stringify({
        precio_base_usd: seleccionado.precio_contado_usd,
        expansion_ram_id: expRamId,
        expansion_ssd_id: expSsdId,
        incluir_cashea: incluirCashea,
      }),
    })
      .then((res) => {
        if (!cancelado) setCalculo(res);
      })
      .catch((err) => {
        if (!cancelado && err instanceof ErrorApi) setError(err.message);
      })
      .finally(() => {
        if (!cancelado) setCalculando(false);
      });
    return () => {
      cancelado = true;
    };
  }, [seleccionado, expRamId, expSsdId, incluirCashea]);

  const expRamSel = useMemo(
    () => expansiones.ram.find((e) => e.id === expRamId) ?? null,
    [expansiones.ram, expRamId]
  );
  const expSsdSel = useMemo(
    () => expansiones.disco.find((e) => e.id === expSsdId) ?? null,
    [expansiones.disco, expSsdId]
  );

  const descripcionFinalModelo = useMemo(() => {
    if (!seleccionado) return "";
    const extras: string[] = [];
    if (expRamSel) extras.push(expRamSel.etiqueta);
    if (expSsdSel) extras.push(expSsdSel.etiqueta);
    const base = `${seleccionado.marca} ${seleccionado.modelo} (${seleccionado.cpu} / ${seleccionado.ram} RAM / ${seleccionado.disco})`;
    return extras.length > 0 ? `${base} + [${extras.join(" + ")}]` : base;
  }, [seleccionado, expRamSel, expSsdSel]);

  const seleccionarModelo = (m: ModeloCotizador) => {
    setSeleccionado(m);
    setExpRamId(null);
    setExpSsdId(null);
    setCopiado(false);
  };

  const copiarCotizacionWhatsApp = async () => {
    if (!seleccionado || !calculo) return;
    const lineas: string[] = [
      "💻 *COTIZACIÓN — ALFA IMPORTACIONES*",
      "━━━━━━━━━━━━━━━━━━━━",
      `*Equipo:* ${seleccionado.marca} ${seleccionado.modelo}`,
      `*Procesador:* ${seleccionado.cpu}`,
      `*Configuración Base:* ${seleccionado.ram} RAM · ${seleccionado.disco}`,
    ];
    if (expRamSel || expSsdSel) {
      lineas.push("");
      lineas.push("⚡ *EXPANSIONES INCLUIDAS:*");
      if (expRamSel) {
        lineas.push(`• RAM: ${expRamSel.etiqueta} (+${formatearUsd(expRamSel.precio_venta_usd)})`);
      }
      if (expSsdSel) {
        lineas.push(`• Disco: ${expSsdSel.etiqueta} (+${formatearUsd(expSsdSel.precio_venta_usd)})`);
      }
    }
    lineas.push("");
    lineas.push("💰 *PRECIO TOTAL:*");
    lineas.push(`• *Contado Divisas (USD / Zelle / USDT):* ${formatearUsd(calculo.precio_total_contado_usd)}`);
    if (calculo.tasa_bcv > 0 && calculo.precio_total_bs_ref > 0) {
      lineas.push(
        `• *Pago en Bolívares (Tasa BCV Bs ${calculo.tasa_bcv.toFixed(2)}):* ${formatearBs(calculo.precio_total_bs_ref)}`
      );
    }
    if (calculo.cashea) {
      lineas.push(
        `• *Referencia Cashea:* Inicial ${formatearUsd(calculo.cashea.inicial_usd)} (${formatearBs(calculo.cashea.inicial_bs)}) + ${calculo.cashea.cuotas} cuotas de ${formatearUsd(calculo.cashea.monto_cuota_usd)}`
      );
    }
    lineas.push("");
    lineas.push("✅ _Equipos refurbished con 6 meses de garantía y batería con aval mínimo de 2 horas._");
    lineas.push("━━━━━━━━━━━━━━━━━━━━");

    await copiarTextoPortapapeles(lineas.join("\n"));
    setCopiado(true);
    setTimeout(() => setCopiado(false), 2500);
  };

  const crearPreNotaConConfig = () => {
    if (!seleccionado || !calculo) return;
    const obsPartes: string[] = [];
    if (expRamSel) obsPartes.push(`Expansión RAM: ${expRamSel.etiqueta} (+$${expRamSel.precio_venta_usd.toFixed(2)})`);
    if (expSsdSel) obsPartes.push(`Expansión Disco: ${expSsdSel.etiqueta} (+$${expSsdSel.precio_venta_usd.toFixed(2)})`);
    if (obsPartes.length > 0) {
      obsPartes.push("Trasladar componente(s) desde Almacén Guaparo a la tienda solicitante");
    }

    const params = new URLSearchParams();
    params.set("nueva", "1");
    params.set("modelo", descripcionFinalModelo);
    params.set("precio", calculo.precio_total_contado_usd.toFixed(2));
    if (seleccionado.sucursal_sugerida_id) {
      params.set("sucursal_id", String(seleccionado.sucursal_sugerida_id));
    }
    if (obsPartes.length > 0) {
      params.set("obs", obsPartes.join(" · "));
    }
    router.push(`/dashboard/pre-notas?${params.toString()}`);
  };

  return (
    <div className="space-y-5">
      {/* Encabezado */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-black text-slate-900 flex items-center gap-2">
            <Calculator className="w-6 h-6 text-[#003566]" />
            Cotizador y Buscador de Stock
          </h1>
          <p className="text-sm text-slate-500">
            Consulta stock real por tienda, cotiza expansiones de RAM/SSD y pasa directo a WhatsApp o Pre-Nota.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span className="px-3 py-1.5 rounded-xl bg-[#EDF3FA] text-[#003566] text-xs font-black">
            {modelos.length} modelos · {totalUnidades} equipos listos
          </span>
          <button
            type="button"
            onClick={() => void cargarDatos()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-bold text-slate-700 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${cargando ? "animate-spin" : ""}`} />
            Actualizar
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 p-3.5 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Filtros rápidos */}
      <div className="bg-white rounded-2xl border border-slate-200 p-4 space-y-3">
        <div className="grid grid-cols-1 md:grid-cols-12 gap-2.5">
          <div className="md:col-span-5 relative">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Buscar marca, modelo o CPU (ej. Latitude, Yoga, i5, Celeron)..."
              className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-sm"
            />
          </div>
          <div className="md:col-span-2">
            <select
              value={ramFiltro}
              onChange={(e) => setRamFiltro(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
            >
              <option value="">RAM: Todas</option>
              <option value="4GB">4GB RAM</option>
              <option value="8GB">8GB RAM</option>
              <option value="16GB">16GB RAM</option>
            </select>
          </div>
          <div className="md:col-span-2">
            <select
              value={discoFiltro}
              onChange={(e) => setDiscoFiltro(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
            >
              <option value="">Disco: Todos</option>
              <option value="128">128GB SSD</option>
              <option value="256">256GB SSD</option>
              <option value="512">512GB SSD</option>
              <option value="1TB">1TB SSD</option>
            </select>
          </div>
          <div className="md:col-span-3 flex items-center gap-1.5">
            <input
              type="number"
              min="0"
              placeholder="Mín $"
              value={precioMin}
              onChange={(e) => setPrecioMin(e.target.value)}
              className="w-1/2 px-2.5 py-2 rounded-xl border border-slate-300 text-sm"
            />
            <input
              type="number"
              min="0"
              placeholder="Máx $"
              value={precioMax}
              onChange={(e) => setPrecioMax(e.target.value)}
              className="w-1/2 px-2.5 py-2 rounded-xl border border-slate-300 text-sm"
            />
          </div>
        </div>

        {/* Botones rápidos por sede */}
        <div className="flex flex-wrap items-center gap-1.5 pt-1">
          <span className="text-[11px] font-bold text-slate-500 inline-flex items-center gap-1 mr-1">
            <Store className="w-3.5 h-3.5" /> Sede:
          </span>
          <button
            type="button"
            onClick={() => setSucursalFiltro("")}
            className={`px-3 py-1 rounded-lg text-xs font-bold border transition cursor-pointer ${
              sucursalFiltro === ""
                ? "bg-[#003566] text-white border-[#003566]"
                : "bg-white text-slate-600 border-slate-200 hover:bg-slate-50"
            }`}
          >
            Todas las sedes
          </button>
          {sucursales.map((s) => (
            <button
              key={s.id}
              type="button"
              onClick={() => setSucursalFiltro(String(s.id))}
              className={`px-3 py-1 rounded-lg text-xs font-bold border transition cursor-pointer ${
                sucursalFiltro === String(s.id)
                  ? "bg-[#003566] text-white border-[#003566]"
                  : "bg-white text-slate-600 border-slate-200 hover:bg-slate-50"
              }`}
            >
              {s.nombre}
            </button>
          ))}
        </div>
      </div>

      {/* Layout 2 columnas: Buscador (Izquierda) + Calculadora (Derecha) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        {/* Panel Izquierdo: Modelos */}
        <div className="lg:col-span-7 space-y-2.5">
          {cargando ? (
            <div className="space-y-2.5">
              {[1, 2, 3, 4].map((n) => (
                <div key={n} className="h-24 rounded-2xl bg-slate-100 animate-pulse" />
              ))}
            </div>
          ) : modelos.length === 0 ? (
            <div className="bg-white rounded-2xl border border-slate-200 p-10 text-center space-y-2">
              <Laptop className="w-10 h-10 text-slate-300 mx-auto" />
              <p className="text-sm font-bold text-slate-700">
                No hay equipos disponibles que coincidan con los filtros.
              </p>
              <p className="text-xs text-slate-500">
                Prueba limpiando el filtro de búsqueda o seleccionando &quot;Todas las sedes&quot;.
              </p>
            </div>
          ) : (
            modelos.map((m) => {
              const esSel = seleccionado?.grupo_id === m.grupo_id;
              return (
                <button
                  key={m.grupo_id}
                  type="button"
                  onClick={() => seleccionarModelo(m)}
                  className={`w-full text-left p-4 rounded-2xl border transition cursor-pointer ${
                    esSel
                      ? "bg-[#EDF3FA]/70 border-[#003566] ring-2 ring-[#003566]/20 shadow-sm"
                      : "bg-white border-slate-200 hover:border-[#003566]/40 hover:bg-slate-50/50"
                  }`}
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="space-y-1 min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-black text-slate-900">
                          {m.marca} {m.modelo}
                        </span>
                        <span className="px-2 py-0.5 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-800 text-[11px] font-bold">
                          Stock: {m.stock_total}
                        </span>
                      </div>
                      <p className="text-xs text-slate-600 flex flex-wrap items-center gap-2">
                        <span className="inline-flex items-center gap-1">
                          <Cpu className="w-3.5 h-3.5 text-slate-400" />
                          {m.cpu}
                        </span>
                        <span>·</span>
                        <span className="font-semibold">{m.ram} RAM</span>
                        <span>·</span>
                        <span className="inline-flex items-center gap-1 font-semibold">
                          <HardDrive className="w-3.5 h-3.5 text-slate-400" />
                          {m.disco}
                        </span>
                      </p>
                      <div className="flex flex-wrap items-center gap-1.5 pt-1">
                        {m.stock_por_sede.map((s) => (
                          <span
                            key={s.sucursal_id}
                            className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 text-[11px] font-bold"
                          >
                            {s.nombre_corto}: {s.cantidad}
                          </span>
                        ))}
                      </div>
                    </div>

                    <div className="text-right shrink-0">
                      <p className="text-[10px] font-bold uppercase text-slate-400">
                        Contado USD
                      </p>
                      <p className="text-xl font-black text-[#003566]">
                        {formatearUsd(m.precio_contado_usd)}
                      </p>
                      <span className="inline-block mt-1 text-[11px] font-bold text-[#003566]">
                        {esSel ? "Seleccionado ✓" : "Cotizar →"}
                      </span>
                    </div>
                  </div>
                </button>
              );
            })
          )}
        </div>

        {/* Panel Derecho: Calculadora de Expansiones */}
        <div className="lg:col-span-5 lg:sticky lg:top-4">
          <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-4 shadow-xs">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h2 className="text-base font-black text-slate-900 flex items-center gap-2">
                <SlidersHorizontal className="w-4 h-4 text-[#003566]" />
                Calculadora de Expansiones
              </h2>
              {seleccionado && (
                <button
                  type="button"
                  onClick={() => {
                    setExpRamId(null);
                    setExpSsdId(null);
                  }}
                  className="text-[11px] font-bold text-slate-500 hover:text-[#003566] cursor-pointer"
                >
                  Restablecer
                </button>
              )}
            </div>

            {!seleccionado ? (
              <div className="py-10 text-center space-y-2">
                <Calculator className="w-10 h-10 text-slate-300 mx-auto" />
                <p className="text-sm font-bold text-slate-600">
                  Selecciona un modelo de la lista
                </p>
                <p className="text-xs text-slate-400">
                  Podrás agregar expansiones de RAM o SSD, ver el total en USD y Bs. al instante y generar tu cotización o Pre-Nota.
                </p>
              </div>
            ) : (
              <>
                {/* Configuración base */}
                <div className="p-3.5 rounded-xl bg-[#EDF3FA]/60 border border-[#003566]/20 space-y-1">
                  <p className="text-xs font-black text-[#003566]">
                    {seleccionado.marca} {seleccionado.modelo}
                  </p>
                  <p className="text-xs text-slate-700">
                    Base: <b>{seleccionado.cpu}</b> · <b>{seleccionado.ram} RAM</b> ·{" "}
                    <b>{seleccionado.disco}</b>
                  </p>
                  <p className="text-xs font-bold text-slate-900">
                    Precio base contado: {formatearUsd(seleccionado.precio_contado_usd)}
                  </p>
                </div>

                {/* Nota operativa de traslado desde Guaparo */}
                <div className="p-2.5 rounded-xl bg-sky-50 border border-sky-200 text-[11px] text-sky-900 font-medium">
                  Si el cliente aprueba la expansión, el componente se traslada desde <b>Almacén Guaparo</b> a la tienda solicitante.
                </div>

                {/* Expansión RAM */}
                <div className="space-y-1.5">
                  <label className="block text-xs font-black text-slate-700 uppercase">
                    1. Expansión de Memoria RAM
                  </label>
                  <div className="space-y-1.5 max-h-44 overflow-y-auto pr-0.5">
                    <button
                      type="button"
                      onClick={() => setExpRamId(null)}
                      className={`w-full flex items-center justify-between px-3 py-2 rounded-xl border text-xs font-bold cursor-pointer ${
                        expRamId === null
                          ? "bg-[#003566] text-white border-[#003566]"
                          : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
                      }`}
                    >
                      <span>Dejar igual ({seleccionado.ram} RAM)</span>
                      <span>+$0.00</span>
                    </button>
                    {expansiones.ram.map((e) => {
                      const b = badgeDepositoInformativo(e.etiqueta_deposito);
                      const activo = expRamId === e.id;
                      return (
                        <button
                          key={e.id}
                          type="button"
                          onClick={() => setExpRamId(e.id)}
                          className={`w-full flex items-center justify-between gap-2 px-3 py-2 rounded-xl border text-xs transition cursor-pointer ${
                            activo
                              ? "bg-[#003566] text-white border-[#003566]"
                              : "bg-white text-slate-800 border-slate-200 hover:border-[#003566]/40"
                          }`}
                        >
                          <div className="text-left min-w-0">
                            <p className="font-bold truncate">{e.etiqueta}</p>
                            {b && (
                              <span
                                className={`inline-block mt-0.5 px-1.5 py-0.2 rounded border text-[10px] font-bold ${
                                  activo ? "bg-white/15 text-white border-white/30" : b.clase
                                }`}
                              >
                                {b.texto}
                              </span>
                            )}
                          </div>
                          <span className="font-black shrink-0">
                            +{formatearUsd(e.precio_venta_usd)}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* Expansión SSD */}
                <div className="space-y-1.5">
                  <label className="block text-xs font-black text-slate-700 uppercase">
                    2. Expansión de Almacenamiento (SSD)
                  </label>
                  <div className="space-y-1.5 max-h-44 overflow-y-auto pr-0.5">
                    <button
                      type="button"
                      onClick={() => setExpSsdId(null)}
                      className={`w-full flex items-center justify-between px-3 py-2 rounded-xl border text-xs font-bold cursor-pointer ${
                        expSsdId === null
                          ? "bg-[#003566] text-white border-[#003566]"
                          : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
                      }`}
                    >
                      <span>Dejar igual ({seleccionado.disco})</span>
                      <span>+$0.00</span>
                    </button>
                    {expansiones.disco.map((e) => {
                      const b = badgeDepositoInformativo(e.etiqueta_deposito);
                      const activo = expSsdId === e.id;
                      return (
                        <button
                          key={e.id}
                          type="button"
                          onClick={() => setExpSsdId(e.id)}
                          className={`w-full flex items-center justify-between gap-2 px-3 py-2 rounded-xl border text-xs transition cursor-pointer ${
                            activo
                              ? "bg-[#003566] text-white border-[#003566]"
                              : "bg-white text-slate-800 border-slate-200 hover:border-[#003566]/40"
                          }`}
                        >
                          <div className="text-left min-w-0">
                            <p className="font-bold truncate">{e.etiqueta}</p>
                            {b && (
                              <span
                                className={`inline-block mt-0.5 px-1.5 py-0.2 rounded border text-[10px] font-bold ${
                                  activo ? "bg-white/15 text-white border-white/30" : b.clase
                                }`}
                              >
                                {b.texto}
                              </span>
                            )}
                          </div>
                          <span className="font-black shrink-0">
                            +{formatearUsd(e.precio_venta_usd)}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* Toggle Cashea */}
                <label className="flex items-center gap-2 text-xs font-bold text-slate-700 cursor-pointer pt-1">
                  <input
                    type="checkbox"
                    checked={incluirCashea}
                    onChange={(e) => setIncluirCashea(e.target.checked)}
                    className="rounded border-slate-300"
                  />
                  Incluir cálculo de referencia Cashea (40% inicial + 3 cuotas)
                </label>

                {/* Resumen de precios en vivo */}
                {calculo && (
                  <div className="p-4 rounded-2xl bg-slate-900 text-white space-y-2.5">
                    <div className="space-y-1 text-xs text-slate-300">
                      <div className="flex justify-between">
                        <span>Equipo base:</span>
                        <span>{formatearUsd(calculo.precio_base_usd)}</span>
                      </div>
                      {calculo.precio_expansion_ram_usd > 0 && (
                        <div className="flex justify-between text-sky-300">
                          <span>{calculo.etiqueta_expansion_ram}:</span>
                          <span>+{formatearUsd(calculo.precio_expansion_ram_usd)}</span>
                        </div>
                      )}
                      {calculo.precio_expansion_ssd_usd > 0 && (
                        <div className="flex justify-between text-sky-300">
                          <span>{calculo.etiqueta_expansion_ssd}:</span>
                          <span>+{formatearUsd(calculo.precio_expansion_ssd_usd)}</span>
                        </div>
                      )}
                    </div>

                    <div className="border-t border-white/15 pt-2 flex items-baseline justify-between">
                      <span className="text-xs font-bold uppercase text-slate-300">
                        Total Contado USD
                      </span>
                      <span className="text-2xl font-black text-emerald-400">
                        {calculando ? "..." : formatearUsd(calculo.precio_total_contado_usd)}
                      </span>
                    </div>

                    {calculo.tasa_bcv > 0 && (
                      <div className="p-2.5 rounded-xl bg-white/10 text-xs space-y-0.5">
                        <div className="flex justify-between font-bold text-amber-300">
                          <span>Total en Bolívares (BCV):</span>
                          <span>{formatearBs(calculo.precio_total_bs_ref)}</span>
                        </div>
                        <p className="text-[10px] text-slate-300">
                          Tasa BCV: Bs {calculo.tasa_bcv.toFixed(2)} · Recargo{" "}
                          {calculo.porcentaje_recargo.toFixed(0)}% (Equiv.{" "}
                          {formatearUsd(calculo.precio_total_usd_bcv)} BCV)
                        </p>
                      </div>
                    )}

                    {calculo.cashea && (
                      <div className="p-2.5 rounded-xl bg-purple-500/20 border border-purple-400/30 text-xs space-y-0.5">
                        <p className="font-bold text-purple-200">
                          Referencia Cashea (Regular {formatearUsd(calculo.cashea.precio_regular_usd)})
                        </p>
                        <p className="text-[11px] text-purple-100">
                          Inicial {calculo.cashea.inicial_pct}%:{" "}
                          <b>{formatearUsd(calculo.cashea.inicial_usd)}</b> (
                          {formatearBs(calculo.cashea.inicial_bs)}) + {calculo.cashea.cuotas} cuotas de{" "}
                          <b>{formatearUsd(calculo.cashea.monto_cuota_usd)}</b>
                        </p>
                      </div>
                    )}
                  </div>
                )}

                {/* 2 Botones de Cierre en 1 Clic */}
                <div className="grid grid-cols-1 gap-2 pt-1">
                  <button
                    type="button"
                    disabled={!calculo}
                    onClick={() => void copiarCotizacionWhatsApp()}
                    className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-bold cursor-pointer disabled:opacity-50"
                  >
                    {copiado ? (
                      <>
                        <Check className="w-4 h-4" />
                        ¡Cotización copiada para WhatsApp!
                      </>
                    ) : (
                      <>
                        <Copy className="w-4 h-4" />
                        Copiar Cotización para WhatsApp
                      </>
                    )}
                  </button>
                  <button
                    type="button"
                    disabled={!calculo}
                    onClick={crearPreNotaConConfig}
                    className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-sm font-bold cursor-pointer disabled:opacity-50"
                  >
                    <FilePlus2 className="w-4 h-4" />
                    Crear Pre-Nota con esta Configuración
                  </button>
                </div>

                {copiado && (
                  <p className="text-[11px] text-emerald-700 font-semibold flex items-center justify-center gap-1">
                    <CheckCircle2 className="w-3.5 h-3.5" /> Listo para pegar en el chat del cliente.
                  </p>
                )}
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
