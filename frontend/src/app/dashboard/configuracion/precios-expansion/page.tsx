"use client";

import React from "react";
import { ShieldAlert } from "lucide-react";
import PanelPreciosExpansion from "@/components/PanelPreciosExpansion";
import { usarSesion } from "@/contexto/SesionContexto";
import { tienePermisoModulo } from "@/lib/permisos";
import { esRolAdministrativo } from "@/servicios/api";

export default function PaginaConfigPreciosExpansion() {
  const { usuario } = usarSesion();
  const autorizado = usuario
    ? esRolAdministrativo(usuario.rol) ||
      tienePermisoModulo(usuario.permisos_efectivos, "gestionar_precios_expansion", false)
    : false;

  if (!autorizado) {
    return (
      <div className="max-w-lg mx-auto mt-10 bg-white rounded-2xl border border-slate-200 p-8 text-center space-y-2">
        <ShieldAlert className="w-10 h-10 text-red-500 mx-auto" />
        <h2 className="text-lg font-black text-slate-900">Acceso restringido</h2>
        <p className="text-sm text-slate-500">
          Solo Dirección, Administración o usuarios con el permiso{" "}
          <code>gestionar_precios_expansion</code> pueden administrar la Tabla de Precios de Expansión.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <PanelPreciosExpansion />
    </div>
  );
}
