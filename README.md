# Observatorio Energía y Clima – Camilo Valencia

[![pipeline](https://github.com/JohhnyMcBrick/pi4-Observatorio-Energia_Camilo_Valencia/actions/workflows/pipeline.yml/badge.svg)](https://github.com/JohhnyMcBrick/pi4-Observatorio-Energia_Camilo_Valencia/actions/workflows/pipeline.yml)

> Proyecto Integrado IV – Integración de Información · IU Digital de Antioquia · 2026-2

## Integrantes

Proyecto individual: el único integrante asume los cuatro roles del reto en las semanas 1 a 4 y en las semanas 5 a 7, por lo que no hay rotación posible.

| Nombre | Usuario GitHub | Rol (S1–S4) | Rol (S5–S7) |
|---|---|---|---|
| Camilo Valencia | JohhnyMcBrick | Data Engineer, Data Quality Analyst, Analytics Engineer y BI Analyst | Data Engineer, Data Quality Analyst, Analytics Engineer y BI Analyst |

## Objetivo

Integrar datos del mercado eléctrico (XM), del clima (IDEAM y NOAA), de las ventas de EnerAndes y del dólar (TRM) para anticipar el riesgo de precios altos y decidir cuánta energía comprar por contrato y cuánta dejar expuesta a la bolsa ante El Niño 2026.

Pregunta propia: ¿el precio del dólar presiona el precio de bolsa y el costo de compra de EnerAndes cuando entra generación térmica?

## Arquitectura

```mermaid
flowchart LR
    F[Fuentes<br/>XM, IDEAM, NOAA, EnerAndes, TRM] -->|src.pipeline| B[(Bronce<br/>data/bronze)]
    B -->|src.transformar + pandera| S[(Plata<br/>data/silver)]
    S -.->|filas no corregibles| Q[Cuarentena]
    S -->|dbt build| O[(Oro<br/>data/observatorio.duckdb)]
    O -->|src.exportar_oro| P[Parquet + agregados]
    P --> D[Dashboard Streamlit]
    P --> I[Informe PDF]
    GH[[GitHub Actions<br/>diario + manual]] -.-> F
```

| Capa | Contenido | Dónde se construye |
|---|---|---|
| Bronce | Datos tal como llegan, con `_fuente`, `_origen` y `_extraido_en` | `src/extract/` |
| Plata | Una tabla limpia por fuente, validada con pandera; cuarentena para lo no corregible | `src/silver/`, `src/quality/` |
| Oro | Esquema estrella con 6 hechos y 6 dimensiones, probado con dbt | `dbt/`, `src/oro_trm.py` |

## Fuentes de datos

| Fuente | Tipo | Frecuencia |
|---|---|---|
| XM (precio de bolsa, demanda, generación por planta, embalses, aportes, catálogo de plantas) | API REST | Horaria y diaria |
| IDEAM (precipitación y temperatura) | API Socrata, SoQL | Diaria por estación |
| NOAA (índice ONI) | Archivo de texto | Trimestres móviles, llevados a mes |
| EnerAndes (ventas 2023-2026) | Excel interno | Mensual |
| TRM, Banco de la República (fuente propia) | API Socrata | Por vigencia, llevada a día |

El rango de fechas de XM se define en `src/config.py` y el calendario de `dim_fecha`, en `dbt/dbt_project.yml`. XM se extrae de 2024-01-01 a 2026-09-30 (33 meses) y el calendario de `dim_fecha` cubre de 2023-01-01 a 2026-12-31. Las ventas de EnerAndes empiezan en 2023, por eso los meses de 2023 no tienen precio de bolsa para cruzar.

## Cómo ejecutar

Requiere Python 3.11 o superior.

```
git clone https://github.com/JohhnyMcBrick/pi4-Observatorio-Energia_Camilo_Valencia.git
cd pi4-Observatorio-Energia_Camilo_Valencia
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m src.pipeline            # bronce
python -m src.transformar         # plata y oro (pandera + dbt build)
python -m src.exportar_oro        # Parquet de la capa oro y agregados del dashboard
python -m pytest                  # pruebas
streamlit run dashboard/app.py    # dashboard
python -m src.informe             # docs/informe_final.pdf
```

El Excel de EnerAndes está en `data/insumos/`. La primera descarga tarda unos 16 minutos; si se interrumpe, al repetir el comando solo se descarga lo que falta.

### Automatización

`.github/workflows/pipeline.yml` se ejecuta todos los días a las 6:00 a. m. (hora Colombia) y a mano desde la pestaña Actions. Corre bronce, plata y oro, exporta la capa oro, ejecuta todas las pruebas con pytest y publica dos artefactos: `capa-oro-parquet` (una tabla por archivo) y `dashboard-datos` (agregados que lee el dashboard). No usa claves: todas las fuentes son abiertas.

## Calidad de datos

Cada tabla se limpia y valida con pandera. Las filas que no se pueden corregir sin inventar datos van a cuarentena con su motivo. El reporte completo, con el conteo antes y después de cada regla, está en [`docs/reporte_calidad.md`](docs/reporte_calidad.md) y lo genera `python -m src.transformar`.

Problemas del Excel de EnerAndes y su tratamiento:

| # | Problema | Regla aplicada |
|---|---|---|
| 1 | Encabezados distintos entre hojas | Mapear cada encabezado a un nombre estándar |
| 2 | Filas de título y notas antes del encabezado | Ubicar la fila de encabezados y descartar lo anterior |
| 3 | Filas de totales | Eliminarlas |
| 4 | Fechas en formatos mixtos | Convertir a AAAA-MM |
| 5 | Fecha día/mes/año en la hoja 2026 | Leer el segundo número como mes |
| 6 | Energía en MWh mezclada con kWh | Multiplicar por 1000 para dejar todo en kWh |
| 7 | Segmento escrito de varias formas o vacío | Unificar a 3 valores y marcar vacíos como 'No informado' |
| 8 | Tipo de compra escrito de varias formas | Unificar a Bolsa y Contrato |
| 9 | Municipio mal escrito | Unificar con nombre oficial y código DIVIPOLA |
| 10 | Filas duplicadas | Dejar una sola copia |
| 11 | Energía vacía o negativa | Pasar la fila a cuarentena |
| 12 | Valor facturado vacío | Dejarlo vacío y documentarlo |

La TRM se valida al expandir cada vigencia a días: se descartan valores vacíos o no positivos y se elimina la vigencia duplicada.

## Modelo dimensional

Seis hechos (`fact_ventas_mensual`, `fact_mercado_horario`, `fact_generacion_recurso`, `fact_hidrologia_diaria`, `fact_clima_diario`, `fact_trm_diaria`) y seis dimensiones (`dim_fecha`, `dim_mes`, `dim_municipio`, `dim_segmento`, `dim_recurso`, `dim_estacion`). El grano de cada hecho está en [`docs/modelo_dimensional.md`](docs/modelo_dimensional.md) y las columnas, en [`docs/diccionario_datos.md`](docs/diccionario_datos.md).

## Dashboard

Aplicación Streamlit en [`dashboard/app.py`](dashboard/app.py). Lee los agregados de la capa oro (`dashboard/datos/`) y responde las seis preguntas de negocio, una por pestaña. Filtros: rango de fechas, fase ENSO, municipio, segmento y tipo de compra.

![Riesgo hídrico](docs/img/dashboard_1_riesgo_hidrico.png)
![Clima y precio](docs/img/dashboard_2_clima_precio.png)
![Impacto en EnerAndes](docs/img/dashboard_5_impacto.png)

Ejecución local: `streamlit run dashboard/app.py`. El dashboard no se publicó en línea.

## Informe

Informe para la gerencia de EnerAndes: [`docs/informe_final.pdf`](docs/informe_final.pdf). Se genera con `python -m src.informe` a partir de la capa oro; las cifras del texto se calculan, no se escriben a mano.

## Hallazgos principales

- **Riesgo hídrico.** Entre 01/2024 y 09/2026 el volumen útil más bajo fue 28,6 % (18/04/2024). El último dato disponible es 76,2 % (30/09/2026). Los días de fase El Niño el promedio fue 61,9 %, frente a 64,1 % en fase Neutral (-2,2 puntos de diferencia).
- **Clima y precio.** Con precios mensuales ponderados por demanda, el ONI se asocia con el precio con 2 meses de rezago (r = 0,37) y la lluvia de las estaciones del IDEAM, con 4 meses (r = -0,36). La muestra tiene 33 meses, por lo que las correlaciones indican asociación y no demuestran causalidad.
- **Matriz de generación.** La generación hidráulica aportó 72,6 % de la energía y la térmica 20,6 %; solar y eólica sumaron 5,7 %. En fase El Niño la hidráulica baja a 62,5 % y la térmica sube a 30,1 %; en fase Neutral son 75,9 % y 17,7 %.
- **Demanda.** La hora pico es las 19:00 con 10,91 GWh promedio, y el valle ocurre a las 03:00 con 8,08 GWh. Los fines de semana la demanda es 7,8 % menor que entre semana. El mes de mayor demanda es el 9 y el de menor, el 1.
- **Impacto en EnerAndes.** EnerAndes compró 22,2 % de su energía en bolsa. Comprar por contrato en lugar de bolsa representó una diferencia acumulada de -949.438 millones de COP (a favor de la bolsa). El municipio con mayor exposición es Santa Fe de Antioquia (0,9 % del total), seguido de Marinilla (1,7 %). Por segmento, el mayor es No informado (0,1 %). En 2 de 33 meses el precio de bolsa superó la tarifa de contrato. El mes promedio en El Niño tuvo una diferencia de -19.711 millones de COP, frente a -30.738 en Neutral.
- **Pregunta propia.** Pregunta propia: ¿el precio del dólar presiona el precio de bolsa? Sobre 1.004 días en común, la correlación entre la TRM y el precio de bolsa es -0,01. Dentro de cada fase ENSO: El Niño: -0,39, La Niña: -0,39, Neutral: 0,43. La asociación es débil: en este periodo el clima explica más el precio que el dólar.

## Uso de IA

Se usó Claude (Anthropic) como apoyo para escribir el workflow de GitHub Actions, el módulo de exportación de la capa oro, el dashboard de Streamlit, las pruebas nuevas de esta entrega y el generador del informe. El autor adaptó el código al repositorio, lo ejecutó, revisó los resultados y es responsable de lo entregado.

## Limitaciones y trabajo futuro

- La serie de XM empieza en 2024 (33 meses) y la del IDEAM en 2025; los eventos de El Niño de 2015-2016 y 2023-2024 quedan fuera.
- La exposición por municipio y segmento es el diferencial neto entre el precio de bolsa y la tarifa de contrato. Como la bolsa fue más barata que el contrato en 31 de 33 meses, los porcentajes son pequeños y no deben leerse como un ranking de riesgo.
- El IDEAM publica datos hasta mediados de 2026 y solo se consultó Antioquia; las estaciones no están asociadas a una cuenca.
- El Excel de EnerAndes es simulado. El costo por contrato usa el valor facturado como aproximación de la tarifa de contrato.
- Las correlaciones y los rezagos muestran asociación, no causalidad. Las comparaciones por fase ENSO mezclan épocas distintas del año.
- Trabajo futuro: mover la TRM a un modelo dbt, comparar más años de embalses y añadir el asistente de datos con IA.
