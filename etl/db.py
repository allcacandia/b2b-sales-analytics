"""Utilidades de conexion a PostgreSQL / Supabase."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import psycopg

from . import config


def conectar() -> psycopg.Connection:
    if not config.DATABASE_URL:
        raise SystemExit(
            "Falta DATABASE_URL. Copia .env.example como .env y pega la cadena del "
            "'Session pooler' de Supabase (Project > Connect)."
        )
    # prepare_threshold=None: compatible con el pooler de Supabase
    return psycopg.connect(config.DATABASE_URL, prepare_threshold=None, connect_timeout=20)


def ejecutar_sql(conn: psycopg.Connection, archivo: Path) -> None:
    conn.execute(archivo.read_text(encoding="utf-8"))


def leer_tabla(conn: psycopg.Connection, consulta: str) -> pd.DataFrame:
    with conn.cursor() as cur:
        cur.execute(consulta)
        columnas = [d.name for d in cur.description]
        return pd.DataFrame(cur.fetchall(), columns=columnas)
