"use client";

import React, { useEffect, useState } from "react";
import { AlertTriangle, Cpu, Save, X } from "lucide-react";
import { solicitarApi } from "@/servicios/api";
import type { EquipoInventario } from "@/tipos/logistica";

const FAMILIAS_POR_MARCA: Record<string, Array<{ val: string; label: string }>> = {
  INTEL: [
    { val: "CELERON_PENTIUM", label: "Celeron / Pentium" },
    { val: "CORE_I3", label: "Core i3" },
    { val: "CORE_I5", label: "Core i5" },
    { val: "CORE_I7", label: "Core i7" },
  ],
  AMD: [
    { val: "ATHLON_A_SERIES", label: "Athlon / A-Series" },
    { val: "RYZEN_3", label: "Ryzen 3" },
    { val: "RYZEN_5", label: "Ryzen 5" },
    { val: "RYZEN_7", label: "Ryzen 7" },
  ],
};

const GENERACIONES_POR_FAMILIA: Record<string, string[]> = {
  CELERON_PENTIUM: ['13"', '14"', '15.6"'],
  ATHLON_A_SERIES: ['13"', '14"', '15.6"'],
  CORE_I3: ["3ra Gen", "4ta Gen", "5ta Gen", "6ta Gen", "7ma Gen", "8va Gen", "9na Gen", "10ma Gen", "11va Gen", "12va Gen", "13va Gen"],
  CORE_I5: ["3ra Gen", "4ta Gen", "5ta Gen", "6ta Gen", "7ma Gen", "8va Gen", "9na Gen", "10ma Gen", "11va Gen", "12va Gen", "13va Gen"],
  CORE_I7: ["3ra Gen", "4ta Gen", "5ta Gen", "6ta Gen", "7ma Gen", "8va Gen", "9na Gen", "10ma Gen", "11va Gen", "12va Gen", "13va Gen"],
  RYZEN_3: ["Serie 2000", "Serie 3000", "Serie 4000", "Serie 5000", "Serie 6000/7020", "Serie 7000"],
  RYZEN_5: ["Serie 2000", "Serie 3000", "Serie 4000", "Serie 5000", "Serie 6000", "Serie 7000"],
  RYZEN_7: ["Serie 2000", "Serie 3000", "Serie 4000", "Serie 5000", "Serie 6000", "Serie 7000"],
};

interface CalcPreview {
  encontrado: boolean;
  precio_tabulador_usd: number | null;
  desglose?: {
    precio_base_cpu: number;
    adicional_ssd: number;
    adicional_ram: number;
    adicional_pantalla: number;
    adicional_serie_h: number;
    adicional_tactil: number;
    adicional_grafica: number;
  };
}

interface Props {
  equipo: EquipoInventario | null;
  alCerrar: () => void;
  alGuardar: () => Promise<void> | void;
}

export default function ModalCompletarFichaTabulador({ equipo, alCerrar, alGuardar }: Props) {
  const [marcaCpu, setMarcaCpu] = useState("INTEL");
  const [familiaCpu, setFamiliaCpu] = useState("CORE_I5");
  const [generacionCpu, setGeneracionCpu] = useState("8va Gen");
  const [procesadorTxt, setProcesadorTxt] = useState("");
  const [ramGb, setRamGb] = useState(8);
  const [tipoRam, setTipoRam] = useState("DDR4");
  const [ssdGb, setSsdGb] = useState(256);
  const [pantalla, setPantalla] = useState('14"');
  const [esSerieH, setEsSerieH] = useState(false);
  const [esTactil, setEsTactil] = useState(false);
  const [tieneGrafica, setTieneGrafica] = useState(false);
  const [preview, setPreview] = useState<CalcPreview | null>(null);
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!equipo) return;
    const m = equipo.marca_cpu || "INTEL";
    const fam = equipo.familia_cpu || (m === "AMD" ? "RYZEN_5" : "CORE_I5");
    const gens = GENERACIONES_POR_FAMILIA[fam] || ["8va Gen"];
    setMarcaCpu(m);
    setFamiliaCpu(fam);
    setGeneracionCpu(equipo.generacion_cpu || gens[0]);
    setProcesadorTxt(equipo.procesador || "");
    setRamGb(equipo.ram_gb || 8);
    setTipoRam(equipo.tipo_ram || "DDR4");
    setSsdGb(equipo.ssd_gb || 256);
    setPantalla(equipo.pantalla_pulgadas || '14"');
    setEsSerieH(Boolean(equipo.es_serie_h));
    setEsTactil(Boolean(equipo.es_tactil));
    setTieneGrafica(Boolean(equipo.tiene_grafica_dedicada));
    setError(null);
  }, [equipo]);

  useEffect(() => {
    if (!equipo) return;
    let activo = true;
    solicitarApi<CalcPreview>("/api/tabulador-precios/calcular", {
      method: "POST",
      body: JSON.stringify({
        marca_cpu: marcaCpu,
        familia_cpu: familiaCpu,
        generacion_cpu: generacionCpu,
        ram_gb: ramGb,
        tipo_ram: tipoRam,
        ssd_gb: ssdGb,
        pantalla_pulgadas: pantalla,
        es_serie_h: esSerieH,
        es_tactil: esTactil,
        tiene_grafica_dedicada: tieneGrafica,
        texto_procesador: procesadorTxt,
      }),
    })
      .then((res) => {
        if (activo) setPreview(res);
      })
      .catch(() => {
        if (activo) setPreview(null);
      });
    return () => {
      activo = false;
    };
  }, [
    equipo,
    marcaCpu,
    familiaCpu,
    generacionCpu,
    ramGb,
    tipoRam,
    ssdGb,
    pantalla,
    esSerieH,
    esTactil,
    tieneGrafica,
    procesadorTxt,
  ]);

  if (!equipo) return null;

  const familias = FAMILIAS_POR_MARCA[marcaCpu] || FAMILIAS_POR_MARCA.INTEL;
  const generaciones = GENERACIONES_POR_FAMILIA[familiaCpu] || [];

  const guardarFicha = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setGuardando(true);
    try {
      await solicitarApi(`/api/inventario/equipos/${equipo.id}/ficha-tecnica`, {
        method: "PATCH",
        body: JSON.stringify({
          procesador: procesadorTxt.trim() || `${marcaCpu} ${familiaCpu} ${generacionCpu}`,
          ram: `${ramGb}GB ${tipoRam}`,
          almacenamiento: ssdGb >= 1000 ? "1TB SSD" : `${ssdGb}GB SSD`,
          marca_cpu: marcaCpu,
          familia_cpu: familiaCpu,
          generacion_cpu: generacionCpu,
          ram_gb: ramGb,
          tipo_ram: tipoRam,
          ssd_gb: ssdGb,
          pantalla_pulgadas: pantalla,
          es_serie_h: esSerieH,
          es_tactil: esTactil,
          tiene_grafica_dedicada: tieneGrafica,
          especificaciones_verificadas: true,
        }),
      });
      await alGuardar();
      alCerrar();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "No se pudo guardar la ficha técnica.");
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
      <div className="w-full max-w-2xl rounded-2xl border border-slate-200 bg-white shadow-2xl overflow-hidden max-h-[92vh] flex flex-col">
        <div className="flex items-center justify-between border-b border-slate-100 bg-[#EDF3FA] px-5 py-4">
          <div className="flex items-center gap-2">
            <Cpu className="w-4 h-4 text-[#003566]" />
            <div>
              <h3 className="text-sm font-black text-[#001D3D]">
                Completar Ficha Técnica · Tabulador 2026
              </h3>
              <p className="text-[11px] font-medium text-slate-600">
                {equipo.modelo} · S/N <span className="font-mono font-bold">{equipo.serial}</span>
              </p>
            </div>
          </div>
          <button type="button" onClick={alCerrar} className="rounded-lg p-1.5 text-slate-500 hover:bg-white">
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={guardarFicha} className="p-5 space-y-4 overflow-y-auto">
          {error && (
            <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-xs font-semibold text-red-700">
              <AlertTriangle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Marca CPU</label>
              <select
                value={marcaCpu}
                onChange={(e) => {
                  const m = e.target.value;
                  setMarcaCpu(m);
                  const f = FAMILIAS_POR_MARCA[m][0].val;
                  setFamiliaCpu(f);
                  setGeneracionCpu(GENERACIONES_POR_FAMILIA[f][0]);
                }}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-bold"
              >
                <option value="INTEL">Intel</option>
                <option value="AMD">AMD Ryzen / Athlon</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Familia</label>
              <select
                value={familiaCpu}
                onChange={(e) => {
                  const f = e.target.value;
                  setFamiliaCpu(f);
                  setGeneracionCpu((GENERACIONES_POR_FAMILIA[f] || [""])[0]);
                }}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-bold"
              >
                {familias.map((f) => (
                  <option key={f.val} value={f.val}>
                    {f.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Generación / Serie</label>
              <select
                value={generacionCpu}
                onChange={(e) => setGeneracionCpu(e.target.value)}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-bold"
              >
                {generaciones.map((g) => (
                  <option key={g} value={g}>
                    {g}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Detalle Procesador (auto-detecta Serie H / HQ / HK)
            </label>
            <input
              type="text"
              value={procesadorTxt}
              onChange={(e) => setProcesadorTxt(e.target.value)}
              placeholder="Ej. AMD Ryzen 5 5600H / Intel Core i5-1135G7"
              className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs"
            />
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">RAM (GB)</label>
              <select
                value={ramGb}
                onChange={(e) => setRamGb(Number(e.target.value))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-bold"
              >
                {[8, 16, 24, 32].map((v) => (
                  <option key={v} value={v}>
                    {v} GB
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Tipo RAM</label>
              <select
                value={tipoRam}
                onChange={(e) => setTipoRam(e.target.value)}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-bold"
              >
                <option value="DDR4">DDR4 / DDR5</option>
                <option value="DDR3">DDR3</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">SSD</label>
              <select
                value={ssdGb}
                onChange={(e) => setSsdGb(Number(e.target.value))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-bold"
              >
                <option value={128}>128 GB</option>
                <option value={256}>256 GB</option>
                <option value={480}>480 GB</option>
                <option value={512}>512 GB</option>
                <option value={1000}>1 TB</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Pantalla</label>
              <select
                value={pantalla}
                onChange={(e) => setPantalla(e.target.value)}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-bold"
              >
                {['12.5"', '13"', '14"', '15.6"', '17.3"'].map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="flex flex-wrap gap-4 pt-1">
            <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-700 cursor-pointer">
              <input type="checkbox" checked={esSerieH} onChange={(e) => setEsSerieH(e.target.checked)} />
              Serie H / HQ / HK (+$10)
            </label>
            <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-700 cursor-pointer">
              <input type="checkbox" checked={esTactil} onChange={(e) => setEsTactil(e.target.checked)} />
              Táctil (+$10)
            </label>
            <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={tieneGrafica}
                onChange={(e) => setTieneGrafica(e.target.checked)}
              />
              Gráfica Dedicada (+$20)
            </label>
          </div>

          {preview?.encontrado && preview.desglose && (
            <div className="rounded-xl border border-[#003566]/20 bg-[#EDF3FA] p-4 space-y-2 tabular-nums">
              <div className="flex items-center justify-between">
                <span className="text-xs font-black uppercase text-[#003566]">
                  Precio Calculado Tabulador 2026
                </span>
                <span className="text-xl font-black text-[#001D3D]">
                  ${Number(preview.precio_tabulador_usd || 0).toFixed(2)}
                </span>
              </div>
              <div className="flex flex-wrap gap-2 text-[11px] text-slate-700">
                <span>Base CPU: ${preview.desglose.precio_base_cpu}</span>
                {preview.desglose.adicional_ram > 0 && <span>· RAM: +${preview.desglose.adicional_ram}</span>}
                {preview.desglose.adicional_ssd > 0 && <span>· SSD: +${preview.desglose.adicional_ssd}</span>}
                {preview.desglose.adicional_pantalla > 0 && (
                  <span>· Pantalla: +${preview.desglose.adicional_pantalla}</span>
                )}
                {preview.desglose.adicional_serie_h > 0 && (
                  <span>· Serie H: +${preview.desglose.adicional_serie_h}</span>
                )}
                {preview.desglose.adicional_tactil > 0 && (
                  <span>· Táctil: +${preview.desglose.adicional_tactil}</span>
                )}
                {preview.desglose.adicional_grafica > 0 && (
                  <span>· Gráfica: +${preview.desglose.adicional_grafica}</span>
                )}
              </div>
              {equipo.precio_personalizado && (
                <p className="text-[11px] font-semibold text-amber-800">
                  Este equipo tiene candado de precio manual (${Number(equipo.precio_promo_usd).toFixed(2)}); al guardar la ficha se conservará su precio manual.
                </p>
              )}
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
            <button
              type="button"
              onClick={alCerrar}
              className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-bold text-slate-600"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={guardando}
              className="inline-flex items-center gap-1.5 rounded-xl bg-[#003566] hover:bg-[#001D3D] px-4 py-2 text-xs font-bold text-white disabled:opacity-50"
            >
              <Save className="w-3.5 h-3.5" />
              {guardando ? "Guardando..." : "Guardar Ficha y Calcular Precio"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
