"""Genera docs/informe_final.pdf con las cifras de la capa oro.

Uso:
    python -m src.informe
    python -m src.informe --datos dashboard/datos --salida docs/informe_final.pdf --autor "Nombre Apellido"

Lee los agregados de dashboard/datos (python -m src.exportar_oro) y, si existen,
los conteos de data/bronze y data/silver para la sección de calidad. Todas las
cifras del texto se calculan; nada está escrito a mano.
"""
import argparse
import sys
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.enums import TA_JUSTIFY  # noqa: E402
from reportlab.lib.pagesizes import letter  # noqa: E402
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet  # noqa: E402
from reportlab.lib.units import inch  # noqa: E402
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate,  # noqa: E402
                                Spacer, Table, TableStyle)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
import kpis  # noqa: E402

NOMBRES = ["hidrologia_diaria", "mercado_diario", "mercado_mensual", "patron_demanda",
           "generacion_mensual", "clima_mensual", "ventas_mensual", "trm_diaria", "resumen_oro"]
AZUL, NARANJA, GRIS = "#1f4e79", "#d9822b", "#6b7280"


def cargar(directorio: Path) -> Dict[str, pd.DataFrame]:
    datos = {}
    for nombre in NOMBRES:
        ruta = Path(directorio) / f"{nombre}.parquet"
        if ruta.exists():
            datos[nombre] = pd.read_parquet(ruta)
    faltan = [n for n in NOMBRES if n not in datos and n not in ("trm_diaria", "resumen_oro")]
    if faltan:
        raise SystemExit(f"Faltan agregados en {directorio}: {faltan}. Ejecuta python -m src.exportar_oro")
    for nombre in ("hidrologia_diaria", "mercado_diario", "trm_diaria"):
        if nombre in datos:
            datos[nombre]["fecha"] = pd.to_datetime(datos[nombre]["fecha"])
    for nombre in ("mercado_mensual", "generacion_mensual", "clima_mensual", "ventas_mensual"):
        mes = datos[nombre]["mes_id"].astype(int)
        datos[nombre]["fecha_mes"] = pd.to_datetime(
            (mes // 100).astype(str) + "-" + (mes % 100).astype(str).str.zfill(2) + "-01")
    return datos


def millones(valor: float) -> str:
    return f"{valor / 1e6:,.0f}".replace(",", ".")


def num(valor: float, dec: int = 0) -> str:
    texto = f"{valor:,.{dec}f}"
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


# -------------------------------------------------------------- hallazgos
def calcular(datos: Dict[str, pd.DataFrame]) -> dict:
    h: dict = {}
    mm, hid, gen = datos["mercado_mensual"], datos["hidrologia_diaria"], datos["generacion_mensual"]
    ventas, clima, patron = datos["ventas_mensual"], datos["clima_mensual"], datos["patron_demanda"]
    diario = datos["mercado_diario"]

    h["inicio"], h["fin"] = diario["fecha"].min().date(), diario["fecha"].max().date()
    h["meses"] = len(mm)
    h["precio_prom"] = diario["precio_prom_cop_kwh"].mean()
    h["precio_max"] = diario["precio_max_cop_kwh"].max()
    por_fase = diario.groupby("fase_enso")["precio_prom_cop_kwh"].mean()
    h["precio_por_fase"] = por_fase.to_dict()

    h["embalses_ultimo"] = hid.dropna(subset=["embalses_pct"]).iloc[-1]
    minimos = kpis.minimo_anual_embalses(hid)
    h["embalses_minimos"] = minimos
    h["embalses_por_fase"] = hid.groupby("fase_enso")["embalses_pct"].mean().to_dict()

    precio = mm.set_index("mes_id")["precio_pond_cop_kwh"]
    h["corr_oni"] = kpis.rezago_correlaciones(mm.set_index("mes_id")["oni"], precio, 6)
    lluvia = clima.groupby("mes_id")["precipitacion_prom_mm_dia"].mean()
    h["corr_lluvia"] = kpis.rezago_correlaciones(lluvia, precio, 6)
    h["mejor_oni"] = kpis.mejor_rezago(h["corr_oni"])
    h["mejor_lluvia"] = kpis.mejor_rezago(h["corr_lluvia"])

    total = kpis.mezcla_generacion(gen)
    h["mezcla_total"] = total.set_index("tipo_recurso")["pct"].to_dict()
    por = kpis.mezcla_generacion(gen, por="fase_enso")
    h["mezcla_fase"] = {f: g.set_index("tipo_recurso")["pct"].to_dict() for f, g in por.groupby("fase_enso")}

    h["hora_pico"] = kpis.hora_pico(patron)
    por_hora = kpis.demanda_por_hora(patron).set_index("hora")["demanda_prom_kwh"]
    h["demanda_pico"], h["demanda_valle"] = por_hora.max(), por_hora.min()
    h["hora_valle"] = int(por_hora.idxmin())
    matriz = kpis.demanda_dia_hora(patron)
    finde = matriz[matriz["dia_semana"] >= 6]["demanda_prom_kwh"].mean()
    semana = matriz[matriz["dia_semana"] < 6]["demanda_prom_kwh"].mean()
    h["finde_vs_semana"] = (finde / semana - 1) * 100
    mes_prom = patron.groupby("mes").apply(lambda d: d["demanda_sum_kwh"].sum() / d["n_demanda"].sum(),
                                            include_groups=False)
    h["mes_max_demanda"], h["mes_min_demanda"] = int(mes_prom.idxmax()), int(mes_prom.idxmin())

    costos = kpis.costo_bolsa_vs_contrato(ventas, mm)
    h["costos"] = costos
    e_bolsa, e_total = ventas.loc[ventas["tipo_compra"] == "Bolsa", "energia_kwh"].sum(), ventas["energia_kwh"].sum()
    h["pct_bolsa"] = e_bolsa / e_total * 100 if e_total else np.nan
    h["sobrecosto_total"] = costos["sobrecosto_cop"].sum()
    h["sobrecosto_fase"] = costos.groupby("fase_enso")["sobrecosto_cop"].mean().to_dict()
    h["riesgo_municipio"] = kpis.riesgo_por(ventas, mm, "municipio")
    h["riesgo_segmento"] = kpis.riesgo_por(ventas, mm, "segmento")
    validos = costos.dropna(subset=["tarifa_contrato_cop_kwh", "precio_pond_cop_kwh"])
    h["meses_bolsa_mas_cara"] = int((validos["precio_pond_cop_kwh"] > validos["tarifa_contrato_cop_kwh"]).sum())
    h["meses_comparados"] = len(validos)
    h["ahorro_10"] = kpis.simular_cobertura(costos, 0.10)
    h["ahorro_10_elnino"] = kpis.simular_cobertura(costos[costos["fase_enso"] == "El Niño"], 0.10)

    if "trm_diaria" in datos:
        union = diario.merge(datos["trm_diaria"], on="fecha", how="inner")
        h["trm_dias"] = len(union)
        h["trm_corr"] = union["trm_cop_usd"].corr(union["precio_prom_cop_kwh"]) if len(union) > 2 else np.nan
        h["trm_corr_fase"] = {f: g["trm_cop_usd"].corr(g["precio_prom_cop_kwh"])
                              for f, g in union.groupby("fase_enso") if len(g) > 10}
        h["trm_union"] = union
    return h


# ---------------------------------------------------------------- gráficos
def _guardar(fig, ruta: Path) -> Path:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(ruta, dpi=150)
    plt.close(fig)
    return ruta


def graficos(datos: dict, h: dict, carpeta: Path) -> Dict[str, Path]:
    g: Dict[str, Path] = {}
    plt.rcParams.update({"font.size": 8, "axes.spines.top": False, "axes.spines.right": False})
    tam = (6.6, 2.6)

    fig, ax = plt.subplots(figsize=(6.6, 2.4))
    cajas = [("Fuentes\nXM · IDEAM · NOAA\nExcel · TRM", 0.00), ("Bronce\nParquet +\nlinaje", 0.21),
             ("Plata\npandera +\ncuarentena", 0.42), ("Oro\ndbt + DuckDB\nesquema estrella", 0.63),
             ("Dashboard\ne informe", 0.84)]
    for texto, x in cajas:
        ax.add_patch(FancyBboxPatch((x, 0.25), 0.16, 0.5, boxstyle="round,pad=0.01", fc="#e8f0f8", ec=AZUL))
        ax.text(x + 0.08, 0.5, texto, ha="center", va="center", fontsize=7.5)
    for x in (0.165, 0.375, 0.585, 0.795):
        ax.annotate("", xy=(x + 0.04, 0.5), xytext=(x, 0.5), arrowprops=dict(arrowstyle="->", color=GRIS))
    ax.text(0.5, 0.05, "GitHub Actions ejecuta todo el flujo cada día y publica la capa oro como artefacto",
            ha="center", fontsize=7.5, color=GRIS)
    ax.set_xlim(-0.01, 1.01), ax.set_ylim(0, 1), ax.axis("off")
    g["arquitectura"] = _guardar(fig, carpeta / "informe_arquitectura.png")

    hid = datos["hidrologia_diaria"]
    fig, ax = plt.subplots(figsize=tam)
    ax.plot(hid["fecha"], hid["embalses_pct"], color=AZUL, lw=1.2)
    ax.fill_between(hid["fecha"], 0, hid["embalses_pct"].where(hid["fase_enso"] == "El Niño"),
                    color=NARANJA, alpha=0.25, label="Fase El Niño")
    ax.set_ylabel("Volumen útil (%)"), ax.legend(frameon=False, loc="lower left")
    g["p1"] = _guardar(fig, carpeta / "informe_p1_embalses.png")

    fig, ax = plt.subplots(figsize=tam)
    ancho = 0.38
    for i, (nombre, tabla, color) in enumerate((("ONI", h["corr_oni"], AZUL), ("Lluvia", h["corr_lluvia"], NARANJA))):
        ax.bar(tabla["rezago_meses"] + (i - 0.5) * ancho, tabla["correlacion"], ancho, label=nombre, color=color)
    ax.axhline(0, color=GRIS, lw=0.6), ax.set_ylim(-1, 1)
    ax.set_xlabel("Rezago (meses)"), ax.set_ylabel("Correlación con el precio"), ax.legend(frameon=False)
    g["p2"] = _guardar(fig, carpeta / "informe_p2_rezago.png")

    gen = datos["generacion_mensual"]
    mezcla = kpis.mezcla_generacion(gen, por="fecha_mes").pivot(index="fecha_mes", columns="tipo_recurso", values="pct")
    fig, ax = plt.subplots(figsize=tam)
    ax.stackplot(mezcla.index, mezcla.fillna(0).T.values, labels=mezcla.columns, alpha=0.9)
    ax.set_ylabel("% de la generación"), ax.set_ylim(0, 100)
    ax.legend(frameon=False, fontsize=6.5, ncol=3, loc="lower left")
    g["p3"] = _guardar(fig, carpeta / "informe_p3_generacion.png")

    matriz = kpis.demanda_dia_hora(datos["patron_demanda"])
    pivote = matriz.pivot(index="dia_semana", columns="hora", values="demanda_prom_kwh") / 1e6
    fig, ax = plt.subplots(figsize=tam)
    im = ax.imshow(pivote.values, aspect="auto", cmap="YlOrRd")
    ax.set_xticks(range(0, 24, 3)), ax.set_xticklabels(range(0, 24, 3))
    ax.set_yticks(range(len(pivote))), ax.set_yticklabels(["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"][:len(pivote)])
    ax.set_xlabel("Hora"), fig.colorbar(im, ax=ax, label="GWh", pad=0.01)
    g["p4"] = _guardar(fig, carpeta / "informe_p4_demanda.png")

    c = h["costos"]
    fig, ax = plt.subplots(figsize=tam)
    x = np.arange(len(c))
    ax.bar(x - 0.2, c["costo_contrato_cop"] / 1e6, 0.4, label="Costo por contrato", color=AZUL)
    ax.bar(x + 0.2, c["costo_bolsa_hipotetico_cop"] / 1e6, 0.4, label="Mismo volumen en bolsa", color=NARANJA)
    ax.set_ylabel("Millones de COP")
    paso = max(1, len(c) // 10)
    ax.set_xticks(x[::paso])
    ax.set_xticklabels(c["periodo"].iloc[::paso], rotation=45, ha="right")
    ax.legend(frameon=False, loc="upper left")
    g["p5"] = _guardar(fig, carpeta / "informe_p5_costos.png")

    if "trm_union" in h and len(h["trm_union"]):
        u = h["trm_union"]
        mes = u.groupby(u["fecha"].dt.to_period("M").dt.to_timestamp()).agg(
            trm=("trm_cop_usd", "mean"), precio=("precio_prom_cop_kwh", "mean"))
        fig, ax = plt.subplots(figsize=tam)
        ax.plot(mes.index, mes["precio"], color=AZUL, label="Precio de bolsa (COP/kWh)")
        ax2 = ax.twinx()
        ax2.plot(mes.index, mes["trm"], color=NARANJA, label="TRM (COP/USD)")
        ax2.spines["right"].set_visible(True)
        lineas = ax.get_lines() + ax2.get_lines()
        ax.legend(lineas, [l.get_label() for l in lineas], frameon=False, loc="upper left")
        g["p6"] = _guardar(fig, carpeta / "informe_p6_trm.png")
    return g


# ------------------------------------------------------------------ textos
def _fase(h: dict, mapa: str, fase: str) -> Optional[float]:
    return h[mapa].get(fase)


def hallazgos_texto(h: dict) -> Dict[str, str]:
    t: Dict[str, str] = {}
    u = h["embalses_ultimo"]
    minimos = h["embalses_minimos"]
    peor = minimos.loc[minimos["minimo_pct"].idxmin()]
    t["p1"] = (f"Entre {h['inicio']:%m/%Y} y {h['fin']:%m/%Y} el volumen útil más bajo fue {num(peor['minimo_pct'], 1)} % "
               f"({pd.to_datetime(peor['fecha_minimo']):%d/%m/%Y}). El último dato disponible es {num(u['embalses_pct'], 1)} % "
               f"({u['fecha']:%d/%m/%Y}).")
    nino, neutral = _fase(h, "embalses_por_fase", "El Niño"), _fase(h, "embalses_por_fase", "Neutral")
    if nino is not None and neutral is not None:
        t["p1"] += (f" Los días de fase El Niño el promedio fue {num(nino, 1)} %, frente a {num(neutral, 1)} % "
                    f"en fase Neutral ({num(nino - neutral, 1)} puntos de diferencia).")

    o, ll = h["mejor_oni"], h["mejor_lluvia"]
    partes = []
    if o is not None:
        partes.append(f"el ONI se asocia con el precio con {int(o['rezago_meses'])} meses de rezago (r = {num(o['correlacion'], 2)})")
    if ll is not None:
        partes.append(f"la lluvia de las estaciones del IDEAM, con {int(ll['rezago_meses'])} meses (r = {num(ll['correlacion'], 2)})")
    t["p2"] = ("Con precios mensuales ponderados por demanda, " + " y ".join(partes) + ". "
               if partes else "No hay suficientes meses para calcular rezagos. ")
    t["p2"] += (f"La muestra tiene {h['meses']} meses, por lo que las correlaciones indican asociación y no "
                "demuestran causalidad.")

    mt = h["mezcla_total"]
    hidr, term = mt.get("HIDRAULICA", 0.0), mt.get("TERMICA", 0.0)
    t["p3"] = (f"La generación hidráulica aportó {num(hidr, 1)} % de la energía y la térmica {num(term, 1)} %; "
               f"solar y eólica sumaron {num(mt.get('SOLAR', 0.0) + mt.get('EOLICA', 0.0), 1)} %.")
    mn, mneu = h["mezcla_fase"].get("El Niño", {}), h["mezcla_fase"].get("Neutral", {})
    if mn and mneu:
        t["p3"] += (f" En fase El Niño la hidráulica baja a {num(mn.get('HIDRAULICA', 0.0), 1)} % y la térmica sube a "
                    f"{num(mn.get('TERMICA', 0.0), 1)} %; en fase Neutral son {num(mneu.get('HIDRAULICA', 0.0), 1)} % y "
                    f"{num(mneu.get('TERMICA', 0.0), 1)} %.")

    t["p4"] = (f"La hora pico es las {h['hora_pico']:02d}:00 con {num(h['demanda_pico'] / 1e6, 2)} GWh promedio, y el valle "
               f"ocurre a las {h['hora_valle']:02d}:00 con {num(h['demanda_valle'] / 1e6, 2)} GWh. Los fines de semana la "
               f"demanda es {num(abs(h['finde_vs_semana']), 1)} % "
               f"{'menor' if h['finde_vs_semana'] < 0 else 'mayor'} que entre semana. El mes de mayor demanda "
               f"es el {h['mes_max_demanda']} y el de menor, el {h['mes_min_demanda']}.")

    mun, seg = h["riesgo_municipio"], h["riesgo_segmento"]
    t["p5"] = (f"EnerAndes compró {num(h['pct_bolsa'], 1)} % de su energía en bolsa. Comprar por contrato en lugar de "
               f"bolsa representó una diferencia acumulada de {millones(h['sobrecosto_total'])} millones de COP "
               f"({'a favor del contrato' if h['sobrecosto_total'] >= 0 else 'a favor de la bolsa'}).")
    if len(mun):
        top = mun.iloc[0]
        t["p5"] += (f" El municipio con mayor exposición es {top['municipio']} ({num(top['pct_exposicion'], 1)} % del total)"
                    + (f", seguido de {mun.iloc[1]['municipio']} ({num(mun.iloc[1]['pct_exposicion'], 1)} %)" if len(mun) > 1 else "")
                    + ".")
    if len(seg):
        t["p5"] += f" Por segmento, el mayor es {seg.iloc[0]['segmento']} ({num(seg.iloc[0]['pct_exposicion'], 1)} %)."
    t["p5"] += (f" En {h['meses_bolsa_mas_cara']} de {h['meses_comparados']} meses el precio de bolsa superó la "
                "tarifa de contrato.")
    sf = h["sobrecosto_fase"]
    if "El Niño" in sf and "Neutral" in sf:
        t["p5"] += (f" El mes promedio en El Niño tuvo una diferencia de {millones(sf['El Niño'])} millones de COP, "
                    f"frente a {millones(sf['Neutral'])} en Neutral.")

    if "trm_corr" in h and not np.isnan(h["trm_corr"]):
        t["p6"] = (f"Pregunta propia: ¿el precio del dólar presiona el precio de bolsa? Sobre {num(h['trm_dias'])} días en común, "
                   f"la correlación entre la TRM y el precio de bolsa es {num(h['trm_corr'], 2)}.")
        if h["trm_corr_fase"]:
            texto = ", ".join(f"{f}: {num(r, 2)}" for f, r in h["trm_corr_fase"].items())
            t["p6"] += f" Dentro de cada fase ENSO: {texto}."
        fuerte = abs(h["trm_corr"]) >= 0.3
        t["p6"] += (" La asociación es relevante y conviene incluir el dólar al fijar la cobertura."
                    if fuerte else " La asociación es débil: en este periodo el clima explica más el precio que el dólar.")
    else:
        t["p6"] = "No hay datos de la TRM en la capa oro; la pregunta propia no se pudo calcular."
    return t


def recomendaciones(h: dict) -> List[str]:
    r = []
    ahorro, ahorro_n = h["ahorro_10"], h["ahorro_10_elnino"]
    if ahorro_n > 0:
        r.append(f"<b>Limitar la bolsa a 10 % de la energía en meses de El Niño.</b> Con los precios históricos, mover a "
                 f"contrato el exceso sobre ese 10 % en esos meses habría ahorrado {millones(ahorro_n)} millones de COP "
                 f"(sobre todo el periodo: {millones(ahorro)} millones). Hoy la bolsa pesa {num(h['pct_bolsa'], 1)} %.")
    else:
        r.append(f"<b>Mantener la cobertura actual.</b> Limitar la bolsa a 10 % no habría ahorrado dinero en el periodo "
                 f"({millones(ahorro)} millones de COP); la bolsa pesa {num(h['pct_bolsa'], 1)} % de la energía.")
    o = h["mejor_oni"]
    if o is not None:
        r.append(f"<b>Usar el ONI como alerta temprana.</b> El efecto sobre el precio aparece unos {int(o['rezago_meses'])} "
                 "meses después del ONI: cuando NOAA reporte ONI >= 0,5, cerrar contratos para los meses siguientes "
                 "antes de que el precio de bolsa reaccione.")
    mun = h["riesgo_municipio"]
    if len(mun) >= 3:
        top3 = mun.head(3)
        r.append(f"<b>Renegociar primero los contratos de {', '.join(top3['municipio'])}.</b> Concentran "
                 f"{num(top3['pct_exposicion'].sum(), 1)} % de la exposición a bolsa.")
    seg = h["riesgo_segmento"]
    if len(seg):
        r.append(f"<b>Priorizar el segmento {seg.iloc[0]['segmento']}</b> en la política de cobertura, porque aporta "
                 f"{num(seg.iloc[0]['pct_exposicion'], 1)} % de la exposición.")
    if "trm_corr" in h and not np.isnan(h["trm_corr"]) and abs(h["trm_corr"]) >= 0.3:
        r.append("<b>Incorporar la TRM en el modelo de precios.</b> La asociación con el precio de bolsa es "
                 "suficiente para incluirla en los escenarios de compra.")
    nino = h["embalses_por_fase"].get("El Niño")
    if nino is not None:
        r.append(f"<b>Seguir el volumen útil de los embalses.</b> En fase El Niño promedió {num(nino, 1)} %; "
                 "definir un umbral interno de revisión de cobertura sobre ese valor.")
    return r


def resumen_calidad(raiz: Path) -> Optional[pd.DataFrame]:
    silver = raiz / "data" / "silver"
    if not silver.exists():
        return None
    filas = []
    con = duckdb.connect()
    for ruta in sorted(silver.glob("*.parquet")):
        if ruta.stem.endswith("_cuarentena"):
            continue
        n = con.execute(f"select count(*) from read_parquet('{ruta.as_posix()}')").fetchone()[0]
        cuarentena = silver / f"{ruta.stem.split('_')[0]}_cuarentena.parquet"
        cuarentena_alt = silver / f"{ruta.stem}_cuarentena.parquet"
        q = next((p for p in (cuarentena_alt, cuarentena) if p.exists()), None)
        nq = con.execute(f"select count(*) from read_parquet('{q.as_posix()}')").fetchone()[0] if q else 0
        bronce = raiz / "data" / "bronze" / f"{ruta.stem}.parquet"
        nb = con.execute(f"select count(*) from read_parquet('{bronce.as_posix()}')").fetchone()[0] if bronce.exists() else None
        filas.append((ruta.stem, nb, n, nq))
    con.close()
    return pd.DataFrame(filas, columns=["tabla", "bronce", "plata", "cuarentena"]) if filas else None


# --------------------------------------------------------------------- PDF
def estilos():
    base = getSampleStyleSheet()
    return {
        "titulo": ParagraphStyle("t", parent=base["Title"], fontSize=22, textColor=colors.HexColor(AZUL)),
        "h1": ParagraphStyle("h1", parent=base["Heading1"], fontSize=14, textColor=colors.HexColor(AZUL), spaceAfter=6),
        "h2": ParagraphStyle("h2", parent=base["Heading2"], fontSize=11, textColor=colors.HexColor(AZUL), spaceAfter=3),
        "cuerpo": ParagraphStyle("c", parent=base["BodyText"], fontSize=9.5, leading=13.5, alignment=TA_JUSTIFY),
        "viñeta": ParagraphStyle("v", parent=base["BodyText"], fontSize=9.5, leading=13.5, leftIndent=12, bulletIndent=2),
        "pie": ParagraphStyle("p", parent=base["BodyText"], fontSize=7.5, textColor=colors.HexColor(GRIS)),
    }


def _pie(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(colors.HexColor(GRIS))
    canvas.drawString(0.8 * inch, 0.5 * inch, "Observatorio Energía y Clima · EnerAndes S.A.S. E.S.P.")
    canvas.drawRightString(letter[0] - 0.8 * inch, 0.5 * inch, f"Página {doc.page}")
    canvas.restoreState()


def _tabla(filas, anchos=None):
    t = Table(filas, colWidths=anchos, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(AZUL)), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 8), ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd5e1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f1f5f9")]),
        ("ALIGN", (1, 1), (-1, -1), "RIGHT")]))
    return t


def construir_pdf(datos: dict, h: dict, g: Dict[str, Path], destino: Path, autor: str,
                  reglas: int, raiz: Path) -> int:
    s = estilos()
    t = hallazgos_texto(h)
    ancho = 6.6 * inch
    historia = []

    def figura(clave):
        return Image(str(g[clave]), width=ancho, height=ancho * (2.6 / 6.6)) if clave in g else Spacer(1, 1)

    historia += [Spacer(1, 0.6 * inch), Paragraph("¿Nos vamos a apagar?", s["titulo"]),
                 Paragraph("Observatorio Energía y Clima Colombia · Informe de hallazgos para la gerencia de "
                           "EnerAndes S.A.S. E.S.P.", s["h2"]),
                 Paragraph(f"{autor} · Proyecto Integrado IV · IU Digital de Antioquia · {date.today():%d/%m/%Y}", s["pie"]),
                 Spacer(1, 0.25 * inch), Paragraph("Resumen ejecutivo", s["h1"])]
    resumen = [
        f"El análisis cubre {h['meses']} meses ({h['inicio']:%m/%Y} a {h['fin']:%m/%Y}) con datos de XM, IDEAM, NOAA, "
        "las ventas de EnerAndes y la TRM.",
        f"El precio de bolsa promedió {num(h['precio_prom'])} COP/kWh y llegó a {num(h['precio_max'])} COP/kWh en una hora.",
        t["p1"], t["p2"], t["p5"]]
    historia += [Paragraph(x, s["viñeta"], bulletText="•") for x in resumen]
    historia += [Spacer(1, 6), Paragraph("Decisión que se propone", s["h2"]),
                 Paragraph(recomendaciones(h)[0], s["cuerpo"]), PageBreak()]

    historia += [Paragraph("1. Contexto y arquitectura", s["h1"]),
                 Paragraph("Colombia depende de la hidroelectricidad. Cuando el fenómeno de El Niño reduce la lluvia, los "
                           "embalses bajan, entran las plantas térmicas y el precio de bolsa sube. EnerAndes decide cuánta "
                           "energía comprar por contrato y cuánta dejar expuesta a la bolsa, pero la información que "
                           "necesita está en fuentes distintas: XM, IDEAM, NOAA y archivos internos.", s["cuerpo"]),
                 Spacer(1, 6),
                 Paragraph("La solución integra esas fuentes con una arquitectura medallion. Un flujo de Python extrae los "
                           "datos tal como llegan (bronce), los limpia y valida con pandera (plata) y los modela como "
                           "esquema estrella con dbt sobre DuckDB (oro). El dashboard y este informe leen únicamente la "
                           "capa oro, y un workflow de GitHub Actions repite todo cada día con pruebas automáticas.",
                           s["cuerpo"]),
                 Spacer(1, 6), figura("arquitectura")]
    oro = datos.get("resumen_oro")
    if oro is not None:
        filas = [["Tabla de la capa oro", "Filas"]] + [[r.tabla, num(r.filas)] for r in oro.itertuples()]
        historia += [Spacer(1, 6), Paragraph("Tablas de la capa oro", s["h2"]), _tabla(filas, [3.2 * inch, 1.2 * inch])]
    historia.append(PageBreak())

    historia += [Paragraph("2. Calidad de los datos", s["h1"]),
                 Paragraph(f"Cada tabla pasa por reglas automáticas de limpieza y validación ({reglas} reglas documentadas en "
                           "docs/reporte_calidad.md). Las filas que no se pueden corregir sin inventar datos van a un "
                           "archivo de cuarentena con su motivo, en lugar de llegar al dashboard. El Excel interno de "
                           "EnerAndes traía fechas en formatos mixtos, municipios mal escritos, duplicados, unidades "
                           "mezcladas, celdas vacías y valores negativos; todos se corrigen o se aíslan.", s["cuerpo"])]
    calidad = resumen_calidad(raiz)
    if calidad is not None:
        filas = [["Tabla", "Filas en bronce", "Filas en plata", "En cuarentena"]]
        for r in calidad.itertuples():
            filas.append([r.tabla, "-" if pd.isna(r.bronce) else num(r.bronce), num(r.plata), num(r.cuarentena)])
        historia += [Spacer(1, 8), _tabla(filas, [2.4 * inch, 1.4 * inch, 1.4 * inch, 1.3 * inch]),
                     Spacer(1, 4), Paragraph("Las tablas por hora crecen en plata porque cada fila de XM trae 24 "
                                             "columnas (una por hora) que se pasan a una fila por hora.", s["pie"])]
    historia.append(PageBreak())

    titulos = {"p1": "3. Riesgo hídrico", "p2": "4. Clima y precio de bolsa", "p3": "5. Matriz de generación",
               "p4": "6. Patrones de demanda", "p5": "7. Impacto en EnerAndes",
               "p6": "8. Pregunta propia: el dólar y el precio de bolsa"}
    for clave in ("p1", "p2", "p3", "p4", "p5", "p6"):
        bloque = [Paragraph(titulos[clave], s["h1"]), figura(clave), Spacer(1, 4), Paragraph(t[clave], s["cuerpo"])]
        historia.append(KeepTogether(bloque))
        historia.append(Spacer(1, 14))

    historia += [PageBreak(), Paragraph("9. Recomendaciones para la gerencia", s["h1"])]
    historia += [Paragraph(x, s["viñeta"], bulletText="•") for x in recomendaciones(h)]
    historia += [Spacer(1, 4), Paragraph("Los ahorros son simulaciones con precios históricos y no garantizan resultados "
                                         "futuros.", s["pie"]), Spacer(1, 14),
                 Paragraph("10. Limitaciones", s["h1"])]
    limites = [
        f"La serie analizada tiene {h['meses']} meses; los eventos de El Niño de 2015-2016 y 2023-2024 solo se "
        "comparan en el tramo cubierto por la extracción.",
        "El IDEAM publica datos hasta mediados de 2026 y solo se consultó Antioquia; las estaciones no están "
        "asociadas a una cuenca hidrográfica.",
        "El Excel de EnerAndes es simulado. El costo por contrato usa el valor facturado como aproximación de la tarifa.",
        "Las correlaciones muestran asociación, no causalidad; los rezagos dependen de la muestra.",
        "Las comparaciones por fase ENSO mezclan épocas distintas del año."]
    historia += [Paragraph(x, s["viñeta"], bulletText="•") for x in limites]

    destino.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(destino), pagesize=letter, leftMargin=0.8 * inch, rightMargin=0.8 * inch,
                            topMargin=0.7 * inch, bottomMargin=0.8 * inch, title="Informe de hallazgos",
                            author=autor)
    doc.build(historia, onFirstPage=_pie, onLaterPages=_pie)
    return doc.page


def escribir_hallazgos_md(h: dict, destino: Path) -> None:
    t = hallazgos_texto(h)
    lineas = ["# Hallazgos principales", ""]
    etiquetas = {"p1": "Riesgo hídrico", "p2": "Clima y precio", "p3": "Matriz de generación",
                 "p4": "Demanda", "p5": "Impacto en EnerAndes", "p6": "Pregunta propia"}
    lineas += [f"- **{etiquetas[k]}.** {t[k]}" for k in ("p1", "p2", "p3", "p4", "p5", "p6")]
    destino.write_text("\n".join(lineas) + "\n", encoding="utf-8")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Genera el informe final en PDF")
    ap.add_argument("--datos", default="dashboard/datos")
    ap.add_argument("--salida", default="docs/informe_final.pdf")
    ap.add_argument("--autor", default="Camilo Valencia")
    ap.add_argument("--reglas", type=int, default=32, help="número de reglas de calidad del reporte")
    args = ap.parse_args(argv)

    raiz = Path.cwd()
    datos = cargar(Path(args.datos))
    h = calcular(datos)
    salida = Path(args.salida)
    g = graficos(datos, h, salida.parent / "img")
    paginas = construir_pdf(datos, h, g, salida, args.autor, args.reglas, raiz)
    escribir_hallazgos_md(h, salida.parent / "hallazgos_principales.md")
    print(f"Informe: {salida} ({paginas} páginas)")
    if not 6 <= paginas <= 10:
        print("Aviso: la rúbrica pide entre 6 y 10 páginas.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
