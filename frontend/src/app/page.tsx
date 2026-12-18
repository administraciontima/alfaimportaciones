"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { usarSesion } from "@/contexto/SesionContexto";
import { obtenerPrimeraRutaPermitida } from "@/lib/permisos";

export default function PaginaInicio() {
  const { usuario, cargandoSesion } = usarSesion();
  const router = useRouter();

  useEffect(() => {
    if (cargandoSesion) return;
    if (usuario) {
      router.replace(
        obtenerPrimeraRutaPermitida(usuario.rol, usuario.permisos_efectivos)
      );
    } else {
      router.replace("/login");
    }
  }, [usuario, cargandoSesion, router]);

  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-50">
      <div className="animate-pulse text-sm font-semibold text-slate-500">
        Cargando Sistema Administrativo ALFA DIGITAL STORE...
      </div>
    </div>
  );
}
