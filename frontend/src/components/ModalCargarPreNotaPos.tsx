"use client";

import React, { useEffect, useState } from "react";
import { Clock, Eye, FileText, Search, X } from "lucide-react";
import { solicitarApi } from "@/servicios/api";

export interface PagoEstimadoPreNota {
  instrumento_id: number | null;
  metodo: string;
  monto_usd: number;
  referencia: string;
}

export interface PreNotaPosItem {
  id: number;
  codigo: string;
  asesor_online_id: number;
  asesor_online_nombre: string;
  sucursal_destino_id: number;
  sucursal_destino_nombre: string;
  origen_venta?: "LEAD" | "PASILLO";
  cliente_nombre: string;
  cliente_cedula: string;
  cliente_telefono: string;
  foto_cedula_firmada_url: string | null;
  foto_comprobante_firmada_url?: string | null;
  modelo_ofrecido_actual: string;
  precio_ofrecido_actual_usd: number;
  forma_pago_estimada: string;
  pagos_estimados?: PagoEstimadoPreNota[];
  usa_cashea?: boolean;
  numero_orden_cashea?: string;
  metodo_entrega?: string;
  datos_entrega?: Record<string, string> | null;
  observaciones_online: string;
  segundos_restantes: number;
}

const fmtRestante = (seg: number) => {
  if (seg <= 0) return "Vencida";
  const h = Math.floor(seg / 3600);
  const m = Math.floor((seg % 3600) / 60);
  return `${h}h ${m}m`;
};

export default function ModalCargarPreNotaPos({
  abierto,
  onClose,
  onSeleccionar,
}: {
  abierto: boolean;
  onClose: () => void;
  onSeleccionar: (pn: PreNotaPosItem) => void;
}) {
  const [buscar, setBuscar] = useState("");
  const [items, setItems] = useState<PreNotaPosItem[]>([]);
  const [cargando, setCargando] = useState(false);
  const [fotoVer, setFotoVer] = useState<string | null>(null);

  useEffect(() => {
    if (!abierto) return;
    setCargando(true);
    const qs = buscar.trim() ? `?buscar=${encodeURIComponent(buscar.trim())}` : "";
    solicitarApi<{ items: PreNotaPosItem[] }>(`/api/pre-notas/activas-pos${qs}`)
      .then((res) => setItems(res.items || []))
      .catch(() => setItems([]))
      .finally(() => setCargando(false));
  }, [abierto, buscar]);

  if (!abierto) return null;

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl w-full max-w-2xl max-h-[85vh] overflow-y-auto p-5 space-y-4 shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-100 pb-3">
          <div>
            <h3 className="text-base font-black text-[#000814] flex items-center gap-2">
              <FileText className="w-4 h-4 text-[#003566]" /> Cargar Pre-Nota Online (Vigente 48h)
            </h3>
            <p className="text-xs text-slate-500">
              Busca por nombre, cédula o código PN-..., verifica la cédula y escanea el Serial físico al facturar.
            </p>
          </div>
          <button type="button" onClick={onClose} className="text-slate-400 hover:text-slate-600 cursor-pointer">
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="relative">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            autoFocus
            value={buscar}
            onChange={(e) => setBuscar(e.target.value)}
            placeholder="Buscar cliente, cédula o PN-YYYYMMDD-..."
            className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-xs"
          />
        </div>

        <div className="space-y-2">
          {cargando ? (
            <p className="py-6 text-center text-xs text-slate-400">Buscando Pre-Notas activas...</p>
          ) : items.length === 0 ? (
            <p className="py-6 text-center text-xs text-slate-400">No hay Pre-Notas pendientes vigentes.</p>
          ) : (
            items.map((pn) => (
              <div
                key={pn.id}
                className="p-3 rounded-xl border border-slate-200 hover:border-[#003566] bg-slate-50/70 flex flex-wrap items-center justify-between gap-3 text-xs"
              >
                <div className="space-y-0.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono font-black text-[#003566]">{pn.codigo}</span>
                    <span className="px-2 py-0.5 rounded-full bg-amber-100 text-amber-900 text-[10px] font-bold inline-flex items-center gap-1">
                      <Clock className="w-3 h-3" /> {fmtRestante(pn.segundos_restantes)}
                    </span>
                    <span
                      className={`px-2 py-0.5 rounded-full text-[10px] font-black ${
                        pn.origen_venta === "PASILLO"
                          ? "bg-sky-100 text-sky-900"
                          : "bg-indigo-100 text-indigo-900"
                      }`}
                    >
                      {pn.origen_venta === "PASILLO" ? "PASILLO (5%)" : "LEAD (8%)"}
                    </span>
                    {pn.usa_cashea && (
                      <span className="px-2 py-0.5 rounded-full bg-yellow-200 text-yellow-950 text-[10px] font-black">
                        CASHEA{pn.numero_orden_cashea ? ` · #${pn.numero_orden_cashea}` : ""}
                      </span>
                    )}
                    {pn.metodo_entrega && pn.metodo_entrega !== "Tienda" && (
                      <span className="px-2 py-0.5 rounded-full bg-teal-100 text-teal-900 text-[10px] font-black">
                        {pn.metodo_entrega === "DELIVERY" ? "DELIVERY" : "ENVÍO NACIONAL"}
                      </span>
                    )}
                  </div>
                  <p className="font-bold text-slate-900">
                    {pn.cliente_nombre} · <span className="font-mono">{pn.cliente_cedula}</span>
                  </p>
                  <p className="text-slate-700">
                    Ofrecido: <b>{pn.modelo_ofrecido_actual}</b> ·{" "}
                    <b className="text-emerald-700">${pn.precio_ofrecido_actual_usd.toFixed(2)}</b>
                  </p>
                  {pn.pagos_estimados && pn.pagos_estimados.length > 0 && (
                    <div className="flex flex-wrap gap-1 pt-0.5">
                      {pn.pagos_estimados.map((pg, idx) => (
                        <span
                          key={idx}
                          className="px-2 py-0.5 rounded bg-[#EDF3FA] text-[#003566] text-[10px] font-bold"
                        >
                          {pg.metodo}: ${pg.monto_usd.toFixed(2)}
                        </span>
                      ))}
                    </div>
                  )}
                  <p className="text-[11px] text-slate-500">
                    Lead: <b>{pn.asesor_online_nombre}</b> · Destino: {pn.sucursal_destino_nombre}
                  </p>
                </div>
                <div className="flex items-center gap-1.5">
                  {pn.foto_cedula_firmada_url && (
                    <button
                      type="button"
                      onClick={() => setFotoVer(pn.foto_cedula_firmada_url)}
                      className="px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-slate-700 font-semibold inline-flex items-center gap-1 cursor-pointer"
                    >
                      <Eye className="w-3.5 h-3.5" /> Cédula
                    </button>
                  )}
                  {pn.foto_comprobante_firmada_url && (
                    <button
                      type="button"
                      onClick={() => setFotoVer(pn.foto_comprobante_firmada_url || null)}
                      className="px-2.5 py-1.5 rounded-lg border border-emerald-300 bg-emerald-50 text-emerald-800 font-semibold inline-flex items-center gap-1 cursor-pointer"
                    >
                      <Eye className="w-3.5 h-3.5" /> Pago
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => {
                      onSeleccionar(pn);
                      onClose();
                    }}
                    className="px-3.5 py-1.5 rounded-lg bg-[#003566] hover:bg-[#001D3D] text-white font-bold cursor-pointer"
                  >
                    Cargar en POS
                  </button>
                </div>
              </div>
            ))
          )}
        </div>

        {fotoVer && (
          <div className="fixed inset-0 z-60 bg-black/75 flex items-center justify-center p-4" onClick={() => setFotoVer(null)}>
            <div className="bg-white rounded-2xl p-3 max-w-lg w-full" onClick={(e) => e.stopPropagation()}>
              <img src={fotoVer} alt="Cédula cliente" className="w-full max-h-[70vh] object-contain rounded-xl" />
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
