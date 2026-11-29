"""Exporta la capa oro a Parquet y genera las tablas agregadas del dashboard.

Uso:
    python -m src.exportar_oro

Salidas:
    data/oro/<tabla>.parquet          una por cada tabla dim_* y fact_* (artefacto del workflow)
    dashboard/datos/<nombre>.parquet  agregados pequeños que lee el dashboard
"""
import os
from pathlib import Path
from typing import Dict, List, Optional

import duckdb
import pandas as pd

from src import oro_trm

RUTA_DUCKDB = Path(os.environ.get("OBSERVATORIO_DUCKDB", "data/observatorio.duckdb"))
DIR_ORO = Path("data/oro")
DIR_DASHBOARD = Path("dashboard/datos")

AGREGADOS: Dict[str, str] = {
    "hidrologia_diaria": """
        select d.fecha, h.embalses_pct, h.aportes_kwh, d.oni, d.fase_enso
        from fact_hidrologia_diaria h
        join dim_fecha d on d.fecha_id = h.fecha_id
        order by d.fecha
    """,
    "mercado_diario": """
        select d.fecha, d.fase_enso, d.oni,
               avg(m.precio_bolsa_cop_kwh) as precio_prom_cop_kwh,
               max(m.precio_bolsa_cop_kwh) as precio_max_cop_kwh,
               sum(m.demanda_kwh) as demanda_kwh
        from fact_mercado_horario m
        join dim_fecha d on d.fecha_id = m.fecha_id
        group by d.fecha, d.fase_enso, d.oni
        order by d.fecha
    """,
    "mercado_mensual": """
        select d.mes_id, mm.periodo, d.anio, d.mes, mm.fase_enso, mm.oni,
               avg(m.precio_bolsa_cop_kwh) as precio_prom_cop_kwh,
               sum(m.precio_bolsa_cop_kwh * m.demanda_kwh)
                 / nullif(sum(case when m.precio_bolsa_cop_kwh is not null then m.demanda_kwh end), 0)
                 as precio_pond_cop_kwh,
               sum(m.demanda_kwh) as demanda_kwh
        from fact_mercado_horario m
        join dim_fecha d on d.fecha_id = m.fecha_id
        join dim_mes mm on mm.mes_id = d.mes_id
        group by d.mes_id, mm.periodo, d.anio, d.mes, mm.fase_enso, mm.oni
        order by d.mes_id
    """,
    "patron_demanda": """
        select d.anio, d.mes, d.dia_semana, d.nombre_dia, m.hora,
               sum(m.demanda_kwh) as demanda_sum_kwh, count(m.demanda_kwh) as n_demanda,
               sum(m.precio_bolsa_cop_kwh) as precio_sum, count(m.precio_bolsa_cop_kwh) as n_precio
        from fact_mercado_horario m
        join dim_fecha d on d.fecha_id = m.fecha_id
        group by d.anio, d.mes, d.dia_semana, d.nombre_dia, m.hora
        order by d.anio, d.mes, d.dia_semana, m.hora
    """,
    "generacion_mensual": """
        select d.mes_id, mm.periodo, d.anio, d.mes, mm.fase_enso,
               coalesce(r.tipo_recurso, 'SIN CATALOGAR') as tipo_recurso,
               sum(g.generacion_kwh) as generacion_kwh
        from fact_generacion_recurso g
        join dim_fecha d on d.fecha_id = g.fecha_id
        join dim_mes mm on mm.mes_id = d.mes_id
        left join dim_recurso r on r.recurso_id = g.recurso_id
        group by d.mes_id, mm.periodo, d.anio, d.mes, mm.fase_enso, coalesce(r.tipo_recurso, 'SIN CATALOGAR')
        order by d.mes_id
    """,
    "clima_mensual": """
        with estacion_mes as (
            select d.mes_id, c.estacion_id,
                   avg(c.precipitacion_mm) as precip, avg(c.temperatura_c) as temp
            from fact_clima_diario c
            join dim_fecha d on d.fecha_id = c.fecha_id
            group by d.mes_id, c.estacion_id
        )
        select e.mes_id, coalesce(s.municipio, 'SIN MUNICIPIO') as municipio,
               avg(e.precip) as precipitacion_prom_mm_dia,
               avg(e.temp) as temperatura_prom_c,
               count(*) as n_estaciones
        from estacion_mes e
        left join dim_estacion s on s.estacion_id = e.estacion_id
        group by e.mes_id, coalesce(s.municipio, 'SIN MUNICIPIO')
        order by e.mes_id
    """,
    "ventas_mensual": """
        select v.mes_id, mm.periodo, mm.anio, mm.mes, mm.fase_enso,
               mu.municipio, sg.segmento, v.tipo_compra,
               sum(v.energia_kwh) as energia_kwh, sum(v.valor_cop) as valor_cop,
               sum(v.clientes) as clientes
        from fact_ventas_mensual v
        join dim_mes mm on mm.mes_id = v.mes_id
        join dim_municipio mu on mu.municipio_id = v.municipio_id
        join dim_segmento sg on sg.segmento_id = v.segmento_id
        group by v.mes_id, mm.periodo, mm.anio, mm.mes, mm.fase_enso, mu.municipio, sg.segmento, v.tipo_compra
        order by v.mes_id
    """,
    "trm_diaria": """
        select fecha, trm_cop_usd from fact_trm_diaria order by fecha
    """,
}


def _tablas_oro(con: duckdb.DuckDBPyConnection) -> List[tuple]:
    filas = con.execute(
        """
        select table_schema, table_name from information_schema.tables
        where table_schema not in ('information_schema', 'pg_catalog')
          and (table_name like 'dim\\_%' escape '\\' or table_name like 'fact\\_%' escape '\\')
        order by table_name
        """
    ).fetchall()
    unicas: Dict[str, str] = {}
    for esquema, nombre in filas:
        unicas.setdefault(nombre, esquema)
    return [(esquema, nombre) for nombre, esquema in unicas.items()]


def exportar_tablas(con: duckdb.DuckDBPyConnection, destino: Path = DIR_ORO) -> List[Path]:
    """Escribe un Parquet por cada tabla dim_* y fact_*."""
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    escritos = []
    for esquema, nombre in _tablas_oro(con):
        ruta = destino / f"{nombre}.parquet"
        con.execute(f"copy (select * from \"{esquema}\".\"{nombre}\") to '{ruta.as_posix()}' (format parquet)")
        escritos.append(ruta)
    return escritos


def _existe(con: duckdb.DuckDBPyConnection, tabla: str) -> bool:
    return bool(con.execute(
        "select count(*) from information_schema.tables where table_name = ?", [tabla]
    ).fetchone()[0])


def exportar_agregados(con: duckdb.DuckDBPyConnection, destino: Path = DIR_DASHBOARD) -> Dict[str, int]:
    """Calcula los agregados del dashboard. Omite los que dependen de tablas inexistentes."""
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    filas: Dict[str, int] = {}
    for nombre, sql in AGREGADOS.items():
        if nombre == "trm_diaria" and not _existe(con, "fact_trm_diaria"):
            continue
        df = con.execute(sql).df()
        df.to_parquet(destino / f"{nombre}.parquet", index=False)
        filas[nombre] = len(df)
    resumen = pd.DataFrame(
        [(nombre, con.execute(f'select count(*) from "{esquema}"."{nombre}"').fetchone()[0])
         for esquema, nombre in _tablas_oro(con)],
        columns=["tabla", "filas"],
    )
    resumen.to_parquet(destino / "resumen_oro.parquet", index=False)
    return filas


def main(ruta_duckdb: Optional[Path] = None) -> None:
    ruta = Path(ruta_duckdb or RUTA_DUCKDB)
    if not ruta.exists():
        raise SystemExit(f"No existe {ruta}. Ejecuta antes: python -m src.transformar")
    con = duckdb.connect(str(ruta))
    try:
        metricas = oro_trm.construir(con)
        print(f"TRM: {metricas}" if metricas else "TRM: sin bronce, se omite fact_trm_diaria")
        tablas = exportar_tablas(con)
        print(f"Capa oro: {len(tablas)} tablas exportadas a {DIR_ORO}/")
        agregados = exportar_agregados(con)
        print(f"Dashboard: {len(agregados)} agregados en {DIR_DASHBOARD}/ -> {agregados}")
    finally:
        con.close()


if __name__ == "__main__":
    main()
