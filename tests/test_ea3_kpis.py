"""Pruebas de la EA3: cálculo de los KPIs que usa el dashboard."""
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "dashboard"))
sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(RAIZ))

import datos_ejemplo  # noqa: E402
import kpis  # noqa: E402
from src import exportar_oro  # noqa: E402


@pytest.fixture(scope="module")
def agregados(tmp_path_factory):
    carpeta = tmp_path_factory.mktemp("kpis")
    ruta = datos_ejemplo.crear_oro(carpeta / "o.duckdb")
    con = duckdb.connect(str(ruta), read_only=True)
    exportar_oro.exportar_agregados(con, carpeta / "dash")
    con.close()
    return {p.stem: pd.read_parquet(p) for p in (carpeta / "dash").glob("*.parquet")}


def test_rezago_detecta_los_meses_de_retraso_del_oni(agregados):
    mensual = agregados["mercado_mensual"].set_index("mes_id")
    corr = kpis.rezago_correlaciones(mensual["oni"], mensual["precio_pond_cop_kwh"], max_rezago=6)
    assert int(kpis.mejor_rezago(corr)["rezago_meses"]) == datos_ejemplo.REZAGO_REAL


def test_costo_bolsa_vs_contrato_con_cifras_conocidas():
    ventas = pd.DataFrame({
        "mes_id": [202601, 202601], "tipo_compra": ["Contrato", "Bolsa"],
        "energia_kwh": [1000.0, 500.0], "valor_cop": [800_000.0, 400_000.0],
        "municipio": ["A", "A"], "segmento": ["Residencial", "Residencial"]})
    mercado = pd.DataFrame({"mes_id": [202601], "periodo": ["2026-01"],
                            "precio_pond_cop_kwh": [1200.0], "fase_enso": ["El Niño"]})
    out = kpis.costo_bolsa_vs_contrato(ventas, mercado).iloc[0]
    assert out["tarifa_contrato_cop_kwh"] == pytest.approx(800.0)
    assert out["costo_contrato_cop"] == pytest.approx(800_000.0)
    assert out["costo_bolsa_hipotetico_cop"] == pytest.approx(1_200_000.0)
    assert out["sobrecosto_cop"] == pytest.approx(400_000.0)
    assert out["costo_bolsa_real_cop"] == pytest.approx(600_000.0)


def test_hora_pico_es_la_de_mayor_demanda():
    patron = pd.DataFrame({"hora": [0, 1, 19, 19], "demanda_sum_kwh": [10.0, 20.0, 50.0, 70.0],
                           "n_demanda": [1, 1, 2, 2]})
    assert kpis.hora_pico(patron) == 19


def test_hora_pico_en_datos_de_ejemplo_es_la_noche(agregados):
    assert kpis.hora_pico(agregados["patron_demanda"]) == 19


def test_mezcla_de_generacion_suma_cien(agregados):
    mezcla = kpis.mezcla_generacion(agregados["generacion_mensual"], por="mes_id")
    sumas = mezcla.groupby("mes_id")["pct"].sum()
    assert np.allclose(sumas, 100.0)


def test_riesgo_por_municipio_reparte_el_total(agregados):
    ventas, mercado = agregados["ventas_mensual"], agregados["mercado_mensual"]
    riesgo = kpis.riesgo_por(ventas, mercado, "municipio")
    assert riesgo["pct_exposicion"].sum() == pytest.approx(100.0)
    assert set(riesgo["municipio"]) == set(ventas["municipio"])


def test_simulacion_de_cobertura_ahorra_cuando_bolsa_supera_contrato():
    costos = pd.DataFrame({"energia_contrato_kwh": [800.0], "energia_bolsa_kwh": [200.0],
                           "precio_pond_cop_kwh": [1000.0], "tarifa_contrato_cop_kwh": [800.0]})
    # Objetivo 10 %: se mueven 100 kWh de bolsa a contrato, ahorro 100 x 200
    assert kpis.simular_cobertura(costos, 0.10) == pytest.approx(20_000.0)
    assert kpis.simular_cobertura(costos, 0.30) == 0.0
