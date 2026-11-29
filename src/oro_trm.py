"""Construye fact_trm_diaria en la capa oro a partir del bronce de la TRM.

La TRM llega con un registro por periodo de vigencia (vigenciadesde,
vigenciahasta). Se expande a una fila por día y se validan los valores.
"""
from pathlib import Path
from typing import Dict, Optional, Tuple

import duckdb
import pandas as pd

RUTA_BRONCE_TRM = Path("data/bronze/trm_diaria.parquet")


def _columna(df: pd.DataFrame, candidatas) -> Optional[str]:
    normal = {c.lower().replace("_", ""): c for c in df.columns}
    for nombre in candidatas:
        if nombre in normal:
            return normal[nombre]
    return None


def _a_fecha(serie: pd.Series) -> pd.Series:
    fechas = pd.to_datetime(serie, errors="coerce", utc=True)
    return fechas.dt.tz_localize(None).dt.normalize()


def expandir_trm(bronce: pd.DataFrame) -> Tuple[pd.DataFrame, Dict[str, int]]:
    """Devuelve (tabla diaria, métricas de calidad)."""
    col_valor = _columna(bronce, ["valor", "trm"])
    col_desde = _columna(bronce, ["vigenciadesde", "fecha"])
    col_hasta = _columna(bronce, ["vigenciahasta"])
    if col_valor is None or col_desde is None:
        raise ValueError(f"El bronce de la TRM no tiene valor/vigencia. Columnas: {list(bronce.columns)}")

    df = pd.DataFrame({
        "desde": _a_fecha(bronce[col_desde]),
        "valor": pd.to_numeric(bronce[col_valor], errors="coerce"),
    })
    df["hasta"] = _a_fecha(bronce[col_hasta]) if col_hasta else pd.NaT
    metricas = {"filas_bronce": len(df)}

    invalidas = df["desde"].isna() | df["valor"].isna() | (df["valor"] <= 0)
    metricas["filas_invalidas"] = int(invalidas.sum())
    df = df[~invalidas]

    antes = len(df)
    df = df.sort_values("desde").drop_duplicates("desde", keep="last")
    metricas["duplicados"] = antes - len(df)

    siguiente = df["desde"].shift(-1) - pd.Timedelta(days=1)
    df["hasta"] = df["hasta"].fillna(siguiente).fillna(df["desde"])
    df["hasta"] = df[["hasta", "desde"]].max(axis=1)

    filas = [
        pd.DataFrame({"fecha": pd.date_range(desde, hasta, freq="D"), "trm_cop_usd": valor})
        for desde, hasta, valor in zip(df["desde"], df["hasta"], df["valor"])
    ]
    diaria = pd.concat(filas, ignore_index=True) if filas else pd.DataFrame(columns=["fecha", "trm_cop_usd"])
    diaria = diaria.drop_duplicates("fecha", keep="last").sort_values("fecha").reset_index(drop=True)
    diaria.insert(0, "fecha_id", diaria["fecha"].dt.strftime("%Y%m%d").astype("int32"))
    diaria["fecha"] = diaria["fecha"].dt.date
    metricas["filas_oro"] = len(diaria)
    return diaria, metricas


def construir(con: duckdb.DuckDBPyConnection, ruta_bronce: Path = RUTA_BRONCE_TRM) -> Optional[Dict[str, int]]:
    """Crea la tabla fact_trm_diaria en la base abierta. Devuelve None si no hay bronce."""
    if not Path(ruta_bronce).exists():
        return None
    diaria, metricas = expandir_trm(pd.read_parquet(ruta_bronce))
    con.register("trm_diaria_df", diaria)
    con.execute("create or replace table fact_trm_diaria as select * from trm_diaria_df")
    con.unregister("trm_diaria_df")
    return metricas
