"""
EXTRACT: copia los archivos de las fuentes al esquema staging SIN modificarlos.

Cada ejecucion vacia staging y vuelve a cargar todo (carga completa).
Se usa COPY de PostgreSQL, que es la forma mas rapida de cargar archivos.
"""
from __future__ import annotations

import csv
import logging

import psycopg

from . import config

log = logging.getLogger(__name__)


def extraer(conn: psycopg.Connection) -> int:
    total = 0
    for archivo, tabla in config.FUENTES.items():
        ruta = config.RAW_DIR / archivo
        if not ruta.exists():
            raise FileNotFoundError(f"No se encontro la fuente {ruta}. Ejecuta scripts/generar_datos.py")
        with open(ruta, encoding="utf-8", newline="") as fh:
            cabecera = next(csv.reader(fh))
        columnas = ", ".join(c.lower() for c in cabecera)

        conn.execute(f"TRUNCATE {tabla}")
        with conn.cursor() as cur:
            with cur.copy(f"COPY {tabla} ({columnas}) FROM STDIN WITH (FORMAT csv, HEADER true)") as cp:
                with open(ruta, "rb") as fh:
                    while bloque := fh.read(1 << 20):
                        cp.write(bloque)
            cur.execute(f"UPDATE {tabla} SET _archivo = %s WHERE _archivo IS NULL", (archivo,))
            filas = cur.rowcount
        total += filas
        log.info("  %-26s -> %-28s %9s filas", archivo, tabla, f"{filas:,}")
    return total
