"""Capa oro sintética con el mismo esquema que el diccionario de datos del proyecto.

El precio de bolsa se construye con el ONI de dos meses antes, de modo que el
rezago esperado en las pruebas es conocido.
"""
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

INICIO, FIN = "2023-01-01", "2026-09-30"
REZAGO_REAL = 2


def _oni_mensual() -> pd.Series:
    meses = pd.period_range(INICIO, FIN, freq="M")
    valores = 1.5 * np.sin(np.arange(len(meses)) / 4.0) + 0.3 * np.cos(np.arange(len(meses)) / 1.7)
    return pd.Series(valores, index=meses)


def crear_oro(ruta: Path) -> Path:
    rng = np.random.default_rng(7)
    con = duckdb.connect(str(ruta))

    oni = _oni_mensual()
    fase = oni.map(lambda v: "El Niño" if v >= 0.5 else ("La Niña" if v <= -0.5 else "Neutral"))
    dias = pd.date_range(INICIO, FIN, freq="D")

    dim_fecha = pd.DataFrame({"fecha": dias})
    dim_fecha["fecha_id"] = dim_fecha["fecha"].dt.strftime("%Y%m%d").astype(int)
    dim_fecha["mes_id"] = dim_fecha["fecha"].dt.strftime("%Y%m").astype(int)
    dim_fecha["anio"] = dim_fecha["fecha"].dt.year
    dim_fecha["mes"] = dim_fecha["fecha"].dt.month
    dim_fecha["nombre_mes"] = dim_fecha["fecha"].dt.month_name()
    dim_fecha["trimestre"] = dim_fecha["fecha"].dt.quarter
    dim_fecha["dia_del_mes"] = dim_fecha["fecha"].dt.day
    dim_fecha["dia_semana"] = dim_fecha["fecha"].dt.dayofweek + 1
    dim_fecha["nombre_dia"] = dim_fecha["fecha"].dt.day_name()
    dim_fecha["es_fin_de_semana"] = dim_fecha["dia_semana"] >= 6
    periodo = dim_fecha["fecha"].dt.to_period("M")
    dim_fecha["oni"] = periodo.map(oni).astype(float)
    dim_fecha["fase_enso"] = periodo.map(fase)

    dim_mes = (dim_fecha.groupby("mes_id", as_index=False)
               .agg(anio=("anio", "first"), mes=("mes", "first"), nombre_mes=("nombre_mes", "first"),
                    trimestre=("trimestre", "first"), oni=("oni", "first"), fase_enso=("fase_enso", "first")))
    dim_mes.insert(1, "periodo", dim_mes["mes_id"].astype(str).str[:4] + "-" + dim_mes["mes_id"].astype(str).str[4:])

    municipios = pd.DataFrame({
        "municipio_id": ["05001", "05088", "05360", "05266", "05615"],
        "municipio": ["Medellín", "Bello", "Itagüí", "Envigado", "Rionegro"],
        "departamento": "Antioquia"})
    segmentos = pd.DataFrame({"segmento_id": [1, 2, 3], "segmento": ["Comercial", "Industrial", "Residencial"]})
    recursos = pd.DataFrame({
        "recurso_id": ["HID1", "HID2", "TER1", "SOL1", "EOL1"],
        "nombre_recurso": ["Hidro uno", "Hidro dos", "Termo uno", "Solar uno", "Eolica uno"],
        "tipo_recurso": ["HIDRAULICA", "HIDRAULICA", "TERMICA", "SOLAR", "EOLICA"],
        "estado": "OPERACION", "fecha_operacion": pd.Timestamp("2010-01-01"), "en_catalogo": True})
    estaciones = pd.DataFrame({
        "estacion_id": ["E1", "E2", "E3"], "estacion": ["Uno", "Dos", "Tres"],
        "municipio": ["Medellín", "Bello", "Rionegro"],
        "latitud": [6.2, 6.3, 6.1], "longitud": [-75.5, -75.6, -75.4]})

    # Mercado horario: precio de hoy depende del ONI de hace REZAGO_REAL meses.
    oni_rezagado = oni.shift(REZAGO_REAL).bfill()
    horas = pd.MultiIndex.from_product([dias, range(24)], names=["fecha", "hora"]).to_frame(index=False)
    per = horas["fecha"].dt.to_period("M")
    base = 250 + 220 * per.map(oni_rezagado).astype(float)
    pico = np.where(horas["hora"].between(18, 20), 1.15, 1.0)
    horas["precio_bolsa_cop_kwh"] = np.clip(base * pico + rng.normal(0, 8, len(horas)), 50, None)
    ciclo = 9.0 + 2.5 * np.exp(-((horas["hora"] - 19) ** 2) / 8.0)
    finde = np.where(horas["fecha"].dt.dayofweek >= 5, 0.93, 1.0)
    horas["demanda_kwh"] = ciclo * finde * 1e6
    horas["fecha_id"] = horas["fecha"].dt.strftime("%Y%m%d").astype(int)
    horas["mercado_hora_id"] = horas["fecha_id"].astype("int64") * 100 + horas["hora"]
    fact_mercado = horas[["mercado_hora_id", "fecha_id", "hora", "precio_bolsa_cop_kwh", "demanda_kwh"]]

    # Generación: más térmica cuando el ONI es alto.
    per_dia = dim_fecha["fecha"].dt.to_period("M")
    peso_termica = 0.15 + 0.08 * per_dia.map(oni).astype(float)
    reg = []
    for codigo, share in [("HID1", 0.4), ("HID2", 0.3), ("SOL1", 0.05), ("EOL1", 0.01)]:
        reg.append(pd.DataFrame({"fecha_id": dim_fecha["fecha_id"], "recurso_id": codigo,
                                 "generacion_kwh": share * 1e8 * (1 - peso_termica)}))
    reg.append(pd.DataFrame({"fecha_id": dim_fecha["fecha_id"], "recurso_id": "TER1",
                             "generacion_kwh": 1e8 * peso_termica}))
    gen = pd.concat(reg, ignore_index=True)
    gen["hora"] = 12
    gen["generacion_id"] = gen["fecha_id"].astype(str) + "-12-" + gen["recurso_id"]
    fact_gen = gen[["generacion_id", "fecha_id", "hora", "recurso_id", "generacion_kwh"]]

    emb = 60 + 20 * np.sin(np.arange(len(dias)) / 90.0) - 3 * per_dia.map(oni).astype(float).to_numpy()
    fact_hid = pd.DataFrame({"fecha_id": dim_fecha["fecha_id"], "embalses_pct": emb,
                             "aportes_kwh": 2e8 - 3e7 * per_dia.map(oni).astype(float).to_numpy()})

    clima = []
    for est in estaciones["estacion_id"]:
        lluvia = np.clip(6 - 2 * per_dia.map(oni).astype(float).to_numpy() + rng.normal(0, 1, len(dias)), 0, None)
        clima.append(pd.DataFrame({"fecha_id": dim_fecha["fecha_id"], "estacion_id": est,
                                   "precipitacion_mm": lluvia, "temperatura_c": 22 + rng.normal(0, 1, len(dias))}))
    fact_clima = pd.concat(clima, ignore_index=True)
    fact_clima["clima_id"] = fact_clima["fecha_id"].astype(str) + "-" + fact_clima["estacion_id"]

    meses = dim_mes["mes_id"].tolist()
    ventas = pd.MultiIndex.from_product(
        [meses, municipios["municipio_id"], segmentos["segmento_id"], ["Bolsa", "Contrato"]],
        names=["mes_id", "municipio_id", "segmento_id", "tipo_compra"]).to_frame(index=False)
    ventas["energia_kwh"] = np.where(ventas["tipo_compra"] == "Bolsa", 2.0e6, 7.0e6)
    ventas["valor_cop"] = ventas["energia_kwh"] * 900.0
    ventas["clientes"] = 100

    tablas = {"dim_fecha": dim_fecha, "dim_mes": dim_mes, "dim_municipio": municipios,
              "dim_segmento": segmentos, "dim_recurso": recursos, "dim_estacion": estaciones,
              "fact_ventas_mensual": ventas, "fact_mercado_horario": fact_mercado,
              "fact_generacion_recurso": fact_gen, "fact_hidrologia_diaria": fact_hid,
              "fact_clima_diario": fact_clima}
    for nombre, df in tablas.items():
        con.register("tmp_df", df)
        con.execute(f"create table {nombre} as select * from tmp_df")
        con.unregister("tmp_df")
    con.close()
    return ruta


def crear_bronce_trm(ruta: Path) -> Path:
    """TRM de ejemplo: un registro por día hábil, como llega del Banco de la República."""
    habiles = pd.bdate_range(INICIO, FIN)
    hasta = habiles.to_series().shift(-1) - pd.Timedelta(days=1)
    hasta = hasta.fillna(habiles.to_series())
    df = pd.DataFrame({"valor": 4000 + 5 * np.arange(len(habiles)) % 300,
                       "unidad": "COP", "vigenciadesde": habiles.strftime("%Y-%m-%dT00:00:00.000"),
                       "vigenciahasta": hasta.dt.strftime("%Y-%m-%dT00:00:00.000").to_numpy()})
    df["valor"] = df["valor"].astype(str)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(ruta, index=False)
    return ruta
