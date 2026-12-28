"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { Bell } from "lucide-react";
import { solicitarApi } from "@/servicios/api";
import { EVENTO_SYNC_GLOBAL } from "@/lib/autoSync";

export default function CampanaAlertasAuditoria() {
  const [pendientes, setPendientes] = useState<number>(0);

  const cargar = useCallback(async () => {
    try {
      const res = await solicitarApi<{ pendientes: number; criticas_pendientes: number }>(
        "/api/auditoria/alertas/contador"
      );
      setPendientes(Number(res.pendientes || 0));
    } catch {
      // Silencioso si no tiene acceso o red offline
    }
  }, []);

  useEffect(() => {
    void cargar();
    const timer = setInterval(() => void cargar(), 60000);
    const onSync = () => void cargar();
    window.addEventListener(EVENTO_SYNC_GLOBAL, onSync);
    return () => {
      clearInterval(timer);
      window.removeEventListener(EVENTO_SYNC_GLOBAL, onSync);
    };
  }, [cargar]);

  return (
    <Link
      href="/dashboard/auditoria/alertas"
      title={
        pendientes > 0
          ? `${pendientes} alerta(s) crítica(s) de auditoría sin revisar`
          : "Centro de Alertas Críticas de Auditoría (sin pendientes)"
      }
      className={`relative inline-flex items-center justify-center p-1.5 rounded-lg border transition-colors ${
        pendientes > 0
          ? "bg-red-50 border-red-300 text-red-700 hover:bg-red-100"
          : "bg-white/80 border-gray-200/80 text-slate-600 hover:bg-white hover:text-[#003566]"
      }`}
    >
      <Bell className="w-4 h-4" />
      {pendientes > 0 && (
        <span className="absolute -top-1.5 -right-1.5 min-w-[18px] h-[18px] px-1 rounded-full bg-red-600 text-white text-[10px] font-black flex items-center justify-center shadow-xs tabular-nums">
          {pendientes > 99 ? "99+" : pendientes}
        </span>
      )}
    </Link>
  );
}
