-- =====================================================================
-- Proyecto BI - Alicorp Soluciones B2B (Oportunidad 1)
-- 03. Vistas para Apache Superset (capa semantica)
--
-- Superset se conecta a estas vistas como "datasets". Las tablas
-- dinamicas (Pivot Table) se arman sobre dw.vw_ventas; los indicadores
-- (Big Number / tabla de KPIs) sobre dw.vw_kpi_periodo y
-- dw.vw_kpi_avance_meta.
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1) Vista plana para tablas dinamicas (todas las dimensiones del Como)
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW dw.vw_ventas AS
SELECT
    f.id_detalle_venta,
    f.id_pedido,
    f.fecha,
    t.anio,
    t.mes,
    t.trimestre,
    t.semestre,
    t.semestre || 'S' || t.anio                         AS periodo,        -- 2S2025, 2S2026
    to_char(f.fecha, 'YYYY-MM')                         AS anio_mes,
    date_trunc('month', f.fecha)::date                  AS mes_inicio,
    c.id_cliente,
    c.cliente,
    c.tipo_cliente,
    c.segmento,
    c.ubicacion,
    p.id_producto,
    p.producto,
    p.categoria,
    p.marca,
    p.presentacion,
    p.unidad_medida,
    ca.canal,
    ca.tipo_canal,
    ca.es_digital,
    pe.estado_pedido,
    pe.fecha_entrega_programada,
    f.cantidad,
    f.monto_venta_neta,
    -- etiquetas para filtros del dashboard (se agregan al final: CREATE OR REPLACE solo permite anexar columnas)
    'T' || t.trimestre                                  AS trimestre_nombre, -- T3, T4
    (ARRAY['Enero','Febrero','Marzo','Abril','Mayo','Junio','Julio','Agosto',
           'Septiembre','Octubre','Noviembre','Diciembre'])[t.mes] AS mes_nombre -- Julio ... Diciembre
FROM dw.fact_ventas_b2b f
JOIN dw.dim_tiempo   t  ON t.fecha        = f.fecha
JOIN dw.dim_cliente  c  ON c.id_cliente   = f.id_cliente
JOIN dw.dim_producto p  ON p.id_producto  = f.id_producto
JOIN dw.dim_canal    ca ON ca.id_canal    = f.id_canal
JOIN dw.dim_pedido   pe ON pe.id_pedido   = f.id_pedido;

-- ---------------------------------------------------------------------
-- 2) Los 4 indicadores por periodo (fichas del documento, seccion 8)
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW dw.vw_kpi_periodo AS
SELECT
    v.periodo,
    MIN(v.fecha)                                                         AS desde,
    MAX(v.fecha)                                                         AS hasta,
    SUM(v.monto_venta_neta)                                              AS ventas_netas_b2b,
    SUM(v.monto_venta_neta) FILTER (WHERE v.es_digital)                  AS ventas_netas_digitales,      -- Indicador 1
    ROUND(100.0 * SUM(v.monto_venta_neta) FILTER (WHERE v.es_digital)
          / NULLIF(SUM(v.monto_venta_neta), 0), 2)                       AS participacion_digital_pct,
    COUNT(DISTINCT v.id_cliente)                                         AS clientes_activos,
    COUNT(DISTINCT v.id_cliente) FILTER (WHERE v.es_digital)             AS clientes_digitales,
    ROUND(100.0 * COUNT(DISTINCT v.id_cliente) FILTER (WHERE v.es_digital)
          / NULLIF(COUNT(DISTINCT v.id_cliente), 0), 2)                  AS tasa_adopcion_digital_pct,   -- Indicador 2
    COUNT(DISTINCT v.id_pedido) FILTER (WHERE v.es_digital)              AS pedidos_digitales,
    ROUND(COUNT(DISTINCT v.id_pedido) FILTER (WHERE v.es_digital)::numeric
          / NULLIF(COUNT(DISTINCT v.id_cliente) FILTER (WHERE v.es_digital), 0), 2)
                                                                         AS frecuencia_compra_digital,   -- Indicador 3
    ROUND(SUM(v.monto_venta_neta) FILTER (WHERE v.es_digital)
          / NULLIF(COUNT(DISTINCT v.id_pedido) FILTER (WHERE v.es_digital), 0), 2)
                                                                         AS ticket_promedio_digital      -- Indicador 4
FROM dw.vw_ventas v
GROUP BY v.periodo;

-- ---------------------------------------------------------------------
-- 3) Avance hacia la meta (+5 %): compara el MISMO rango de meses
--    del 2S2026 (cerrado a la ultima fecha cargada) contra el 2S2025
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW dw.vw_kpi_avance_meta AS
WITH corte AS (
    SELECT MAX(fecha) AS ultima_fecha FROM dw.fact_ventas_b2b WHERE fecha >= DATE '2026-07-01'
), base AS (
    SELECT
        SUM(v.monto_venta_neta) FILTER (WHERE v.es_digital AND v.periodo = '2S2025')            AS digital_2s2025_total,
        SUM(v.monto_venta_neta) FILTER (WHERE v.es_digital AND v.periodo = '2S2025'
                                          AND v.fecha <= (SELECT ultima_fecha FROM corte) - INTERVAL '1 year') AS digital_2s2025_mismo_corte,
        SUM(v.monto_venta_neta) FILTER (WHERE v.es_digital AND v.periodo = '2S2026')            AS digital_2s2026_a_la_fecha
    FROM dw.vw_ventas v
)
SELECT
    (SELECT ultima_fecha FROM corte)                                     AS fecha_corte,
    b.digital_2s2025_total                                               AS linea_base_2s2025,
    ROUND(b.digital_2s2025_total * 1.05, 2)                              AS meta_2s2026,
    b.digital_2s2025_mismo_corte                                         AS digital_2s2025_mismo_periodo,
    b.digital_2s2026_a_la_fecha                                          AS digital_2s2026_a_la_fecha,
    ROUND(100.0 * (b.digital_2s2026_a_la_fecha - b.digital_2s2025_mismo_corte)
          / NULLIF(b.digital_2s2025_mismo_corte, 0), 2)                  AS crecimiento_vs_mismo_periodo_pct,
    ROUND(100.0 * b.digital_2s2026_a_la_fecha
          / NULLIF(b.digital_2s2025_total * 1.05, 0), 2)                 AS avance_meta_pct
FROM base b;

-- ---------------------------------------------------------------------
-- 4) Cliente x canal (O1A1I2 y O1A2I1): historial y mezcla de canales
--    Sirve para encontrar clientes presenciales con potencial digital
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW dw.vw_cliente_canal AS
SELECT
    v.periodo,
    v.id_cliente,
    v.cliente,
    v.segmento,
    v.ubicacion,
    v.tipo_cliente,
    SUM(v.monto_venta_neta) FILTER (WHERE v.es_digital)        AS ventas_digitales,
    SUM(v.monto_venta_neta) FILTER (WHERE NOT v.es_digital)    AS ventas_tradicionales,
    ROUND(100.0 * COALESCE(SUM(v.monto_venta_neta) FILTER (WHERE v.es_digital), 0)
          / NULLIF(SUM(v.monto_venta_neta), 0), 2)             AS participacion_digital_pct,
    COUNT(DISTINCT v.id_pedido) FILTER (WHERE v.es_digital)    AS pedidos_digitales,
    COUNT(DISTINCT v.id_pedido) FILTER (WHERE NOT v.es_digital) AS pedidos_tradicionales,
    MAX(v.fecha) FILTER (WHERE v.es_digital)                   AS ultima_compra_digital,
    MAX(v.fecha)                                               AS ultima_compra
FROM dw.vw_ventas v
GROUP BY v.periodo, v.id_cliente, v.cliente, v.segmento, v.ubicacion, v.tipo_cliente;

-- ---------------------------------------------------------------------
-- 5) KPI 3 - distribucion de la frecuencia de compra digital
--    Grano: cliente digital x mes. Muestra cuantos clientes compran
--    1, 2, 3-4 o 5+ veces al mes (el promedio esconde esa distribucion)
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW dw.vw_frecuencia_cliente_mes AS
SELECT
    v.anio,
    v.mes,
    v.mes_nombre,
    v.trimestre_nombre,
    v.periodo,
    v.id_cliente,
    v.segmento,
    COUNT(DISTINCT v.id_pedido)                                AS pedidos_digitales,
    CASE
        WHEN COUNT(DISTINCT v.id_pedido) = 1 THEN '1 pedido'
        WHEN COUNT(DISTINCT v.id_pedido) = 2 THEN '2 pedidos'
        WHEN COUNT(DISTINCT v.id_pedido) <= 4 THEN '3-4 pedidos'
        ELSE '5+ pedidos'
    END                                                        AS tramo_pedidos
FROM dw.vw_ventas v
WHERE v.es_digital
GROUP BY v.anio, v.mes, v.mes_nombre, v.trimestre_nombre, v.periodo, v.id_cliente, v.segmento;

-- ---------------------------------------------------------------------
-- 6) KPI 4 - distribucion del ticket digital
--    Grano: pedido digital. El ticket esta muy sesgado (mediana ~S/ 7 mil,
--    promedio ~S/ 16.7 mil): los rangos muestran de donde sale el promedio.
--    La letra inicial de cada rango solo fija el orden en los graficos.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW dw.vw_ticket_pedido AS
SELECT
    v.anio,
    v.mes,
    v.mes_nombre,
    v.trimestre_nombre,
    v.periodo,
    v.id_pedido,
    v.id_cliente,
    v.segmento,
    SUM(v.monto_venta_neta)                                    AS ticket,
    CASE
        WHEN SUM(v.monto_venta_neta) < 2000  THEN 'A. Menos de S/ 2 mil'
        WHEN SUM(v.monto_venta_neta) < 5000  THEN 'B. S/ 2 a 5 mil'
        WHEN SUM(v.monto_venta_neta) < 10000 THEN 'C. S/ 5 a 10 mil'
        WHEN SUM(v.monto_venta_neta) < 20000 THEN 'D. S/ 10 a 20 mil'
        WHEN SUM(v.monto_venta_neta) < 50000 THEN 'E. S/ 20 a 50 mil'
        ELSE 'F. S/ 50 mil a más'
    END                                                        AS rango_ticket
FROM dw.vw_ventas v
WHERE v.es_digital
GROUP BY v.anio, v.mes, v.mes_nombre, v.trimestre_nombre, v.periodo, v.id_pedido, v.id_cliente, v.segmento;
