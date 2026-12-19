"""
Genera un ZIP importable en Preset / Apache Superset (Dashboards -> Import) con:
conexion a Supabase, dataset dw.vw_ventas con sus metricas, las 4 tablas dinamicas
de los KPIs del Balanced Scorecard y el dashboard "Balanced Scorecard - 4 KPIs".

No necesita acceso a la API de Preset. La contrasena de la base NO va en el ZIP:
Preset la pide al importar.

    python scripts/exportar_dashboard_kpis_zip.py   -> dist/dashboard_bsc_4_kpis.zip

Los UUID son fijos: reimportar el ZIP (marcando "Overwrite") actualiza en vez de duplicar.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.parse
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from crear_dashboard_preset import COLUMNAS_CALCULADAS, COLUMNAS_FECHA, ESQUEMA, ETIQUETAS, METRICAS_VENTAS, NOMBRE_BD  # noqa: E402
from crear_dashboard_kpis_preset import (  # noqa: E402
    DASHBOARD_SLUG, DASHBOARD_TITULO, DATASET, DATASET_FRECUENCIA, DATASET_TICKET, GRAFICOS, armar_filtros,
    armar_layout,
)

BASE_DIR = Path(__file__).resolve().parents[1]
SALIDA = BASE_DIR / "dist" / "dashboard_bsc_4_kpis.zip"
NS = uuid.UUID("6f1c1d3e-6b1a-4b7e-9a51-a11c0b2b2026")   # espacio de nombres para UUID estables


def uid(nombre: str) -> str:
    return str(uuid.uuid5(NS, nombre))


# columnas de cada vista (information_schema) -> tipo
_PERIODO = {"anio": "INTEGER", "mes": "INTEGER", "mes_nombre": "TEXT", "trimestre_nombre": "TEXT", "periodo": "TEXT"}
COLUMNAS = {
    DATASET: {
        "id_detalle_venta": "BIGINT", "id_pedido": "VARCHAR", "fecha": "DATE", "anio": "INTEGER", "mes": "INTEGER",
        "trimestre": "INTEGER", "semestre": "INTEGER", "periodo": "TEXT", "anio_mes": "TEXT", "mes_inicio": "DATE",
        "id_cliente": "INTEGER", "cliente": "VARCHAR", "tipo_cliente": "VARCHAR", "segmento": "VARCHAR",
        "ubicacion": "VARCHAR", "id_producto": "INTEGER", "producto": "VARCHAR", "categoria": "VARCHAR",
        "marca": "VARCHAR", "presentacion": "VARCHAR", "unidad_medida": "VARCHAR", "canal": "VARCHAR",
        "tipo_canal": "VARCHAR", "es_digital": "BOOLEAN", "estado_pedido": "VARCHAR",
        "fecha_entrega_programada": "DATE", "cantidad": "NUMERIC", "monto_venta_neta": "NUMERIC",
        "trimestre_nombre": "TEXT", "mes_nombre": "TEXT",
    },
    DATASET_FRECUENCIA: {**_PERIODO, "id_cliente": "INTEGER", "segmento": "VARCHAR", "pedidos_digitales": "BIGINT",
                         "tramo_pedidos": "TEXT"},
    DATASET_TICKET: {**_PERIODO, "id_pedido": "VARCHAR", "id_cliente": "INTEGER", "segmento": "VARCHAR",
                     "ticket": "NUMERIC", "rango_ticket": "TEXT"},
}
# UUID de los objetos que ya existen en el workspace AlicorpUTP (asi el ZIP los reutiliza en vez de duplicarlos)
UUID_BD = os.getenv("PRESET_DB_UUID", "f9e471af-6352-419e-b7bd-c6ce2ef4fec5")
UUID_DATASETS = {
    DATASET: os.getenv("PRESET_DATASET_UUID", "d718d11a-fcda-4b9e-9e35-e9ae05f779f6"),
    DATASET_FRECUENCIA: "a6d9c3b2-148a-43b7-8230-6e23924c51c8",
    DATASET_TICKET: "09305800-7370-4048-9574-e523556ba383",
}
ETIQUETAS_EXTRA = {"ticket": "Ticket del pedido (S/)", "rango_ticket": "Rango de ticket",
                   "pedidos_digitales": "Pedidos digitales"}


def yaml_dataset(vista: str) -> dict:
    columnas = [{"column_name": c, "verbose_name": ETIQUETAS.get(c, ETIQUETAS_EXTRA.get(c)),
                 "is_dttm": c in COLUMNAS_FECHA, "is_active": True, "type": t, "advanced_data_type": None,
                 "groupby": True, "filterable": True, "expression": None, "description": None,
                 "python_date_format": None, "extra": {}} for c, t in COLUMNAS[vista].items()]
    metricas = []
    if vista == DATASET:
        columnas += [{"column_name": c, "verbose_name": et, "is_dttm": False, "is_active": True, "type": "TEXT",
                      "advanced_data_type": None, "groupby": True, "filterable": False, "expression": expr,
                      "description": None, "python_date_format": None, "extra": {}}
                     for c, (expr, et) in COLUMNAS_CALCULADAS.items()]
        metricas = [{"metric_name": n, "verbose_name": et, "metric_type": None, "expression": expr,
                     "description": None, "d3format": fmt, "currency": None, "extra": {}, "warning_text": None}
                    for n, expr, fmt, et in METRICAS_VENTAS]
    return {"table_name": vista, "main_dttm_col": "fecha" if vista == DATASET else None, "description": None,
            "default_endpoint": None, "offset": 0, "cache_timeout": None, "schema": ESQUEMA, "sql": None,
            "params": None, "template_params": None, "filter_select_enabled": True, "fetch_values_predicate": None,
            "extra": None, "normalize_columns": False, "always_filter_main_dttm": False,
            "uuid": UUID_DATASETS[vista], "database_uuid": UUID_BD, "version": "1.0.0",
            "metrics": metricas, "columns": columnas}


def uri_enmascarada() -> str:
    url = os.getenv("DATABASE_URL", "")
    if not url:
        sys.exit("Falta DATABASE_URL en .env")
    p = urllib.parse.urlsplit(url)
    q = dict(urllib.parse.parse_qsl(p.query))
    q.setdefault("sslmode", "require")
    netloc = f"{p.username}:XXXXXXXXXX@{p.hostname}:{p.port or 5432}"
    return urllib.parse.urlunsplit(p._replace(netloc=netloc, query=urllib.parse.urlencode(q)))


def main() -> None:
    u_bd, u_ds = UUID_BD, UUID_DATASETS[DATASET]
    u_dash = uid(f"dashboard:{DASHBOARD_SLUG}")
    archivos: dict[str, dict] = {}

    archivos["metadata.yaml"] = {"version": "1.0.0", "type": "Dashboard",
                                 "timestamp": datetime.now(timezone.utc).isoformat()}

    archivos["databases/Supabase_Alicorp_B2B.yaml"] = {
        "database_name": NOMBRE_BD, "sqlalchemy_uri": uri_enmascarada(), "cache_timeout": None,
        "expose_in_sqllab": True, "allow_run_async": False, "allow_ctas": False, "allow_cvas": False,
        "allow_dml": False, "allow_file_upload": False, "extra": {"allows_virtual_table_explore": True},
        "uuid": u_bd, "version": "1.0.0",
    }

    for vista in UUID_DATASETS:
        archivos[f"datasets/Supabase_Alicorp_B2B/{vista}.yaml"] = yaml_dataset(vista)

    # ids "viejos" (1..n) solo para enlazar layout y filtros; Superset los reasigna al importar
    ids = {g["titulo"]: i for i, g in enumerate(GRAFICOS, start=1)}
    uuids = {g["titulo"]: uid(f"chart:{g['titulo']}") for g in GRAFICOS}
    for g in GRAFICOS:
        params = {"viz_type": g["viz_type"], "datasource": f"1__table", **g["params"]}
        nombre = "".join(c if c.isascii() and c.isalnum() else "_" for c in g["titulo"])
        archivos[f"charts/{nombre}_{ids[g['titulo']]}.yaml"] = {
            "slice_name": g["titulo"], "description": None, "certified_by": None, "certification_details": None,
            "viz_type": g["viz_type"], "params": params, "query_context": None, "cache_timeout": None,
            "uuid": uuids[g["titulo"]], "dataset_uuid": UUID_DATASETS[g["dataset"]], "version": "1.0.0",
        }

    filtros = armar_filtros(ids, 1)
    for f in filtros:
        for t in f["targets"]:
            t.pop("datasetId")
            t["datasetUuid"] = u_ds
    archivos["dashboards/Balanced_Scorecard_4_KPIs.yaml"] = {
        "dashboard_title": DASHBOARD_TITULO, "description": None, "css": "", "slug": DASHBOARD_SLUG,
        "certified_by": None, "certification_details": None, "published": True, "uuid": u_dash,
        "position": armar_layout(ids, uuids),
        "metadata": {"native_filter_configuration": filtros, "color_scheme": "supersetColors",
                     "refresh_frequency": 0, "cross_filters_enabled": True, "expanded_slices": {},
                     "timed_refresh_immune_slices": [], "default_filters": "{}",
                     "chart_configuration": {}, "shared_label_colors": {}, "color_scheme_domain": []},
        "version": "1.0.0",
    }

    SALIDA.parent.mkdir(exist_ok=True)
    raiz = "dashboard_bsc_4_kpis"
    with zipfile.ZipFile(SALIDA, "w", zipfile.ZIP_DEFLATED) as z:
        for ruta, contenido in archivos.items():   # JSON es YAML valido
            z.writestr(f"{raiz}/{ruta}", json.dumps(contenido, ensure_ascii=False, indent=2))
    print(f"ZIP generado: {SALIDA} ({len(archivos)} archivos)")


if __name__ == "__main__":
    main()
