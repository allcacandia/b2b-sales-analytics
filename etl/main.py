"""
Orquestador del proceso ETL - Alicorp Soluciones B2B

    python -m etl.main            ETL completo (crea estructuras si no existen)
    python -m etl.main --solo-ddl Solo crea esquemas, tablas y vistas
    python -m etl.main --vaciar-staging  ETL completo y luego vacia staging
"""
from __future__ import annotations

import argparse
import json
import logging
import time

from . import config
from .db import conectar, ejecutar_sql, leer_tabla
from .extract import extraer
from .load import cargar
from .transform import transformar

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("etl")


def crear_estructuras(conn) -> None:
    for archivo in sorted(config.SQL_DIR.glob("*.sql")):
        ejecutar_sql(conn, archivo)
        log.info("  %s", archivo.name)
    conn.commit()


def mostrar_kpis(conn) -> None:
    kpi = leer_tabla(conn, "SELECT * FROM dw.vw_kpi_periodo ORDER BY periodo")
    meta = leer_tabla(conn, "SELECT * FROM dw.vw_kpi_avance_meta")
    log.info("Indicadores por periodo:")
    for _, k in kpi.iterrows():
        log.info("  %s (%s a %s) | Ventas digitales S/ %s (%s%% del total) | Adopcion %s%% | "
                 "Frecuencia %s pedidos/cliente | Ticket S/ %s",
                 k.periodo, k.desde, k.hasta, f"{k.ventas_netas_digitales:,.2f}", k.participacion_digital_pct,
                 k.tasa_adopcion_digital_pct, k.frecuencia_compra_digital, f"{k.ticket_promedio_digital:,.2f}")
    if len(meta):
        m = meta.iloc[0]
        log.info("Avance hacia la meta (corte %s): crecimiento vs mismo periodo 2025 = %s%% | avance de la meta = %s%%",
                 m.fecha_corte, m.crecimiento_vs_mismo_periodo_pct, m.avance_meta_pct)


def main() -> None:
    parser = argparse.ArgumentParser(description="ETL Alicorp Soluciones B2B")
    parser.add_argument("--solo-ddl", action="store_true", help="solo crea esquemas, tablas y vistas")
    parser.add_argument("--vaciar-staging", action="store_true",
                        help="vacia las tablas staging despues de una carga exitosa (libera espacio en Supabase)")
    args = parser.parse_args()

    inicio = time.time()
    with conectar() as conn:
        log.info("[0/3] Estructuras (sql/*.sql)")
        crear_estructuras(conn)
        if args.solo_ddl:
            return

        id_ejec = conn.execute("INSERT INTO staging.etl_ejecucion DEFAULT VALUES RETURNING id_ejecucion").fetchone()[0]
        conn.commit()
        try:
            log.info("[1/3] EXTRACT  -> staging")
            extraidas = extraer(conn)
            conn.commit()

            log.info("[2/3] TRANSFORM")
            r = transformar(conn)

            log.info("[3/3] LOAD     -> dw")
            cargar(conn, r, id_ejec)

            conn.execute(
                "UPDATE staging.etl_ejecucion SET fin = now(), estado = 'OK', filas_extraidas = %s, "
                "filas_fact = %s, filas_rechazadas = %s, detalle = %s WHERE id_ejecucion = %s",
                (extraidas, len(r.fact), len(r.rechazos), json.dumps(r.resumen, default=str), id_ejec))
            conn.commit()
            if args.vaciar_staging:
                for tabla in config.FUENTES.values():
                    conn.execute(f"TRUNCATE {tabla}")
                conn.commit()
                log.info("Staging vaciado (los CSV de data/raw siguen disponibles para volver a extraer)")
        except Exception as exc:
            conn.rollback()
            conn.execute("UPDATE staging.etl_ejecucion SET fin = now(), estado = 'ERROR', detalle = %s "
                         "WHERE id_ejecucion = %s", (str(exc)[:2000], id_ejec))
            conn.commit()
            raise

        mostrar_kpis(conn)
    log.info("ETL finalizado en %.1f s", time.time() - inicio)


if __name__ == "__main__":
    main()
