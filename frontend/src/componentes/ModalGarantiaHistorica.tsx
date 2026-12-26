"use client";

import React, { useEffect, useMemo, useState } from "react";
import { AlertTriangle, CheckCircle2, History, ShieldCheck, X } from "lucide-react";
import { ErrorApi, solicitarApi } from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";

interface ClienteResumen {
  id: number;
  nombre: string;
  documento?: string;
  telefono?: string;
}

export interface GarantiaCreadaResumen {
  id: number;
  codigo: string;
  es_venta_historica?: boolean;
}

interface Props {
  abierto: boolean;
  sucursales?: Sucursal[];
  sucursalDefaultId?: number | null;
  puedeAprobarExcepcion: boolean;
  alCerrar: () => void;
  alCrear: (mensaje: string, creada?: GarantiaCreadaResumen) => Promise<void> | void;
}

export default function ModalGarantiaHistorica({
  abierto,
  sucursales: sucursalesProp,
  sucursalDefaultId,
  puedeAprobarExcepcion,
  alCerrar,
  alCrear,
}: Props) {
  const [modo, setModo] = useState<"SISTEMA" | "HISTORICA">("HISTORICA");
  const [sucursalesLocales, setSucursalesLocales] = useState<Sucursal[]>([]);
  const sucursales =
    sucursalesProp && sucursalesProp.length > 0 ? sucursalesProp : sucursalesLocales;

  const [sucursalId, setSucursalId] = useState(
    sucursalDefaultId ? String(sucursalDefaultId) : ""
  );

  // Cliente: buscar o crear rápido
  const [clientes, setClientes] = useState<ClienteResumen[]>([]);
  const [modoCliente, setModoCliente] = useState<"RAPIDO" | "EXISTENTE">("RAPIDO");
  const [clienteId, setClienteId] = useState("");
  const [busqCliente, setBusqCliente] = useState("");
  const [clienteNombre, setClienteNombre] = useState("");
  const [clienteDocumento, setClienteDocumento] = useState("");
  const [clienteTelefono, setClienteTelefono] = useState("");

  // Compra / referencia
  const [numeroNotaSistema, setNumeroNotaSistema] = useState("");
  const [fechaCompraOriginal, setFechaCompraOriginal] = useState("");
  const [nroNotaHistorica, setNroNotaHistorica] = useState("");
  const [sucursalVentaOriginal, setSucursalVentaOriginal] = useState("ALFA (Local T38)");
  const [excepcionFueraPlazo, setExcepcionFueraPlazo] = useState(false);

  // Ítem
  const [tipoItem, setTipoItem] = useState<"EQUIPO" | "COMPONENTE">("EQUIPO");
  const [serial, setSerial] = useState("");
  const [marcaModelo, setMarcaModelo] = useState("");
  const [descComponente, setDescComponente] = useState("");
  const [traeCargador, setTraeCargador] = useState(false);

  // Falla y estado físico
  const [fallaReportada, setFallaReportada] = useState("");
  const [estadoFisico, setEstadoFisico] = useState("");
  const [accesorios, setAccesorios] = useState("");

  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!abierto) return;
    if (!sucursalesProp || sucursalesProp.length === 0) {
      void solicitarApi<Sucursal[]>("/api/sucursales")
        .then((res) => setSucursalesLocales(Array.isArray(res) ? res : []))
        .catch(() => setSucursalesLocales([]));
    }
    void solicitarApi<ClienteResumen[]>("/api/clientes")
      .then((res) => setClientes(Array.isArray(res) ? res : []))
      .catch(() => setClientes([]));
  }, [abierto, sucursalesProp]);

  useEffect(() => {
    if (!abierto) return;
    if (!sucursalId && sucursales.length > 0) {
      const def =
        sucursales.find((s) => s.id === sucursalDefaultId) ||
        sucursales.find(
          (s) => s.estado === "ACTIVA" && s.nombre.toLowerCase().includes("alfa")
        ) ||
        sucursales.find((s) => s.estado === "ACTIVA") ||
        sucursales[0];
      if (def) setSucursalId(String(def.id));
    }
  }, [abierto, sucursales, sucursalDefaultId, sucursalId]);

  // Cálculo en vivo de días transcurridos (America/Caracas)
  const calculoVigencia = useMemo(() => {
    if (!fechaCompraOriginal) return null;
    const [anio, mes, dia] = fechaCompraOriginal.split("-").map(Number);
    if (!anio || !mes || !dia) return null;
    const ahoraCaracas = new Date(
      new Date().toLocaleString("en-US", { timeZone: "America/Caracas" })
    );
    const hoyCero = new Date(
      ahoraCaracas.getFullYear(),
      ahoraCaracas.getMonth(),
      ahoraCaracas.getDate()
    );
    const compra = new Date(anio, mes - 1, dia);
    const dias = Math.floor(
      (hoyCero.getTime() - compra.getTime()) / (1000 * 60 * 60 * 24)
    );
    return { dias, vigente: dias >= 0 && dias <= 180, futura: dias < 0 };
  }, [fechaCompraOriginal]);

  const clientesFiltrados = useMemo(() => {
    const q = busqCliente.trim().toLowerCase();
    if (!q) return clientes.slice(0, 40);
    return clientes
      .filter((c) =>
        `${c.nombre} ${c.documento || ""} ${c.telefono || ""}`
          .toLowerCase()
          .includes(q)
      )
      .slice(0, 40);
  }, [clientes, busqCliente]);

  if (!abierto) return null;

  const manejarGuardar = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    if (fallaReportada.trim().length < 3) {
      setError("Describe la falla reportada por el cliente (mínimo 3 caracteres).");
      return;
    }
    setGuardando(true);
    try {
      const esHistorica = modo === "HISTORICA";
      const payload: Record<string, unknown> = {
        sucursal_id: sucursalId ? Number(sucursalId) : null,
        es_venta_historica: esHistorica,
        tipo_item: tipoItem,
        trae_cargador: traeCargador,
        falla_declarada_cliente: fallaReportada.trim(),
        detalles_esteticos: estadoFisico.trim(),
        accesorios_otros: accesorios.trim(),
        condiciones_aceptadas: true,
      };

      if (modoCliente === "EXISTENTE" && clienteId) {
        payload.cliente_id = Number(clienteId);
      } else if (clienteNombre.trim()) {
        payload.cliente_nombre = clienteNombre.trim();
        payload.cliente_documento = clienteDocumento.trim();
        payload.cliente_telefono = clienteTelefono.trim();
      }

      if (esHistorica) {
        payload.fecha_compra_original = fechaCompraOriginal || null;
        payload.nro_nota_historica = nroNotaHistorica.trim() || null;
        payload.sucursal_venta_original = sucursalVentaOriginal.trim() || null;
        payload.excepcion_fuera_plazo = excepcionFueraPlazo;
        if (tipoItem === "EQUIPO") {
          payload.serial_historico = serial.trim().toUpperCase();
          payload.serial = serial.trim().toUpperCase();
          payload.marca_modelo_historico = marcaModelo.trim() || null;
          payload.modelo = marcaModelo.trim() || "Equipo Histórico";
        } else {
          payload.descripcion_componente_historico = descComponente.trim();
          payload.modelo = descComponente.trim().slice(0, 160) || "Componente Histórico";
          if (serial.trim()) {
            payload.serial_historico = serial.trim().toUpperCase();
            payload.serial = serial.trim().toUpperCase();
          }
        }
      } else {
        payload.numero_nota_venta = numeroNotaSistema.trim() || null;
        payload.serial = serial.trim().toUpperCase();
        payload.modelo =
          (tipoItem === "EQUIPO" ? marcaModelo.trim() : descComponente.trim()).slice(
            0,
            160
          ) || "Equipo en Garantía";
      }

      const creada = await solicitarApi<GarantiaCreadaResumen>("/api/garantias", {
        method: "POST",
        body: JSON.stringify(payload),
      });

      // Reset parcial
      setSerial("");
      setMarcaModelo("");
      setDescComponente("");
      setFallaReportada("");
      setEstadoFisico("");
      setAccesorios("");
      setNroNotaHistorica("");
      setNumeroNotaSistema("");
      setExcepcionFueraPlazo(false);

      await alCrear(
        `Garantía ${creada.codigo} registrada correctamente${
          esHistorica ? " (Histórica · sin alterar ventas ni comisiones)" : ""
        }.`,
        creada
      );
      alCerrar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar la garantía."
      );
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4 overflow-y-auto">
      <div className="bg-white rounded-2xl max-w-2xl w-full p-6 shadow-xl space-y-4 my-6">
        <div className="flex items-center justify-between gap-3">
          <div>
            <h3 className="text-lg font-black text-slate-900">Nueva Garantía</h3>
            <p className="text-xs text-slate-500">
              Registra garantías de ventas actuales o de ventas anteriores al sistema sin afectar ventas, caja ni comisiones.
            </p>
          </div>
          <button
            type="button"
            onClick={alCerrar}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Selector superior 2 opciones */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 p-1.5 rounded-xl bg-slate-100">
          <button
            type="button"
            onClick={() => setModo("SISTEMA")}
            className={`flex items-center justify-center gap-2 px-3 py-2.5 rounded-lg text-xs font-bold transition cursor-pointer ${
              modo === "SISTEMA"
                ? "bg-white text-slate-900 shadow-sm"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <ShieldCheck className="w-4 h-4 text-emerald-600" />
            1. Venta registrada en el sistema
          </button>
          <button
            type="button"
            onClick={() => setModo("HISTORICA")}
            className={`flex items-center justify-center gap-2 px-3 py-2.5 rounded-lg text-xs font-bold transition cursor-pointer ${
              modo === "HISTORICA"
                ? "bg-amber-600 text-white shadow-sm"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <History className="w-4 h-4" />
            2. Venta anterior al sistema (Histórica)
          </button>
        </div>

        {error && (
          <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
            {error}
          </div>
        )}

        <form onSubmit={manejarGuardar} className="space-y-4">
          {/* Sucursal de recepción y Cliente */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Sede que recibe la garantía
              </label>
              <select
                required
                value={sucursalId}
                onChange={(e) => setSucursalId(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
              >
                <option value="">Seleccionar sede...</option>
                {sucursales
                  .filter((s) => s.estado === "ACTIVA")
                  .map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.nombre}
                    </option>
                  ))}
              </select>
            </div>

            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Cliente
              </label>
              <div className="flex gap-1.5">
                <button
                  type="button"
                  onClick={() => setModoCliente("RAPIDO")}
                  className={`flex-1 py-2 rounded-xl text-xs font-bold border cursor-pointer ${
                    modoCliente === "RAPIDO"
                      ? "border-amber-600 bg-amber-50 text-amber-800"
                      : "border-slate-300 text-slate-600"
                  }`}
                >
                  Crear rápido
                </button>
                <button
                  type="button"
                  onClick={() => setModoCliente("EXISTENTE")}
                  className={`flex-1 py-2 rounded-xl text-xs font-bold border cursor-pointer ${
                    modoCliente === "EXISTENTE"
                      ? "border-amber-600 bg-amber-50 text-amber-800"
                      : "border-slate-300 text-slate-600"
                  }`}
                >
                  Buscar existente
                </button>
              </div>
            </div>
          </div>

          {modoCliente === "RAPIDO" ? (
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
              <input
                type="text"
                required={modo === "HISTORICA"}
                placeholder="Nombre del cliente *"
                value={clienteNombre}
                onChange={(e) => setClienteNombre(e.target.value)}
                className="px-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
              <input
                type="text"
                placeholder="Cédula / RIF (ej. V-18123456)"
                value={clienteDocumento}
                onChange={(e) => setClienteDocumento(e.target.value)}
                className="px-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
              <input
                type="text"
                placeholder="Teléfono (ej. 0414-5551234)"
                value={clienteTelefono}
                onChange={(e) => setClienteTelefono(e.target.value)}
                className="px-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <input
                type="text"
                placeholder="Filtrar cliente por nombre, cédula o teléfono..."
                value={busqCliente}
                onChange={(e) => setBusqCliente(e.target.value)}
                className="px-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
              <select
                value={clienteId}
                onChange={(e) => setClienteId(e.target.value)}
                className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
              >
                <option value="">Seleccionar cliente...</option>
                {clientesFiltrados.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.nombre} {c.documento ? `(${c.documento})` : ""}
                  </option>
                ))}
              </select>
            </div>
          )}

          {/* Datos de compra previa vs sistema */}
          {modo === "HISTORICA" ? (
            <div className="p-3.5 rounded-xl bg-amber-50/70 border border-amber-200 space-y-3">
              <p className="text-xs font-black text-amber-900 uppercase tracking-wide">
                Datos de Compra Previa (Garantía Histórica)
              </p>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Fecha de compra original *
                  </label>
                  <input
                    type="date"
                    required
                    value={fechaCompraOriginal}
                    onChange={(e) => setFechaCompraOriginal(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    N° Nota / Factura física
                  </label>
                  <input
                    type="text"
                    placeholder="Ej. NF-0842"
                    value={nroNotaHistorica}
                    onChange={(e) => setNroNotaHistorica(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Sede donde compró
                  </label>
                  <input
                    type="text"
                    placeholder="ALFA (Local T38) / INFOT (V30-V31)"
                    value={sucursalVentaOriginal}
                    onChange={(e) => setSucursalVentaOriginal(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  />
                </div>
              </div>

              {calculoVigencia && (
                <div
                  className={`flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-xl text-xs font-bold ${
                    calculoVigencia.futura
                      ? "bg-red-100 text-red-800 border border-red-200"
                      : calculoVigencia.vigente
                      ? "bg-emerald-100 text-emerald-800 border border-emerald-200"
                      : "bg-red-100 text-red-800 border border-red-200"
                  }`}
                >
                  <span className="inline-flex items-center gap-1.5">
                    {calculoVigencia.vigente ? (
                      <>
                        <CheckCircle2 className="w-4 h-4" />
                        Dentro de garantía — {calculoVigencia.dias} días (límite 180 días)
                      </>
                    ) : calculoVigencia.futura ? (
                      <>
                        <AlertTriangle className="w-4 h-4" />
                        La fecha de compra no puede ser futura.
                      </>
                    ) : (
                      <>
                        <AlertTriangle className="w-4 h-4" />
                        Fuera de 6 meses — {calculoVigencia.dias} días transcurridos
                      </>
                    )}
                  </span>

                  {!calculoVigencia.vigente &&
                    !calculoVigencia.futura &&
                    puedeAprobarExcepcion && (
                      <label className="inline-flex items-center gap-1.5 cursor-pointer bg-white px-2.5 py-1 rounded-lg border border-red-300 text-red-900">
                        <input
                          type="checkbox"
                          checked={excepcionFueraPlazo}
                          onChange={(e) => setExcepcionFueraPlazo(e.target.checked)}
                        />
                        Aprobar excepción fuera de plazo
                      </label>
                    )}
                </div>
              )}
            </div>
          ) : (
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                N° de Nota de Entrega en el sistema (opcional si busca por Serial)
              </label>
              <input
                type="text"
                placeholder="Ej. N-0018"
                value={numeroNotaSistema}
                onChange={(e) => setNumeroNotaSistema(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
            </div>
          )}

          {/* Selector Equipo vs Componente */}
          <div className="space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label className="text-xs font-bold text-slate-700">
                Tipo de Ítem en Garantía
              </label>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => setTipoItem("EQUIPO")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold border cursor-pointer ${
                    tipoItem === "EQUIPO"
                      ? "bg-[#003566] text-white border-[#003566]"
                      : "bg-white text-slate-700 border-slate-300"
                  }`}
                >
                  Equipo (Laptop)
                </button>
                <button
                  type="button"
                  onClick={() => setTipoItem("COMPONENTE")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold border cursor-pointer ${
                    tipoItem === "COMPONENTE"
                      ? "bg-[#003566] text-white border-[#003566]"
                      : "bg-white text-slate-700 border-slate-300"
                  }`}
                >
                  Componente / Accesorio
                </button>
              </div>
            </div>

            {tipoItem === "EQUIPO" ? (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                <input
                  type="text"
                  required={modo === "HISTORICA"}
                  placeholder="Serial del equipo * (se normaliza en MAYÚSCULAS)"
                  value={serial}
                  onChange={(e) => setSerial(e.target.value.toUpperCase())}
                  className="px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono uppercase"
                />
                <input
                  type="text"
                  required
                  placeholder="Marca y Modelo * (ej. Dell Latitude 5420)"
                  value={marcaModelo}
                  onChange={(e) => setMarcaModelo(e.target.value)}
                  className="px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                <input
                  type="text"
                  required
                  placeholder="Descripción del componente / accesorio *"
                  value={descComponente}
                  onChange={(e) => setDescComponente(e.target.value)}
                  className="px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
                <input
                  type="text"
                  placeholder="SKU o código (opcional)"
                  value={serial}
                  onChange={(e) => setSerial(e.target.value.toUpperCase())}
                  className="px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono uppercase"
                />
              </div>
            )}

            <label className="inline-flex items-center gap-2 text-xs font-bold text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={traeCargador}
                onChange={(e) => setTraeCargador(e.target.checked)}
                className="w-4 h-4 accent-amber-600"
              />
              ¿Trae cargador?
            </label>
          </div>

          {/* Falla reportada y observaciones */}
          <div className="space-y-2.5">
            <textarea
              required
              rows={2}
              placeholder="Falla reportada por el cliente *"
              value={fallaReportada}
              onChange={(e) => setFallaReportada(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
            />
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <input
                type="text"
                placeholder="Observaciones físicas (rayones, golpes, etc.)"
                value={estadoFisico}
                onChange={(e) => setEstadoFisico(e.target.value)}
                className="px-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
              <input
                type="text"
                placeholder="Otros accesorios recibidos (funda, mouse...)"
                value={accesorios}
                onChange={(e) => setAccesorios(e.target.value)}
                className="px-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
            </div>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={alCerrar}
              className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={guardando}
              className="px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-sm font-bold disabled:opacity-50 cursor-pointer"
            >
              {guardando ? "Registrando..." : "Registrar Garantía"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
