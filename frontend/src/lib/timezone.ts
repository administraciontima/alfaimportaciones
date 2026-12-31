export const CARACAS_TZ = "America/Caracas";

/**
 * Devuelve la fecha actual exacta en Venezuela (America/Caracas, UTC-4)
 * en formato ISO YYYY-MM-DD. Nunca usa UTC ni cambia de día a las 8:00 PM.
 */
export function getTodayCaracas(): string {
  const partes = new Intl.DateTimeFormat("en-CA", {
    timeZone: CARACAS_TZ,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date());
  const y = partes.find((p) => p.type === "year")?.value ?? "2026";
  const m = partes.find((p) => p.type === "month")?.value ?? "01";
  const d = partes.find((p) => p.type === "day")?.value ?? "01";
  return `${y}-${m}-${d}`;
}

/**
 * Formatea una fecha o timestamp ISO como DD/MM/YYYY en zona horaria America/Caracas.
 */
export function formatDateCaracas(iso: string | Date | null | undefined): string {
  if (!iso) return "—";
  if (typeof iso === "string" && /^\d{4}-\d{2}-\d{2}$/.test(iso.trim())) {
    const [y, m, d] = iso.trim().split("-");
    return `${d}/${m}/${y}`;
  }
  const fecha = iso instanceof Date ? iso : new Date(iso);
  if (Number.isNaN(fecha.getTime())) return String(iso);
  return new Intl.DateTimeFormat("es-VE", {
    timeZone: CARACAS_TZ,
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  }).format(fecha);
}

/**
 * Formatea un timestamp ISO como DD/MM/YYYY, hh:mm a en zona horaria America/Caracas.
 */
export function formatDateTimeCaracas(iso: string | Date | null | undefined): string {
  if (!iso) return "—";
  const fecha = iso instanceof Date ? iso : new Date(iso);
  if (Number.isNaN(fecha.getTime())) return String(iso);
  return new Intl.DateTimeFormat("es-VE", {
    timeZone: CARACAS_TZ,
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: true,
  }).format(fecha);
}

/**
 * Calcula los rangos de quincena (YYYY-MM-DD) estrictamente según la fecha actual de Caracas.
 */
export function getQuincenaCaracas(
  modo: "actual" | "q1" | "q2" | "anterior"
): { desde: string; hasta: string } {
  const hoyStr = getTodayCaracas();
  const [yStr, mStr, dStr] = hoyStr.split("-");
  const y = Number(yStr);
  const m = Number(mStr); // 1-12
  const d = Number(dStr);

  const fmt = (yr: number, mo: number, dy: number) =>
    `${yr}-${String(mo).padStart(2, "0")}-${String(dy).padStart(2, "0")}`;
  const ultimoDiaMes = (yr: number, mo: number) => new Date(yr, mo, 0).getDate();

  const modoEfectivo = modo === "actual" ? (d <= 15 ? "q1" : "q2") : modo;
  if (modoEfectivo === "q1") {
    return { desde: fmt(y, m, 1), hasta: fmt(y, m, 15) };
  }
  if (modoEfectivo === "q2") {
    return { desde: fmt(y, m, 16), hasta: fmt(y, m, ultimoDiaMes(y, m)) };
  }
  // anterior
  if (d <= 15) {
    const prevM = m === 1 ? 12 : m - 1;
    const prevY = m === 1 ? y - 1 : y;
    return {
      desde: fmt(prevY, prevM, 16),
      hasta: fmt(prevY, prevM, ultimoDiaMes(prevY, prevM)),
    };
  }
  return { desde: fmt(y, m, 1), hasta: fmt(y, m, 15) };
}
