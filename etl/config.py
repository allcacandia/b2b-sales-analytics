"""Configuracion del ETL: se lee del archivo .env (ver .env.example)."""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BASE_DIR / ".env")

# Cadena de conexion de Supabase -> Connect -> "Session pooler" (IPv4)
DATABASE_URL = os.getenv("DATABASE_URL", "")

RAW_DIR = Path(os.getenv("RAW_DIR", BASE_DIR / "data" / "raw"))
SQL_DIR = BASE_DIR / "sql"

# Inicio del periodo evaluado (2S2026): define Tipo_Cliente = Nuevo / Recurrente
INICIO_PERIODO_EVALUADO = date.fromisoformat(os.getenv("INICIO_PERIODO_EVALUADO", "2026-07-01"))

# Rango del calendario de DIM_TIEMPO
CALENDARIO_DESDE = date(2025, 1, 1)
CALENDARIO_HASTA = date(2026, 12, 31)

# Zona horaria del negocio (Insuma exporta fechas en UTC)
ZONA_HORARIA = "America/Lima"

# Estados que representan una venta efectiva (regla de negocio del Indicador 1)
ESTADOS_VALIDOS = ("Entregado", "En despacho")

# Archivo de origen -> tabla staging
FUENTES = {
    "sap_t005u.csv": "staging.sap_t005u",
    "sap_t016t.csv": "staging.sap_t016t",
    "sap_kna1.csv": "staging.sap_kna1",
    "sap_vbak.csv": "staging.sap_vbak",
    "sap_vbap.csv": "staging.sap_vbap",
    "insuma_users.csv": "staging.insuma_users",
    "insuma_orders.csv": "staging.insuma_orders",
    "insuma_order_items.csv": "staging.insuma_order_items",
    "mdm_productos.csv": "staging.mdm_productos",
}
