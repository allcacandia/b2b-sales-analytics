"""
LOAD: carga el modelo estrella en una sola transaccion.

Orden (integridad referencial):
  1. Dimensiones (DIM_CLIENTE, DIM_PRODUCTO, DIM_CANAL, DIM_TIEMPO): upsert
     -> INSERT ... ON CONFLICT DO UPDATE (si el registro existe, se actualiza).
  2. DIM_PEDIDO y FACT_VENTAS_B2B: recarga completa del periodo.
Si algo falla, se hace ROLLBACK y el data mart queda como estaba.
"""
from __future__ import annotations

import logging

import pandas as pd
import psycopg

from .transform import Resultado

log = logging.getLogger(__name__)


def _copiar(cur: psycopg.Cursor, tabla: str, df: pd.DataFrame) -> None:
    cols = ", ".join(df.columns)
    with cur.copy(f"COPY {tabla} ({cols}) FROM STDIN") as cp:
        for fila in df.itertuples(index=False, name=None):
            cp.write_row([None if pd.isna(v) else v for v in fila])


def _upsert(cur: psycopg.Cursor, tabla: str, df: pd.DataFrame, pk: str) -> None:
    tmp = "tmp_" + tabla.split(".")[1]
    cur.execute(f"CREATE TEMP TABLE {tmp} (LIKE {tabla}) ON COMMIT DROP")
    _copiar(cur, tmp, df)
    cols = list(df.columns)
    set_ = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols if c != pk)
    cur.execute(f"INSERT INTO {tabla} ({', '.join(cols)}) SELECT {', '.join(cols)} FROM {tmp} "
                f"ON CONFLICT ({pk}) DO UPDATE SET {set_}")
    log.info("  %-24s %9s filas (upsert)", tabla, f"{len(df):,}")


def cargar(conn: psycopg.Connection, r: Resultado, id_ejecucion: int) -> None:
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute("TRUNCATE dw.fact_ventas_b2b")
            cur.execute("DELETE FROM dw.dim_pedido")
            _upsert(cur, "dw.dim_cliente", r.dim_cliente, "id_cliente")
            _upsert(cur, "dw.dim_producto", r.dim_producto, "id_producto")
            _upsert(cur, "dw.dim_canal", r.dim_canal, "id_canal")
            _upsert(cur, "dw.dim_tiempo", r.dim_tiempo, "fecha")
            _copiar(cur, "dw.dim_pedido", r.dim_pedido)
            log.info("  %-24s %9s filas", "dw.dim_pedido", f"{len(r.dim_pedido):,}")
            _copiar(cur, "dw.fact_ventas_b2b", r.fact)
            log.info("  %-24s %9s filas", "dw.fact_ventas_b2b", f"{len(r.fact):,}")
            if len(r.rechazos):
                df = r.rechazos.assign(id_ejecucion=id_ejecucion)[["id_ejecucion", "fuente", "clave", "motivo"]]
                _copiar(cur, "staging.etl_rechazos", df)
            # control: lo cargado debe ser igual a lo transformado
            cur.execute("SELECT COALESCE(SUM(monto_venta_neta), 0) FROM dw.fact_ventas_b2b")
            cargado = float(cur.fetchone()[0])
            esperado = r.resumen["control_total_fuentes"]
            if abs(cargado - esperado) > 0.01:
                raise RuntimeError(f"Control de totales fallido: cargado {cargado:,.2f} vs esperado {esperado:,.2f}")
            log.info("  Control de totales OK: S/ %s", f"{cargado:,.2f}")
    conn.execute("ANALYZE dw.fact_ventas_b2b")
