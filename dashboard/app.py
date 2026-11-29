"""Dashboard del Observatorio Energía y Clima (EnerAndes).

Lee los agregados de la capa oro que genera `python -m src.exportar_oro`
(carpeta dashboard/datos). Ejecutar con:

    streamlit run dashboard/app.py
"""
import os
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import kpis

DIR_DATOS = Path(os.environ.get("DASHBOARD_DATOS", Path(__file__).parent / "datos"))
NOMBRES = ["hidrologia_diaria", "mercado_diario", "mercado_mensual", "patron_demanda",
           "generacion_mensual", "clima_mensual", "ventas_mensual", "trm_diaria"]
FASES = ["El Niño", "Neutral", "La Niña", "Sin dato"]

st.set_page_config(page_title="Observatorio Energía y Clima", layout="wide")


@st.cache_data(show_spinner=False)
def cargar(directorio: str) -> dict:
    datos = {}
    for nombre in NOMBRES:
        ruta = Path(directorio) / f"{nombre}.parquet"
        if ruta.exists():
            datos[nombre] = pd.read_parquet(ruta)
    for nombre in ("hidrologia_diaria", "mercado_diario", "trm_diaria"):
        if nombre in datos:
            datos[nombre]["fecha"] = pd.to_datetime(datos[nombre]["fecha"])
    for nombre in ("mercado_mensual", "generacion_mensual", "clima_mensual", "ventas_mensual"):
        if nombre in datos:
            mes = datos[nombre]["mes_id"].astype(int)
            datos[nombre]["fecha_mes"] = pd.to_datetime(
                (mes // 100).astype(str) + "-" + (mes % 100).astype(str).str.zfill(2) + "-01")
    return datos


datos = cargar(str(DIR_DATOS))
faltan = [n for n in NOMBRES if n not in datos and n != "trm_diaria"]
if faltan:
    st.error("Faltan datos de la capa oro: " + ", ".join(faltan)
             + ". Ejecuta `python -m src.exportar_oro` o descarga el artefacto "
               "`dashboard-datos` del workflow y cópialo en dashboard/datos/.")
    st.stop()

st.title("Observatorio Energía y Clima")
st.caption("EnerAndes S.A.S. E.S.P. · Fuentes: XM, IDEAM, NOAA, ventas internas y TRM (Banco de la República)")

# ---------------------------------------------------------------- filtros
fechas = datos["mercado_diario"]["fecha"]
rango = st.sidebar.date_input("Rango de fechas", (fechas.min().date(), fechas.max().date()),
                              min_value=fechas.min().date(), max_value=fechas.max().date())
inicio, fin = (rango if isinstance(rango, (tuple, list)) and len(rango) == 2 else (rango[0], rango[0]))
inicio, fin = pd.Timestamp(inicio), pd.Timestamp(fin)

fases_disp = [f for f in FASES if f in set(datos["mercado_diario"]["fase_enso"].dropna())]
fases = st.sidebar.multiselect("Fase ENSO", fases_disp, default=fases_disp)
ventas_all = datos["ventas_mensual"]
municipios = st.sidebar.multiselect("Municipio", sorted(ventas_all["municipio"].unique()))
segmentos = st.sidebar.multiselect("Segmento", sorted(ventas_all["segmento"].unique()))
tipos = st.sidebar.multiselect("Tipo de compra", sorted(ventas_all["tipo_compra"].unique()))
st.sidebar.caption("Municipio, segmento y tipo de compra filtran las ventas de EnerAndes. "
                   "Fecha y fase ENSO filtran todo.")


def en_rango(df: pd.DataFrame, col: str) -> pd.DataFrame:
    return df[(df[col] >= inicio) & (df[col] <= fin + pd.offsets.MonthEnd(0))]


def por_fase(df: pd.DataFrame) -> pd.DataFrame:
    return df[df["fase_enso"].isin(fases)] if fases else df


hidro = por_fase(en_rango(datos["hidrologia_diaria"], "fecha"))
diario = por_fase(en_rango(datos["mercado_diario"], "fecha"))
mensual = por_fase(en_rango(datos["mercado_mensual"], "fecha_mes"))
gener = por_fase(en_rango(datos["generacion_mensual"], "fecha_mes"))
clima = en_rango(datos["clima_mensual"], "fecha_mes")
ventas = por_fase(en_rango(ventas_all, "fecha_mes"))
if municipios:
    ventas = ventas[ventas["municipio"].isin(municipios)]
if segmentos:
    ventas = ventas[ventas["segmento"].isin(segmentos)]
patron = datos["patron_demanda"]
patron = patron[(pd.to_datetime(dict(year=patron["anio"], month=patron["mes"], day=1)) >= inicio.replace(day=1))
                & (pd.to_datetime(dict(year=patron["anio"], month=patron["mes"], day=1)) <= fin)]

# ------------------------------------------------------------------- KPIs
k1, k2, k3, k4, k5 = st.columns(5)
if not diario.empty:
    k1.metric("Precio de bolsa promedio", f"{diario['precio_prom_cop_kwh'].mean():,.0f} COP/kWh")
    k2.metric("Precio máximo horario", f"{diario['precio_max_cop_kwh'].max():,.0f} COP/kWh")
if not hidro.empty:
    ultimo = hidro.dropna(subset=["embalses_pct"]).iloc[-1]
    k3.metric("Embalses (último dato)", f"{ultimo['embalses_pct']:.1f} %", help=str(ultimo["fecha"].date()))
if not gener.empty:
    mezcla_total = kpis.mezcla_generacion(gener)
    hidraulica = mezcla_total.loc[mezcla_total["tipo_recurso"] == "HIDRAULICA", "pct"].sum()
    k4.metric("Generación hidráulica", f"{hidraulica:.1f} %")
if not patron.empty:
    k5.metric("Hora pico de demanda", f"{kpis.hora_pico(patron):02d}:00")

pestanas = st.tabs(["1. Riesgo hídrico", "2. Clima y precio", "3. Matriz de generación",
                    "4. Demanda", "5. Impacto en EnerAndes", "6. Pregunta propia: dólar"])

# ------------------------------------------------------- 1. riesgo hídrico
with pestanas[0]:
    st.subheader("Volumen útil de los embalses")
    if hidro.empty:
        st.info("Sin datos para los filtros elegidos.")
    else:
        fig = px.scatter(hidro, x="fecha", y="embalses_pct", color="fase_enso",
                 labels={"embalses_pct": "Volumen útil (%)", "fecha": "", "fase_enso": "Fase ENSO"})
        fig.add_scatter(x=hidro["fecha"], y=hidro["embalses_pct"], mode="lines",
                line=dict(color="gray", width=1), showlegend=False)
        st.plotly_chart(fig, width="stretch")
        c1, c2 = st.columns(2)
        c1.markdown("**Mínimo anual del volumen útil**")
        c1.dataframe(kpis.minimo_anual_embalses(hidro).assign(
            fecha_minimo=lambda d: pd.to_datetime(d["fecha_minimo"]).dt.date), hide_index=True)
        resumen = hidro.groupby("fase_enso")["embalses_pct"].agg(["mean", "min"]).round(1)
        c2.markdown("**Volumen útil por fase ENSO (promedio y mínimo, %)**")
        c2.dataframe(resumen.rename(columns={"mean": "promedio", "min": "mínimo"}))
        st.caption("La serie de la capa oro empieza donde empieza la extracción de XM; "
                   "los eventos 2015-2016 y 2023-2024 solo se comparan en el tramo disponible.")

# --------------------------------------------------------- 2. clima -> precio
with pestanas[1]:
    st.subheader("Rezago entre ONI, lluvia y precio de bolsa")
    max_rez = st.slider("Rezago máximo (meses)", 3, 12, 6)
    precio = mensual.set_index("mes_id")["precio_pond_cop_kwh"]
    oni = mensual.set_index("mes_id")["oni"]
    lluvia = clima.groupby("mes_id")["precipitacion_prom_mm_dia"].mean()
    corr_oni = kpis.rezago_correlaciones(oni, precio, max_rez).assign(variable="ONI")
    corr_lluvia = kpis.rezago_correlaciones(lluvia, precio, max_rez).assign(variable="Lluvia (IDEAM)")
    corr = pd.concat([corr_oni, corr_lluvia], ignore_index=True)
    if corr["correlacion"].notna().any():
        fig = px.bar(corr, x="rezago_meses", y="correlacion", color="variable", barmode="group",
                     labels={"rezago_meses": "Rezago (meses)", "correlacion": "Correlación con el precio",
                             "variable": ""})
        fig.update_yaxes(range=[-1, 1])
        st.plotly_chart(fig, width="stretch")
        for etiqueta, tabla in (("ONI", corr_oni), ("Lluvia", corr_lluvia)):
            mejor = kpis.mejor_rezago(tabla)
            if mejor is not None:
                st.write(f"{etiqueta}: la mayor correlación con el precio aparece con **{int(mejor['rezago_meses'])} "
                         f"meses** de rezago (r = {mejor['correlacion']:.2f}, {int(mejor['n_meses'])} meses).")
    else:
        st.info("Se necesitan al menos 3 meses con datos para calcular la correlación.")
    st.caption("La correlación no prueba causalidad. La lluvia es el promedio de las estaciones del IDEAM "
               "disponibles en Antioquia.")

# ------------------------------------------------------- 3. matriz generación
with pestanas[2]:
    st.subheader("Mezcla de generación")
    if gener.empty:
        st.info("Sin datos para los filtros elegidos.")
    else:
        mensual_mezcla = kpis.mezcla_generacion(gener, por="fecha_mes")
        fig = px.area(mensual_mezcla, x="fecha_mes", y="pct", color="tipo_recurso",
                      labels={"pct": "% de la generación", "fecha_mes": "", "tipo_recurso": "Tipo"})
        st.plotly_chart(fig, width="stretch")
        fase_mezcla = kpis.mezcla_generacion(gener, por="fase_enso")
        fig2 = px.bar(fase_mezcla, x="fase_enso", y="pct", color="tipo_recurso", barmode="stack",
                      labels={"pct": "% de la generación", "fase_enso": "Fase ENSO", "tipo_recurso": "Tipo"})
        st.markdown("**Mezcla según la fase ENSO**")
        st.plotly_chart(fig2, width="stretch")

# ------------------------------------------------------------- 4. demanda
with pestanas[3]:
    st.subheader("Patrones de demanda")
    if patron.empty:
        st.info("Sin datos para los filtros elegidos.")
    else:
        matriz = kpis.demanda_dia_hora(patron)
        pivote = matriz.pivot(index="nombre_dia", columns="hora", values="demanda_prom_kwh")
        orden = matriz.drop_duplicates("nombre_dia").sort_values("dia_semana")["nombre_dia"]
        fig = px.imshow(pivote.loc[orden] / 1e6, aspect="auto", color_continuous_scale="YlOrRd",
                        labels={"x": "Hora", "y": "", "color": "GWh"})
        st.plotly_chart(fig, width="stretch")
        c1, c2 = st.columns(2)
        por_hora = kpis.demanda_por_hora(patron)
        c1.plotly_chart(px.line(por_hora, x="hora", y="demanda_prom_kwh",
                                labels={"hora": "Hora", "demanda_prom_kwh": "Demanda promedio (kWh)"},
                                title="Demanda promedio por hora"), width="stretch")
        por_mes = patron.groupby("mes", as_index=False).agg(s=("demanda_sum_kwh", "sum"), n=("n_demanda", "sum"))
        por_mes["demanda_prom_kwh"] = por_mes["s"] / por_mes["n"]
        c2.plotly_chart(px.bar(por_mes, x="mes", y="demanda_prom_kwh",
                               labels={"mes": "Mes", "demanda_prom_kwh": "Demanda promedio (kWh)"},
                               title="Demanda promedio por mes del año"), width="stretch")
        st.write(f"La hora pico es las **{kpis.hora_pico(patron):02d}:00**.")

# ------------------------------------------------ 5. impacto en EnerAndes
with pestanas[4]:
    st.subheader("Contrato frente a bolsa")
    ventas_t = ventas[ventas["tipo_compra"].isin(tipos)] if tipos else ventas
    if ventas.empty or mensual.empty:
        st.info("Sin datos para los filtros elegidos.")
    else:
        costos = kpis.costo_bolsa_vs_contrato(ventas, mensual)
        if costos.empty:
            st.info("Sin meses en común entre las ventas y el mercado para los filtros elegidos.")
        else:
            fig = go.Figure()
            fig.add_bar(x=costos["periodo"], y=costos["costo_contrato_cop"] / 1e6, name="Costo por contrato")
            fig.add_bar(x=costos["periodo"], y=costos["costo_bolsa_hipotetico_cop"] / 1e6,
                        name="Mismo volumen comprado en bolsa")
            fig.update_layout(barmode="group", yaxis_title="Millones de COP", xaxis_title="")
            st.plotly_chart(fig, width="stretch")
            total = costos["sobrecosto_cop"].sum() / 1e6
            st.write(f"Diferencia acumulada en el periodo: **{total:,.0f} millones de COP** "
                     "(positiva: comprar por contrato resultó más barato que la bolsa).")
        c1, c2 = st.columns(2)
        for columna, dimension, titulo in ((c1, "municipio", "Municipios"), (c2, "segmento", "Segmentos")):
            riesgo = kpis.riesgo_por(ventas, mensual, dimension)
            if not riesgo.empty:
                columna.markdown(f"**Exposición a bolsa por {dimension}**")
                columna.plotly_chart(px.bar(riesgo.head(10), x="exposicion_cop", y=dimension, orientation="h",
                                            labels={"exposicion_cop": "Exposición (COP)", dimension: ""}),
                                     width="stretch")
        st.caption("El costo por contrato usa el valor facturado del Excel de EnerAndes como aproximación de la "
                   "tarifa de contrato. La exposición es energía comprada en bolsa por la diferencia entre el "
                   "precio de bolsa del mes y esa tarifa.")

# ------------------------------------------------------ 6. pregunta propia
with pestanas[5]:
    st.subheader("¿El dólar presiona el precio de bolsa?")
    if "trm_diaria" not in datos:
        st.info("No hay datos de la TRM en la capa oro. Ejecuta el pipeline con la fuente `trm`.")
    else:
        trm = datos["trm_diaria"]
        union = diario.merge(trm, on="fecha", how="inner")
        if union.empty:
            st.info("Sin datos para los filtros elegidos.")
        else:
            union["mes"] = union["fecha"].dt.to_period("M").dt.to_timestamp()
            mes = union.groupby("mes", as_index=False).agg(
                trm=("trm_cop_usd", "mean"), precio=("precio_prom_cop_kwh", "mean"))
            fig = go.Figure()
            fig.add_scatter(x=mes["mes"], y=mes["precio"], name="Precio de bolsa (COP/kWh)")
            fig.add_scatter(x=mes["mes"], y=mes["trm"], name="TRM (COP/USD)", yaxis="y2")
            fig.update_layout(yaxis=dict(title="COP/kWh"),
                              yaxis2=dict(title="COP/USD", overlaying="y", side="right"))
            st.plotly_chart(fig, width="stretch")
            c1, c2 = st.columns(2)
            c1.plotly_chart(px.scatter(union, x="trm_cop_usd", y="precio_prom_cop_kwh", color="fase_enso",
                                       opacity=0.5, labels={"trm_cop_usd": "TRM (COP/USD)",
                                                            "precio_prom_cop_kwh": "Precio de bolsa (COP/kWh)",
                                                            "fase_enso": "Fase ENSO"}),
                            width="stretch")
            r_total = union["trm_cop_usd"].corr(union["precio_prom_cop_kwh"])
            c2.metric("Correlación TRM y precio (diaria)", f"{r_total:.2f}")
            por = union.groupby("fase_enso").apply(
                lambda d: d["trm_cop_usd"].corr(d["precio_prom_cop_kwh"]), include_groups=False
            ).rename("correlación").round(2)
            c2.markdown("**Correlación dentro de cada fase ENSO**")
            c2.dataframe(por)
            st.caption("Comparar dentro de cada fase separa el efecto del clima del efecto del dólar.")
