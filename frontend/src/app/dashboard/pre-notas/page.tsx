"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Camera,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  Edit3,
  ExternalLink,
  Eye,
  FileText,
  History,
  Plus,
  RefreshCw,
  Repeat2,
  RotateCcw,
  Search,
  ShieldCheck,
  Trash2,
  X,
  XCircle,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { ErrorApi, URL_BASE_API, abrirPdfEnPestanaApi, obtenerToken, solicitarApi } from "@/servicios/api";

interface SucursalItem {
  id: number;
  nombre: string;
  estado?: string;
}

interface CatalogoModelo {
  marca: string;
  modelo: string;
  etiqueta: string;
  procesador: string;
  configuracion: string;
  precio_lista_usd: number;
  stock_disponible: number;
}

interface HistorialItem {
  id: number;
  evento: string;
  usuario_nombre: string;
  rol: string;
  campo_modificado: string | null;
  valor_anterior: string | null;
  valor_nuevo: string | null;
  motivo: string | null;
  timestamp: string | null;
}

interface MetodoPosItem {
  id: number;
  nombre_pos: string;
  moneda: string;
}

interface PagoEstimadoForm {
  instrumento_id: string;
  metodo: string;
  monto_usd: string;
  referencia: string;
}

interface PagoEstimadoPreNota {
  instrumento_id: number | null;
  metodo: string;
  monto_usd: number;
  referencia: string;
}

interface PreNotaLineaItem {
  id: number | null;
  orden: number;
  modelo_ofrecido_original: string;
  modelo_ofrecido_actual: string;
  cantidad: number;
  precio_unitario_original_usd: number;
  precio_unitario_actual_usd: number;
  subtotal_usd: number;
  detalle_expansion: string;
}

interface ItemFormRow {
  modelo_ofrecido: string;
  cantidad: string;
  precio_unitario_usd: string;
  detalle_expansion: string;
}

interface PreNotaItem {
  id: number;
  codigo: string;
  asesor_online_id: number;
  asesor_online_nombre: string;
  sucursal_destino_id: number;
  sucursal_destino_nombre: string;
  fue_reasignada?: boolean;
  ultima_reasignacion?: {
    desde: string;
    hacia: string;
    motivo: string;
    usuario_nombre: string;
    timestamp: string | null;
  } | null;
  origen_venta?: "LEAD" | "PASILLO";
  cliente_nombre: string;
  cliente_cedula: string;
  cliente_telefono: string;
  tiene_foto_cedula: boolean;
  foto_cedula_firmada_url: string | null;
  tiene_foto_comprobante?: boolean;
  foto_comprobante_firmada_url?: string | null;
  modelo_ofrecido_original: string;
  precio_ofrecido_original_usd: number;
  observaciones_online_original: string;
  modelo_ofrecido_actual: string;
  precio_ofrecido_actual_usd: number;
  cantidad_equipos_total?: number;
  items?: PreNotaLineaItem[];
  forma_pago_estimada: string;
  pagos_estimados?: PagoEstimadoPreNota[];
  usa_cashea?: boolean;
  numero_orden_cashea?: string;
  metodo_entrega?: string;
  datos_entrega?: Record<string, string> | null;
  observaciones_online: string;
  estado: string;
  vence_en: string | null;
  segundos_restantes: number;
  venta_id: number | null;
  asesor_tienda_nombre: string | null;
  motivo_cambio_tienda: string | null;
  tiene_diferencia_vs_prenota: boolean;
  hubo_edicion_online: boolean;
  created_at: string | null;
  venta_final?: {
    venta_id: number;
    numero_venta: string;
    fecha: string | null;
    origen_venta: string;
    total_promo_usd: number;
    equipos: { serial: string; modelo: string; precio_promo_usd: number }[];
  };
  historial?: HistorialItem[];
}

const fmtUsd = (v: number | null | undefined) =>
  v === null || v === undefined
    ? "—"
    : `$${Number(v).toLocaleString("en-US", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      })}`;

function fmtVencimientoWa(iso: string | null | undefined): string {
  if (!iso) return "48 horas";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const dd = String(d.getDate()).padStart(2, "0");
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const yyyy = d.getFullYear();
  const hh = String(d.getHours()).padStart(2, "0");
  const min = String(d.getMinutes()).padStart(2, "0");
  return `${dd}/${mm}/${yyyy} ${hh}:${min}`;
}

function formatearWhatsAppPreNota(
  pn: PreNotaItem,
  reasig?: { desde: string; hacia: string; motivo: string } | null
): string {
  const esPasillo = pn.origen_venta === "PASILLO";
  const etiquetaAsesor = esPasillo ? "Asesor (Pasillo)" : "Asesor Online (Lead)";
  const cedulaExtra = pn.tiene_foto_cedula ? " *(Foto cargada en sistema ✅)*" : "";

  const pagos = Array.isArray(pn.pagos_estimados) ? pn.pagos_estimados : [];
  let formaPago = (pn.forma_pago_estimada || "").trim();
  if (!formaPago) {
    if (pn.usa_cashea) {
      formaPago = pn.numero_orden_cashea
        ? `Cashea (Orden ${pn.numero_orden_cashea})`
        : "Cashea";
    } else if (pagos.length > 1) {
      formaPago = "Mixto";
    } else if (pagos.length === 1) {
      formaPago = pagos[0].metodo || "Contado";
    } else {
      formaPago = "Contado";
    }
  } else if (pn.usa_cashea && pn.numero_orden_cashea && !formaPago.includes(pn.numero_orden_cashea)) {
    formaPago = `${formaPago} (Orden ${pn.numero_orden_cashea})`;
  }

  const mEntRaw = (pn.metodo_entrega || "Tienda").trim().toUpperCase();
  const de = pn.datos_entrega || {};
  let tipoEntrega = "Retiro en Tienda";
  let detalleEntrega = "Retira directo en mostrador";
  if (mEntRaw === "DELIVERY") {
    tipoEntrega = "Delivery";
    const partes = [
      de.direccion,
      de.zona_municipio,
      de.punto_referencia ? `Ref: ${de.punto_referencia}` : "",
      de.horario_instrucciones ? `Horario: ${de.horario_instrucciones}` : "",
    ].filter(Boolean);
    detalleEntrega = partes.join(" · ") || "Delivery coordinado con cliente";
  } else if (mEntRaw === "ENVIO" || mEntRaw === "ENVÍO") {
    tipoEntrega = "Envío Nacional";
    const partes = [
      de.empresa_envio,
      de.estado_ciudad,
      de.agencia_oficina ? `Agencia: ${de.agencia_oficina}` : "",
      de.modalidad,
    ].filter(Boolean);
    detalleEntrega = partes.join(" · ") || "Envío nacional por agencia";
  }

  const tienePagoReportado = pagos.length > 0 || Boolean(pn.tiene_foto_comprobante);
  const estadoPago = tienePagoReportado ? "Por verificar en caja" : "Sin pago previo";
  const resumenPagos =
    pagos.length > 0
      ? pagos
          .map(
            (p) =>
              `$${Number(p.monto_usd || 0).toFixed(2)} — ${p.metodo || "Pago"}${
                p.referencia ? ` — Ref: ${p.referencia}` : ""
              }`
          )
          .join(" | ")
      : "N/A";
  const captureExtra = pn.tiene_foto_comprobante ? " *(Capture en sistema ✅)*" : "";
  const obs = (pn.observaciones_online || "").trim() || "Sin observaciones";

  const encabezado = reasig
    ? [
        `🔄 *PRE-NOTA REASIGNADA* — Desde *${reasig.desde}* → *${reasig.hacia}*`,
        `📌 *Motivo:* ${reasig.motivo}`,
      ]
    : ["📋 *NUEVA PRE-NOTA CARGADA — ALFA IMPORTACIONES*"];

  const itemsPn: PreNotaLineaItem[] =
    Array.isArray(pn.items) && pn.items.length > 0
      ? pn.items
      : [
          {
            id: null,
            orden: 1,
            modelo_ofrecido_original: pn.modelo_ofrecido_original || "",
            modelo_ofrecido_actual: pn.modelo_ofrecido_actual || pn.modelo_ofrecido_original || "N/A",
            cantidad: 1,
            precio_unitario_original_usd: Number(pn.precio_ofrecido_original_usd || 0),
            precio_unitario_actual_usd: Number(pn.precio_ofrecido_actual_usd || 0),
            subtotal_usd: Number(pn.precio_ofrecido_actual_usd || 0),
            detalle_expansion: "",
          },
        ];
  const totalEquiposWa =
    pn.cantidad_equipos_total ?? itemsPn.reduce((acc, it) => acc + Math.max(1, Number(it.cantidad || 1)), 0);
  const lineasEquiposWa = itemsPn.map((it, idx) => {
    const exp = (it.detalle_expansion || "").trim();
    const etiqueta = exp ? `${it.modelo_ofrecido_actual} (${exp})` : it.modelo_ofrecido_actual;
    const cant = Math.max(1, Number(it.cantidad || 1));
    const unit = Number(it.precio_unitario_actual_usd || 0).toFixed(2);
    const sub = Number(it.subtotal_usd || cant * Number(it.precio_unitario_actual_usd || 0)).toFixed(2);
    return `${idx + 1}. ${cant}x ${etiqueta} — $${unit} c/u (Subtotal: $${sub})`;
  });

  return [
    ...encabezado,
    "━━━━━━━━━━━━━━━━━━━━",
    `🔖 *Código:* ${pn.codigo}`,
    `🏪 *Tienda Destino:* ${pn.sucursal_destino_nombre || "Tienda"}`,
    `👤 *${etiquetaAsesor}:* ${pn.asesor_online_nombre || "Asesor"}`,
    `⏳ *Vigencia:* 48 horas (Vence: ${fmtVencimientoWa(pn.vence_en)})`,
    "",
    "*DATOS DEL CLIENTE*",
    `• *Nombre:* ${pn.cliente_nombre || "N/A"}`,
    `• *Cédula:* ${pn.cliente_cedula || "N/A"}${cedulaExtra}`,
    `• *Teléfono:* ${pn.cliente_telefono || "N/A"}`,
    "",
    `*EQUIPOS Y OFERTA (Total: ${totalEquiposWa} ${totalEquiposWa === 1 ? "equipo" : "equipos"})*`,
    ...lineasEquiposWa,
    `• *Total General:* $${Number(pn.precio_ofrecido_actual_usd || 0).toFixed(2)}`,
    `• *Forma de Pago:* ${formaPago}`,
    "",
    "*MODALIDAD DE ENTREGA*",
    `• *Tipo:* ${tipoEntrega}`,
    `• *Detalle:* ${detalleEntrega}`,
    "",
    "*PAGO REPORTADO (Si aplica)*",
    `• *Estado:* ${estadoPago}`,
    `• *Monto y Ref:* ${resumenPagos}${captureExtra}`,
    "",
    "📝 *Observaciones / Promesas al cliente:*",
    obs,
    "━━━━━━━━━━━━━━━━━━━━",
    "⚠️ _Cargar en POS usando el código de Pre-Nota y asignar el Serial físico al entregar._",
  ].join("\n");
}

const fmtRestante = (seg: number) => {
  if (seg <= 0) return "Vencida";
  const h = Math.floor(seg / 3600);
  const m = Math.floor((seg % 3600) / 60);
  return `${h}h ${m}m`;
};

const ROLES_AUDITORIA = new Set([
  "DIRECCION",
  "ADMINISTRACION",
  "DIRECTOR",
  "LIDER_VENTAS",
  "LIDER",
]);

export default function PaginaPreNotasVenta() {
  const { usuario } = usarSesion();
  const puedeAuditar = usuario ? ROLES_AUDITORIA.has(usuario.rol) : false;

  const [vista, setVista] = useState<"MIAS" | "AUDITORIA">("MIAS");
  const [sucursales, setSucursales] = useState<SucursalItem[]>([]);
  const [catalogo, setCatalogo] = useState<CatalogoModelo[]>([]);
  const [metodosPos, setMetodosPos] = useState<MetodoPosItem[]>([]);
  const [misPreNotas, setMisPreNotas] = useState<PreNotaItem[]>([]);
  const [auditoriaItems, setAuditoriaItems] = useState<PreNotaItem[]>([]);
  const [kpisAud, setKpisAud] = useState({
    pendientes: 0,
    completadas: 0,
    vencidas: 0,
    con_diferencias: 0,
  });

  const [filtroEstado, setFiltroEstado] = useState("");
  const [soloDiferencias, setSoloDiferencias] = useState(false);
  const [buscarAud, setBuscarAud] = useState("");
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mensaje, setMensaje] = useState<string | null>(null);

  // Formulario nueva Pre-Nota
  const [clienteNombre, setClienteNombre] = useState("");
  const [clienteCedula, setClienteCedula] = useState("");
  const [clienteTelefono, setClienteTelefono] = useState("");
  const [sucursalDestinoId, setSucursalDestinoId] = useState<number>(0);
  const [origenVenta, setOrigenVenta] = useState<"LEAD" | "PASILLO">("LEAD");
  const [itemsForm, setItemsForm] = useState<ItemFormRow[]>([
    { modelo_ofrecido: "", cantidad: "1", precio_unitario_usd: "", detalle_expansion: "" },
  ]);
  const [formaPagoEst, setFormaPagoEst] = useState("Efectivo USD / Zelle");
  const [pagosEst, setPagosEst] = useState<PagoEstimadoForm[]>([
    { instrumento_id: "", metodo: "Efectivo USD", monto_usd: "", referencia: "" },
  ]);
  const [numeroOrdenCashea, setNumeroOrdenCashea] = useState("");
  const [metodoEntrega, setMetodoEntrega] = useState("Tienda");
  // Planilla Delivery
  const [delNombre, setDelNombre] = useState("");
  const [delTelefono, setDelTelefono] = useState("");
  const [delDireccion, setDelDireccion] = useState("");
  const [delReferencia, setDelReferencia] = useState("");
  const [delZona, setDelZona] = useState("");
  const [delHorario, setDelHorario] = useState("");
  // Planilla Envío Nacional
  const [envDestinatario, setEnvDestinatario] = useState("");
  const [envCedula, setEnvCedula] = useState("");
  const [envTelefono, setEnvTelefono] = useState("");
  const [envEmpresa, setEnvEmpresa] = useState("MRW");
  const [envEmpresaOtra, setEnvEmpresaOtra] = useState("");
  const [envEstadoCiudad, setEnvEstadoCiudad] = useState("");
  const [envAgencia, setEnvAgencia] = useState("");
  const [envDireccionOficina, setEnvDireccionOficina] = useState("");
  const [envModalidad, setEnvModalidad] = useState("Cobro en destino");
  const [tasaBcv, setTasaBcv] = useState<number>(0);
  const [recargoPct, setRecargoPct] = useState<number>(0);
  const [observaciones, setObservaciones] = useState("");
  const [fotoFile, setFotoFile] = useState<File | null>(null);

  // Pre-carga desde el Cotizador de Stock (?nueva=1&modelo=...&precio=...&sucursal_id=...&obs=...)
  useEffect(() => {
    if (typeof window === "undefined") return;
    const sp = new URLSearchParams(window.location.search);
    if (sp.get("nueva") !== "1") return;
    const mod = sp.get("modelo");
    const prec = sp.get("precio");
    const sucId = sp.get("sucursal_id");
    const obs = sp.get("obs");
    if (mod || prec) {
      setItemsForm([
        {
          modelo_ofrecido: mod || "",
          cantidad: "1",
          precio_unitario_usd: prec || "",
          detalle_expansion: "",
        },
      ]);
    }
    if (sucId && Number(sucId) > 0) setSucursalDestinoId(Number(sucId));
    if (obs) setObservaciones(obs);
    setVista("MIAS");
  }, []);
  const [fotoPreview, setFotoPreview] = useState<string | null>(null);
  const [compFile, setCompFile] = useState<File | null>(null);
  const [compPreview, setCompPreview] = useState<string | null>(null);
  const [creando, setCreando] = useState(false);

  // Modales
  const [pnEditar, setPnEditar] = useState<PreNotaItem | null>(null);
  const [edItems, setEdItems] = useState<ItemFormRow[]>([
    { modelo_ofrecido: "", cantidad: "1", precio_unitario_usd: "", detalle_expansion: "" },
  ]);
  const [edOrigenVenta, setEdOrigenVenta] = useState<"LEAD" | "PASILLO">("LEAD");
  const [edNroCashea, setEdNroCashea] = useState("");
  const [edObs, setEdObs] = useState("");
  const [edMotivo, setEdMotivo] = useState("");

  const [pnHistorial, setPnHistorial] = useState<PreNotaItem | null>(null);
  const [fotoAmpliada, setFotoAmpliada] = useState<{ url: string; titulo: string } | null>(null);

  const cargarTodo = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const [sucs, cat, mias, mets, tasaResp] = await Promise.all([
        solicitarApi<SucursalItem[]>("/api/sucursales"),
        solicitarApi<{ items: CatalogoModelo[] }>("/api/pre-notas/catalogo-disponible"),
        solicitarApi<{ items: PreNotaItem[] }>("/api/pre-notas/mias"),
        solicitarApi<MetodoPosItem[]>("/api/pos/metodos-pago").catch(() => [] as MetodoPosItem[]),
        solicitarApi<{ tasa_bcv?: number; recargo_porcentaje?: number }>("/api/tasas/hoy").catch(() => null),
      ]);
      setMetodosPos(Array.isArray(mets) ? mets : []);
      if (tasaResp) {
        setTasaBcv(Number(tasaResp.tasa_bcv || 0));
        setRecargoPct(Number(tasaResp.recargo_porcentaje || 0));
      }
      const sucsActivas = (sucs || []).filter((s) => s.estado !== "CERRADA");
      setSucursales(sucsActivas);
      if (sucsActivas.length > 0 && !sucursalDestinoId) {
        const tienda = sucsActivas.find((s) => s.nombre.toLowerCase().includes("local")) || sucsActivas[0];
        setSucursalDestinoId(tienda.id);
      }
      setCatalogo(cat.items || []);
      setMisPreNotas(mias.items || []);

      if (puedeAuditar) {
        const params = new URLSearchParams();
        if (filtroEstado) params.set("estado", filtroEstado);
        if (soloDiferencias) params.set("solo_con_diferencias", "true");
        if (buscarAud.trim()) params.set("buscar", buscarAud.trim());
        const aud = await solicitarApi<{
          kpis: { pendientes: number; completadas: number; vencidas: number; con_diferencias: number };
          items: PreNotaItem[];
        }>(`/api/pre-notas/auditoria${params.toString() ? `?${params.toString()}` : ""}`);
        setAuditoriaItems(aud.items || []);
        setKpisAud(aud.kpis || { pendientes: 0, completadas: 0, vencidas: 0, con_diferencias: 0 });
      }
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cargando Pre-Notas.");
    } finally {
      setCargando(false);
    }
  }, [puedeAuditar, filtroEstado, soloDiferencias, buscarAud, sucursalDestinoId]);

  useEffect(() => {
    void cargarTodo();
  }, [cargarTodo]);

  const esPagoCashea = useCallback((pg: PagoEstimadoForm) => {
    return (pg.metodo || "").toLowerCase().includes("cashea");
  }, []);

  const metodoCasheaPos = useMemo(
    () => metodosPos.find((m) => (m.nombre_pos || "").toLowerCase().includes("cashea")) || null,
    [metodosPos]
  );

  const indiceCashea = useMemo(
    () => pagosEst.findIndex((p) => esPagoCashea(p)),
    [pagosEst, esPagoCashea]
  );
  const usaCasheaForm = indiceCashea >= 0;

  const totalEquiposForm = itemsForm.reduce(
    (acc, it) => acc + Math.max(0, Math.floor(Number(it.cantidad) || 0)),
    0
  );
  const totalGeneralForm = itemsForm.reduce(
    (acc, it) =>
      acc +
      Math.max(0, Math.floor(Number(it.cantidad) || 0)) *
        Math.max(0, Number(it.precio_unitario_usd) || 0),
    0
  );
  const precioPromoNum = totalGeneralForm;
  const precioRegularCasheaUsd = useMemo(() => {
    if (!usaCasheaForm || precioPromoNum <= 0) return 0;
    return Number((precioPromoNum * (1 + recargoPct / 100)).toFixed(2));
  }, [usaCasheaForm, precioPromoNum, recargoPct]);

  const inicialesCasheaUsd = useMemo(() => {
    if (!usaCasheaForm) return 0;
    return Number(
      pagosEst
        .reduce((acc, p) => (esPagoCashea(p) ? acc : acc + (Number(p.monto_usd) || 0)), 0)
        .toFixed(2)
    );
  }, [usaCasheaForm, pagosEst, esPagoCashea]);

  const casheaFinanciadoAutoUsd = useMemo(() => {
    if (!usaCasheaForm || precioRegularCasheaUsd <= 0) return 0;
    return Math.max(0, Number((precioRegularCasheaUsd - inicialesCasheaUsd).toFixed(2)));
  }, [usaCasheaForm, precioRegularCasheaUsd, inicialesCasheaUsd]);

  const casheaFinanciadoAutoBs = useMemo(() => {
    if (!usaCasheaForm || tasaBcv <= 0) return null;
    return Number((casheaFinanciadoAutoUsd * tasaBcv).toFixed(2));
  }, [usaCasheaForm, tasaBcv, casheaFinanciadoAutoUsd]);

  // Recalcular automáticamente la fila de Cashea igual que en Nueva Venta (POS)
  useEffect(() => {
    if (indiceCashea < 0) return;
    const montoStr = precioRegularCasheaUsd > 0 ? casheaFinanciadoAutoUsd.toFixed(2) : "";
    setPagosEst((prev) => {
      const idx = prev.findIndex((p) => (p.metodo || "").toLowerCase().includes("cashea"));
      if (idx < 0 || prev[idx].monto_usd === montoStr) return prev;
      const copia = [...prev];
      copia[idx] = { ...copia[idx], monto_usd: montoStr };
      return copia;
    });
  }, [indiceCashea, precioRegularCasheaUsd, casheaFinanciadoAutoUsd]);

  const alternarCasheaForm = () => {
    if (usaCasheaForm) {
      setPagosEst((prev) => {
        const filtrados = prev.filter((p) => !(p.metodo || "").toLowerCase().includes("cashea"));
        return filtrados.length > 0
          ? filtrados
          : [{ instrumento_id: "", metodo: "Efectivo USD", monto_usd: "", referencia: "" }];
      });
      setNumeroOrdenCashea("");
    } else {
      const filaCashea: PagoEstimadoForm = {
        instrumento_id: metodoCasheaPos ? String(metodoCasheaPos.id) : "",
        metodo: metodoCasheaPos ? metodoCasheaPos.nombre_pos : "Cashea",
        monto_usd: "",
        referencia: "",
      };
      setPagosEst((prev) => [...prev, filaCashea]);
    }
  };

  const manejarCrearPreNota = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!sucursalDestinoId) {
      setError("Selecciona la tienda destino.");
      return;
    }
    setCreando(true);
    setError(null);
    setMensaje(null);
    try {
      const pagosValidos = pagosEst
        .filter((p) => p.metodo.trim() && Number(p.monto_usd) > 0)
        .map((p) => ({
          instrumento_id: p.instrumento_id ? Number(p.instrumento_id) : null,
          metodo: p.metodo.trim(),
          monto_usd: Number(p.monto_usd),
          referencia: p.referencia.trim(),
        }));

      const datosEntregaPayload =
        metodoEntrega === "DELIVERY"
          ? {
              nombre_recibe: (delNombre || clienteNombre).trim(),
              telefono: (delTelefono || clienteTelefono).trim(),
              direccion: delDireccion.trim(),
              punto_referencia: delReferencia.trim(),
              zona_municipio: delZona.trim(),
              horario_instrucciones: delHorario.trim(),
            }
          : metodoEntrega === "ENVIO"
            ? {
                destinatario: (envDestinatario || clienteNombre).trim(),
                cedula: (envCedula || clienteCedula).trim(),
                telefono: (envTelefono || clienteTelefono).trim(),
                empresa_envio:
                  envEmpresa === "Otra"
                    ? envEmpresaOtra.trim() || "Otra"
                    : envEmpresa,
                estado_ciudad: envEstadoCiudad.trim(),
                agencia_oficina: envAgencia.trim(),
                direccion_oficina: envDireccionOficina.trim(),
                modalidad: envModalidad,
              }
            : null;

      const itemsValidos = itemsForm
        .map((it) => ({
          modelo_ofrecido: it.modelo_ofrecido.trim(),
          cantidad: Math.max(1, Math.floor(Number(it.cantidad) || 1)),
          precio_unitario_usd: Number(it.precio_unitario_usd),
          detalle_expansion: it.detalle_expansion.trim(),
        }))
        .filter((it) => it.modelo_ofrecido.length >= 2 && it.precio_unitario_usd > 0);

      if (itemsValidos.length === 0) {
        setError("Agrega al menos 1 equipo válido con modelo y precio mayor a $0.");
        setCreando(false);
        return;
      }

      const creada = await solicitarApi<PreNotaItem>("/api/pre-notas", {
        method: "POST",
        body: JSON.stringify({
          sucursal_destino_id: Number(sucursalDestinoId),
          origen_venta: origenVenta,
          cliente_nombre: clienteNombre.trim(),
          cliente_cedula: clienteCedula.trim(),
          cliente_telefono: clienteTelefono.trim(),
          items: itemsValidos,
          forma_pago_estimada: formaPagoEst.trim(),
          pagos_estimados: pagosValidos,
          usa_cashea: usaCasheaForm,
          numero_orden_cashea: usaCasheaForm ? numeroOrdenCashea.trim().toUpperCase() : "",
          metodo_entrega: metodoEntrega,
          datos_entrega: datosEntregaPayload,
          observaciones_online: observaciones.trim(),
        }),
      });

      let fotoCedulaOk = Boolean(creada.tiene_foto_cedula);
      if (fotoFile) {
        const token = obtenerToken();
        const fd = new FormData();
        fd.append("archivo", fotoFile);
        const rFoto = await fetch(`${URL_BASE_API}/api/pre-notas/${creada.id}/foto-cedula`, {
          method: "POST",
          headers: token ? { Authorization: `Bearer ${token}` } : {},
          body: fd,
        });
        if (rFoto.ok) {
          fotoCedulaOk = true;
        } else {
          setError("Pre-Nota creada, pero hubo un problema subiendo la foto de cédula.");
        }
      }

      let fotoCompOk = Boolean(creada.tiene_foto_comprobante);
      if (compFile) {
        const token = obtenerToken();
        const fdComp = new FormData();
        fdComp.append("archivo", compFile);
        const rComp = await fetch(`${URL_BASE_API}/api/pre-notas/${creada.id}/foto-comprobante`, {
          method: "POST",
          headers: token ? { Authorization: `Bearer ${token}` } : {},
          body: fdComp,
        });
        if (rComp.ok) {
          fotoCompOk = true;
        } else {
          setError("Pre-Nota creada, pero hubo un problema subiendo el comprobante de pago.");
        }
      }

      const creadaFinal: PreNotaItem = {
        ...creada,
        tiene_foto_cedula: fotoCedulaOk,
        tiene_foto_comprobante: fotoCompOk,
      };
      setMensaje(`Pre-Nota ${creada.codigo} creada (vigente por 48 horas).`);
      setCopiadoModalWa(false);
      setPnConfirmWa({ pn: creadaFinal, titulo: `Pre-Nota ${creada.codigo} creada con éxito` });
      setClienteNombre("");
      setClienteCedula("");
      setClienteTelefono("");
      setItemsForm([
        { modelo_ofrecido: "", cantidad: "1", precio_unitario_usd: "", detalle_expansion: "" },
      ]);
      setPagosEst([{ instrumento_id: "", metodo: "Efectivo USD", monto_usd: "", referencia: "" }]);
      setNumeroOrdenCashea("");
      setMetodoEntrega("Tienda");
      setDelNombre("");
      setDelTelefono("");
      setDelDireccion("");
      setDelReferencia("");
      setDelZona("");
      setDelHorario("");
      setEnvDestinatario("");
      setEnvCedula("");
      setEnvTelefono("");
      setEnvEmpresa("MRW");
      setEnvEmpresaOtra("");
      setEnvEstadoCiudad("");
      setEnvAgencia("");
      setEnvDireccionOficina("");
      setEnvModalidad("Cobro en destino");
      setObservaciones("");
      setFotoFile(null);
      setFotoPreview(null);
      setCompFile(null);
      setCompPreview(null);
      await cargarTodo();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo crear la Pre-Nota.");
    } finally {
      setCreando(false);
    }
  };

  const abrirEditar = (pn: PreNotaItem) => {
    setPnEditar(pn);
    const baseItems: ItemFormRow[] =
      Array.isArray(pn.items) && pn.items.length > 0
        ? pn.items.map((it) => ({
            modelo_ofrecido: it.modelo_ofrecido_actual,
            cantidad: String(it.cantidad || 1),
            precio_unitario_usd: String(it.precio_unitario_actual_usd),
            detalle_expansion: it.detalle_expansion || "",
          }))
        : [
            {
              modelo_ofrecido: pn.modelo_ofrecido_actual,
              cantidad: "1",
              precio_unitario_usd: String(pn.precio_ofrecido_actual_usd),
              detalle_expansion: "",
            },
          ];
    setEdItems(baseItems);
    setEdOrigenVenta(pn.origen_venta === "PASILLO" ? "PASILLO" : "LEAD");
    setEdNroCashea(pn.numero_orden_cashea || "");
    setEdObs(pn.observaciones_online || "");
    setEdMotivo("");
  };

  const guardarEdicion = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!pnEditar) return;
    setError(null);
    const itemsEditValidos = edItems
      .map((it) => ({
        modelo_ofrecido: it.modelo_ofrecido.trim(),
        cantidad: Math.max(1, Math.floor(Number(it.cantidad) || 1)),
        precio_unitario_usd: Number(it.precio_unitario_usd),
        detalle_expansion: it.detalle_expansion.trim(),
      }))
      .filter((it) => it.modelo_ofrecido.length >= 2 && it.precio_unitario_usd > 0);
    if (itemsEditValidos.length === 0) {
      setError("La Pre-Nota debe tener al menos 1 equipo válido.");
      return;
    }
    try {
      const actualizada = await solicitarApi<PreNotaItem>(`/api/pre-notas/${pnEditar.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          items: itemsEditValidos,
          origen_venta: edOrigenVenta,
          numero_orden_cashea: edNroCashea.trim().toUpperCase(),
          observaciones_online: edObs.trim(),
          motivo: edMotivo.trim(),
        }),
      });
      setMensaje(`Pre-Nota ${pnEditar.codigo} actualizada (oferta original intacta en historial).`);
      setPnEditar(null);
      setCopiadoModalWa(false);
      setPnConfirmWa({
        pn: actualizada,
        titulo: `Pre-Nota ${actualizada.codigo} actualizada`,
      });
      await cargarTodo();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo actualizar la Pre-Nota.");
    }
  };

  const cambiarVigencia = async (pn: PreNotaItem, accion: "VENCER" | "REACTIVAR") => {
    const label = accion === "VENCER" ? "vencer manualmente" : "reactivar (+48h)";
    const motivo = window.prompt(`Motivo obligatorio para ${label} la Pre-Nota ${pn.codigo}:`, "");
    if (!motivo || motivo.trim().length < 3) return;
    setError(null);
    try {
      await solicitarApi(`/api/pre-notas/${pn.id}/vigencia`, {
        method: "PATCH",
        body: JSON.stringify({ accion, motivo: motivo.trim() }),
      });
      setMensaje(`Pre-Nota ${pn.codigo}: ${accion === "VENCER" ? "vencida manualmente" : "reactivada por +48 horas"}.`);
      await cargarTodo();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cambiando vigencia.");
    }
  };

  const [pnCopiadaId, setPnCopiadaId] = useState<number | null>(null);
  const [pnConfirmWa, setPnConfirmWa] = useState<{
    pn: PreNotaItem;
    titulo: string;
    reasig?: { desde: string; hacia: string; motivo: string } | null;
  } | null>(null);
  const [copiadoModalWa, setCopiadoModalWa] = useState(false);

  // Modal Reasignar Tienda
  const [pnReasignar, setPnReasignar] = useState<PreNotaItem | null>(null);
  const [reasigSucId, setReasigSucId] = useState<string>("");
  const [reasigMotivo, setReasigMotivo] = useState<
    "SIN_STOCK_EN_TIENDA" | "EQUIPO_MALAS_CONDICIONES" | "SOLICITUD_CLIENTE" | "OTRO"
  >("SIN_STOCK_EN_TIENDA");
  const [reasigObs, setReasigObs] = useState("");
  const [reasignando, setReasignando] = useState(false);

  const abrirReasignar = (pn: PreNotaItem) => {
    setPnReasignar(pn);
    const otra = sucursales.find((s) => s.id !== pn.sucursal_destino_id);
    setReasigSucId(otra ? String(otra.id) : "");
    setReasigMotivo("SIN_STOCK_EN_TIENDA");
    setReasigObs("");
  };

  const confirmarReasignacion = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!pnReasignar || !reasigSucId) return;
    setError(null);
    setReasignando(true);
    try {
      const resp = await solicitarApi<
        PreNotaItem & { sucursal_anterior_nombre?: string; motivo_reasignacion_texto?: string }
      >(`/api/pre-notas/${pnReasignar.id}/reasignar-tienda`, {
        method: "PATCH",
        body: JSON.stringify({
          nueva_sucursal_id: Number(reasigSucId),
          motivo_reasignacion: reasigMotivo,
          observacion: reasigObs.trim(),
        }),
      });
      const desde = resp.sucursal_anterior_nombre || pnReasignar.sucursal_destino_nombre;
      const hacia = resp.sucursal_destino_nombre;
      const motivoTxt = resp.motivo_reasignacion_texto || reasigMotivo;
      setMensaje(`Pre-Nota ${resp.codigo} reasignada: ${desde} → ${hacia}.`);
      setPnReasignar(null);
      setCopiadoModalWa(false);
      setPnConfirmWa({
        pn: resp,
        titulo: `Pre-Nota ${resp.codigo} reasignada a ${hacia}`,
        reasig: { desde, hacia, motivo: motivoTxt },
      });
      await cargarTodo();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo reasignar la Pre-Nota.");
    } finally {
      setReasignando(false);
    }
  };

  const copiarWhatsApp = async (pn: PreNotaItem) => {
    try {
      await navigator.clipboard.writeText(formatearWhatsAppPreNota(pn));
      setPnCopiadaId(pn.id);
      setMensaje(`Resumen WhatsApp de ${pn.codigo} copiado al portapapeles.`);
      setTimeout(() => setPnCopiadaId((prev) => (prev === pn.id ? null : prev)), 2500);
    } catch {
      setError("No se pudo copiar el mensaje al portapapeles.");
    }
  };

  const cerrarPreNota = async (pn: PreNotaItem) => {
    const motivo = window.prompt(
      `¿Cerrar / cancelar la Pre-Nota ${pn.codigo}? Motivo (opcional):`,
      "Cliente canceló / Pre-Nota cerrada"
    );
    if (motivo === null) return;
    setError(null);
    try {
      await solicitarApi(`/api/pre-notas/${pn.id}/cancelar`, {
        method: "PATCH",
        body: JSON.stringify({ motivo: motivo.trim() || "Cerrada manualmente" }),
      });
      setMensaje(`Pre-Nota ${pn.codigo} cerrada.`);
      await cargarTodo();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo cerrar la Pre-Nota.");
    }
  };

  const eliminarPreNota = async (pn: PreNotaItem) => {
    const ok = window.confirm(
      `¿Eliminar permanentemente la Pre-Nota ${pn.codigo} (${pn.cliente_nombre})? Esta acción no se puede deshacer.`
    );
    if (!ok) return;
    setError(null);
    try {
      await solicitarApi(`/api/pre-notas/${pn.id}`, { method: "DELETE" });
      setMensaje(`Pre-Nota ${pn.codigo} eliminada.`);
      await cargarTodo();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo eliminar la Pre-Nota.");
    }
  };

  const abrirHistorial = async (id: number) => {
    try {
      const det = await solicitarApi<PreNotaItem>(`/api/pre-notas/${id}/historial`);
      setPnHistorial(det);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo cargar el historial.");
    }
  };

  const badgeEstado = (est: string) => {
    if (est === "PENDIENTE") return "bg-amber-100 text-amber-900";
    if (est === "COMPLETADA") return "bg-emerald-100 text-emerald-900";
    if (est === "VENCIDA") return "bg-red-100 text-red-800";
    return "bg-slate-200 text-slate-700";
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-[#EDF3FA] text-[#003566] text-xs font-bold">
            <FileText className="w-3.5 h-3.5" /> Leads Online → Tienda Física · Vigencia 48h
          </span>
          <h1 className="text-2xl font-black text-[#000814] mt-1">
            Pre-Notas de Venta
          </h1>
          <p className="text-sm text-slate-500">
            Reserva la oferta online con foto de cédula y trazabilidad inmutable hasta el cierre con Serial real en tienda.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <div className="inline-flex rounded-xl bg-slate-100 p-1 text-xs font-bold">
            <button
              type="button"
              onClick={() => setVista("MIAS")}
              className={`px-3.5 py-1.5 rounded-lg cursor-pointer ${
                vista === "MIAS" ? "bg-[#003566] text-white" : "text-slate-600"
              }`}
            >
              Mis Pre-Notas
            </button>
            {puedeAuditar && (
              <button
                type="button"
                onClick={() => setVista("AUDITORIA")}
                className={`px-3.5 py-1.5 rounded-lg cursor-pointer inline-flex items-center gap-1.5 ${
                  vista === "AUDITORIA" ? "bg-[#003566] text-white" : "text-slate-600"
                }`}
              >
                <ShieldCheck className="w-3.5 h-3.5" /> Auditoría Global
                {kpisAud.con_diferencias > 0 && (
                  <span className="px-1.5 py-0.2 rounded-full bg-red-500 text-white text-[10px]">
                    {kpisAud.con_diferencias}
                  </span>
                )}
              </button>
            )}
          </div>
          <button
            type="button"
            onClick={() => void cargarTodo()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-600 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${cargando ? "animate-spin" : ""}`} /> Actualizar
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

      {vista === "MIAS" ? (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          {/* Formulario creación rápida */}
          <form
            onSubmit={manejarCrearPreNota}
            className="lg:col-span-5 bg-white rounded-2xl border border-slate-200 p-5 space-y-4 shadow-sm"
          >
            <h2 className="text-sm font-black text-[#000814] flex items-center gap-2">
              <Plus className="w-4 h-4 text-[#003566]" /> Nueva Pre-Nota Online (48h)
            </h2>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
              <div className="sm:col-span-2">
                <label className="block font-bold text-slate-700 mb-1">Nombre del Cliente *</label>
                <input
                  type="text"
                  required
                  value={clienteNombre}
                  onChange={(e) => setClienteNombre(e.target.value)}
                  placeholder="Ej. María González"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300"
                />
              </div>
              <div>
                <label className="block font-bold text-slate-700 mb-1">Cédula / RIF *</label>
                <input
                  type="text"
                  required
                  value={clienteCedula}
                  onChange={(e) => setClienteCedula(e.target.value)}
                  placeholder="V-20123456"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 uppercase"
                />
              </div>
              <div>
                <label className="block font-bold text-slate-700 mb-1">Teléfono WhatsApp</label>
                <input
                  type="text"
                  value={clienteTelefono}
                  onChange={(e) => setClienteTelefono(e.target.value)}
                  placeholder="0414-1234567"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300"
                />
              </div>
              <div>
                <label className="block font-bold text-slate-700 mb-1">Tienda Destino *</label>
                <select
                  required
                  value={sucursalDestinoId}
                  onChange={(e) => setSucursalDestinoId(Number(e.target.value))}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white"
                >
                  {sucursales.map((s) => (
                    <option key={s.id} value={s.id}>{s.nombre}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block font-bold text-slate-700 mb-1">Origen de la Venta *</label>
                <div className="grid grid-cols-2 gap-1.5">
                  <button
                    type="button"
                    onClick={() => setOrigenVenta("LEAD")}
                    className={`py-2 px-2 rounded-xl border text-[11px] font-black transition-colors cursor-pointer ${
                      origenVenta === "LEAD"
                        ? "bg-[#003566] border-[#003566] text-white"
                        : "bg-white border-slate-300 text-slate-700 hover:bg-slate-50"
                    }`}
                  >
                    Lead / Online (8%)
                  </button>
                  <button
                    type="button"
                    onClick={() => setOrigenVenta("PASILLO")}
                    className={`py-2 px-2 rounded-xl border text-[11px] font-black transition-colors cursor-pointer ${
                      origenVenta === "PASILLO"
                        ? "bg-sky-700 border-sky-700 text-white"
                        : "bg-white border-slate-300 text-slate-700 hover:bg-slate-50"
                    }`}
                  >
                    Pasillo / Tienda (5%)
                  </button>
                </div>
              </div>
              <div className="sm:col-span-2">
                <label className="block font-bold text-slate-700 mb-1">Método de Entrega *</label>
                <select
                  value={metodoEntrega}
                  onChange={(e) => setMetodoEntrega(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white"
                >
                  <option value="Tienda">Retiro en tienda</option>
                  <option value="DELIVERY">Delivery</option>
                  <option value="ENVIO">Envío nacional (Encomienda)</option>
                </select>
              </div>
              {metodoEntrega === "DELIVERY" && (
                <div className="sm:col-span-2 p-3 rounded-xl bg-sky-50/70 border border-sky-200 space-y-2">
                  <p className="text-[11px] font-black text-sky-900 uppercase">Planilla de Delivery</p>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    <input
                      type="text"
                      required
                      value={delNombre}
                      onChange={(e) => setDelNombre(e.target.value)}
                      placeholder="Nombre de quien recibe *"
                      className="w-full px-2.5 py-1.5 rounded-lg border border-sky-300 text-xs bg-white"
                    />
                    <input
                      type="text"
                      required
                      value={delTelefono}
                      onChange={(e) => setDelTelefono(e.target.value)}
                      placeholder="Teléfono de contacto *"
                      className="w-full px-2.5 py-1.5 rounded-lg border border-sky-300 text-xs bg-white"
                    />
                    <input
                      type="text"
                      required
                      value={delDireccion}
                      onChange={(e) => setDelDireccion(e.target.value)}
                      placeholder="Dirección exacta de entrega *"
                      className="sm:col-span-2 w-full px-2.5 py-1.5 rounded-lg border border-sky-300 text-xs bg-white"
                    />
                    <input
                      type="text"
                      value={delReferencia}
                      onChange={(e) => setDelReferencia(e.target.value)}
                      placeholder="Punto de referencia"
                      className="w-full px-2.5 py-1.5 rounded-lg border border-sky-300 text-xs bg-white"
                    />
                    <input
                      type="text"
                      value={delZona}
                      onChange={(e) => setDelZona(e.target.value)}
                      placeholder="Zona / Municipio"
                      className="w-full px-2.5 py-1.5 rounded-lg border border-sky-300 text-xs bg-white"
                    />
                    <input
                      type="text"
                      value={delHorario}
                      onChange={(e) => setDelHorario(e.target.value)}
                      placeholder="Horario / Instrucciones de entrega"
                      className="sm:col-span-2 w-full px-2.5 py-1.5 rounded-lg border border-sky-300 text-xs bg-white"
                    />
                  </div>
                </div>
              )}
              {metodoEntrega === "ENVIO" && (
                <div className="sm:col-span-2 p-3 rounded-xl bg-amber-50/70 border border-amber-200 space-y-2">
                  <p className="text-[11px] font-black text-amber-900 uppercase">Planilla de Envío Nacional (Encomienda)</p>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    <input
                      type="text"
                      required
                      value={envDestinatario}
                      onChange={(e) => setEnvDestinatario(e.target.value)}
                      placeholder="Nombre completo del destinatario *"
                      className="w-full px-2.5 py-1.5 rounded-lg border border-amber-300 text-xs bg-white"
                    />
                    <input
                      type="text"
                      required
                      value={envCedula}
                      onChange={(e) => setEnvCedula(e.target.value)}
                      placeholder="Cédula de Identidad *"
                      className="w-full px-2.5 py-1.5 rounded-lg border border-amber-300 text-xs bg-white font-mono"
                    />
                    <input
                      type="text"
                      required
                      value={envTelefono}
                      onChange={(e) => setEnvTelefono(e.target.value)}
                      placeholder="Teléfono de contacto *"
                      className="w-full px-2.5 py-1.5 rounded-lg border border-amber-300 text-xs bg-white"
                    />
                    <select
                      value={envEmpresa}
                      onChange={(e) => setEnvEmpresa(e.target.value)}
                      className="w-full px-2.5 py-1.5 rounded-lg border border-amber-300 text-xs bg-white"
                    >
                      <option value="MRW">MRW</option>
                      <option value="Zoom">Zoom</option>
                      <option value="Tealca">Tealca</option>
                      <option value="Domesa">Domesa</option>
                      <option value="Liberty Express">Liberty Express</option>
                      <option value="Otra">Otra empresa</option>
                    </select>
                    {envEmpresa === "Otra" && (
                      <input
                        type="text"
                        required
                        value={envEmpresaOtra}
                        onChange={(e) => setEnvEmpresaOtra(e.target.value)}
                        placeholder="Indicar nombre de la empresa *"
                        className="sm:col-span-2 w-full px-2.5 py-1.5 rounded-lg border border-amber-300 text-xs bg-white"
                      />
                    )}
                    <input
                      type="text"
                      required
                      value={envEstadoCiudad}
                      onChange={(e) => setEnvEstadoCiudad(e.target.value)}
                      placeholder="Estado / Ciudad destino *"
                      className="w-full px-2.5 py-1.5 rounded-lg border border-amber-300 text-xs bg-white"
                    />
                    <input
                      type="text"
                      required
                      value={envAgencia}
                      onChange={(e) => setEnvAgencia(e.target.value)}
                      placeholder="Agencia / Código oficina *"
                      className="w-full px-2.5 py-1.5 rounded-lg border border-amber-300 text-xs bg-white"
                    />
                    <input
                      type="text"
                      value={envDireccionOficina}
                      onChange={(e) => setEnvDireccionOficina(e.target.value)}
                      placeholder="Dirección de la agencia / oficina"
                      className="sm:col-span-2 w-full px-2.5 py-1.5 rounded-lg border border-amber-300 text-xs bg-white"
                    />
                    <select
                      value={envModalidad}
                      onChange={(e) => setEnvModalidad(e.target.value)}
                      className="sm:col-span-2 w-full px-2.5 py-1.5 rounded-lg border border-amber-300 text-xs bg-white"
                    >
                      <option value="Cobro en destino">Cobro en destino</option>
                      <option value="Prepagado">Prepagado</option>
                    </select>
                  </div>
                </div>
              )}
              <div className="sm:col-span-2 space-y-2.5 rounded-xl border border-slate-200 bg-slate-50/70 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label className="text-xs font-black text-[#001D3D] uppercase">
                    Equipos de la Pre-Nota *
                  </label>
                  <button
                    type="button"
                    onClick={() =>
                      setItemsForm((prev) => [
                        ...prev,
                        { modelo_ofrecido: "", cantidad: "1", precio_unitario_usd: "", detalle_expansion: "" },
                      ])
                    }
                    className="inline-flex items-center gap-1 rounded-lg bg-[#003566] px-2.5 py-1 text-[11px] font-bold text-white hover:bg-[#001D3D] cursor-pointer"
                  >
                    <Plus className="w-3.5 h-3.5" /> Agregar otro equipo
                  </button>
                </div>

                <div>
                  <select
                    value=""
                    onChange={(e) => {
                      const idx = Number(e.target.value);
                      const m = catalogo[idx];
                      if (!m) return;
                      const label = `${m.etiqueta}${m.configuracion ? ` (${m.configuracion})` : ""}`;
                      const precStr = m.precio_lista_usd > 0 ? String(m.precio_lista_usd) : "";
                      setItemsForm((prev) => {
                        const emptyIdx = prev.findIndex((r) => !r.modelo_ofrecido.trim());
                        if (emptyIdx >= 0) {
                          const next = [...prev];
                          next[emptyIdx] = {
                            ...next[emptyIdx],
                            modelo_ofrecido: label,
                            precio_unitario_usd: precStr || next[emptyIdx].precio_unitario_usd,
                          };
                          return next;
                        }
                        return [
                          ...prev,
                          {
                            modelo_ofrecido: label,
                            cantidad: "1",
                            precio_unitario_usd: precStr,
                            detalle_expansion: "",
                          },
                        ];
                      });
                    }}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-xs"
                  >
                    <option value="">— Agregar rápido desde inventario disponible ({catalogo.length} modelos) —</option>
                    {catalogo.map((m, idx) => (
                      <option key={idx} value={idx}>
                        {m.etiqueta} · {m.configuracion || m.procesador} · {fmtUsd(m.precio_lista_usd)} ({m.stock_disponible} disp.)
                      </option>
                    ))}
                  </select>
                </div>

                <div className="space-y-2">
                  {itemsForm.map((row, idx) => {
                    const cantNum = Math.max(1, Math.floor(Number(row.cantidad) || 1));
                    const precNum = Math.max(0, Number(row.precio_unitario_usd) || 0);
                    const subUsd = cantNum * precNum;
                    return (
                      <div
                        key={idx}
                        className="rounded-xl border border-slate-200 bg-white p-2.5 space-y-2"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-[11px] font-black text-[#003566]">
                            Equipo #{idx + 1}
                          </span>
                          <div className="flex items-center gap-2">
                            <span className="text-[11px] font-black text-emerald-700 tabular-nums">
                              Subtotal: {fmtUsd(subUsd)}
                            </span>
                            {itemsForm.length > 1 && (
                              <button
                                type="button"
                                onClick={() =>
                                  setItemsForm((prev) => prev.filter((_, i) => i !== idx))
                                }
                                className="p-1 rounded-lg text-rose-600 hover:bg-rose-50 cursor-pointer"
                                title="Eliminar equipo"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            )}
                          </div>
                        </div>
                        <input
                          type="text"
                          required
                          value={row.modelo_ofrecido}
                          onChange={(e) =>
                            setItemsForm((prev) =>
                              prev.map((r, i) =>
                                i === idx ? { ...r, modelo_ofrecido: e.target.value } : r
                              )
                            )
                          }
                          placeholder="Modelo / Configuración (ej. Lenovo ThinkPad Yoga 11e 8GB/128GB)"
                          className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs"
                        />
                        <div className="grid grid-cols-12 gap-2">
                          <div className="col-span-3">
                            <label className="block text-[10px] font-bold text-slate-500 mb-0.5">
                              Cantidad *
                            </label>
                            <input
                              type="number"
                              required
                              min={1}
                              step={1}
                              value={row.cantidad}
                              onChange={(e) =>
                                setItemsForm((prev) =>
                                  prev.map((r, i) =>
                                    i === idx ? { ...r, cantidad: e.target.value } : r
                                  )
                                )
                              }
                              className="w-full px-2 py-1.5 rounded-lg border border-slate-300 text-xs tabular-nums"
                            />
                          </div>
                          <div className="col-span-4">
                            <label className="block text-[10px] font-bold text-slate-500 mb-0.5">
                              Precio Unit. ($) *
                            </label>
                            <input
                              type="number"
                              required
                              min={1}
                              step="0.01"
                              value={row.precio_unitario_usd}
                              onChange={(e) =>
                                setItemsForm((prev) =>
                                  prev.map((r, i) =>
                                    i === idx ? { ...r, precio_unitario_usd: e.target.value } : r
                                  )
                                )
                              }
                              placeholder="250.00"
                              className="w-full px-2 py-1.5 rounded-lg border border-slate-300 text-xs tabular-nums"
                            />
                          </div>
                          <div className="col-span-5">
                            <label className="block text-[10px] font-bold text-slate-500 mb-0.5">
                              Expansión / Nota (opc.)
                            </label>
                            <input
                              type="text"
                              value={row.detalle_expansion}
                              onChange={(e) =>
                                setItemsForm((prev) =>
                                  prev.map((r, i) =>
                                    i === idx ? { ...r, detalle_expansion: e.target.value } : r
                                  )
                                )
                              }
                              placeholder="Ej. +8GB RAM / SSD 512GB"
                              className="w-full px-2 py-1.5 rounded-lg border border-slate-300 text-xs"
                            />
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>

                <div className="flex items-center justify-between rounded-xl bg-[#001D3D] px-3.5 py-2 text-xs text-white">
                  <span className="font-bold">
                    Total Equipos: <b className="text-amber-300">{totalEquiposForm}</b>
                  </span>
                  <span className="font-black text-emerald-300 tabular-nums">
                    Total General: {fmtUsd(totalGeneralForm)}
                  </span>
                </div>
              </div>

              {/* Multi-Pagos Estimados + Proceso Cashea */}
              <div className="sm:col-span-2 space-y-2 p-3 rounded-xl bg-slate-50 border border-slate-200">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label className="font-bold text-slate-700">Multi-Pagos Estimados (se precargan en POS)</label>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={alternarCasheaForm}
                      className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-black cursor-pointer border transition-colors ${
                        usaCasheaForm
                          ? "bg-yellow-300 border-yellow-500 text-yellow-950"
                          : "bg-yellow-50 border-yellow-300 text-yellow-900 hover:bg-yellow-200"
                      }`}
                    >
                      {usaCasheaForm ? "✓ Cashea Activo" : "+ Proceso Cashea"}
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        setPagosEst((prev) => [
                          ...prev,
                          { instrumento_id: "", metodo: "Zelle", monto_usd: "", referencia: "" },
                        ])
                      }
                      className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-[#EDF3FA] hover:bg-[#003566] hover:text-white text-[#003566] text-[11px] font-bold cursor-pointer"
                    >
                      <Plus className="w-3 h-3" /> Agregar pago
                    </button>
                  </div>
                </div>
                {usaCasheaForm && (
                  <div className="p-2.5 rounded-xl bg-yellow-50 border border-yellow-300 space-y-2 text-[11px]">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-black text-yellow-950">
                        Proceso Cashea (igual que en Caja POS)
                      </span>
                      <span className="text-yellow-900 font-semibold tabular-nums">
                        Recargo +{recargoPct.toFixed(2)}% · BCV Bs. {tasaBcv > 0 ? tasaBcv.toFixed(2) : "—"}
                      </span>
                    </div>
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 bg-white/80 p-2 rounded-lg border border-yellow-200 tabular-nums">
                      <div>
                        <p className="text-[10px] text-slate-500">Precio Promo</p>
                        <p className="font-bold text-slate-800">{fmtUsd(precioPromoNum)}</p>
                      </div>
                      <div>
                        <p className="text-[10px] text-slate-500">Regular Cashea</p>
                        <p className="font-black text-[#003566]">{fmtUsd(precioRegularCasheaUsd)}</p>
                      </div>
                      <div>
                        <p className="text-[10px] text-slate-500">Iniciales</p>
                        <p className="font-bold text-emerald-700">{fmtUsd(inicialesCasheaUsd)}</p>
                      </div>
                      <div>
                        <p className="text-[10px] text-slate-500">Financiado Cashea</p>
                        <p className="font-black text-yellow-950">{fmtUsd(casheaFinanciadoAutoUsd)}</p>
                        {casheaFinanciadoAutoBs !== null && (
                          <p className="text-[10px] text-slate-600">
                            Bs. {casheaFinanciadoAutoBs.toLocaleString("es-VE", { minimumFractionDigits: 2 })}
                          </p>
                        )}
                      </div>
                    </div>
                    <div>
                      <label className="block font-bold text-yellow-950 mb-1">
                        N° de Orden Cashea (opcional — para adelantar el proceso antes de llegar a caja)
                      </label>
                      <input
                        type="text"
                        value={numeroOrdenCashea}
                        onChange={(e) => setNumeroOrdenCashea(e.target.value.toUpperCase())}
                        placeholder="Ej. CSH-123456 (si el cliente ya la generó online)"
                        className="w-full px-2.5 py-1.5 rounded-lg border border-yellow-400 bg-white text-[11px] font-mono uppercase"
                      />
                    </div>
                  </div>
                )}
                {pagosEst.map((pg, idx) => {
                  const esFilaCashea = esPagoCashea(pg);
                  return (
                  <div key={idx} className="grid grid-cols-12 gap-1.5 items-center">
                    <select
                      value={pg.instrumento_id ? `ID:${pg.instrumento_id}` : `TXT:${pg.metodo}`}
                      onChange={(e) => {
                        const val = e.target.value;
                        setPagosEst((prev) =>
                          prev.map((item, i) => {
                            if (i !== idx) return item;
                            if (val.startsWith("ID:")) {
                              const idNum = val.slice(3);
                              const found = metodosPos.find((m) => String(m.id) === idNum);
                              return {
                                ...item,
                                instrumento_id: idNum,
                                metodo: found ? found.nombre_pos : item.metodo,
                              };
                            }
                            return { ...item, instrumento_id: "", metodo: val.slice(4) };
                          })
                        );
                      }}
                      className="col-span-5 px-2 py-1.5 rounded-lg border border-slate-300 bg-white text-[11px]"
                    >
                      {metodosPos.length > 0 && (
                        <optgroup label="Métodos POS Activos">
                          {metodosPos.map((m) => (
                            <option key={m.id} value={`ID:${m.id}`}>
                              {m.nombre_pos} ({m.moneda})
                            </option>
                          ))}
                        </optgroup>
                      )}
                      <optgroup label="Generales">
                        <option value="TXT:Efectivo USD">Efectivo USD</option>
                        <option value="TXT:Zelle">Zelle</option>
                        <option value="TXT:Binance USDT">Binance USDT</option>
                        <option value="TXT:Pago Móvil Bs">Pago Móvil Bs</option>
                        <option value="TXT:Cashea">Cashea</option>
                        <option value="TXT:Parte de Pago">Parte de Pago</option>
                      </optgroup>
                    </select>
                    <input
                      type="number"
                      min={0}
                      step="0.01"
                      readOnly={esFilaCashea}
                      value={pg.monto_usd}
                      onChange={(e) =>
                        setPagosEst((prev) =>
                          prev.map((item, i) => (i === idx ? { ...item, monto_usd: e.target.value } : item))
                        )
                      }
                      placeholder={esFilaCashea ? "Auto" : "USD"}
                      title={esFilaCashea ? "Calculado automáticamente: Precio Regular Cashea - Iniciales" : "Monto en USD"}
                      className={`col-span-3 px-2 py-1.5 rounded-lg border text-[11px] tabular-nums ${
                        esFilaCashea
                          ? "border-yellow-400 bg-yellow-50 font-black text-yellow-950"
                          : "border-slate-300 bg-white"
                      }`}
                    />
                    <input
                      type="text"
                      value={pg.referencia}
                      onChange={(e) =>
                        setPagosEst((prev) =>
                          prev.map((item, i) => (i === idx ? { ...item, referencia: e.target.value } : item))
                        )
                      }
                      placeholder={esFilaCashea ? "Cuotas / Nota" : "Ref. (opc.)"}
                      className="col-span-3 px-2 py-1.5 rounded-lg border border-slate-300 bg-white text-[11px]"
                    />
                    <button
                      type="button"
                      disabled={pagosEst.length <= 1}
                      onClick={() => setPagosEst((prev) => prev.filter((_, i) => i !== idx))}
                      className="col-span-1 p-1 text-slate-400 hover:text-red-600 disabled:opacity-30 cursor-pointer"
                      title="Quitar fila"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                  );
                })}
                {(() => {
                  const sumaPagos = pagosEst.reduce((acc, p) => acc + (Number(p.monto_usd) || 0), 0);
                  const objetivo = usaCasheaForm ? precioRegularCasheaUsd : precioPromoNum;
                  const diff = Number((objetivo - sumaPagos).toFixed(2));
                  if (sumaPagos <= 0) return null;
                  return (
                    <div className="flex items-center justify-between text-[11px] pt-1 border-t border-slate-200 tabular-nums">
                      <span className="text-slate-600">
                        Suma multi-pagos: <b>{fmtUsd(sumaPagos)}</b>
                      </span>
                      {objetivo > 0 && (
                        <span className={Math.abs(diff) <= 0.01 ? "text-emerald-700 font-black" : "text-amber-700 font-bold"}>
                          {Math.abs(diff) <= 0.01
                            ? usaCasheaForm
                              ? "Cuadrado con Regular Cashea"
                              : "Cuadrado con oferta"
                            : diff > 0
                              ? `Falta: ${fmtUsd(diff)}`
                              : `Excede: ${fmtUsd(Math.abs(diff))}`}
                        </span>
                      )}
                    </div>
                  );
                })()}
              </div>
              <div className="sm:col-span-2">
                <label className="block font-bold text-slate-700 mb-1">Foto de Cédula (Galería o Cámara)</label>
                <div className="grid grid-cols-2 gap-2">
                  <label className="flex items-center justify-center gap-2 px-3 py-2.5 rounded-xl border-2 border-dashed border-[#003566]/40 hover:border-[#003566] cursor-pointer bg-[#EDF3FA]/60 text-[#003566] font-bold">
                    <FileText className="w-4 h-4 shrink-0" />
                    <span>Elegir de Galería</span>
                    <input
                      type="file"
                      accept="image/*"
                      className="hidden"
                      onChange={(e) => {
                        const f = e.target.files?.[0] || null;
                        setFotoFile(f);
                        if (f) {
                          const reader = new FileReader();
                          reader.onload = () => setFotoPreview(String(reader.result || ""));
                          reader.readAsDataURL(f);
                        } else {
                          setFotoPreview(null);
                        }
                      }}
                    />
                  </label>
                  <label className="flex items-center justify-center gap-2 px-3 py-2.5 rounded-xl border-2 border-dashed border-slate-300 hover:border-[#003566] cursor-pointer bg-slate-50 text-slate-700 font-semibold">
                    <Camera className="w-4 h-4 text-[#003566] shrink-0" />
                    <span>Tomar Foto</span>
                    <input
                      type="file"
                      accept="image/*"
                      capture="environment"
                      className="hidden"
                      onChange={(e) => {
                        const f = e.target.files?.[0] || null;
                        setFotoFile(f);
                        if (f) {
                          const reader = new FileReader();
                          reader.onload = () => setFotoPreview(String(reader.result || ""));
                          reader.readAsDataURL(f);
                        } else {
                          setFotoPreview(null);
                        }
                      }}
                    />
                  </label>
                </div>
                {fotoFile && (
                  <p className="mt-1 text-[11px] text-emerald-700 font-semibold truncate">
                    Archivo seleccionado: {fotoFile.name}
                  </p>
                )}
                {fotoPreview && (
                  <img
                    src={fotoPreview}
                    alt="Vista previa cédula"
                    className="mt-2 h-24 rounded-lg border border-slate-200 object-cover"
                  />
                )}
              </div>
              <div className="sm:col-span-2">
                <label className="block font-bold text-slate-700 mb-1">
                  Foto de Comprobante de Pago (opcional — Galería o Cámara)
                </label>
                <div className="grid grid-cols-2 gap-2">
                  <label className="flex items-center justify-center gap-2 px-3 py-2.5 rounded-xl border-2 border-dashed border-emerald-400/60 hover:border-emerald-600 cursor-pointer bg-emerald-50/60 text-emerald-800 font-bold">
                    <FileText className="w-4 h-4 shrink-0" />
                    <span>Elegir de Galería</span>
                    <input
                      type="file"
                      accept="image/*"
                      className="hidden"
                      onChange={(e) => {
                        const f = e.target.files?.[0] || null;
                        setCompFile(f);
                        if (f) {
                          const reader = new FileReader();
                          reader.onload = () => setCompPreview(String(reader.result || ""));
                          reader.readAsDataURL(f);
                        } else {
                          setCompPreview(null);
                        }
                      }}
                    />
                  </label>
                  <label className="flex items-center justify-center gap-2 px-3 py-2.5 rounded-xl border-2 border-dashed border-slate-300 hover:border-emerald-600 cursor-pointer bg-slate-50 text-slate-700 font-semibold">
                    <Camera className="w-4 h-4 text-emerald-700 shrink-0" />
                    <span>Tomar Foto</span>
                    <input
                      type="file"
                      accept="image/*"
                      capture="environment"
                      className="hidden"
                      onChange={(e) => {
                        const f = e.target.files?.[0] || null;
                        setCompFile(f);
                        if (f) {
                          const reader = new FileReader();
                          reader.onload = () => setCompPreview(String(reader.result || ""));
                          reader.readAsDataURL(f);
                        } else {
                          setCompPreview(null);
                        }
                      }}
                    />
                  </label>
                </div>
                {compFile && (
                  <p className="mt-1 text-[11px] text-emerald-700 font-semibold truncate">
                    Comprobante seleccionado: {compFile.name}
                  </p>
                )}
                {compPreview && (
                  <img
                    src={compPreview}
                    alt="Vista previa comprobante"
                    className="mt-2 h-24 rounded-lg border border-emerald-200 object-cover"
                  />
                )}
              </div>
              <div className="sm:col-span-2">
                <label className="block font-bold text-slate-700 mb-1">Observaciones Online</label>
                <textarea
                  rows={2}
                  value={observaciones}
                  onChange={(e) => setObservaciones(e.target.value)}
                  placeholder="Ej. Cliente retira hoy a las 3pm, se ofreció mouse de cortesía"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300"
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={creando}
              className="w-full py-2.5 rounded-xl bg-[#003566] hover:bg-[#001D3D] disabled:opacity-50 text-white text-xs font-bold cursor-pointer"
            >
              {creando ? "Creando Pre-Nota..." : "Crear Pre-Nota (Vigente 48 Horas)"}
            </button>
          </form>

          {/* Tabla de Mis Pre-Notas */}
          <div className="lg:col-span-7 bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-3">
            <h2 className="text-sm font-black text-[#000814]">
              Mis Pre-Notas ({misPreNotas.length})
            </h2>
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-slate-200 text-left text-slate-500 uppercase">
                    <th className="py-2 pr-2">Código</th>
                    <th className="py-2 pr-2">Cliente</th>
                    <th className="py-2 pr-2">Oferta Vigente</th>
                    <th className="py-2 pr-2">Estado / 48h</th>
                    <th className="py-2 text-right">Acciones</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 tabular-nums">
                  {misPreNotas.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="py-8 text-center text-slate-400">
                        Aún no has creado Pre-Notas.
                      </td>
                    </tr>
                  ) : (
                    misPreNotas.map((pn) => (
                      <tr key={pn.id} className="hover:bg-slate-50">
                        <td className="py-2.5 pr-2 font-mono font-bold text-[#003566]">
                          <div>{pn.codigo}</div>
                          <div className="text-[10px] font-sans text-slate-400">{pn.sucursal_destino_nombre}</div>
                        </td>
                        <td className="py-2.5 pr-2">
                          <div className="font-bold text-slate-900">{pn.cliente_nombre}</div>
                          <div className="text-[11px] text-slate-500">{pn.cliente_cedula}</div>
                        </td>
                        <td className="py-2.5 pr-2">
                          <div className="font-semibold text-slate-800">{pn.modelo_ofrecido_actual}</div>
                          <div className="font-black text-emerald-700">{fmtUsd(pn.precio_ofrecido_actual_usd)}</div>
                          {pn.pagos_estimados && pn.pagos_estimados.length > 0 && (
                            <div className="flex flex-wrap gap-1 mt-0.5">
                              {pn.pagos_estimados.map((pg, i) => (
                                <span key={i} className="px-1.5 py-0.2 rounded bg-[#EDF3FA] text-[#003566] text-[10px] font-bold">
                                  {pg.metodo}: {fmtUsd(pg.monto_usd)}
                                </span>
                              ))}
                            </div>
                          )}
                        </td>
                        <td className="py-2.5 pr-2">
                          <span className={`px-2 py-0.5 rounded-full text-[10px] font-black ${badgeEstado(pn.estado)}`}>
                            {pn.estado}
                          </span>
                          {pn.estado === "PENDIENTE" && (
                            <div className="text-[10px] text-amber-700 font-semibold flex items-center gap-1 mt-0.5">
                              <Clock className="w-3 h-3" /> {fmtRestante(pn.segundos_restantes)}
                            </div>
                          )}
                        </td>
                        <td className="py-2.5 text-right">
                          <div className="inline-flex items-center gap-1">
                            {pn.foto_cedula_firmada_url && (
                              <button
                                type="button"
                                onClick={() =>
                                  setFotoAmpliada({
                                    url: pn.foto_cedula_firmada_url!,
                                    titulo: `Cédula ${pn.cliente_nombre} (${pn.cliente_cedula})`,
                                  })
                                }
                                className="p-1.5 rounded-lg border border-slate-200 hover:bg-slate-100 text-slate-700 cursor-pointer"
                                title="Ver foto de cédula"
                              >
                                <Eye className="w-3.5 h-3.5" />
                              </button>
                            )}
                            {pn.foto_comprobante_firmada_url && (
                              <button
                                type="button"
                                onClick={() =>
                                  setFotoAmpliada({
                                    url: pn.foto_comprobante_firmada_url!,
                                    titulo: `Comprobante de Pago — ${pn.codigo} (${pn.cliente_nombre})`,
                                  })
                                }
                                className="px-2 py-1 rounded-lg border border-emerald-200 bg-emerald-50 hover:bg-emerald-600 hover:text-white text-emerald-800 font-bold cursor-pointer inline-flex items-center gap-1"
                                title="Ver comprobante de pago"
                              >
                                <Eye className="w-3 h-3" /> Pago
                              </button>
                            )}
                            {(pn.metodo_entrega === "ENVIO" || pn.metodo_entrega === "DELIVERY") && (
                              <button
                                type="button"
                                onClick={() =>
                                  void abrirPdfEnPestanaApi(`/api/pre-notas/${pn.id}/etiqueta-envio`)
                                }
                                className="px-2 py-1 rounded-lg border border-red-200 bg-red-50 hover:bg-red-600 hover:text-white text-red-700 font-bold cursor-pointer inline-flex items-center gap-1"
                                title="Imprimir Etiqueta de Envío FRÁGIL (Hoja Carta)"
                              >
                                <FileText className="w-3 h-3" /> Envío Frágil
                              </button>
                            )}
                            {pn.estado === "PENDIENTE" && (
                              <>
                                <button
                                  type="button"
                                  onClick={() => void copiarWhatsApp(pn)}
                                  className="px-2 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer inline-flex items-center gap-1"
                                  title="Copiar Aviso para Tienda (WhatsApp)"
                                >
                                  {pnCopiadaId === pn.id ? (
                                    <>
                                      <Check className="w-3 h-3" /> Copiado
                                    </>
                                  ) : (
                                    <>
                                      <Copy className="w-3 h-3" /> Copiar Aviso (WhatsApp)
                                    </>
                                  )}
                                </button>
                                <button
                                  type="button"
                                  onClick={() => abrirReasignar(pn)}
                                  className="px-2 py-1 rounded-lg border border-purple-300 bg-purple-50 hover:bg-purple-600 hover:text-white text-purple-800 font-bold cursor-pointer inline-flex items-center gap-1"
                                  title="Reasignar Tienda Destino"
                                >
                                  <Repeat2 className="w-3 h-3" /> Reasignar
                                </button>
                                <button
                                  type="button"
                                  onClick={() => abrirEditar(pn)}
                                  className="px-2 py-1 rounded-lg bg-[#EDF3FA] hover:bg-[#003566] hover:text-white text-[#003566] font-bold cursor-pointer inline-flex items-center gap-1"
                                >
                                  <Edit3 className="w-3 h-3" /> Editar
                                </button>
                                <button
                                  type="button"
                                  onClick={() => void cerrarPreNota(pn)}
                                  className="px-2 py-1 rounded-lg border border-amber-300 bg-amber-50 hover:bg-amber-600 hover:text-white text-amber-900 font-bold cursor-pointer inline-flex items-center gap-1"
                                  title="Cerrar / cancelar Pre-Nota"
                                >
                                  <XCircle className="w-3 h-3" /> Cerrar
                                </button>
                              </>
                            )}
                            {pn.estado !== "COMPLETADA" && !pn.venta_id && (
                              <button
                                type="button"
                                onClick={() => void eliminarPreNota(pn)}
                                className="p-1.5 rounded-lg border border-red-200 hover:bg-red-600 hover:text-white text-red-600 cursor-pointer"
                                title="Eliminar Pre-Nota"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() => void abrirHistorial(pn.id)}
                              className="p-1.5 rounded-lg border border-slate-200 hover:bg-slate-100 text-slate-700 cursor-pointer"
                              title="Ver historial"
                            >
                              <History className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      ) : (
        /* Panel de Auditoría Global (LIDER_VENTAS / ADMIN / DIRECTOR) */
        <div className="space-y-4">
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            <div className="p-4 rounded-2xl bg-white border border-slate-200">
              <p className="text-[11px] font-bold text-slate-500 uppercase">Pendientes (48h)</p>
              <p className="text-2xl font-black text-amber-700 tabular-nums">{kpisAud.pendientes}</p>
            </div>
            <div className="p-4 rounded-2xl bg-white border border-slate-200">
              <p className="text-[11px] font-bold text-slate-500 uppercase">Completadas en Tienda</p>
              <p className="text-2xl font-black text-emerald-700 tabular-nums">{kpisAud.completadas}</p>
            </div>
            <div className="p-4 rounded-2xl bg-white border border-slate-200">
              <p className="text-[11px] font-bold text-slate-500 uppercase">Vencidas</p>
              <p className="text-2xl font-black text-slate-700 tabular-nums">{kpisAud.vencidas}</p>
            </div>
            <div className="p-4 rounded-2xl bg-red-50 border border-red-200">
              <p className="text-[11px] font-bold text-red-700 uppercase">Con Diferencias</p>
              <p className="text-2xl font-black text-red-800 tabular-nums">{kpisAud.con_diferencias}</p>
            </div>
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 p-4 space-y-3">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <div className="relative flex-1 min-w-[200px]">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={buscarAud}
                  onChange={(e) => setBuscarAud(e.target.value)}
                  placeholder="Buscar por código PN-, cliente, cédula o modelo..."
                  className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300"
                />
              </div>
              <select
                value={filtroEstado}
                onChange={(e) => setFiltroEstado(e.target.value)}
                className="px-3 py-2 rounded-xl border border-slate-300 bg-white"
              >
                <option value="">Todos los estados</option>
                <option value="PENDIENTE">Pendientes</option>
                <option value="COMPLETADA">Completadas</option>
                <option value="VENCIDA">Vencidas</option>
                <option value="CANCELADA">Canceladas</option>
              </select>
              <label className="inline-flex items-center gap-2 px-3 py-2 rounded-xl border border-red-200 bg-red-50/70 text-red-800 font-bold cursor-pointer">
                <input
                  type="checkbox"
                  checked={soloDiferencias}
                  onChange={(e) => setSoloDiferencias(e.target.checked)}
                />
                Solo Con Diferencias
              </label>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-slate-200 text-left text-slate-500 uppercase">
                    <th className="py-2 pr-2">Pre-Nota / Asesor</th>
                    <th className="py-2 pr-2">Cliente</th>
                    <th className="py-2 pr-2">Original vs. Vigente</th>
                    <th className="py-2 pr-2">Estado</th>
                    <th className="py-2 text-right">Control / Auditoría</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 tabular-nums">
                  {auditoriaItems.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="py-8 text-center text-slate-400">
                        Sin Pre-Notas para los filtros seleccionados.
                      </td>
                    </tr>
                  ) : (
                    auditoriaItems.map((pn) => (
                      <tr key={pn.id} className="hover:bg-slate-50">
                        <td className="py-2.5 pr-2">
                          <div className="flex flex-wrap items-center gap-1">
                            <span className="font-mono font-bold text-[#003566]">{pn.codigo}</span>
                            {pn.fue_reasignada && (
                              <span
                                className="px-1.5 py-0.5 rounded bg-purple-100 text-purple-800 text-[9px] font-black"
                                title={
                                  pn.ultima_reasignacion
                                    ? `Reasignada desde ${pn.ultima_reasignacion.desde} → ${pn.ultima_reasignacion.hacia} (${pn.ultima_reasignacion.motivo})`
                                    : "Pre-Nota reasignada de tienda"
                                }
                              >
                                Reasignada
                              </span>
                            )}
                          </div>
                          <div className="text-[11px] text-slate-600">{pn.asesor_online_nombre}</div>
                          <div className="text-[10px] text-slate-400">{pn.sucursal_destino_nombre}</div>
                        </td>
                        <td className="py-2.5 pr-2">
                          <div className="font-bold text-slate-900">{pn.cliente_nombre}</div>
                          <div className="text-[11px] text-slate-500">{pn.cliente_cedula}</div>
                        </td>
                        <td className="py-2.5 pr-2">
                          <div className="text-[11px] text-slate-500">
                            Orig: {pn.modelo_ofrecido_original} ({fmtUsd(pn.precio_ofrecido_original_usd)})
                          </div>
                          <div className="font-bold text-slate-900">
                            Actual: {pn.modelo_ofrecido_actual} ({fmtUsd(pn.precio_ofrecido_actual_usd)})
                          </div>
                          {pn.tiene_diferencia_vs_prenota && (
                            <span className="inline-flex items-center gap-1 mt-0.5 px-2 py-0.5 rounded bg-red-100 text-red-800 text-[10px] font-black">
                              <AlertTriangle className="w-3 h-3" /> DIFERENCIA VS PRE-NOTA
                            </span>
                          )}
                        </td>
                        <td className="py-2.5 pr-2">
                          <span className={`px-2 py-0.5 rounded-full text-[10px] font-black ${badgeEstado(pn.estado)}`}>
                            {pn.estado}
                          </span>
                          {pn.estado === "PENDIENTE" && (
                            <div className="text-[10px] text-amber-700 font-semibold mt-0.5">
                              {fmtRestante(pn.segundos_restantes)}
                            </div>
                          )}
                        </td>
                        <td className="py-2.5 text-right">
                          <div className="inline-flex flex-wrap items-center justify-end gap-1">
                            {pn.foto_cedula_firmada_url && (
                              <button
                                type="button"
                                onClick={() =>
                                  setFotoAmpliada({
                                    url: pn.foto_cedula_firmada_url!,
                                    titulo: `Cédula ${pn.cliente_nombre} (${pn.cliente_cedula})`,
                                  })
                                }
                                className="px-2 py-1 rounded-lg border border-slate-200 hover:bg-slate-100 text-slate-700 font-semibold cursor-pointer inline-flex items-center gap-1"
                              >
                                <Eye className="w-3 h-3" /> Cédula
                              </button>
                            )}
                            {pn.foto_comprobante_firmada_url && (
                              <button
                                type="button"
                                onClick={() =>
                                  setFotoAmpliada({
                                    url: pn.foto_comprobante_firmada_url!,
                                    titulo: `Comprobante de Pago — ${pn.codigo} (${pn.cliente_nombre})`,
                                  })
                                }
                                className="px-2 py-1 rounded-lg border border-emerald-200 bg-emerald-50 hover:bg-emerald-600 hover:text-white text-emerald-800 font-bold cursor-pointer inline-flex items-center gap-1"
                              >
                                <Eye className="w-3 h-3" /> Pago
                              </button>
                            )}
                            {pn.estado === "PENDIENTE" && (
                              <>
                                <button
                                  type="button"
                                  onClick={() => void copiarWhatsApp(pn)}
                                  className="px-2 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer inline-flex items-center gap-1"
                                  title="Copiar Aviso para Tienda (WhatsApp)"
                                >
                                  {pnCopiadaId === pn.id ? (
                                    <>
                                      <Check className="w-3 h-3" /> Copiado
                                    </>
                                  ) : (
                                    <>
                                      <Copy className="w-3 h-3" /> Copiar Aviso (WhatsApp)
                                    </>
                                  )}
                                </button>
                                <button
                                  type="button"
                                  onClick={() => abrirReasignar(pn)}
                                  className="px-2 py-1 rounded-lg border border-purple-300 bg-purple-50 hover:bg-purple-600 hover:text-white text-purple-800 font-bold cursor-pointer inline-flex items-center gap-1"
                                  title="Reasignar Tienda Destino"
                                >
                                  <Repeat2 className="w-3 h-3" /> Reasignar
                                </button>
                              </>
                            )}
                            <button
                              type="button"
                              onClick={() => void abrirHistorial(pn.id)}
                              className="px-2 py-1 rounded-lg bg-[#EDF3FA] hover:bg-[#003566] hover:text-white text-[#003566] font-bold cursor-pointer inline-flex items-center gap-1"
                            >
                              <History className="w-3 h-3" /> Historial
                            </button>
                            {pn.estado === "PENDIENTE" && (
                              <>
                                <button
                                  type="button"
                                  onClick={() => void cerrarPreNota(pn)}
                                  className="px-2 py-1 rounded-lg border border-amber-300 bg-amber-50 hover:bg-amber-600 hover:text-white text-amber-900 font-bold cursor-pointer inline-flex items-center gap-1"
                                >
                                  <XCircle className="w-3 h-3" /> Cerrar
                                </button>
                                <button
                                  type="button"
                                  onClick={() => void cambiarVigencia(pn, "VENCER")}
                                  className="px-2 py-1 rounded-lg bg-red-600 hover:bg-red-700 text-white font-bold cursor-pointer inline-flex items-center gap-1"
                                >
                                  <XCircle className="w-3 h-3" /> Vencer ahora
                                </button>
                              </>
                            )}
                            {(pn.estado === "VENCIDA" || pn.estado === "CANCELADA") && (
                              <button
                                type="button"
                                onClick={() => void cambiarVigencia(pn, "REACTIVAR")}
                                className="px-2 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer inline-flex items-center gap-1"
                              >
                                <RotateCcw className="w-3 h-3" /> Reactivar +48h
                              </button>
                            )}
                            {pn.estado !== "COMPLETADA" && !pn.venta_id && (
                              <button
                                type="button"
                                onClick={() => void eliminarPreNota(pn)}
                                className="p-1.5 rounded-lg border border-red-200 hover:bg-red-600 hover:text-white text-red-600 cursor-pointer"
                                title="Eliminar Pre-Nota"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* Modal Editar Pre-Nota Online */}
      {pnEditar && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <form onSubmit={guardarEdicion} className="bg-white rounded-2xl w-full max-w-xl max-h-[90vh] overflow-y-auto p-6 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-base font-black text-[#000814]">Editar {pnEditar.codigo}</h3>
              <button type="button" onClick={() => setPnEditar(null)} className="text-slate-400">
                <X className="w-5 h-5" />
              </button>
            </div>
            <p className="text-[11px] text-amber-800 bg-amber-50 p-2.5 rounded-xl border border-amber-200">
              La oferta original ({pnEditar.modelo_ofrecido_original} · {fmtUsd(pnEditar.precio_ofrecido_original_usd)}) permanece intacta en auditoría.
            </p>
            <div className="space-y-3 text-xs">
              <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50/70 p-3">
                <div className="flex items-center justify-between">
                  <label className="font-black text-[#001D3D] uppercase">Equipos ({edItems.reduce((a, r) => a + Math.max(1, Number(r.cantidad) || 1), 0)})</label>
                  <button
                    type="button"
                    onClick={() =>
                      setEdItems((prev) => [
                        ...prev,
                        { modelo_ofrecido: "", cantidad: "1", precio_unitario_usd: "", detalle_expansion: "" },
                      ])
                    }
                    className="inline-flex items-center gap-1 rounded-lg bg-[#003566] px-2.5 py-1 text-[11px] font-bold text-white hover:bg-[#001D3D] cursor-pointer"
                  >
                    <Plus className="w-3.5 h-3.5" /> Agregar otro equipo
                  </button>
                </div>
                {edItems.map((row, idx) => (
                  <div key={idx} className="rounded-xl border border-slate-200 bg-white p-2.5 space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="text-[11px] font-black text-[#003566]">Equipo #{idx + 1}</span>
                      <div className="flex items-center gap-2">
                        <span className="text-[11px] font-black text-emerald-700 tabular-nums">
                          {fmtUsd(Math.max(1, Number(row.cantidad) || 1) * (Number(row.precio_unitario_usd) || 0))}
                        </span>
                        {edItems.length > 1 && (
                          <button
                            type="button"
                            onClick={() => setEdItems((prev) => prev.filter((_, i) => i !== idx))}
                            className="p-1 rounded-lg text-rose-600 hover:bg-rose-50 cursor-pointer"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>
                    </div>
                    <input
                      type="text"
                      required
                      value={row.modelo_ofrecido}
                      onChange={(e) =>
                        setEdItems((prev) =>
                          prev.map((r, i) => (i === idx ? { ...r, modelo_ofrecido: e.target.value } : r))
                        )
                      }
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs"
                    />
                    <div className="grid grid-cols-12 gap-2">
                      <input
                        type="number"
                        required
                        min={1}
                        step={1}
                        value={row.cantidad}
                        onChange={(e) =>
                          setEdItems((prev) =>
                            prev.map((r, i) => (i === idx ? { ...r, cantidad: e.target.value } : r))
                          )
                        }
                        placeholder="Cant."
                        className="col-span-3 px-2 py-1.5 rounded-lg border border-slate-300 text-xs tabular-nums"
                      />
                      <input
                        type="number"
                        required
                        min={1}
                        step="0.01"
                        value={row.precio_unitario_usd}
                        onChange={(e) =>
                          setEdItems((prev) =>
                            prev.map((r, i) => (i === idx ? { ...r, precio_unitario_usd: e.target.value } : r))
                          )
                        }
                        placeholder="Precio Unit."
                        className="col-span-4 px-2 py-1.5 rounded-lg border border-slate-300 text-xs tabular-nums"
                      />
                      <input
                        type="text"
                        value={row.detalle_expansion}
                        onChange={(e) =>
                          setEdItems((prev) =>
                            prev.map((r, i) => (i === idx ? { ...r, detalle_expansion: e.target.value } : r))
                          )
                        }
                        placeholder="Expansión (opc.)"
                        className="col-span-5 px-2 py-1.5 rounded-lg border border-slate-300 text-xs"
                      />
                    </div>
                  </div>
                ))}
                <div className="flex items-center justify-between rounded-lg bg-[#001D3D] px-3 py-1.5 text-[11px] text-white">
                  <span>
                    Total Equipos: <b>{edItems.reduce((a, r) => a + Math.max(1, Number(r.cantidad) || 1), 0)}</b>
                  </span>
                  <span className="font-black text-emerald-300 tabular-nums">
                    Total: {fmtUsd(edItems.reduce((a, r) => a + Math.max(1, Number(r.cantidad) || 1) * (Number(r.precio_unitario_usd) || 0), 0))}
                  </span>
                </div>
              </div>
              <div>
                <label className="block font-bold text-slate-700 mb-1">Origen de la Venta</label>
                <div className="grid grid-cols-2 gap-1.5">
                  <button
                    type="button"
                    onClick={() => setEdOrigenVenta("LEAD")}
                    className={`py-2 px-2 rounded-xl border text-[11px] font-black cursor-pointer ${
                      edOrigenVenta === "LEAD"
                        ? "bg-[#003566] border-[#003566] text-white"
                        : "bg-white border-slate-300 text-slate-700"
                    }`}
                  >
                    Lead / Online (8%)
                  </button>
                  <button
                    type="button"
                    onClick={() => setEdOrigenVenta("PASILLO")}
                    className={`py-2 px-2 rounded-xl border text-[11px] font-black cursor-pointer ${
                      edOrigenVenta === "PASILLO"
                        ? "bg-sky-700 border-sky-700 text-white"
                        : "bg-white border-slate-300 text-slate-700"
                    }`}
                  >
                    Pasillo / Tienda (5%)
                  </button>
                </div>
              </div>
              <div>
                <label className="block font-bold text-slate-700 mb-1">N° de Orden Cashea (opcional)</label>
                <input
                  type="text"
                  value={edNroCashea}
                  onChange={(e) => setEdNroCashea(e.target.value.toUpperCase())}
                  placeholder="Ej. CSH-123456"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 font-mono uppercase"
                />
              </div>
              <div>
                <label className="block font-bold text-slate-700 mb-1">Observaciones</label>
                <textarea
                  rows={2}
                  value={edObs}
                  onChange={(e) => setEdObs(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300"
                />
              </div>
              <div>
                <label className="block font-bold text-slate-700 mb-1">Motivo del cambio</label>
                <input
                  type="text"
                  value={edMotivo}
                  onChange={(e) => setEdMotivo(e.target.value)}
                  placeholder="Ej. Cliente pidió upgrade a 16GB RAM"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
              <button type="button" onClick={() => setPnEditar(null)} className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-bold">
                Cancelar
              </button>
              <button type="submit" className="px-4 py-2 rounded-xl bg-[#003566] text-white text-xs font-bold cursor-pointer">
                Guardar Cambios
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Modal Historial Inmutable de Responsabilidad */}
      {pnHistorial && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl w-full max-w-3xl max-h-[90vh] overflow-y-auto p-6 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div>
                <h3 className="text-base font-black text-[#000814]">
                  Historial de Responsabilidad — {pnHistorial.codigo}
                </h3>
                <p className="text-xs text-slate-500">
                  Cliente: <b>{pnHistorial.cliente_nombre}</b> ({pnHistorial.cliente_cedula}) · Asesor Online: <b>{pnHistorial.asesor_online_nombre}</b>
                </p>
              </div>
              <button type="button" onClick={() => setPnHistorial(null)} className="text-slate-400">
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Comparativa 3 columnas */}
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
              <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                <p className="text-[10px] font-black text-slate-500 uppercase">1. Oferta Original Online (Inmutable)</p>
                <p className="font-bold text-slate-900 mt-1">{pnHistorial.modelo_ofrecido_original}</p>
                <p className="font-black text-[#003566] tabular-nums">{fmtUsd(pnHistorial.precio_ofrecido_original_usd)}</p>
                {pnHistorial.observaciones_online_original && (
                  <p className="text-[11px] text-slate-500 mt-1">{pnHistorial.observaciones_online_original}</p>
                )}
              </div>
              <div className="p-3 rounded-xl bg-blue-50/70 border border-blue-200">
                <p className="text-[10px] font-black text-[#003566] uppercase">2. Oferta Vigente / Editada</p>
                <p className="font-bold text-slate-900 mt-1">{pnHistorial.modelo_ofrecido_actual}</p>
                <p className="font-black text-[#003566] tabular-nums">{fmtUsd(pnHistorial.precio_ofrecido_actual_usd)}</p>
                {pnHistorial.observaciones_online && (
                  <p className="text-[11px] text-slate-600 mt-1">{pnHistorial.observaciones_online}</p>
                )}
              </div>
              <div className={`p-3 rounded-xl border ${pnHistorial.tiene_diferencia_vs_prenota ? "bg-red-50 border-red-200" : "bg-emerald-50 border-emerald-200"}`}>
                <p className="text-[10px] font-black uppercase text-slate-600">3. Venta Final en Tienda</p>
                {pnHistorial.venta_final ? (
                  <>
                    <p className="font-bold text-slate-900 mt-1">
                      Nota {pnHistorial.venta_final.numero_venta} ({pnHistorial.venta_final.origen_venta})
                    </p>
                    <p className="font-black text-emerald-800 tabular-nums">{fmtUsd(pnHistorial.venta_final.total_promo_usd)}</p>
                    {pnHistorial.venta_final.equipos.map((e, i) => (
                      <p key={i} className="text-[11px] font-mono text-slate-700 mt-0.5">
                        {e.modelo} · S/N: {e.serial}
                      </p>
                    ))}
                    {pnHistorial.motivo_cambio_tienda && (
                      <p className="text-[11px] text-red-700 font-semibold mt-1">
                        Motivo tienda: {pnHistorial.motivo_cambio_tienda}
                      </p>
                    )}
                  </>
                ) : (
                  <p className="text-slate-500 mt-1">Aún sin facturar en tienda ({pnHistorial.estado}).</p>
                )}
              </div>
            </div>

            {/* Línea de tiempo inmutable */}
            <div className="space-y-2">
              <p className="text-xs font-black text-slate-700">Línea de Tiempo Inmutable</p>
              {(pnHistorial.historial || []).map((h) => (
                <div key={h.id} className="p-3 rounded-xl border border-slate-200 bg-slate-50/70 text-xs flex items-start justify-between gap-3">
                  <div>
                    <span className="px-2 py-0.5 rounded-full bg-[#EDF3FA] text-[#003566] font-black text-[10px]">
                      {h.evento}
                    </span>
                    <span className="ml-2 text-[11px] font-semibold text-slate-600">
                      {h.usuario_nombre} ({h.rol})
                    </span>
                    {h.campo_modificado && (
                      <p className="mt-1 text-slate-800">
                        <b>{h.campo_modificado}:</b>{" "}
                        {h.valor_anterior ? <span className="line-through text-slate-400 mr-1">{h.valor_anterior}</span> : null}
                        <span className="font-bold text-[#003566]">{h.valor_nuevo}</span>
                      </p>
                    )}
                    {h.motivo && <p className="text-[11px] text-slate-500 mt-0.5">Motivo: {h.motivo}</p>}
                  </div>
                  <span className="text-[10px] text-slate-400 shrink-0">
                    {h.timestamp ? new Date(h.timestamp).toLocaleString("es-VE") : ""}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Modal Foto de Cédula Ampliada */}
      {fotoAmpliada && (
        <div
          className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4"
          onClick={() => setFotoAmpliada(null)}
        >
          <div className="bg-white rounded-2xl p-4 max-w-xl w-full space-y-3" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between">
              <h4 className="text-sm font-black text-[#000814]">{fotoAmpliada.titulo}</h4>
              <button type="button" onClick={() => setFotoAmpliada(null)} className="text-slate-400">
                <X className="w-5 h-5" />
              </button>
            </div>
            <img src={fotoAmpliada.url} alt={fotoAmpliada.titulo} className="w-full max-h-[70vh] object-contain rounded-xl border" />
          </div>
        </div>
      )}

      {/* Modal de Confirmación post-creación / edición con Aviso para Tienda (WhatsApp) */}
      {pnConfirmWa && (
        <div
          className="fixed inset-0 z-50 bg-black/60 flex items-center justify-center p-4"
          onClick={() => setPnConfirmWa(null)}
        >
          <div
            className="bg-white rounded-2xl shadow-2xl max-w-lg w-full overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between bg-emerald-50">
              <div className="flex items-center gap-2">
                <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0" />
                <h3 className="text-sm font-black text-emerald-950">{pnConfirmWa.titulo}</h3>
              </div>
              <button
                type="button"
                onClick={() => setPnConfirmWa(null)}
                className="p-1 rounded-lg text-slate-400 hover:text-slate-700 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-5 space-y-4">
              <p className="text-xs text-slate-600">
                Comparte este aviso en el grupo o chat de la tienda destino para agilizar la atención en mostrador:
              </p>
              <pre className="whitespace-pre-wrap font-sans text-xs bg-slate-50 border border-slate-200 rounded-xl p-3.5 max-h-72 overflow-y-auto text-slate-800 leading-relaxed">
                {formatearWhatsAppPreNota(pnConfirmWa.pn, pnConfirmWa.reasig)}
              </pre>

              <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2 pt-1">
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      await navigator.clipboard.writeText(
                        formatearWhatsAppPreNota(pnConfirmWa.pn, pnConfirmWa.reasig)
                      );
                      setCopiadoModalWa(true);
                      setTimeout(() => setCopiadoModalWa(false), 2500);
                    } catch {
                      setError("No se pudo copiar al portapapeles.");
                    }
                  }}
                  className="flex-1 inline-flex items-center justify-center gap-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 px-4 py-2.5 text-xs font-black text-white cursor-pointer"
                >
                  {copiadoModalWa ? (
                    <>
                      <Check className="w-4 h-4" /> ¡Aviso Copiado!
                    </>
                  ) : (
                    <>
                      <Copy className="w-4 h-4" />{" "}
                      {pnConfirmWa.reasig
                        ? "Copiar Aviso de Reasignación para WhatsApp"
                        : "Copiar Aviso para WhatsApp"}
                    </>
                  )}
                </button>
                <a
                  href={`https://wa.me/?text=${encodeURIComponent(
                    formatearWhatsAppPreNota(pnConfirmWa.pn, pnConfirmWa.reasig)
                  )}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-emerald-600 bg-white hover:bg-emerald-50 px-4 py-2.5 text-xs font-bold text-emerald-700"
                >
                  <ExternalLink className="w-4 h-4" />
                  Abrir en WhatsApp
                </a>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Modal Reasignar Tienda */}
      {pnReasignar && (
        <div
          className="fixed inset-0 z-50 bg-black/60 flex items-center justify-center p-4"
          onClick={() => setPnReasignar(null)}
        >
          <div
            className="bg-white rounded-2xl shadow-2xl max-w-md w-full overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between bg-purple-50">
              <h3 className="text-sm font-black text-purple-950 flex items-center gap-2">
                <Repeat2 className="w-4 h-4 text-purple-700" />
                Reasignar Tienda — {pnReasignar.codigo}
              </h3>
              <button
                type="button"
                onClick={() => setPnReasignar(null)}
                className="text-slate-400 hover:text-slate-700 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
            <form onSubmit={confirmarReasignacion} className="p-5 space-y-4 text-xs">
              <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                <p className="text-[11px] text-slate-500">Tienda actual:</p>
                <p className="font-black text-slate-900 text-sm">
                  {pnReasignar.sucursal_destino_nombre}
                </p>
                <p className="text-[11px] text-slate-500 mt-1">
                  Cliente: <b>{pnReasignar.cliente_nombre}</b> · {pnReasignar.modelo_ofrecido_actual}
                </p>
              </div>

              <div>
                <label className="block font-bold text-slate-700 mb-1">Nueva Tienda Destino *</label>
                <select
                  required
                  value={reasigSucId}
                  onChange={(e) => setReasigSucId(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-bold"
                >
                  <option value="">Selecciona nueva tienda...</option>
                  {sucursales
                    .filter((s) => s.id !== pnReasignar.sucursal_destino_id)
                    .map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.nombre}
                      </option>
                    ))}
                </select>
              </div>

              <div>
                <label className="block font-bold text-slate-700 mb-1">Motivo de Reasignación *</label>
                <select
                  value={reasigMotivo}
                  onChange={(e) =>
                    setReasigMotivo(
                      e.target.value as
                        | "SIN_STOCK_EN_TIENDA"
                        | "EQUIPO_MALAS_CONDICIONES"
                        | "SOLICITUD_CLIENTE"
                        | "OTRO"
                    )
                  }
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-bold"
                >
                  <option value="SIN_STOCK_EN_TIENDA">Sin stock en tienda</option>
                  <option value="EQUIPO_MALAS_CONDICIONES">Equipo en malas condiciones</option>
                  <option value="SOLICITUD_CLIENTE">Solicitud del cliente</option>
                  <option value="OTRO">Otro</option>
                </select>
              </div>

              <div>
                <label className="block font-bold text-slate-700 mb-1">
                  Observación {reasigMotivo === "OTRO" ? "*" : "(opcional)"}
                </label>
                <textarea
                  rows={2}
                  required={reasigMotivo === "OTRO"}
                  value={reasigObs}
                  onChange={(e) => setReasigObs(e.target.value)}
                  placeholder="Ej: La unidad en T38 tenía detalle de pantalla, se envía cliente a INFOT."
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs"
                />
              </div>

              <div className="flex items-center justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => setPnReasignar(null)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-slate-700 font-bold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={reasignando || !reasigSucId}
                  className="px-4 py-2 rounded-xl bg-purple-600 hover:bg-purple-700 text-white font-black disabled:opacity-50 cursor-pointer"
                >
                  {reasignando ? "Reasignando..." : "Confirmar Reasignación"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
