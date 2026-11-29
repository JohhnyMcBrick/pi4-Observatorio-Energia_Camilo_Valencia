"""Pruebas de la EA3: exportación de la capa oro y agregados del dashboard."""
import sys
from pathlib import Path

import duckdb
import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).parent))

import datos_ejemplo  # noqa: E402
from src import exportar_oro, oro_trm  # noqa: E402


@pytest.fixture(scope="module")
def oro(tmp_path_factory):
    carpeta = tmp_path_factory.mktemp("oro")
    ruta = datos_ejemplo.crear_oro(carpeta / "observatorio.duckdb")
    return ruta


def test_exporta_un_parquet_por_tabla(oro, tmp_path):
    con = duckdb.connect(str(oro), read_only=True)
    escritos = exportar_oro.exportar_tablas(con, tmp_path / "oro")
    con.close()
    nombres = {p.stem for p in escritos}
    assert len(escritos) == 11
    assert {"dim_fecha", "fact_mercado_horario", "fact_ventas_mensual"} <= nombres
    assert all(p.exists() and p.stat().st_size > 0 for p in escritos)


def test_agregado_mensual_tiene_los_meses_esperados(oro, tmp_path):
    con = duckdb.connect(str(oro), read_only=True)
    exportar_oro.exportar_agregados(con, tmp_path)
    con.close()
    mensual = pd.read_parquet(tmp_path / "mercado_mensual.parquet")
    esperados = pd.period_range(datos_ejemplo.INICIO, datos_ejemplo.FIN, freq="M")
    assert len(mensual) == len(esperados)
    assert mensual["periodo"].iloc[0] == "2023-01"
    assert mensual["periodo"].iloc[-1] == "2026-09"
    assert mensual["precio_pond_cop_kwh"].notna().all()


def test_agregado_demanda_cubre_24_horas_y_7_dias(oro, tmp_path):
    con = duckdb.connect(str(oro), read_only=True)
    exportar_oro.exportar_agregados(con, tmp_path)
    con.close()
    patron = pd.read_parquet(tmp_path / "patron_demanda.parquet")
    assert patron["hora"].nunique() == 24
    assert patron["dia_semana"].nunique() == 7


def test_trm_se_expande_a_una_fila_por_dia(tmp_path):
    bronce = datos_ejemplo.crear_bronce_trm(tmp_path / "trm_diaria.parquet")
    diaria, metricas = oro_trm.expandir_trm(pd.read_parquet(bronce))
    dias = (pd.Timestamp(datos_ejemplo.FIN) - pd.Timestamp(datos_ejemplo.INICIO)).days + 1
    assert diaria["fecha"].is_unique
    assert len(diaria) >= dias - 3
    assert metricas["filas_invalidas"] == 0
    assert (diaria["trm_cop_usd"] > 0).all()


def test_trm_descarta_valores_invalidos():
    bronce = pd.DataFrame({
        "valor": ["4000", "-5", None, "4100", "4100"],
        "vigenciadesde": ["2026-01-02", "2026-01-03", "2026-01-04", "2026-01-05", "2026-01-05"],
        "vigenciahasta": ["2026-01-02", "2026-01-03", "2026-01-04", "2026-01-05", "2026-01-05"],
    })
    diaria, metricas = oro_trm.expandir_trm(bronce)
    assert metricas["filas_invalidas"] == 2
    assert metricas["duplicados"] == 1
    assert len(diaria) == 2


def test_construir_trm_crea_la_tabla_y_su_agregado(oro, tmp_path):
    copia = tmp_path / "copia.duckdb"
    copia.write_bytes(Path(oro).read_bytes())
    bronce = datos_ejemplo.crear_bronce_trm(tmp_path / "trm_diaria.parquet")
    con = duckdb.connect(str(copia))
    assert oro_trm.construir(con, bronce)["filas_oro"] > 1000
    exportar_oro.exportar_agregados(con, tmp_path / "dash")
    con.close()
    assert (tmp_path / "dash" / "trm_diaria.parquet").exists()
