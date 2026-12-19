# Guía: dashboard y tablas dinámicas en Apache Superset (Preset)

Esta guía arma el dashboard de la **Oportunidad 1** sobre el data mart que carga el ETL.
Usa **Preset** (Superset en la nube, plan Starter gratuito), así el profesor solo necesita un navegador.

---

## Opción automática (recomendada)

El script `scripts/crear_dashboard_preset.py` crea con la API de Preset todo lo que describen las secciones 1 a 5: la conexión, los 4 datasets con sus métricas, los 12 gráficos y el dashboard **"Oportunidad 1 - Ventas digitales B2B"**, con las pestañas Ejecutivo, Táctico y Analista y los filtros nativos de Periodo, Segmento, Canal y Marca.

1. En Preset, abre el menú de tu usuario → **Manage user settings → API Keys → Generate API key**. Guarda el *token* y el *secret*: el secret solo se muestra una vez.
2. Agrega a tu `.env` estas tres líneas (ver `.env.example`). Nunca compartas el secret.
   ```
   PRESET_API_TOKEN=...
   PRESET_API_SECRET=...
   PRESET_WORKSPACE_URL=https://xxxxxxxx.us1a.app.preset.io
   ```
3. Con el entorno activado, ejecuta `python scripts/crear_dashboard_preset.py`.

El script prueba la consulta de cada gráfico y al final imprime el enlace al dashboard. Puedes volver a ejecutarlo cuando quieras, porque actualiza lo que ya existe en vez de duplicarlo. Si cambias las vistas SQL, ejecútalo de nuevo para que Preset lea las columnas nuevas.

Las secciones siguientes explican lo mismo paso a paso, por si quieres hacerlo a mano o entender qué creó el script.

---

## 1. Conectar Superset a Supabase

1. En Supabase, abre tu proyecto, pulsa **Connect** y entra en la pestaña **Session pooler**. Copia el host, el puerto, el usuario y la base.
2. En Preset, ve a **Settings → Database Connections → + Database → PostgreSQL** y completa:

| Campo | Valor |
|---|---|
| Host | `aws-0-<region>.pooler.supabase.com` (el del session pooler) |
| Port | `5432` |
| Database name | `postgres` |
| Username | `postgres.<id-de-tu-proyecto>` |
| Password | la contraseña de la base de datos |
| SSL | activado |

3. Pulsa **Test connection** y luego **Connect**.

## 2. Crear los datasets

Ve a **Datasets → + Dataset**, elige la base, el esquema **`dw`** y la vista. Crea estos cuatro:

| Dataset | Para qué |
|---|---|
| `dw.vw_ventas` | Tablas dinámicas (tiene todas las dimensiones de la matriz Qué/Cómo) |
| `dw.vw_kpi_periodo` | Los 4 indicadores por periodo |
| `dw.vw_kpi_avance_meta` | Avance hacia la meta de +5 % |
| `dw.vw_cliente_canal` | Mezcla de canales por cliente (clientes con potencial digital) |

### Métricas del dataset `dw.vw_ventas`

Abre el dataset, entra en **Edit dataset → Metrics** y agrega estas métricas. Así quedan disponibles en todas las tablas dinámicas.

| Métrica | Expresión SQL | Formato |
|---|---|---|
| `ventas_netas` | `SUM(monto_venta_neta)` | `,.2f` |
| `ventas_digitales` | `SUM(CASE WHEN es_digital THEN monto_venta_neta ELSE 0 END)` | `,.2f` |
| `n_pedidos` | `COUNT(DISTINCT id_pedido)` | `,d` |
| `unidades` | `SUM(cantidad)` | `,.0f` |
| `n_clientes` | `COUNT(DISTINCT id_cliente)` | `,d` |
| `ticket_promedio` | `SUM(monto_venta_neta) / NULLIF(COUNT(DISTINCT id_pedido), 0)` | `,.2f` |
| `frecuencia_compra` | `COUNT(DISTINCT id_pedido)::numeric / NULLIF(COUNT(DISTINCT id_cliente), 0)` | `.2f` |
| `tasa_adopcion_pct` | `100.0 * COUNT(DISTINCT CASE WHEN es_digital THEN id_cliente END) / NULLIF(COUNT(DISTINCT id_cliente), 0)` | `.2f` |

En **Columns**, puedes poner nombres en español con tildes en *Label*: `anio` → "Año", `ubicacion` → "Ubicación".

## 3. Tablas dinámicas (una por cada fila de la matriz Qué/Cómo)

Crea cada gráfico con **Charts → + Chart → dataset `dw.vw_ventas` → Pivot Table**.

| Requerimiento | Filas (Rows) | Columnas (Columns) | Filtros | Métricas (Qué) |
|---|---|---|---|---|
| **O1A1I1** Ventas digitales por cliente | `cliente` | `canal` | `periodo`, `es_digital = true` | `n_pedidos`, `ventas_netas` |
| **O1A1I2** Historial de compras digitales | `cliente` | `anio_mes` | `es_digital = true` | `n_pedidos`, `ventas_netas` |
| **O1A2I1** Ventas por canal y cliente | `segmento`, `cliente` | `tipo_canal` | `periodo` | `n_pedidos`, `ventas_netas` |
| **O1A2I2** Datos del cliente | `segmento`, `ubicacion` | `tipo_canal` | `periodo`, `tipo_cliente` | `n_clientes`, `ventas_netas`, `tasa_adopcion_pct` |
| **O1A3I1** Ticket promedio por cliente | `cliente`, `producto` | `periodo` | `es_digital = true` | `unidades`, `ticket_promedio` |
| **O1A3I2** Datos del producto | `categoria`, `marca`, `producto` | `periodo` | `es_digital = true` | `ventas_netas`, `unidades` |

**Configuración recomendada:**
- En *Options*, activa **Show rows total** y **Show columns total**.
- **Cuidado con los totales de `ticket_promedio`, `frecuencia_compra` y `tasa_adopcion_pct`.** La tabla dinámica calcula los totales sumando las celdas, y en una razón eso da un resultado incorrecto. En esas tablas, **desactiva los totales** o arma un gráfico aparte sin la dimensión.
- Si la tabla tiene muchos clientes, en *Row limit* deja 10 000 y en *Sort* ordena por `ventas_netas` de mayor a menor.

## 4. Indicadores (Big Number)

| Gráfico | Dataset | Métrica / columna |
|---|---|---|
| Ventas digitales 2S2025 (línea base) | `vw_kpi_avance_meta` | `MAX(linea_base_2s2025)` |
| Meta 2S2026 (+5 %) | `vw_kpi_avance_meta` | `MAX(meta_2s2026)` |
| Crecimiento vs. mismo periodo 2025 | `vw_kpi_avance_meta` | `MAX(crecimiento_vs_mismo_periodo_pct)` |
| Avance de la meta | `vw_kpi_avance_meta` | `MAX(avance_meta_pct)` |
| Tabla de los 4 KPI por periodo | `vw_kpi_periodo` | gráfico **Table** con todas las columnas |

Para una línea de tiempo, usa un gráfico **Line Chart** sobre `vw_ventas`: eje X `mes_inicio`, métrica `ventas_digitales` y serie `periodo`.

## 5. Armar el dashboard por perfil (sección "Herramientas para hacer el BI")

| Pestaña | Perfil | Contenido |
|---|---|---|
| **Ejecutivo** | Gerencia Comercial B2B | Big Numbers de meta y avance, tabla de KPI y línea de tiempo |
| **Táctico** | Jefes de canal | Tablas O1A2I1 y O1A2I2, con filtros nativos de `periodo`, `segmento` y `canal` |
| **Analista** | Inteligencia comercial | Tablas O1A1I1, O1A1I2, O1A3I1 y O1A3I2 (exploración OLAP) |

Crea el dashboard en **Dashboards → + Dashboard**, arrastra los gráficos y usa **Tabs** para separar las pestañas. Agrega **filtros nativos** (`periodo`, `segmento`, `canal`, `marca`) con *Add/Edit filters*.

## 6. Compartir con el profesor

1. En Preset, ve a **Settings → Manage users → Invite** e invita al profesor con su correo (el plan Starter permite hasta 5 usuarios) con rol de solo lectura.
2. Como respaldo, en el dashboard usa **⋯ → Download → Export to PDF**.
3. **Antes de presentar**, entra a Supabase y verifica que el proyecto no esté pausado. Los proyectos gratuitos se pausan tras 7 días sin actividad.
