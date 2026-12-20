# B2B Sales Analytics

[![Abrir en Streamlit](https://static.streamlit.io/badges/streamlit_badge_black_white.svg)](https://b2b-sales-analytics-wvsq29jzdd7xz7vjy5mmaf.streamlit.app/)

**👉 [Ver el dashboard en vivo](https://b2b-sales-analytics-wvsq29jzdd7xz7vjy5mmaf.streamlit.app/)**: público, sin cuenta ni registro.

Pipeline **ETL en Python** que integra los datos de ventas de un ERP (SAP S/4HANA), una plataforma de e-commerce B2B y un maestro de productos (MDM). Con ellos llena un **data mart con modelo estrella** en PostgreSQL, y ese data mart alimenta un **dashboard de Balanced Scorecard** en Apache Superset que sigue las ventas por canales digitales.

![Flujo ETL](docs/diagramas/png/flujo-etl.png)

---

## El problema

Una empresa de consumo masivo que vende a negocios (bodegas, mayoristas, distribuidores) recibe pedidos por dos vías:

- **Canales tradicionales**, registrados en el ERP (SAP SD).
- **Canal digital**, una plataforma de e-commerce B2B que exporta sus propios archivos.

Cada sistema guarda los datos a su manera. Los RUC tienen distinto formato, las fechas vienen en otra zona horaria, los SKU no coinciden, hay pedidos duplicados y las unidades de medida son distintas. Por eso nadie podía responder con un solo número:

> **¿Estamos creciendo en ventas digitales? ¿Cumpliremos la meta de +5 % en el 2S2026 frente al 2S2025?**

## La solución

1. **Extrae** las 9 fuentes tal como llegan a un esquema `staging`. Quedan trazables y no se modifican.
2. **Transforma** con pandas: limpia, estandariza, homologa y cruza el ERP con el e-commerce por RUC. Aplica 18 reglas de calidad documentadas (R01–R18).
3. **Carga** un modelo estrella (`dw`) en una sola transacción, con **control de totales**: si los montos no cuadran, hace *rollback* en vez de cargar datos inconsistentes.
4. **Expone** vistas SQL listas para BI y un dashboard con los **4 KPIs** del Balanced Scorecard.

Cada registro descartado se guarda en `staging.etl_rechazos` con su motivo. Ninguno se pierde sin dejar rastro. Además, cada ejecución queda registrada en `staging.etl_ejecucion`.

## Stack tecnológico

| Capa | Tecnología | Uso |
|---|---|---|
| Lenguaje | **Python 3.9+** | Orquestación del ETL y scripts |
| Transformación | **pandas** | Limpieza, homologación e integración de fuentes |
| Base de datos | **PostgreSQL** en **Supabase** | Esquemas `staging` (crudo) y `dw` (modelo estrella) |
| Conexión | **psycopg 3** | Carga masiva con `COPY` y transacciones |
| Configuración | **python-dotenv** | Credenciales y parámetros en `.env` |
| Documentación de datos | **openpyxl** / Excel | Mapeo físico de datos y trazabilidad de KPIs |
| Visualización | **Apache Superset** / **Preset** | Dashboard BSC de 4 KPIs (creado por API o importado como ZIP) |
| Dashboard público | **Streamlit** + **Altair** | App web de los 4 KPIs, abierta sin cuenta en Streamlit Community Cloud |
| Diagramas | **PlantUML** | Flujo ETL y modelo estrella |

## Modelo de datos

Una tabla de hechos con grano **línea de pedido** y cinco dimensiones:

![Modelo estrella](docs/diagramas/png/modelo-estrella.png)

| Tabla | Descripción |
|---|---|
| `fact_ventas_b2b` | Cantidad (en kg/L) y monto de venta neta por línea de pedido |
| `dim_cliente` | Cliente B2B (RUC, razón social, segmento, ubicación, tipo nuevo/recurrente) |
| `dim_producto` | Producto homologado con el MDM (categoría, marca, factor de conversión) |
| `dim_canal` | Canal de venta y si es digital (`es_digital`) |
| `dim_tiempo` | Calendario (año, semestre, trimestre, mes) |
| `dim_pedido` | Pedido de origen (sistema, número, estado) |

**Vistas para BI** (`sql/03_vistas_superset.sql`): `vw_ventas`, `vw_kpi_periodo`, `vw_kpi_avance_meta`, `vw_cliente_canal`, `vw_frecuencia_cliente_mes` y `vw_ticket_pedido`.

## KPIs del dashboard

| Perspectiva BSC | KPI | Fórmula |
|---|---|---|
| Financiera | **Ventas netas digitales** | `SUM(monto_venta_neta)` donde `es_digital` |
| Clientes | **Tasa de adopción digital** | clientes con ≥ 1 compra digital / clientes activos × 100 |
| Clientes | **Frecuencia de compra digital** | pedidos digitales / clientes digitales |
| Procesos internos | **Ticket promedio digital** | ventas digitales / pedidos digitales |

El dashboard compara 2026 contra 2025 en los mismos meses y muestra el acumulado frente a la meta semestral. Las métricas que son razones se recalculan sobre el periodo filtrado; nunca se promedian. El detalle está en [`docs/GUIA_DASHBOARD_4_KPIS.md`](docs/GUIA_DASHBOARD_4_KPIS.md).

### Resultados (datos al 01/12/2026)

| Periodo | Ventas digitales | % del total | Adopción digital | Frecuencia | Ticket promedio |
|---|---|---|---|---|---|
| 2S2025 (jul–dic) | S/ 556.15 M | 33.00 % | 47.59 % | 9.29 pedidos/cliente | S/ 16,584.14 |
| 2S2026 (01/07 al 01/12) | S/ 491.04 M | 34.36 % | 49.11 % | 7.49 pedidos/cliente | S/ 16,761.87 |

Al corte, las ventas digitales crecen **+6.20 %** frente al mismo periodo de 2025. Eso supera la meta de +5 %, y ya se alcanzó el **84.09 %** de la meta semestral (S/ 583.96 M).

## Calidad de datos que resuelve el ETL

| Problema en la fuente | Regla aplicada |
|---|---|
| Pedidos anulados o pendientes | Se excluyen porque no son venta efectiva (R01) |
| Pedidos duplicados en la exportación del e-commerce | Se deduplican por `order_id` y se conserva la última versión (R13) |
| RUC con guiones o espacios | Se limpian antes de cruzar con el ERP (R04) |
| Pedidos sin cliente en el ERP | Van a `etl_rechazos` con su motivo (R04) |
| Fechas en UTC | Se convierten a hora de Lima (R07) |
| SKU sin ceros a la izquierda | Se homologan con el código del MDM (R05) |
| Cantidades en unidades de venta (bolsas, cajas) | Se convierten a kg o L con el factor del MDM (R08) |
| Razón social en mayúsculas o con espacios | Se estandariza (R09) |
| Canal o estado sin homologar | El pedido va a `etl_rechazos`, sin detener la carga (R06, R14) |
| Fechas inválidas, líneas sin cabecera, cantidades ≤ 0 | Van a `etl_rechazos` (R15–R17) |
| Montos que no cuadran tras el cruce | El ETL se detiene y hace *rollback* (R11) |

Las reglas completas y su trazabilidad hasta cada KPI están en [`docs/mapeo_datos.xlsx`](docs/mapeo_datos.xlsx).

## Estructura del proyecto

```
├── app/
│   ├── streamlit_app.py      Dashboard público de los 4 KPIs
│   └── requirements.txt      Dependencias de la app (Streamlit Cloud)
├── data/raw/                 Fuentes simuladas (ERP, e-commerce, MDM) en CSV
├── etl/
│   ├── extract.py            E: copia los CSV a staging con COPY
│   ├── transform.py          T: limpieza, homologación, integración y validación
│   ├── load.py               L: upsert de dimensiones y carga de hechos con control de totales
│   ├── main.py               Orquestador E → T → L con bitácora
│   ├── config.py             Parámetros leídos desde .env
│   └── db.py                 Conexión a PostgreSQL
├── sql/
│   ├── 01_esquemas_y_staging.sql
│   ├── 02_modelo_estrella_dw.sql
│   └── 03_vistas_superset.sql
├── scripts/
│   ├── generar_datos.py              Genera los datos simulados (semilla fija)
│   ├── crear_usuario_lectura.py      Crea el usuario de solo lectura para la app
│   ├── despertar_streamlit.py        Abre el dashboard para que no se duerma
│   ├── crear_dashboard_kpis_preset.py Crea el dashboard BSC por API
│   └── exportar_dashboard_kpis_zip.py Exporta el dashboard como ZIP importable
└── docs/                     Guías, mapeo de datos y diagramas
```

## Puesta en marcha

**1. Base de datos.** Crea un proyecto en [Supabase](https://supabase.com) (o usa cualquier PostgreSQL). Copia la cadena de conexión del *Session pooler*.

**2. Entorno.**
```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # y pega tu DATABASE_URL
```

**3. Ejecutar el ETL.**
```bash
python -m etl.main
```
Crea los esquemas, tablas y vistas si no existen, carga todo y muestra los indicadores. Es **idempotente**: puedes ejecutarlo varias veces y el data mart queda igual.

| Comando | Qué hace |
|---|---|
| `python -m etl.main --solo-ddl` | Solo crea las estructuras |
| `python -m etl.main --vaciar-staging` | Ejecuta el ETL completo y luego vacía staging |
| `python scripts/generar_datos.py` | Vuelve a generar los CSV de origen (siempre los mismos datos) |

**4. Dashboard.** Genera el ZIP con `python scripts/exportar_dashboard_kpis_zip.py` e impórtalo en Superset o Preset (*Dashboards → Import*). Si tu plan de Preset tiene API, usa `scripts/crear_dashboard_kpis_preset.py`. Hay un paso a paso en [`docs/GUIA_SUPERSET.md`](docs/GUIA_SUPERSET.md).

## Dashboard público (Streamlit)

`app/streamlit_app.py` es una versión pública del dashboard, publicada en **[b2b-sales-analytics-wvsq29jzdd7xz7vjy5mmaf.streamlit.app](https://b2b-sales-analytics-wvsq29jzdd7xz7vjy5mmaf.streamlit.app/)**. Cualquiera puede abrirla sin cuenta ni invitación. Muestra el avance hacia la meta, las tarjetas de los 4 KPIs (2026 frente a 2025), los gráficos por mes, las distribuciones y las tablas por segmento, con filtros de meses y segmento. Las razones se recalculan en SQL sobre el periodo filtrado.

La app se conecta con un **usuario de solo lectura** (`streamlit_lector`). Ese usuario solo puede hacer `SELECT` sobre el esquema `dw`: no ve `staging`, tiene sus transacciones en modo solo lectura y sus consultas se cortan a los 30 segundos.

```bash
python scripts/crear_usuario_lectura.py   # crea el usuario y escribe app/.streamlit/secrets.toml
pip install -r app/requirements.txt
streamlit run app/streamlit_app.py
```

**Publicarla en Streamlit Community Cloud (gratis):**
1. Entra a [share.streamlit.io](https://share.streamlit.io) con tu cuenta de GitHub y pulsa **Create app**.
2. Elige el repositorio, la rama `main` y el archivo `app/streamlit_app.py`.
3. En **Advanced settings → Secrets**, pega el contenido de `app/.streamlit/secrets.toml`.
4. Pulsa **Deploy**. La app queda en una URL pública `*.streamlit.app`.

**Mantenerlo activo.** El workflow `.github/workflows/keepalive.yml` evita que los planes gratuitos se apaguen:
- **Cada 2 días** consulta el data mart, porque Supabase pausa los proyectos gratuitos tras 7 días sin actividad.
- **Cada 6 horas** abre el dashboard con un navegador sin pantalla (`scripts/despertar_streamlit.py`) y lo despierta si está dormido, porque Streamlit duerme las apps tras unas 12 horas sin visitas.

Usa el secret `DATABASE_URL` del repositorio (*Settings → Secrets and variables → Actions*). GitHub desactiva los workflows programados si el repositorio pasa 60 días sin commits. Si eso pasa, actívalo de nuevo en **Actions → Keepalive → Enable workflow**.

## Nota sobre los datos

Todos los datos son **simulados** (`scripts/generar_datos.py`) y reproducen la estructura de tablas reales de SAP SD (KNA1, VBAK, VBAP, T005U, T016T). Están calibrados a una línea base de negocio y traen a propósito los problemas de calidad que el ETL debe resolver.

Proyecto académico del curso de **Inteligencia de Negocios**, Universidad Tecnológica del Perú (UTP), 2026.
