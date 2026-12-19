-- =====================================================================
-- Proyecto BI - Alicorp Soluciones B2B (Oportunidad 1)
-- 02. Modelo estrella (esquema dw)
--
-- Implementa el diccionario de datos y la metadata tecnica del documento.
-- Convencion fisica: nombres en minuscula y sin tildes (snake_case),
-- p. ej. "Año" -> anio, "Ubicación" -> ubicacion.
-- =====================================================================

-- ---------------------------- Dimensiones ----------------------------
CREATE TABLE IF NOT EXISTS dw.dim_cliente (
    id_cliente     INT           NOT NULL,
    cliente        VARCHAR(150)  NOT NULL,
    tipo_cliente   VARCHAR(50),
    segmento       VARCHAR(100),
    ubicacion      VARCHAR(150),
    CONSTRAINT pk_dim_cliente PRIMARY KEY (id_cliente)
);
COMMENT ON TABLE  dw.dim_cliente IS 'Negocios clientes B2B (fuente: SAP KNA1 + Insuma)';
COMMENT ON COLUMN dw.dim_cliente.tipo_cliente IS 'Nuevo: primera compra valida desde el 01/07/2026; Recurrente: compro antes';

CREATE TABLE IF NOT EXISTS dw.dim_producto (
    id_producto    INT           NOT NULL,
    producto       VARCHAR(150)  NOT NULL,
    categoria      VARCHAR(100),
    marca          VARCHAR(100),
    presentacion   VARCHAR(100),
    unidad_medida  VARCHAR(30),
    CONSTRAINT pk_dim_producto PRIMARY KEY (id_producto)
);
COMMENT ON TABLE dw.dim_producto IS 'Portafolio B2B (fuente: Product MDM - Stibo Systems)';

CREATE TABLE IF NOT EXISTS dw.dim_canal (
    id_canal       INT           NOT NULL,
    canal          VARCHAR(100)  NOT NULL,
    tipo_canal     VARCHAR(50)   NOT NULL,
    es_digital     BOOLEAN       NOT NULL,
    CONSTRAINT pk_dim_canal PRIMARY KEY (id_canal)
);

CREATE TABLE IF NOT EXISTS dw.dim_tiempo (
    fecha          DATE  NOT NULL,
    anio           INT   NOT NULL,
    mes            INT   NOT NULL,
    trimestre      INT   NOT NULL,
    semestre       INT   NOT NULL,
    CONSTRAINT pk_dim_tiempo PRIMARY KEY (fecha),
    CONSTRAINT ck_dim_tiempo_mes CHECK (mes BETWEEN 1 AND 12),
    CONSTRAINT ck_dim_tiempo_trim CHECK (trimestre BETWEEN 1 AND 4),
    CONSTRAINT ck_dim_tiempo_sem CHECK (semestre IN (1, 2))
);

CREATE TABLE IF NOT EXISTS dw.dim_pedido (
    id_pedido                 VARCHAR(30) NOT NULL,
    fecha_entrega_programada  DATE,
    estado_pedido             VARCHAR(30),
    CONSTRAINT pk_dim_pedido PRIMARY KEY (id_pedido)
);

-- -------------------------- Tabla de hechos --------------------------
-- Grano: una fila por producto vendido en cada pedido valido.
CREATE TABLE IF NOT EXISTS dw.fact_ventas_b2b (
    id_detalle_venta  BIGINT         NOT NULL,
    id_pedido         VARCHAR(30)    NOT NULL,
    id_cliente        INT            NOT NULL,
    id_producto       INT            NOT NULL,
    id_canal          INT            NOT NULL,
    fecha             DATE           NOT NULL,
    cantidad          DECIMAL(18,3)  NOT NULL,
    monto_venta_neta  DECIMAL(18,2)  NOT NULL,
    CONSTRAINT pk_fact_ventas_b2b PRIMARY KEY (id_detalle_venta),
    CONSTRAINT fk_fact_pedido   FOREIGN KEY (id_pedido)   REFERENCES dw.dim_pedido (id_pedido),
    CONSTRAINT fk_fact_cliente  FOREIGN KEY (id_cliente)  REFERENCES dw.dim_cliente (id_cliente),
    CONSTRAINT fk_fact_producto FOREIGN KEY (id_producto) REFERENCES dw.dim_producto (id_producto),
    CONSTRAINT fk_fact_canal    FOREIGN KEY (id_canal)    REFERENCES dw.dim_canal (id_canal),
    CONSTRAINT fk_fact_tiempo   FOREIGN KEY (fecha)       REFERENCES dw.dim_tiempo (fecha)
);
COMMENT ON TABLE dw.fact_ventas_b2b IS 'Ventas B2B validas (Entregado / En despacho), montos netos en soles';

CREATE INDEX IF NOT EXISTS ix_fact_pedido   ON dw.fact_ventas_b2b (id_pedido);
CREATE INDEX IF NOT EXISTS ix_fact_cliente  ON dw.fact_ventas_b2b (id_cliente);
CREATE INDEX IF NOT EXISTS ix_fact_producto ON dw.fact_ventas_b2b (id_producto);
CREATE INDEX IF NOT EXISTS ix_fact_canal    ON dw.fact_ventas_b2b (id_canal);
CREATE INDEX IF NOT EXISTS ix_fact_fecha    ON dw.fact_ventas_b2b (fecha);
