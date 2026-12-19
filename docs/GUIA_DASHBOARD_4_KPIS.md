# Dashboard "Balanced Scorecard - 4 KPIs (Oportunidad 1)"

Publicado en Preset, workspace AlicorpUTP: `/superset/dashboard/bsc-4-kpis/` (dashboard id 9).
Muestra los 4 KPIs de la sección 3.6 de `docs/Proyecto - BI 03.docx` y compara **2026 contra 2025 en los mismos meses**.

## 1. Estructura

| Fila | Perspectiva BSC | Gráficos |
|---|---|---|
| 0 | Resumen ejecutivo | 4 **tarjetas**: valor 2026, valor 2025 y variación (verde si mejora, rojo si empeora) |
| 1 | Financiera: **KPI 1 Ventas netas digitales** | Tabla por segmento (2025, 2026, Var %) · Barras por mes · **Acumulado vs meta 2S2026** (línea punteada de S/ 583.96 M) |
| 2 | Clientes: **KPI 2 Tasa de adopción digital** | Tabla por segmento (2025, 2026, Var %, **Var pp**) · Líneas por mes con el eje Y ajustado |
| 3 | Clientes: **KPI 3 Frecuencia de compra digital** | Tabla por segmento · Líneas por mes (eje desde 0) · **% de clientes por N° de pedidos al mes** |
| 4 | Procesos internos: **KPI 4 Ticket promedio digital** | Tabla por categoría · Líneas por mes (eje desde 0) · **% de pedidos por rango de ticket** |

**Filtros** (panel izquierdo):
- **Año**: aplica solo a los gráficos por mes y a las distribuciones. Las tarjetas y las tablas ya separan 2025 y 2026.
- **Trimestre**: T3 o T4.
- **Mes**: viene preseleccionado de **julio a octubre**, los meses que tienen datos en ambos años.
- **Segmento**.

## 2. Reglas de negocio

- **Periodo de cada mes:** es el mes calendario completo, del día 1 al último día, según `fact_ventas_b2b.fecha`. De julio a octubre, ambos años tienen todos los días con ventas. 2026 llega hasta el 31/10/2026.
- **¿Por qué julio a octubre por defecto?** Si se compara el semestre completo de 2025 (6 meses) contra 2026 (4 meses), las ventas y la frecuencia acumuladas salen artificialmente menores. Para ver noviembre y diciembre de 2025, quita esos meses del filtro (o pulsa *Clear all*) y luego **Apply filters**.
- **Pedidos "En despacho":** se **incluyen**. Son pedidos confirmados que todavía no se entregaron, y aparecen solo en la última semana de cada corte de datos (24–31/10/2026 y 26–31/12/2025). Si se excluyeran, octubre de 2026 perdería S/ 14.68 M frente a un octubre de 2025 ya entregado por completo, y la comparación quedaría sesgada.
- **Los KPIs 2, 3 y 4 son razones y no son aditivos.** No se suman ni se promedian entre meses o segmentos. La fila *Summary* de las tablas y las tarjetas **recalculan la fórmula** sobre el periodo filtrado; no promedian las filas.

## 3. Cómo leer cada KPI (valores de julio a octubre)

| KPI | Fórmula | 2025 | 2026 | Lectura |
|---|---|---|---|---|
| 1. Ventas netas digitales | `SUM(monto_venta_neta)` con `es_digital` | S/ 363.29 M | S/ 385.81 M | **+6.20 %**, por encima de la meta de +5 %. Es el único KPI aditivo. |
| 2. Tasa de adopción | clientes con ≥1 compra digital / clientes activos (cualquier canal) × 100 | 47.08 % | 48.75 % | **+1.67 pp** (+3.55 % relativo). En una tasa se reporta en **pp**. Ejemplo de julio: 2,741 de 6,129 clientes activos compraron digital (44.72 %). |
| 3. Frecuencia de compra | pedidos digitales / clientes digitales | 6.13 | 5.99 | −2.31 %. Por mes se mantiene en ~2.05 pedidos en ambos años. **El 43 % de los clientes digitales compra una sola vez al mes**: ese es el público del apalancador O1A1. |
| 4. Ticket promedio | ventas digitales / pedidos digitales | S/ 16,702.91 | S/ 16,703.28 | Sin cambio. Es un promedio ponderado por pedido. La **mediana es de ~S/ 7.1 mil**: el promedio lo eleva el 7.6 % de pedidos de S/ 50 mil o más. |

Los totales de 4 meses son mayores que los valores mensuales (por ejemplo, frecuencia 6.13 frente a ~2.05 por mes) porque los clientes se cuentan una sola vez en todo el periodo.

## 4. Decisiones de diseño

| Decisión | Motivo |
|---|---|
| Barras solo en KPI 1 | Es la única cantidad aditiva. Las barras parten de 0 y sugieren que los meses se pueden sumar, lo que no aplica a las razones. |
| Acumulado vs meta en KPI 1 | La meta es semestral y acumulada: lo que importa es si el ritmo alcanza para llegar a ella. |
| Líneas con el eje ajustado en KPI 2 | La brecha de ~1.5 pp entre años es la señal; con el eje desde 0 se vería plana. |
| Líneas con el eje desde 0 en KPIs 3 y 4 | Las variaciones de ±3–5 % de un mes a otro son ruido. Con el eje recortado parecerían saltos. |
| Distribuciones en KPIs 3 y 4 | El promedio esconde la forma de los datos: quiénes compran una sola vez y qué pedidos inflan el ticket. Así se puede actuar. |
| Box plot descartado en KPI 4 | Con la cola larga del ticket (hasta S/ 700 mil) las cajas quedaban aplastadas y no se podían leer. |
| Eje de meses `mes_eje` | Preset usa el locale `en`. Cada mes lleva delante espacios de ancho cero (invisibles) para que "Jul, Ago… Dic" queden en español y en orden. |

## 5. Modelo y código

**Vistas** (en `sql/03_vistas_superset.sql`, se aplican con `python -m etl.main --solo-ddl`):

| Vista | Grano | Uso |
|---|---|---|
| `dw.vw_ventas` | línea de venta | Tarjetas, tablas y gráficos por mes. Incluye `mes_nombre` y `trimestre_nombre` para los filtros. |
| `dw.vw_frecuencia_cliente_mes` | cliente digital × mes | Tramos de pedidos (KPI 3) |
| `dw.vw_ticket_pedido` | pedido digital | Rangos de ticket (KPI 4) |

**Fuente de verdad del dashboard:** `scripts/crear_dashboard_kpis_preset.py`. Ahí están las fórmulas por año (`KPI_SQL`), los 15 gráficos, el layout y los filtros.

| Comando | Uso |
|---|---|
| `python scripts/crear_dashboard_kpis_preset.py --dry-run` | Valida los payloads |
| `python scripts/crear_dashboard_kpis_preset.py` | Publica por API (requiere un plan de Preset con API) |
| `python scripts/crear_dashboard_kpis_preset.py --json` | Genera la especificación para publicar desde el navegador con la sesión iniciada (así se publicó, porque el plan actual no tiene API) |
| `python scripts/exportar_dashboard_kpis_zip.py` | Genera `dist/dashboard_bsc_4_kpis.zip`, importable en *Dashboards → Import*. Reutiliza los UUID de la conexión y de los datasets del workspace. |
