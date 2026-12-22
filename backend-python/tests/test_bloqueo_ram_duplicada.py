from types import SimpleNamespace

from app.rutas.almacen_control import _equipo_incluye_ram_en_costo_base


def test_equipo_opcion_b_sin_prorrateo_ram_bloqueado():
    eq = SimpleNamespace(
        lote_recepcion_codigo="GUAPARO-297-OPCIONB-20261222",
        nota="Carga Depósito Guaparo 22/12/2026 (Sheet F950)",
    )
    assert _equipo_incluye_ram_en_costo_base(eq) is True


def test_equipo_opcion_b_con_ram_prorrateada_permitido():
    eq = SimpleNamespace(
        lote_recepcion_codigo="GUAPARO-297-OPCIONB-20261222",
        nota="Carga Depósito Guaparo 22/12/2026 | Prorrateado a 1.1.05.01: RAM-DDR4-8G ($24.30)",
    )
    assert _equipo_incluye_ram_en_costo_base(eq) is False


def test_equipo_normal_permitido():
    eq = SimpleNamespace(
        lote_recepcion_codigo="LOTE-NUEVO-2026",
        nota="Recepción normal sin RAM",
    )
    assert _equipo_incluye_ram_en_costo_base(eq) is False
