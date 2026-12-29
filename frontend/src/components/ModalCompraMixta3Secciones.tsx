"use client";

import React, { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Cpu,
  Laptop,
  Loader2,
  Package,
  Plus,
  Trash2,
  X,
} from "lucide-react";
import { ErrorApi, formatearUsd, solicitarApi } from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";

interface GrupoConSerialForm {
  marca: string;
  modelo: string;
  cpu: string;
  ram: string;
  disco: string;
  costo_unitario_usd: string;
  destino_sub_almacen: "PREPARACION" | "PRODUCTO_TERMINADO";
  serialesTexto: string;
  observaciones: string;
}

interface GrupoSinSerialForm {
  marca: string;
  modelo: string;
  cpu: string;
  ram: string;
  disco: string;
  cantidad: string;
  costo_unitario_usd: string;
  observaciones: string;
}

interface ComponenteForm {
  sku_componente: string;
  descripcion: string;
  cantidad: string;
  costo_unitario_usd: string;
  requisicion_compra_id: string;
}

interface Props {
  abierto: boolean;
  alCerrar: () => void;
  sucursales: Sucursal[];
  alCompletar?: (resp: {
    numero_compra: string;
    tipo_compra_detectado: string;
    total_general_usd: number;
    seriales_provisionales: string[];
  }) => void;
}

const parseSeriales = (txt: string): string[] =>
  txt
    .split(/[\n,;]+/)
    .map((s) => s.trim().toUpperCase())
    .filter(Boolean);

const num = (v: string): number => {
  const n = parseFloat((v || "").replace(",", "."));
  return Number.isFinite(n) && n >= 0 ? n : 0;
};

export default function ModalCompraMixta3Secciones({
  abierto,
  alCerrar,
  sucursales,
  alCompletar,
}: Props) {
  const [proveedorNombre, setProveedorNombre] = useState("");
  const [facturaOrden, setFacturaOrden] = useState("");
  const [almacenId, setAlmacenId] = useState("");
  const [formaPago, setFormaPago] = useState<"CREDITO" | "CONTADO">("CREDITO");
  const [fleteUsd, setFleteUsd] = useState("0");
  const [otrosGastosUsd, setOtrosGastosUsd] = useState("0");
  const [metodoProrrateo, setMetodoProrrateo] = useState<"POR_VALOR_COSTO" | "POR_UNIDAD">(
    "POR_VALOR_COSTO"
  );
  const [nota, setNota] = useState("");

  const [conSerial, setConSerial] = useState<GrupoConSerialForm[]>([]);
  const [sinSerial, setSinSerial] = useState<GrupoSinSerialForm[]>([]);
  const [componentes, setComponentes] = useState<ComponenteForm[]>([]);

  const [rqcs, setRqcs] = useState<
    { id: number; codigo: string; estado: string; total_unidades_a_comprar: number }[]
  >([]);
  const [compActivoIdx, setCompActivoIdx] = useState<number>(0);
  const [skuIntel, setSkuIntel] = useState<{
    coincidencias: {
      sku: string;
      descripcion: string;
      stock_sano_guaparo: number;
      stock_danado_guaparo: number;
      deficit_pendiente_rqc: number;
    }[];
  } | null>(null);

  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!abierto) return;
    setError(null);
    if (!almacenId && sucursales.length > 0) {
      const guaparo = sucursales.find((s) => s.nombre.toLowerCase().includes("guaparo"));
      setAlmacenId(String((guaparo || sucursales[0]).id));
    }
    void solicitarApi<
      { id: number; codigo: string; estado: string; total_unidades_a_comprar: number }[]
    >("/api/almacen/requisiciones-compra")
      .then((res) =>
        setRqcs((res || []).filter((r) => r.estado !== "CERRADA" && r.estado !== "ANULADA"))
      )
      .catch(() => setRqcs([]));
  }, [abierto, almacenId, sucursales]);

  const queryCompActivo = useMemo(() => {
    const c = componentes[compActivoIdx];
    if (!c) return "";
    return (c.sku_componente || c.descripcion || "").trim();
  }, [componentes, compActivoIdx]);

  useEffect(() => {
    if (!abierto || queryCompActivo.length < 2) {
      setSkuIntel(null);
      return;
    }
    const t = setTimeout(() => {
      void solicitarApi<typeof skuIntel>(
        `/api/logistica/compras/sku-inteligencia?q=${encodeURIComponent(queryCompActivo)}`
      )
        .then((res) => setSkuIntel(res))
        .catch(() => setSkuIntel(null));
    }, 250);
    return () => clearTimeout(t);
  }, [abierto, queryCompActivo]);

  const resumen = useMemo(() => {
    let cantConSerial = 0;
    let subConSerial = 0;
    for (const g of conSerial) {
      const n = parseSeriales(g.serialesTexto).length;
      cantConSerial += n;
      subConSerial += n * num(g.costo_unitario_usd);
    }
    let cantSinSerial = 0;
    let subSinSerial = 0;
    for (const g of sinSerial) {
      const n = Math.max(0, parseInt(g.cantidad || "0", 10) || 0);
      cantSinSerial += n;
      subSinSerial += n * num(g.costo_unitario_usd);
    }
    let cantComp = 0;
    let subComp = 0;
    for (const c of componentes) {
      const n = Math.max(0, parseInt(c.cantidad || "0", 10) || 0);
      cantComp += n;
      subComp += n * num(c.costo_unitario_usd);
    }
    const gastos = num(fleteUsd) + num(otrosGastosUsd);
    const totalGeneral = subConSerial + subSinSerial + subComp + gastos;
    const tieneEq = cantConSerial + cantSinSerial > 0;
    const tieneComp = cantComp > 0;
    const tipoDetectado =
      tieneEq && tieneComp
        ? "COMPRA_MIXTA"
        : tieneEq
        ? "COMPRA_EQUIPOS"
        : tieneComp
        ? "COMPRA_COMPONENTES"
        : "SIN_ITEMS";
    return {
      cantConSerial,
      subConSerial,
      cantSinSerial,
      subSinSerial,
      cantComp,
      subComp,
      gastos,
      totalGeneral,
      tipoDetectado,
    };
  }, [conSerial, sinSerial, componentes, fleteUsd, otrosGastosUsd]);

  if (!abierto) return null;

  const guardar = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!proveedorNombre.trim() || proveedorNombre.trim().length < 2) {
      setError("Indica el nombre del proveedor.");
      return;
    }
    if (resumen.tipoDetectado === "SIN_ITEMS") {
      setError("Agrega al menos un equipo (con o sin serial) o un componente.");
      return;
    }

    setGuardando(true);
    try {
      const payload = {
        origen: "COMPRA_NACIONAL",
        proveedor_nombre: proveedorNombre.trim(),
        factura_orden: facturaOrden.trim(),
        almacen_destino_id: almacenId ? Number(almacenId) : null,
        forma_pago: formaPago,
        costo_flete_usd: num(fleteUsd),
        costo_aduana_otros_usd: num(otrosGastosUsd),
        metodo_prorrateo: metodoProrrateo,
        nota: nota.trim(),
        equipos_con_serial: conSerial
          .map((g) => ({
            marca: g.marca.trim(),
            modelo: g.modelo.trim(),
            cpu: g.cpu.trim(),
            ram: g.ram.trim(),
            disco: g.disco.trim(),
            costo_unitario_usd: num(g.costo_unitario_usd),
            destino_sub_almacen: g.destino_sub_almacen,
            seriales: parseSeriales(g.serialesTexto),
            observaciones: g.observaciones.trim(),
          }))
          .filter((g) => g.modelo && g.seriales.length > 0),
        equipos_sin_serial: sinSerial
          .map((g) => ({
            marca: g.marca.trim(),
            modelo: g.modelo.trim(),
            cpu: g.cpu.trim(),
            ram: g.ram.trim(),
            disco: g.disco.trim(),
            cantidad: Math.max(1, parseInt(g.cantidad || "1", 10) || 1),
            costo_unitario_usd: num(g.costo_unitario_usd),
            observaciones: g.observaciones.trim(),
          }))
          .filter((g) => g.modelo),
        componentes: componentes
          .map((c) => ({
            sku_componente: c.sku_componente.trim().toUpperCase(),
            descripcion: c.descripcion.trim(),
            cantidad: Math.max(1, parseInt(c.cantidad || "1", 10) || 1),
            costo_unitario_usd: num(c.costo_unitario_usd),
            requisicion_compra_id: c.requisicion_compra_id
              ? Number(c.requisicion_compra_id)
              : null,
          }))
          .filter((c) => c.sku_componente),
      };

      const resp = await solicitarApi<{
        numero_compra: string;
        tipo_compra_detectado: string;
        total_general_usd: number;
        seriales_provisionales: string[];
      }>("/api/compras", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      alCompletar?.(resp);
      setConSerial([]);
      setSinSerial([]);
      setComponentes([]);
      setProveedorNombre("");
      setFacturaOrden("");
      setFleteUsd("0");
      setOtrosGastosUsd("0");
      setNota("");
      alCerrar();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo registrar la compra."
      );
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4">
      <div className="w-full max-w-5xl max-h-[93vh] flex flex-col overflow-hidden rounded-2xl bg-white shadow-2xl">
        <div className="flex items-center justify-between bg-[#003566] px-5 py-4 text-white">
          <div>
            <h3 className="text-base font-black">
              Nueva Compra Unificada (Pura o Mixta — 3 Secciones)
            </h3>
            <p className="text-xs text-sky-200">
              Combina Equipos con Serial, Equipos sin Serial (provisional PROV-CMP) y Componentes en una sola factura cuadrada en $0.00.
            </p>
          </div>
          <button
            type="button"
            onClick={alCerrar}
            className="rounded-lg p-1.5 text-sky-200 hover:bg-white/10 cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={guardar} className="flex-1 overflow-y-auto p-5 space-y-5">
          {error && (
            <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-700">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {/* Cabecera */}
          <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
            <div>
              <label className="block text-[11px] font-bold text-slate-600 mb-1">
                Proveedor *
              </label>
              <input
                required
                value={proveedorNombre}
                onChange={(e) => setProveedorNombre(e.target.value)}
                placeholder="Ej. Importadora Tech LLC"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] font-bold text-slate-600 mb-1">
                Factura / Orden
              </label>
              <input
                value={facturaOrden}
                onChange={(e) => setFacturaOrden(e.target.value)}
                placeholder="Ej. INV-2026-099"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] font-bold text-slate-600 mb-1">
                Almacén Destino
              </label>
              <select
                value={almacenId}
                onChange={(e) => setAlmacenId(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
              >
                {sucursales.map((s) => (
                  <option key={s.id} value={String(s.id)}>
                    {s.nombre}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-bold text-slate-600 mb-1">
                Forma de Pago
              </label>
              <select
                value={formaPago}
                onChange={(e) => setFormaPago(e.target.value as "CREDITO" | "CONTADO")}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
              >
                <option value="CREDITO">Crédito Proveedor (CxP 2.1.01)</option>
                <option value="CONTADO">Contado (Caja/Banco 1.1.01)</option>
              </select>
            </div>
          </div>

          {/* SECCIÓN 1: EQUIPOS CON SERIAL */}
          <div className="rounded-xl border border-slate-200 p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Laptop className="h-4 w-4 text-[#003566]" />
                <h4 className="text-xs font-black uppercase text-[#001D3D]">
                  1. Equipos CON Serial ({resumen.cantConSerial} u. · {formatearUsd(resumen.subConSerial)})
                </h4>
              </div>
              <button
                type="button"
                onClick={() =>
                  setConSerial((prev) => [
                    ...prev,
                    {
                      marca: "Dell",
                      modelo: "",
                      cpu: "",
                      ram: "8GB",
                      disco: "256GB SSD",
                      costo_unitario_usd: "",
                      destino_sub_almacen: "PREPARACION",
                      serialesTexto: "",
                      observaciones: "",
                    },
                  ])
                }
                className="inline-flex items-center gap-1 rounded-lg bg-[#EDF3FA] px-2.5 py-1 text-xs font-bold text-[#003566] hover:bg-[#003566] hover:text-white cursor-pointer"
              >
                <Plus className="h-3.5 w-3.5" /> Agregar Modelo con Seriales
              </button>
            </div>
            {conSerial.map((g, idx) => (
              <div key={idx} className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 space-y-2">
                <div className="grid grid-cols-2 sm:grid-cols-6 gap-2">
                  <input
                    value={g.marca}
                    onChange={(e) =>
                      setConSerial((p) => p.map((x, i) => (i === idx ? { ...x, marca: e.target.value } : x)))
                    }
                    placeholder="Marca"
                    className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                  />
                  <input
                    value={g.modelo}
                    onChange={(e) =>
                      setConSerial((p) => p.map((x, i) => (i === idx ? { ...x, modelo: e.target.value } : x)))
                    }
                    placeholder="Modelo *"
                    className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs sm:col-span-2"
                  />
                  <input
                    value={g.cpu}
                    onChange={(e) =>
                      setConSerial((p) => p.map((x, i) => (i === idx ? { ...x, cpu: e.target.value } : x)))
                    }
                    placeholder="CPU (ej. i5 10ma)"
                    className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                  />
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={g.costo_unitario_usd}
                    onChange={(e) =>
                      setConSerial((p) =>
                        p.map((x, i) => (i === idx ? { ...x, costo_unitario_usd: e.target.value } : x))
                      )
                    }
                    placeholder="Costo Unit. $"
                    className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                  />
                  <select
                    value={g.destino_sub_almacen}
                    onChange={(e) =>
                      setConSerial((p) =>
                        p.map((x, i) =>
                          i === idx
                            ? { ...x, destino_sub_almacen: e.target.value as "PREPARACION" | "PRODUCTO_TERMINADO" }
                            : x
                        )
                      )
                    }
                    className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                  >
                    <option value="PREPARACION">Preparación (1.1.04)</option>
                    <option value="PRODUCTO_TERMINADO">Prod. Terminado (1.1.03)</option>
                  </select>
                </div>
                <div className="flex items-start gap-2">
                  <textarea
                    rows={2}
                    value={g.serialesTexto}
                    onChange={(e) =>
                      setConSerial((p) =>
                        p.map((x, i) => (i === idx ? { ...x, serialesTexto: e.target.value } : x))
                      )
                    }
                    placeholder="Pega o escanea los seriales separados por salto de línea o coma..."
                    className="flex-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs"
                  />
                  <button
                    type="button"
                    onClick={() => setConSerial((p) => p.filter((_, i) => i !== idx))}
                    className="p-1.5 text-red-500 hover:bg-red-50 rounded-lg cursor-pointer"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
                <p className="text-[11px] font-semibold text-slate-500">
                  Seriales detectados: <b>{parseSeriales(g.serialesTexto).length}</b>
                </p>
              </div>
            ))}
          </div>

          {/* SECCIÓN 2: EQUIPOS SIN SERIAL */}
          <div className="rounded-xl border border-amber-200 bg-amber-50/30 p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Package className="h-4 w-4 text-amber-700" />
                <h4 className="text-xs font-black uppercase text-amber-950">
                  2. Equipos SIN Serial — Pendientes de Serializar ({resumen.cantSinSerial} u. ·{" "}
                  {formatearUsd(resumen.subSinSerial)})
                </h4>
              </div>
              <button
                type="button"
                onClick={() =>
                  setSinSerial((prev) => [
                    ...prev,
                    {
                      marca: "Dell",
                      modelo: "",
                      cpu: "",
                      ram: "8GB",
                      disco: "256GB SSD",
                      cantidad: "1",
                      costo_unitario_usd: "",
                      observaciones: "",
                    },
                  ])
                }
                className="inline-flex items-center gap-1 rounded-lg bg-amber-100 px-2.5 py-1 text-xs font-bold text-amber-950 hover:bg-amber-200 cursor-pointer"
              >
                <Plus className="h-3.5 w-3.5" /> Agregar Lote sin Serial
              </button>
            </div>
            {sinSerial.length > 0 && (
              <p className="text-[11px] text-amber-900">
                Se crearán seriales provisionales automáticos (<b>PROV-CMP-...</b>) en ALM-01 → PREPARACIÓN (bloqueados para venta POS hasta asignar serial real).
              </p>
            )}
            {sinSerial.map((g, idx) => (
              <div key={idx} className="grid grid-cols-2 sm:grid-cols-7 gap-2 items-center">
                <input
                  value={g.marca}
                  onChange={(e) =>
                    setSinSerial((p) => p.map((x, i) => (i === idx ? { ...x, marca: e.target.value } : x)))
                  }
                  placeholder="Marca"
                  className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                />
                <input
                  value={g.modelo}
                  onChange={(e) =>
                    setSinSerial((p) => p.map((x, i) => (i === idx ? { ...x, modelo: e.target.value } : x)))
                  }
                  placeholder="Modelo *"
                  className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs sm:col-span-2"
                />
                <input
                  value={g.cpu}
                  onChange={(e) =>
                    setSinSerial((p) => p.map((x, i) => (i === idx ? { ...x, cpu: e.target.value } : x)))
                  }
                  placeholder="CPU / Specs"
                  className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                />
                <input
                  type="number"
                  min="1"
                  value={g.cantidad}
                  onChange={(e) =>
                    setSinSerial((p) => p.map((x, i) => (i === idx ? { ...x, cantidad: e.target.value } : x)))
                  }
                  placeholder="Cant."
                  className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                />
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  value={g.costo_unitario_usd}
                  onChange={(e) =>
                    setSinSerial((p) =>
                      p.map((x, i) => (i === idx ? { ...x, costo_unitario_usd: e.target.value } : x))
                    )
                  }
                  placeholder="Costo Unit. $"
                  className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                />
                <button
                  type="button"
                  onClick={() => setSinSerial((p) => p.filter((_, i) => i !== idx))}
                  className="p-1.5 text-red-500 hover:bg-red-50 rounded-lg justify-self-end cursor-pointer"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            ))}
          </div>

          {/* SECCIÓN 3: COMPONENTES / REPUESTOS */}
          <div className="rounded-xl border border-emerald-200 bg-emerald-50/30 p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Cpu className="h-4 w-4 text-emerald-700" />
                <h4 className="text-xs font-black uppercase text-emerald-950">
                  3. Componentes / Repuestos ({resumen.cantComp} u. · {formatearUsd(resumen.subComp)})
                </h4>
              </div>
              <button
                type="button"
                onClick={() =>
                  setComponentes((prev) => [
                    ...prev,
                    {
                      sku_componente: "",
                      descripcion: "",
                      cantidad: "1",
                      costo_unitario_usd: "",
                      requisicion_compra_id: "",
                    },
                  ])
                }
                className="inline-flex items-center gap-1 rounded-lg bg-emerald-100 px-2.5 py-1 text-xs font-bold text-emerald-950 hover:bg-emerald-200 cursor-pointer"
              >
                <Plus className="h-3.5 w-3.5" /> Agregar Componente
              </button>
            </div>

            {skuIntel && skuIntel.coincidencias.length > 0 && (
              <div className="flex flex-wrap gap-2 rounded-lg border border-amber-200 bg-white p-2 text-[11px]">
                {skuIntel.coincidencias.slice(0, 3).map((c) => (
                  <button
                    key={c.sku}
                    type="button"
                    onClick={() =>
                      setComponentes((p) =>
                        p.map((x, i) =>
                          i === compActivoIdx
                            ? { ...x, sku_componente: c.sku, descripcion: c.descripcion }
                            : x
                        )
                      )
                    }
                    className="rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-left hover:border-[#003566] cursor-pointer"
                  >
                    <b className="font-mono text-[#003566]">{c.sku}</b> · Sanos: {c.stock_sano_guaparo} · Dañados:{" "}
                    {c.stock_danado_guaparo} · Déficit RQC: {c.deficit_pendiente_rqc}
                  </button>
                ))}
              </div>
            )}

            {componentes.map((c, idx) => (
              <div
                key={idx}
                onFocus={() => setCompActivoIdx(idx)}
                className="grid grid-cols-2 sm:grid-cols-6 gap-2 items-center"
              >
                <input
                  value={c.sku_componente}
                  onChange={(e) =>
                    setComponentes((p) =>
                      p.map((x, i) => (i === idx ? { ...x, sku_componente: e.target.value.toUpperCase() } : x))
                    )
                  }
                  placeholder="SKU (ej. RAM-DDR4-8G)"
                  className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 font-mono text-xs"
                />
                <input
                  value={c.descripcion}
                  onChange={(e) =>
                    setComponentes((p) =>
                      p.map((x, i) => (i === idx ? { ...x, descripcion: e.target.value } : x))
                    )
                  }
                  placeholder="Descripción"
                  className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                />
                <input
                  type="number"
                  min="1"
                  value={c.cantidad}
                  onChange={(e) =>
                    setComponentes((p) =>
                      p.map((x, i) => (i === idx ? { ...x, cantidad: e.target.value } : x))
                    )
                  }
                  placeholder="Cant."
                  className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                />
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  value={c.costo_unitario_usd}
                  onChange={(e) =>
                    setComponentes((p) =>
                      p.map((x, i) => (i === idx ? { ...x, costo_unitario_usd: e.target.value } : x))
                    )
                  }
                  placeholder="Costo Unit. $"
                  className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                />
                <select
                  value={c.requisicion_compra_id}
                  onChange={(e) =>
                    setComponentes((p) =>
                      p.map((x, i) => (i === idx ? { ...x, requisicion_compra_id: e.target.value } : x))
                    )
                  }
                  className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                >
                  <option value="">Sin RQC</option>
                  {rqcs.map((r) => (
                    <option key={r.id} value={String(r.id)}>
                      {r.codigo}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={() => setComponentes((p) => p.filter((_, i) => i !== idx))}
                  className="p-1.5 text-red-500 hover:bg-red-50 rounded-lg justify-self-end cursor-pointer"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            ))}
          </div>

          {/* Gastos Adicionales + Resumen en Vivo */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 rounded-xl border border-slate-200 bg-slate-50 p-4">
            <div className="space-y-2">
              <p className="text-xs font-black uppercase text-[#001D3D]">
                Prorrateo de Gastos Adicionales (Opcional)
              </p>
              <div className="grid grid-cols-3 gap-2">
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  value={fleteUsd}
                  onChange={(e) => setFleteUsd(e.target.value)}
                  placeholder="Flete $"
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                />
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  value={otrosGastosUsd}
                  onChange={(e) => setOtrosGastosUsd(e.target.value)}
                  placeholder="Aduana/Otros $"
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                />
                <select
                  value={metodoProrrateo}
                  onChange={(e) =>
                    setMetodoProrrateo(e.target.value as "POR_VALOR_COSTO" | "POR_UNIDAD")
                  }
                  className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                >
                  <option value="POR_VALOR_COSTO">Por Valor (%)</option>
                  <option value="POR_UNIDAD">Por Unidad</option>
                </select>
              </div>
              <input
                value={nota}
                onChange={(e) => setNota(e.target.value)}
                placeholder="Notas u observaciones de la factura..."
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
              />
            </div>

            <div className="rounded-xl bg-[#001D3D] p-3.5 text-white space-y-1.5 text-xs tabular-nums">
              <div className="flex items-center justify-between">
                <span className="text-sky-200 font-bold">Tipo detectado:</span>
                <span className="rounded-full bg-sky-500/20 px-2.5 py-0.5 font-black text-sky-200">
                  {resumen.tipoDetectado}
                </span>
              </div>
              <div className="flex justify-between">
                <span>Equipos con Serial ({resumen.cantConSerial}):</span>
                <span>{formatearUsd(resumen.subConSerial)}</span>
              </div>
              <div className="flex justify-between">
                <span>Equipos sin Serial ({resumen.cantSinSerial}):</span>
                <span>{formatearUsd(resumen.subSinSerial)}</span>
              </div>
              <div className="flex justify-between">
                <span>Componentes ({resumen.cantComp}):</span>
                <span>{formatearUsd(resumen.subComp)}</span>
              </div>
              <div className="flex justify-between">
                <span>Flete / Gastos:</span>
                <span>{formatearUsd(resumen.gastos)}</span>
              </div>
              <div className="flex justify-between border-t border-white/20 pt-1.5 text-sm font-black">
                <span>Total General Compra:</span>
                <span className="text-emerald-300">{formatearUsd(resumen.totalGeneral)}</span>
              </div>
            </div>
          </div>

          <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-200">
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
              className="inline-flex items-center gap-2 rounded-xl bg-[#003566] px-5 py-2 text-xs font-bold text-white hover:bg-[#001D3D] disabled:opacity-50 cursor-pointer"
            >
              {guardando ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <CheckCircle2 className="h-3.5 w-3.5" />}
              Registrar Compra ({formatearUsd(resumen.totalGeneral)})
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
