"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  BellRing,
  CheckCircle2,
  FileSpreadsheet,
  Loader2,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import { formatDateTimeCaracas, getTodayCaracas } from "@/lib/timezone";
import { usarSesion } from "@/contexto/SesionContexto";
import { ErrorApi, obtenerToken, solicitarApi, URL_BASE_API } from "@/servicios/api";

interface AlertaAuditoriaItem {
  id: number;
  tipo_alerta: string;
  severidad: "CRITICA" | "ALTA";
  usuario_actor_id: number | null;
  usuario_actor_nombre: string;
  usuario_actor_rol: string | null;
  entidad_tipo: string;
  entidad_id: string;
  valor_anterior: Record<string, unknown> | null;
  valor_nuevo: Record<string, unknown> | null;
  motivo: string;
  leida: boolean;
  revisada_por_nombre: string | null;
  revisada_en: string | null;
  created_at: string | null;
}

const TIPOS_ALERTA: { valor: string; etiqueta: string }[] = [
  { valor: "TODOS", etiqueta: "Todos los tipos" },
  { valor: "COSTO_COMPRA_MODIFICADO", etiqueta: "Costo de compra modificado" },
  { valor: "VENTA_ANULADA_ELIMINADA", etiqueta: "Venta anulada / eliminada" },
  { valor: "AJUSTE_MANUAL_INVENTARIO", etiqueta: "Ajuste manual / Merma 7.3.02" },
  { valor: "EQUIPO_SALIDA_SIN_NOTA", etiqueta: "Equipo salida sin nota" },
  { valor: "SERIAL_FALTANTE_CONTEO", etiqueta: "Serial faltante en conteo" },
  { valor: "CUENTA_BANCARIA_PROVEEDOR_MODIFICADA", etiqueta: "Cuenta bancaria proveedor" },
  { valor: "REPUESTO_SIN_EQUIPO", etiqueta: "Repuesto sin equipo asignado" },
  { valor: "PERMISO_USUARIO_MODIFICADO", etiqueta: "Permisos de usuario modificados" },
  { valor: "INTENTO_CAMBIO_FECHA_NOTA", etiqueta: "Intento cambio de fecha en nota" },
];

export default function PaginaAlertasAuditoria() {
  const { usuario } = usarSesion();
  const autorizado =
    usuario?.rol === "DIRECCION" ||
    usuario?.rol === "ADMINISTRACION" ||
    usuario?.rol === "DIRECTOR";

  const [tipo, setTipo] = useState("TODOS");
  const [severidad, setSeveridad] = useState("TODAS");
  const [estado, setEstado] = useState("PENDIENTES");
  const [fechaDesde, setFechaDesde] = useState("");
  const [fechaHasta, setFechaHasta] = useState("");

  const [items, setItems] = useState<AlertaAuditoriaItem[]>([]);
  const [totalPendientes, setTotalPendientes] = useState(0);
  const [cargando, setCargando] = useState(true);
  const [procesandoId, setProcesandoId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [mensaje, setMensaje] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    if (!autorizado) {
      setCargando(false);
      return;
    }
    setCargando(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ estado });
      if (tipo !== "TODOS") qs.set("tipo_alerta", tipo);
      if (severidad !== "TODAS") qs.set("severidad", severidad);
      if (fechaDesde) qs.set("fecha_desde", fechaDesde);
      if (fechaHasta) qs.set("fecha_hasta", fechaHasta);

      const resp = await solicitarApi<{
        total_pendientes: number;
        items: AlertaAuditoriaItem[];
      }>(`/api/auditoria/alertas?${qs.toString()}`);
      setItems(resp.items || []);
      setTotalPendientes(resp.total_pendientes || 0);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudieron cargar las alertas de auditoría."
      );
    } finally {
      setCargando(false);
    }
  }, [autorizado, tipo, severidad, estado, fechaDesde, fechaHasta]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  const marcarRevisada = async (id: number) => {
    setProcesandoId(id);
    setError(null);
    setMensaje(null);
    try {
      await solicitarApi(`/api/auditoria/alertas/${id}/marcar-revisada`, {
        method: "PATCH",
      });
      setMensaje(`Alerta #${id} marcada como revisada.`);
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo marcar la alerta como revisada."
      );
    } finally {
      setProcesandoId(null);
    }
  };

  const exportarExcel = async () => {
    setError(null);
    try {
      const qs = new URLSearchParams({ estado });
      if (tipo !== "TODOS") qs.set("tipo_alerta", tipo);
      if (severidad !== "TODAS") qs.set("severidad", severidad);
      if (fechaDesde) qs.set("fecha_desde", fechaDesde);
      if (fechaHasta) qs.set("fecha_hasta", fechaHasta);

      const token = obtenerToken();
      const resp = await fetch(
        `${URL_BASE_API}/api/auditoria/alertas/exportar?${qs.toString()}`,
        {
          headers: token ? { Authorization: `Bearer ${token}` } : {},
        }
      );
      if (!resp.ok) {
        throw new Error(`Error ${resp.status} al exportar Excel.`);
      }
      const blob = await resp.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `Alertas_Auditoria_${getTodayCaracas()}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo exportar Excel.");
    }
  };

  if (!autorizado) {
    return (
      <div className="rounded-2xl border border-red-200 bg-red-50 p-6 text-center space-y-2">
        <ShieldAlert className="w-8 h-8 text-red-600 mx-auto" />
        <h2 className="text-base font-black text-red-900">Acceso Restringido</h2>
        <p className="text-xs text-red-700">
          El Centro de Alertas Críticas de Auditoría es exclusivo para Dirección y Administración.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <span className="inline-flex items-center gap-1.5 rounded-full bg-red-100 px-2.5 py-0.5 text-xs font-bold text-red-800">
            <BellRing className="h-3.5 w-3.5" /> Registro Inmutable · {totalPendientes} pendiente
            {totalPendientes === 1 ? "" : "s"}
          </span>
          <h1 className="text-2xl font-black text-[#000814] mt-1">
            Centro de Alertas Críticas de Auditoría
          </h1>
          <p className="text-sm text-slate-500">
            Bitácora inmutable de eventos sensibles (anulación de ventas, cambios de costos, permisos, ajustes, conteo físico e intentos de cambio de fecha).
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void exportarExcel()}
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-emerald-700 cursor-pointer"
          >
            <FileSpreadsheet className="h-4 w-4" /> Exportar a Excel
          </button>
          <button
            type="button"
            onClick={() => void cargar()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Actualizar
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {mensaje && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{mensaje}</span>
        </div>
      )}

      {/* Filtros */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 rounded-2xl border border-slate-200 bg-white p-4">
        <select
          value={tipo}
          onChange={(e) => setTipo(e.target.value)}
          className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold"
        >
          {TIPOS_ALERTA.map((t) => (
            <option key={t.valor} value={t.valor}>
              {t.etiqueta}
            </option>
          ))}
        </select>
        <select
          value={severidad}
          onChange={(e) => setSeveridad(e.target.value)}
          className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold"
        >
          <option value="TODAS">Severidad: Todas</option>
          <option value="CRITICA">CRÍTICA</option>
          <option value="ALTA">ALTA</option>
        </select>
        <select
          value={estado}
          onChange={(e) => setEstado(e.target.value)}
          className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold"
        >
          <option value="PENDIENTES">Pendientes</option>
          <option value="REVISADAS">Revisadas</option>
          <option value="TODAS">Todas</option>
        </select>
        <input
          type="date"
          value={fechaDesde}
          onChange={(e) => setFechaDesde(e.target.value)}
          className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs"
          title="Desde"
        />
        <input
          type="date"
          value={fechaHasta}
          onChange={(e) => setFechaHasta(e.target.value)}
          className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs"
          title="Hasta"
        />
      </div>

      {/* Lista de Alertas */}
      <div className="space-y-3">
        {cargando ? (
          <div className="flex items-center justify-center gap-2 rounded-2xl border border-slate-200 bg-white py-12 text-xs text-slate-500">
            <Loader2 className="h-4 w-4 animate-spin" /> Cargando alertas...
          </div>
        ) : items.length === 0 ? (
          <div className="rounded-2xl border border-slate-200 bg-white py-12 text-center text-xs text-slate-400">
            No hay alertas registradas para los filtros seleccionados.
          </div>
        ) : (
          items.map((a) => (
            <div
              key={a.id}
              className={`rounded-2xl border p-4 space-y-3 bg-white ${
                a.leida
                  ? "border-slate-200 opacity-85"
                  : a.severidad === "CRITICA"
                  ? "border-red-300 shadow-xs"
                  : "border-amber-300 shadow-xs"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[10px] font-black uppercase ${
                      a.severidad === "CRITICA"
                        ? "bg-red-100 text-red-800"
                        : "bg-amber-100 text-amber-900"
                    }`}
                  >
                    {a.severidad}
                  </span>
                  <span className="font-mono text-xs font-black text-[#003566]">
                    {a.tipo_alerta}
                  </span>
                  <span className="text-xs text-slate-500">
                    · {a.entidad_tipo} <b>{a.entidad_id}</b>
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-[11px] text-slate-500">
                    {a.created_at ? a.created_at.replace("T", " ").slice(0, 19) : ""}
                  </span>
                  {a.leida ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-[10px] font-bold text-emerald-800">
                      <CheckCircle2 className="h-3 w-3" /> Revisada por{" "}
                      {a.revisada_por_nombre || "Dirección"}
                    </span>
                  ) : (
                    <button
                      type="button"
                      disabled={procesandoId === a.id}
                      onClick={() => void marcarRevisada(a.id)}
                      className="inline-flex items-center gap-1 rounded-lg bg-[#003566] px-3 py-1 text-[11px] font-bold text-white hover:bg-[#001D3D] disabled:opacity-50 cursor-pointer"
                    >
                      {procesandoId === a.id ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <CheckCircle2 className="h-3 w-3" />
                      )}
                      Marcar Revisada
                    </button>
                  )}
                </div>
              </div>

              <div className="text-xs text-slate-700">
                <b>Actor:</b> {a.usuario_actor_nombre}{" "}
                {a.usuario_actor_rol ? `(${a.usuario_actor_rol})` : ""}
                {a.motivo ? (
                  <>
                    {" "}
                    · <b>Motivo:</b> {a.motivo}
                  </>
                ) : null}
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-[11px]">
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-2.5">
                  <p className="font-bold uppercase text-slate-500 mb-1">
                    Valor Anterior
                  </p>
                  <pre className="whitespace-pre-wrap break-all font-mono text-slate-700">
                    {a.valor_anterior ? JSON.stringify(a.valor_anterior, null, 2) : "—"}
                  </pre>
                </div>
                <div className="rounded-xl border border-sky-200 bg-[#EDF3FA]/60 p-2.5">
                  <p className="font-bold uppercase text-[#003566] mb-1">
                    Valor Nuevo
                  </p>
                  <pre className="whitespace-pre-wrap break-all font-mono text-[#001D3D]">
                    {a.valor_nuevo ? JSON.stringify(a.valor_nuevo, null, 2) : "—"}
                  </pre>
                </div>
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
