"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Pencil,
  Plus,
  RefreshCw,
  Save,
  Trash2,
  X,
  Zap,
} from "lucide-react";
import { ErrorApi, formatearUsd, solicitarApi } from "@/servicios/api";

interface ExpansionAdmin {
  id: number;
  codigo: string;
  tipo: "RAM" | "DISCO";
  modalidad: "ADICIONAL" | "CAMBIO";
  etiqueta: string;
  descripcion: string;
  sku_componente_referencia?: string | null;
  sku_componente_requerido?: string;
  precio_venta_usd: number;
  costo_promedio_ponderado_usd?: number;
  stock_alm01: number;
  margen_usd?: number;
  margen_pct?: number | null;
  activo: boolean;
  orden_visual: number;
}

export default function PanelPreciosExpansion() {
  const [items, setItems] = useState<ExpansionAdmin[]>([]);
  const [preciosInline, setPreciosInline] = useState<Record<number, string>>({});
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const [guardando, setGuardando] = useState(false);

  // Modal crear/editar
  const [modalAbierto, setModalAbierto] = useState(false);
  const [editId, setEditId] = useState<number | null>(null);
  const [codigo, setCodigo] = useState("");
  const [tipo, setTipo] = useState<"RAM" | "DISCO">("RAM");
  const [modalidad, setModalidad] = useState<"ADICIONAL" | "CAMBIO">("ADICIONAL");
  const [etiqueta, setEtiqueta] = useState("");
  const [descripcion, setDescripcion] = useState("");
  const [skuRef, setSkuRef] = useState("");
  const [precioVenta, setPrecioVenta] = useState("");
  const [ordenVisual, setOrdenVisual] = useState("100");
  const [activo, setActivo] = useState(true);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const lista = await solicitarApi<ExpansionAdmin[]>("/api/admin/precios-expansion");
      const arr = Array.isArray(lista) ? lista : [];
      setItems(arr);
      const mapa: Record<number, string> = {};
      for (const it of arr) {
        mapa[it.id] = Number(it.precio_venta_usd || 0).toFixed(2);
      }
      setPreciosInline(mapa);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar la Tabla de Precios de Expansión."
      );
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  const mostrarCostos = items.some((i) => i.costo_promedio_ponderado_usd !== undefined);

  const abrirCrear = () => {
    setEditId(null);
    setCodigo("");
    setTipo("RAM");
    setModalidad("ADICIONAL");
    setEtiqueta("");
    setDescripcion("");
    setSkuRef("");
    setPrecioVenta("0.00");
    setOrdenVisual("110");
    setActivo(true);
    setModalAbierto(true);
  };

  const abrirEditar = (it: ExpansionAdmin) => {
    setEditId(it.id);
    setCodigo(it.codigo);
    setTipo(it.tipo);
    setModalidad(it.modalidad);
    setEtiqueta(it.etiqueta);
    setDescripcion(it.descripcion);
    setSkuRef(it.sku_componente_referencia || it.sku_componente_requerido || "");
    setPrecioVenta(it.precio_venta_usd.toFixed(2));
    setOrdenVisual(String(it.orden_visual));
    setActivo(it.activo);
    setModalAbierto(true);
  };

  const guardar = async (e: React.FormEvent) => {
    e.preventDefault();
    setGuardando(true);
    setError(null);
    setExito(null);
    try {
      const payload = {
        codigo: codigo.trim().toUpperCase(),
        tipo,
        modalidad,
        etiqueta: etiqueta.trim(),
        descripcion: descripcion.trim(),
        sku_componente_referencia: skuRef.trim().toUpperCase() || null,
        precio_venta_usd: Number(precioVenta || 0),
        orden_visual: Number(ordenVisual || 100),
        activo,
      };
      if (editId === null) {
        await solicitarApi("/api/admin/precios-expansion", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        setExito("Opción de expansión creada correctamente.");
      } else {
        await solicitarApi(`/api/admin/precios-expansion/${editId}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        setExito("Precio de expansión actualizado correctamente.");
      }
      setModalAbierto(false);
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo guardar la expansión."
      );
    } finally {
      setGuardando(false);
    }
  };

  const guardarCargaRapida = async () => {
    const modificados = items.filter((it) => {
      const val = Number(preciosInline[it.id] ?? it.precio_venta_usd);
      return !Number.isNaN(val) && Math.abs(val - it.precio_venta_usd) >= 0.005;
    });
    if (modificados.length === 0) {
      setExito("No hay cambios de precio pendientes por guardar.");
      return;
    }
    setGuardando(true);
    setError(null);
    setExito(null);
    try {
      await Promise.all(
        modificados.map((it) => {
          const nuevoPrecio = Number(preciosInline[it.id] ?? 0);
          return solicitarApi(`/api/admin/precios-expansion/${it.id}`, {
            method: "PATCH",
            body: JSON.stringify({
              precio_venta_usd: nuevoPrecio,
              activo: nuevoPrecio > 0 ? true : it.activo,
            }),
          });
        })
      );
      setExito(`Carga rápida aplicada: ${modificados.length} precio(s) actualizados y activados.`);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error en carga rápida.");
    } finally {
      setGuardando(false);
    }
  };

  const toggleActivo = async (it: ExpansionAdmin) => {
    setError(null);
    try {
      await solicitarApi(`/api/admin/precios-expansion/${it.id}`, {
        method: "PATCH",
        body: JSON.stringify({ activo: !it.activo }),
      });
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error actualizando estado.");
    }
  };

  const eliminar = async (it: ExpansionAdmin) => {
    if (!window.confirm(`¿Eliminar la expansión "${it.etiqueta}"?`)) return;
    setError(null);
    try {
      await solicitarApi(`/api/admin/precios-expansion/${it.id}`, {
        method: "DELETE",
      });
      setExito(`"${it.etiqueta}" eliminada.`);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error eliminando expansión.");
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-lg font-black text-slate-900">
            Tabla de Precios de Expansión (RAM / SSD)
          </h3>
          <p className="text-xs text-slate-500">
            Solo las opciones activas con precio mayor a $0.00 aparecen en el Cotizador de Ventas (sin bloqueo de stock).
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void cargar()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 bg-white text-xs font-bold text-slate-700 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${cargando ? "animate-spin" : ""}`} />
            Refrescar
          </button>
          <button
            type="button"
            disabled={guardando}
            onClick={() => void guardarCargaRapida()}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer disabled:opacity-50"
          >
            <Zap className="w-3.5 h-3.5" />
            Carga Rápida (Guardar precios)
          </button>
          <button
            type="button"
            onClick={abrirCrear}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5" />
            Nueva Expansión
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2 p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-700">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      <div className="bg-white rounded-2xl border border-slate-200 overflow-x-auto">
        <table className="w-full text-xs text-left">
          <thead className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
            <tr>
              <th className="px-3 py-2.5">Tipo / Modalidad</th>
              <th className="px-3 py-2.5">Etiqueta</th>
              <th className="px-3 py-2.5">SKU Ref. ALM-01</th>
              {mostrarCostos && <th className="px-3 py-2.5 text-right">Costo Ref.</th>}
              <th className="px-3 py-2.5 text-right">Precio Venta USD (Editable)</th>
              {mostrarCostos && <th className="px-3 py-2.5 text-right">Margen Est.</th>}
              <th className="px-3 py-2.5 text-center">Estado</th>
              <th className="px-3 py-2.5 text-right">Acciones</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {cargando ? (
              <tr>
                <td colSpan={mostrarCostos ? 8 : 6} className="px-4 py-6 text-center text-slate-400">
                  Cargando Tabla de Precios de Expansión...
                </td>
              </tr>
            ) : (
              items.map((it) => (
                <tr key={it.id} className="hover:bg-slate-50">
                  <td className="px-3 py-2.5">
                    <span className="px-2 py-0.5 rounded bg-[#EDF3FA] text-[#003566] font-bold">
                      {it.tipo}
                    </span>
                    <span className="ml-1 text-[10px] text-slate-500 font-semibold">
                      {it.modalidad}
                    </span>
                  </td>
                  <td className="px-3 py-2.5">
                    <p className="font-bold text-slate-900">{it.etiqueta}</p>
                    <p className="text-[10px] text-slate-400 font-mono">{it.codigo}</p>
                  </td>
                  <td className="px-3 py-2.5 font-mono text-slate-600">
                    {it.sku_componente_referencia || "—"}
                  </td>
                  {mostrarCostos && (
                    <td className="px-3 py-2.5 text-right text-slate-600">
                      {formatearUsd(it.costo_promedio_ponderado_usd ?? 0)}
                    </td>
                  )}
                  <td className="px-3 py-2.5 text-right">
                    <input
                      type="number"
                      step="0.01"
                      min="0"
                      value={preciosInline[it.id] ?? it.precio_venta_usd.toFixed(2)}
                      onChange={(e) =>
                        setPreciosInline((prev) => ({ ...prev, [it.id]: e.target.value }))
                      }
                      className="w-24 px-2 py-1 rounded-lg border border-slate-300 text-right font-black text-[#003566] bg-white"
                    />
                  </td>
                  {mostrarCostos && (
                    <td className="px-3 py-2.5 text-right font-bold text-emerald-700">
                      {formatearUsd(it.margen_usd ?? 0)}
                      {it.margen_pct !== null && it.margen_pct !== undefined && (
                        <span className="block text-[10px] text-slate-500">
                          {it.margen_pct.toFixed(1)}%
                        </span>
                      )}
                    </td>
                  )}
                  <td className="px-3 py-2.5 text-center">
                    <button
                      type="button"
                      onClick={() => void toggleActivo(it)}
                      className={`px-2 py-0.5 rounded-full text-[10px] font-bold cursor-pointer ${
                        it.activo
                          ? "bg-emerald-100 text-emerald-800"
                          : "bg-slate-200 text-slate-600"
                      }`}
                    >
                      {it.activo ? "ACTIVO" : "INACTIVO"}
                    </button>
                  </td>
                  <td className="px-3 py-2.5 text-right space-x-1 whitespace-nowrap">
                    <button
                      type="button"
                      onClick={() => abrirEditar(it)}
                      className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-slate-200 bg-white hover:bg-[#EDF3FA] text-[#003566] font-bold cursor-pointer"
                    >
                      <Pencil className="w-3 h-3" /> Editar
                    </button>
                    <button
                      type="button"
                      onClick={() => void eliminar(it)}
                      className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-red-200 text-red-700 hover:bg-red-50 font-bold cursor-pointer"
                    >
                      <Trash2 className="w-3 h-3" />
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {modalAbierto && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-lg w-full p-5 space-y-4 shadow-xl">
            <div className="flex items-center justify-between">
              <h4 className="text-base font-black text-slate-900">
                {editId === null ? "Nueva Opción de Expansión" : "Editar Opción de Expansión"}
              </h4>
              <button
                type="button"
                onClick={() => setModalAbierto(false)}
                className="text-slate-400 hover:text-slate-700 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={guardar} className="space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-2.5">
                <div>
                  <label className="block font-bold text-slate-700 mb-1">Código único *</label>
                  <input
                    type="text"
                    required
                    disabled={editId !== null}
                    value={codigo}
                    onChange={(e) => setCodigo(e.target.value)}
                    placeholder="RAM-DDR4-8G-ADD"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 font-mono disabled:bg-slate-100"
                  />
                </div>
                <div>
                  <label className="block font-bold text-slate-700 mb-1">
                    SKU Ref. ALM-01 (opcional)
                  </label>
                  <input
                    type="text"
                    value={skuRef}
                    onChange={(e) => setSkuRef(e.target.value)}
                    placeholder="RAM-DDR4-8G"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 font-mono"
                  />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-2.5">
                <div>
                  <label className="block font-bold text-slate-700 mb-1">Tipo</label>
                  <select
                    value={tipo}
                    onChange={(e) => setTipo(e.target.value as "RAM" | "DISCO")}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white"
                  >
                    <option value="RAM">RAM</option>
                    <option value="DISCO">DISCO</option>
                  </select>
                </div>
                <div>
                  <label className="block font-bold text-slate-700 mb-1">Modalidad</label>
                  <select
                    value={modalidad}
                    onChange={(e) => setModalidad(e.target.value as "ADICIONAL" | "CAMBIO")}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white"
                  >
                    <option value="ADICIONAL">ADICIONAL</option>
                    <option value="CAMBIO">CAMBIO</option>
                  </select>
                </div>
              </div>
              <div>
                <label className="block font-bold text-slate-700 mb-1">Etiqueta visible *</label>
                <input
                  type="text"
                  required
                  value={etiqueta}
                  onChange={(e) => setEtiqueta(e.target.value)}
                  placeholder="+8GB RAM DDR4 Adicional"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300"
                />
              </div>
              <div>
                <label className="block font-bold text-slate-700 mb-1">Descripción</label>
                <input
                  type="text"
                  value={descripcion}
                  onChange={(e) => setDescripcion(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300"
                />
              </div>
              <div className="grid grid-cols-2 gap-2.5">
                <div>
                  <label className="block font-bold text-slate-700 mb-1">Precio Venta USD *</label>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    required
                    value={precioVenta}
                    onChange={(e) => setPrecioVenta(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 font-bold"
                  />
                </div>
                <div>
                  <label className="block font-bold text-slate-700 mb-1">Orden visual</label>
                  <input
                    type="number"
                    min="0"
                    value={ordenVisual}
                    onChange={(e) => setOrdenVisual(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300"
                  />
                </div>
              </div>
              <label className="flex items-center gap-2 font-bold text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={activo}
                  onChange={(e) => setActivo(e.target.checked)}
                />
                Visible en el Cotizador de Ventas (requiere precio &gt; $0)
              </label>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setModalAbierto(false)}
                  className="px-4 py-2 rounded-xl border border-slate-300 font-bold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardando}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white font-bold cursor-pointer disabled:opacity-50"
                >
                  <Save className="w-3.5 h-3.5" />
                  {guardando ? "Guardando..." : "Guardar"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
