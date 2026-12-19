-- =====================================================================
-- Proyecto BI - Alicorp Soluciones B2B (Oportunidad 1)
-- 01. Esquemas y area de preparacion (staging)
--
-- staging : los datos llegan TAL CUAL vienen de la fuente (todo TEXT),
--           sin limpiar ni transformar. Cada fila guarda el archivo de
--           origen y la fecha/hora de carga (trazabilidad).
-- dw      : modelo dimensional (estrella) que consume Apache Superset.
-- =====================================================================

CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS dw;

-- ---------------------------------------------------------------------
-- Fuente 1: SAP S/4HANA (modulo SD - Ventas y Distribucion)
-- ---------------------------------------------------------------------
-- T005U: textos de regiones (departamentos)
CREATE TABLE IF NOT EXISTS staging.sap_t005u (
    land1 TEXT, bland TEXT, bezei TEXT,
    _archivo TEXT, _cargado_en TIMESTAMPTZ DEFAULT now()
);
-- T016T: textos de ramo / sector industrial del cliente
CREATE TABLE IF NOT EXISTS staging.sap_t016t (
    brsch TEXT, brtxt TEXT,
    _archivo TEXT, _cargado_en TIMESTAMPTZ DEFAULT now()
);
-- KNA1: maestro de clientes
CREATE TABLE IF NOT EXISTS staging.sap_kna1 (
    kunnr TEXT, name1 TEXT, stcd1 TEXT, land1 TEXT, regio TEXT, brsch TEXT, erdat TEXT,
    _archivo TEXT, _cargado_en TIMESTAMPTZ DEFAULT now()
);
-- VBAK: cabecera de pedidos de venta
CREATE TABLE IF NOT EXISTS staging.sap_vbak (
    vbeln TEXT, auart TEXT, audat TEXT, vdatu TEXT, kunnr TEXT, vtweg TEXT,
    gbstk TEXT, abstk TEXT, waerk TEXT,
    _archivo TEXT, _cargado_en TIMESTAMPTZ DEFAULT now()
);
-- VBAP: posiciones (lineas) de pedidos de venta
CREATE TABLE IF NOT EXISTS staging.sap_vbap (
    vbeln TEXT, posnr TEXT, matnr TEXT, kwmeng TEXT, vrkme TEXT, netwr TEXT,
    _archivo TEXT, _cargado_en TIMESTAMPTZ DEFAULT now()
);

-- ---------------------------------------------------------------------
-- Fuente 2: Insuma (plataforma digital B2B)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS staging.insuma_users (
    user_id TEXT, ruc TEXT, business_name TEXT, registered_at TEXT,
    _archivo TEXT, _cargado_en TIMESTAMPTZ DEFAULT now()
);
CREATE TABLE IF NOT EXISTS staging.insuma_orders (
    order_id TEXT, user_id TEXT, created_at TEXT, delivery_date TEXT, status TEXT, total_amount TEXT,
    _archivo TEXT, _cargado_en TIMESTAMPTZ DEFAULT now()
);
CREATE TABLE IF NOT EXISTS staging.insuma_order_items (
    order_id TEXT, sku TEXT, quantity TEXT, unit_price TEXT, discount_pct TEXT, line_total TEXT,
    _archivo TEXT, _cargado_en TIMESTAMPTZ DEFAULT now()
);

-- ---------------------------------------------------------------------
-- Fuente 3: Product MDM (Stibo Systems) - maestro de productos
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS staging.mdm_productos (
    product_code TEXT, description TEXT, category TEXT, brand TEXT, packaging TEXT,
    base_uom TEXT, conversion_factor TEXT, sales_uom TEXT,
    _archivo TEXT, _cargado_en TIMESTAMPTZ DEFAULT now()
);

-- ---------------------------------------------------------------------
-- Control del proceso ETL
-- ---------------------------------------------------------------------
-- Bitacora de ejecuciones (auditoria)
CREATE TABLE IF NOT EXISTS staging.etl_ejecucion (
    id_ejecucion   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    inicio         TIMESTAMPTZ NOT NULL DEFAULT now(),
    fin            TIMESTAMPTZ,
    estado         VARCHAR(20) NOT NULL DEFAULT 'EN CURSO',
    filas_extraidas   INT,
    filas_fact        INT,
    filas_rechazadas  INT,
    detalle        TEXT
);
-- Registros que no superaron las reglas de calidad (no se pierden: se explican)
CREATE TABLE IF NOT EXISTS staging.etl_rechazos (
    id_ejecucion BIGINT,
    fuente       VARCHAR(50),
    clave        VARCHAR(60),
    motivo       VARCHAR(200),
    registrado_en TIMESTAMPTZ DEFAULT now()
);
