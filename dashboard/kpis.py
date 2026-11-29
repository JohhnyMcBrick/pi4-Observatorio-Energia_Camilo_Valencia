"""Cálculos de los KPIs del Observatorio. Solo pandas: se prueban sin Streamlit."""
from typing import Optional

import numpy as np
import pandas as pd


def rezago_correlaciones(causa: pd.Series, efecto: pd.Series, max_rezago: int = 6) -> pd.DataFrame:
    """Correlación entre la causa desplazada k meses y el efecto, para k = 0..max_rezago.

    Ambas series deben estar indexadas por mes y ordenadas en el tiempo.
    """
    causa, efecto = causa.align(efecto, join="inner")
    filas = []
    for k in range(max_rezago + 1):
        par = pd.concat([causa.shift(k), efecto], axis=1).dropna()
        corr = par.iloc[:, 0].corr(par.iloc[:, 1]) if len(par) >= 3 else np.nan
        filas.append({"rezago_meses": k, "correlacion": corr, "n_meses": len(par)})
    return pd.DataFrame(filas)


def mejor_rezago(correlaciones: pd.DataFrame) -> Optional[pd.Series]:
    validas = correlaciones.dropna(subset=["correlacion"])
    if validas.empty:
        return None
    return validas.loc[validas["correlacion"].abs().idxmax()]


def tarifa_contrato_mensual(ventas: pd.DataFrame) -> pd.Series:
    """Tarifa de contrato por mes (COP/kWh), usando el valor facturado como aproximación."""
    contrato = ventas[(ventas["tipo_compra"] == "Contrato") & ventas["valor_cop"].notna()]
    por_mes = contrato.groupby("mes_id").agg(valor=("valor_cop", "sum"), energia=("energia_kwh", "sum"))
    return (por_mes["valor"] / por_mes["energia"]).rename("tarifa_contrato_cop_kwh")


def costo_bolsa_vs_contrato(ventas: pd.DataFrame, mercado_mensual: pd.DataFrame) -> pd.DataFrame:
    """Costo mensual de la energía comprada por contrato frente a haberla comprado en bolsa.

    costo_contrato = energía por contrato x tarifa de contrato
    costo_bolsa_hipotetico = energía por contrato x precio de bolsa ponderado por demanda
    sobrecosto = costo_bolsa_hipotetico - costo_contrato (positivo: el contrato ahorró dinero)
    """
    energia = ventas.pivot_table(index="mes_id", columns="tipo_compra", values="energia_kwh",
                                 aggfunc="sum", fill_value=0.0)
    for tipo in ("Contrato", "Bolsa"):
        if tipo not in energia:
            energia[tipo] = 0.0
    base = energia.rename(columns={"Contrato": "energia_contrato_kwh", "Bolsa": "energia_bolsa_kwh"})
    base = base[["energia_contrato_kwh", "energia_bolsa_kwh"]].join(tarifa_contrato_mensual(ventas))
    precios = mercado_mensual.set_index("mes_id")[["periodo", "precio_pond_cop_kwh", "fase_enso"]]
    out = base.join(precios, how="inner").reset_index()
    out["costo_contrato_cop"] = out["energia_contrato_kwh"] * out["tarifa_contrato_cop_kwh"]
    out["costo_bolsa_hipotetico_cop"] = out["energia_contrato_kwh"] * out["precio_pond_cop_kwh"]
    out["sobrecosto_cop"] = out["costo_bolsa_hipotetico_cop"] - out["costo_contrato_cop"]
    out["costo_bolsa_real_cop"] = out["energia_bolsa_kwh"] * out["precio_pond_cop_kwh"]
    return out.sort_values("mes_id").reset_index(drop=True)


def riesgo_por(ventas: pd.DataFrame, mercado_mensual: pd.DataFrame, dimension: str) -> pd.DataFrame:
    """Exposición a bolsa por municipio o segmento.

    exposicion = energía comprada en bolsa x (precio de bolsa - tarifa de contrato) del mes.
    """
    bolsa = ventas[ventas["tipo_compra"] == "Bolsa"]
    precios = mercado_mensual.set_index("mes_id")["precio_pond_cop_kwh"]
    tarifa = tarifa_contrato_mensual(ventas)
    datos = bolsa.merge(precios.rename("precio"), left_on="mes_id", right_index=True, how="inner")
    datos = datos.merge(tarifa, left_on="mes_id", right_index=True, how="left")
    datos["exposicion_cop"] = datos["energia_kwh"] * (datos["precio"] - datos["tarifa_contrato_cop_kwh"])
    out = datos.groupby(dimension).agg(
        energia_bolsa_kwh=("energia_kwh", "sum"), exposicion_cop=("exposicion_cop", "sum")
    )
    total = out["exposicion_cop"].sum()
    out["pct_exposicion"] = out["exposicion_cop"] / total * 100 if total else np.nan
    return out.sort_values("exposicion_cop", ascending=False).reset_index()


def mezcla_generacion(generacion: pd.DataFrame, por: Optional[str] = None) -> pd.DataFrame:
    """Participación (%) de cada tipo de planta, total o por columna (mes_id, fase_enso...)."""
    llaves = [por] if por else []
    suma = generacion.groupby(llaves + ["tipo_recurso"], as_index=False)["generacion_kwh"].sum()
    total = suma.groupby(llaves)["generacion_kwh"].transform("sum") if llaves else suma["generacion_kwh"].sum()
    suma["pct"] = suma["generacion_kwh"] / total * 100
    return suma


def demanda_por_hora(patron: pd.DataFrame) -> pd.DataFrame:
    """Demanda promedio (kWh) por hora del día, a partir de las sumas del agregado."""
    g = patron.groupby("hora", as_index=False).agg(s=("demanda_sum_kwh", "sum"), n=("n_demanda", "sum"))
    g["demanda_prom_kwh"] = g["s"] / g["n"]
    return g[["hora", "demanda_prom_kwh"]]


def hora_pico(patron: pd.DataFrame) -> int:
    por_hora = demanda_por_hora(patron)
    return int(por_hora.loc[por_hora["demanda_prom_kwh"].idxmax(), "hora"])


def demanda_dia_hora(patron: pd.DataFrame) -> pd.DataFrame:
    """Matriz día de la semana x hora con la demanda promedio."""
    g = patron.groupby(["dia_semana", "nombre_dia", "hora"], as_index=False).agg(
        s=("demanda_sum_kwh", "sum"), n=("n_demanda", "sum"))
    g["demanda_prom_kwh"] = g["s"] / g["n"]
    return g[["dia_semana", "nombre_dia", "hora", "demanda_prom_kwh"]]


def minimo_anual_embalses(hidrologia: pd.DataFrame) -> pd.DataFrame:
    h = hidrologia.dropna(subset=["embalses_pct"]).copy()
    h["anio"] = pd.to_datetime(h["fecha"]).dt.year
    idx = h.groupby("anio")["embalses_pct"].idxmin()
    out = h.loc[idx, ["anio", "fecha", "embalses_pct"]].rename(
        columns={"fecha": "fecha_minimo", "embalses_pct": "minimo_pct"})
    return out.reset_index(drop=True)


def simular_cobertura(costos: pd.DataFrame, pct_bolsa_objetivo: float) -> float:
    """Ahorro estimado (COP) de fijar un porcentaje máximo de energía en bolsa.

    Para cada mes se mueve a contrato la energía de bolsa que excede el objetivo.
    Ahorro neto = energía movida x (precio de bolsa - tarifa de contrato); puede ser negativo.
    """
    c = costos.copy()
    total = c["energia_contrato_kwh"] + c["energia_bolsa_kwh"]
    exceso = (c["energia_bolsa_kwh"] - total * pct_bolsa_objetivo).clip(lower=0)
    diferencial = c["precio_pond_cop_kwh"] - c["tarifa_contrato_cop_kwh"]
    return float((exceso * diferencial).sum())
