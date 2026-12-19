"""
Crea (o actualiza) en Preset / Apache Superset todo lo de docs/GUIA_SUPERSET.md:
conexion a Supabase, los 4 datasets con sus metricas, los graficos y el dashboard
de 3 pestanas (Ejecutivo, Tactico, Analista) con filtros nativos.

Es idempotente: busca cada objeto por nombre y, si ya existe, lo actualiza.

    python scripts/crear_dashboard_preset.py            crea / actualiza todo
    python scripts/crear_dashboard_preset.py --dry-run  arma los payloads sin conectarse

Necesita en .env (ver .env.example): DATABASE_URL, PRESET_API_TOKEN,
PRESET_API_SECRET y PRESET_WORKSPACE_URL.
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BASE_DIR / ".env")

NOMBRE_BD = "Supabase - Alicorp B2B"
ESQUEMA = "dw"
DASHBOARD_TITULO = "Oportunidad 1 - Ventas digitales B2B"
DASHBOARD_SLUG = "oportunidad-1-ventas-digitales"

# ----------------------------------------------------------------------------- datasets
DATASETS = ["vw_ventas", "vw_kpi_periodo", "vw_kpi_avance_meta", "vw_cliente_canal"]

METRICAS_VENTAS = [  # (nombre, expresion SQL, formato d3, etiqueta)
    ("ventas_netas", "SUM(monto_venta_neta)", ",.2f", "Ventas netas (S/)"),
    ("ventas_digitales", "SUM(CASE WHEN es_digital THEN monto_venta_neta ELSE 0 END)", ",.2f", "Ventas digitales (S/)"),
    ("n_pedidos", "COUNT(DISTINCT id_pedido)", ",d", "N° pedidos"),
    ("unidades", "SUM(cantidad)", ",.0f", "Cantidad (kg / L)"),
    ("n_clientes", "COUNT(DISTINCT id_cliente)", ",d", "N° clientes"),
    ("ticket_promedio", "SUM(monto_venta_neta) / NULLIF(COUNT(DISTINCT id_pedido), 0)", ",.2f", "Ticket promedio (S/)"),
    ("frecuencia_compra", "COUNT(DISTINCT id_pedido)::numeric / NULLIF(COUNT(DISTINCT id_cliente), 0)", ".2f",
     "Frecuencia de compra"),
    ("tasa_adopcion_pct",
     "100.0 * COUNT(DISTINCT CASE WHEN es_digital THEN id_cliente END) / NULLIF(COUNT(DISTINCT id_cliente), 0)",
     ".2f", "Tasa de adopción digital (%)"),
    ("orden_mes", "MIN(mes)", ",d", "Orden del mes"),   # ordena el filtro Mes de julio a diciembre
]

ETIQUETAS = {  # columna -> etiqueta en espanol (todas las vistas)
    "anio": "Año", "mes": "Mes (número)", "trimestre": "Trimestre", "semestre": "Semestre", "periodo": "Periodo",
    "anio_mes": "Año-mes", "mes_inicio": "Mes", "fecha": "Fecha", "cliente": "Cliente", "tipo_cliente": "Tipo de cliente",
    "segmento": "Segmento", "ubicacion": "Ubicación", "producto": "Producto", "categoria": "Categoría", "marca": "Marca",
    "presentacion": "Presentación", "unidad_medida": "Unidad de medida", "canal": "Canal", "tipo_canal": "Tipo de canal",
    "es_digital": "Es digital", "estado_pedido": "Estado del pedido",
    "fecha_entrega_programada": "Fecha de entrega programada", "cantidad": "Cantidad (kg / L)",
    "monto_venta_neta": "Monto venta neta (S/)", "id_pedido": "Pedido", "id_cliente": "Código cliente",
    "id_producto": "Código producto",
    "desde": "Desde", "hasta": "Hasta", "ventas_netas_b2b": "Ventas netas B2B (S/)",
    "ventas_netas_digitales": "Ventas netas digitales (S/)", "participacion_digital_pct": "Participación digital (%)",
    "clientes_activos": "Clientes activos", "clientes_digitales": "Clientes digitales",
    "tasa_adopcion_digital_pct": "Tasa de adopción digital (%)", "pedidos_digitales": "Pedidos digitales",
    "frecuencia_compra_digital": "Frecuencia de compra digital", "ticket_promedio_digital": "Ticket promedio digital (S/)",
    "fecha_corte": "Fecha de corte", "linea_base_2s2025": "Línea base 2S2025 (S/)", "meta_2s2026": "Meta 2S2026 (S/)",
    "digital_2s2025_mismo_periodo": "Digital 2S2025 mismo periodo (S/)",
    "digital_2s2026_a_la_fecha": "Digital 2S2026 a la fecha (S/)",
    "crecimiento_vs_mismo_periodo_pct": "Crecimiento vs mismo periodo (%)", "avance_meta_pct": "Avance de la meta (%)",
    "ventas_digitales": "Ventas digitales (S/)", "ventas_tradicionales": "Ventas presenciales (S/)",
    "pedidos_tradicionales": "Pedidos presenciales", "ultima_compra_digital": "Última compra digital",
    "ultima_compra": "Última compra",
    "mes_nombre": "Mes", "trimestre_nombre": "Trimestre", "tramo_pedidos": "Pedidos digitales en el mes",
}
# columna calculada (capa de presentacion) del dataset vw_ventas para el eje X de los graficos por mes.
# Preset usa locale "en" y ordena las categorias alfabeticamente: cada mes lleva delante tantos
# espacios de ancho cero (U+200B, invisibles) como su numero, asi "Jul" < "Ago" < ... < "Dic".
# mes_nombre (Julio...) y trimestre_nombre (T3, T4) son columnas reales de dw.vw_ventas (sql/03).
COLUMNAS_CALCULADAS = {
    "mes_eje": ("repeat(chr(8203), mes) || (ARRAY['Ene','Feb','Mar','Abr','May','Jun','Jul','Ago','Sep','Oct',"
                "'Nov','Dic'])[mes]", "Mes"),
}
COLUMNAS_FECHA = {"fecha", "mes_inicio", "desde", "hasta", "fecha_corte", "fecha_entrega_programada",
                  "ultima_compra_digital", "ultima_compra"}

# ----------------------------------------------------------------------------- graficos
SOLO_DIGITAL = "es_digital"   # filtro SQL de los requerimientos sobre ventas digitales


def _filtro_sql(expr: str) -> dict:
    return {"expressionType": "SQL", "sqlExpression": expr, "clause": "WHERE",
            "filterOptionName": "filtro_" + "".join(c for c in expr if c.isalnum())}


def _metrica_sql(expr: str, etiqueta: str) -> dict:
    return {"expressionType": "SQL", "sqlExpression": expr, "label": etiqueta,
            "optionName": "metric_" + "".join(c for c in etiqueta if c.isalnum()).lower()}


def _pivot(titulo, filas, columnas, metricas, filtros=(), totales=True):
    return {"titulo": titulo, "dataset": "vw_ventas", "viz_type": "pivot_table_v2", "params": {
        "groupbyRows": list(filas), "groupbyColumns": list(columnas), "metrics": list(metricas),
        "metricsLayout": "COLUMNS", "adhoc_filters": [_filtro_sql(f) for f in filtros],
        "row_limit": 50000, "series_limit_metric": metricas[-1], "order_desc": True,
        "aggregateFunction": "Sum", "rowTotals": totales, "colTotals": totales,
        "rowSubTotals": False, "colSubTotals": False, "transposePivot": False, "combineMetric": False,
        "valueFormat": "SMART_NUMBER", "date_format": "smart_date",
        "rowOrder": "key_a_to_z", "colOrder": "key_a_to_z",
    }}


def _big_number(titulo, columna, formato, subtitulo):
    return {"titulo": titulo, "dataset": "vw_kpi_avance_meta", "viz_type": "big_number_total", "params": {
        "metric": _metrica_sql(f"MAX({columna})", titulo), "adhoc_filters": [],
        "y_axis_format": formato, "header_font_size": 0.4, "subheader_font_size": 0.15,
        "subheader": subtitulo, "time_format": "smart_date",
    }}


GRAFICOS = {
    "Ejecutivo": [
        [_big_number("Ventas digitales 2S2025 (línea base, S/)", "linea_base_2s2025", ",.2f", "Julio a diciembre 2025"),
         _big_number("Meta 2S2026 (+5 %, S/)", "meta_2s2026", ",.2f", "Línea base x 1.05"),
         _big_number("Crecimiento vs mismo periodo 2025 (%)", "crecimiento_vs_mismo_periodo_pct", ",.2f",
                     "2S2026 a la fecha de corte vs mismos meses de 2025"),
         _big_number("Avance de la meta (%)", "avance_meta_pct", ",.2f", "Ventas digitales 2S2026 / meta")],
        [{"titulo": "Indicadores por periodo", "dataset": "vw_kpi_periodo", "viz_type": "table", "ancho": 12, "params": {
            "query_mode": "raw",
            "all_columns": ["periodo", "desde", "hasta", "ventas_netas_b2b", "ventas_netas_digitales",
                            "participacion_digital_pct", "clientes_activos", "clientes_digitales",
                            "tasa_adopcion_digital_pct", "pedidos_digitales", "frecuencia_compra_digital",
                            "ticket_promedio_digital"],
            "order_by_cols": [json.dumps(["periodo", True])], "row_limit": 100, "adhoc_filters": [],
            "table_timestamp_format": "%d/%m/%Y", "include_search": False, "page_length": 0,
            "column_config": {c: {"d3NumberFormat": ",.2f"} for c in [
                "ventas_netas_b2b", "ventas_netas_digitales", "ticket_promedio_digital"]},
        }}],
        [{"titulo": "Ventas digitales por mes", "dataset": "vw_ventas", "viz_type": "echarts_timeseries_line",
          "ancho": 12, "params": {
              "x_axis": "mes_inicio", "time_grain_sqla": "P1M", "metrics": ["ventas_digitales"],
              "groupby": ["periodo"], "adhoc_filters": [], "row_limit": 10000,
              "y_axis_format": "SMART_NUMBER", "x_axis_time_format": "%b %Y", "rich_tooltip": True,
              "show_legend": True, "markerEnabled": True, "truncate_metric": True,
          }}],
    ],
    "Táctico": [
        [_pivot("O1A2I1 - Ventas por canal y cliente", ["segmento", "cliente"], ["tipo_canal"],
                ["n_pedidos", "ventas_netas"]) | {"ancho": 12}],
        [_pivot("O1A2I2 - Datos del cliente", ["segmento", "ubicacion"], ["tipo_canal"],
                ["n_clientes", "ventas_netas", "tasa_adopcion_pct"], totales=False) | {"ancho": 12}],
    ],
    "Analista": [
        [_pivot("O1A1I1 - Ventas digitales por cliente", ["cliente"], ["canal"], ["n_pedidos", "ventas_netas"],
                [SOLO_DIGITAL]) | {"ancho": 6},
         _pivot("O1A3I2 - Datos del producto", ["categoria", "marca", "producto"], ["periodo"],
                ["unidades", "ventas_netas"], [SOLO_DIGITAL]) | {"ancho": 6}],
        [_pivot("O1A1I2 - Historial de compras digitales", ["cliente"], ["anio_mes"], ["n_pedidos", "ventas_netas"],
                [SOLO_DIGITAL]) | {"ancho": 12}],
        [_pivot("O1A3I1 - Ticket promedio por cliente", ["cliente", "producto"], ["periodo"],
                ["unidades", "ticket_promedio"], [SOLO_DIGITAL], totales=False) | {"ancho": 12}],
    ],
}

FILTROS_NATIVOS = [("periodo", "Periodo"), ("segmento", "Segmento"), ("canal", "Canal"), ("marca", "Marca")]


# ----------------------------------------------------------------------------- cliente API
def rison(v) -> str:
    """Codificacion rison minima (la usa la API de Superset en el parametro q)."""
    if isinstance(v, bool):
        return "!t" if v else "!f"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, dict):
        return "(" + ",".join(f"{k}:{rison(x)}" for k, x in v.items()) + ")"
    if isinstance(v, (list, tuple)):
        return "!(" + ",".join(rison(x) for x in v) + ")"
    return "'" + str(v).replace("!", "!!").replace("'", "!'") + "'"


class ErrorAPI(RuntimeError):
    pass


class Preset:
    def __init__(self, workspace_url: str, token: str, secret: str):
        partes = urllib.parse.urlsplit(workspace_url.strip())   # se ignora cualquier ruta (/welcome, /superset/...)
        self.base = f"{partes.scheme or 'https'}://{partes.netloc or partes.path.split('/')[0]}"
        # el token CSRF de Superset va ligado a la cookie de sesion: se guardan las cookies
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        auth = self._http("POST", "https://api.app.preset.io/v1/auth/", {"name": token, "secret": secret}, auth=False)
        self.jwt = auth["payload"]["access_token"]
        self.csrf = None

    def _http(self, metodo, url, cuerpo=None, auth=True):
        datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
        req = urllib.request.Request(url, data=datos, method=metodo)
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "application/json")
        if auth:
            req.add_header("Authorization", f"Bearer {self.jwt}")
            # Preset rechaza las escrituras (POST/PUT) sin Referer del propio workspace
            req.add_header("Referer", self.base + "/")
            if self.csrf:
                req.add_header("X-CSRFToken", self.csrf)
        try:
            with self.opener.open(req, timeout=120) as r:
                texto = r.read().decode()
                return json.loads(texto) if texto else {}
        except urllib.error.HTTPError as e:
            detalle = e.read().decode(errors="replace")
            if auth and not self.csrf and e.code in (400, 403) and "csrf" in detalle.lower():
                self.csrf = self._http("GET", f"{self.base}/api/v1/security/csrf_token/")["result"]
                return self._http(metodo, url, cuerpo, auth)
            raise ErrorAPI(f"{metodo} {url.replace(self.base, '')} -> HTTP {e.code}: {detalle[:1500]}") from None

    def get(self, ruta, q=None):
        url = f"{self.base}/api/v1/{ruta}"
        if q is not None:
            url += "?q=" + urllib.parse.quote(rison(q), safe="")
        return self._http("GET", url)

    def post(self, ruta, cuerpo):
        return self._http("POST", f"{self.base}/api/v1/{ruta}", cuerpo)

    def put(self, ruta, cuerpo):
        return self._http("PUT", f"{self.base}/api/v1/{ruta}", cuerpo)

    def buscar(self, recurso, columna, valor, extra=()):
        filtros = [{"col": columna, "opr": "eq", "value": valor}, *extra]
        res = self.get(f"{recurso}/", {"filters": filtros, "page_size": 100})["result"]
        return res[0]["id"] if res else None


# ----------------------------------------------------------------------------- pasos
def uri_supabase() -> str:
    url = os.getenv("DATABASE_URL", "")
    if not url:
        sys.exit("Falta DATABASE_URL en .env")
    partes = urllib.parse.urlsplit(url)
    q = dict(urllib.parse.parse_qsl(partes.query))
    q.setdefault("sslmode", "require")
    return urllib.parse.urlunsplit(partes._replace(query=urllib.parse.urlencode(q)))


def crear_bd(api: Preset) -> int:
    cuerpo = {"database_name": NOMBRE_BD, "sqlalchemy_uri": uri_supabase(), "expose_in_sqllab": True,
              "allow_run_async": False}
    api.post("database/test_connection/", {k: cuerpo[k] for k in ("database_name", "sqlalchemy_uri")})
    print("  Conexión a Supabase probada: OK")
    id_bd = api.buscar("database", "database_name", NOMBRE_BD)
    if id_bd:
        api.put(f"database/{id_bd}", cuerpo)
    else:
        id_bd = api.post("database/", cuerpo)["id"]
    print(f"  Base de datos '{NOMBRE_BD}' (id {id_bd})")
    return id_bd


CAMPOS_COLUMNA = ("id", "column_name", "type", "verbose_name", "description", "expression", "filterable", "groupby",
                  "is_active", "is_dttm", "python_date_format", "extra", "advanced_data_type")
CAMPOS_METRICA = ("id", "metric_name", "metric_type", "expression", "verbose_name", "description", "d3format",
                  "warning_text", "extra", "currency")


def crear_dataset(api: Preset, id_bd: int, vista: str) -> int:
    extra = [{"col": "database", "opr": "rel_o_m", "value": id_bd}, {"col": "schema", "opr": "eq", "value": ESQUEMA}]
    id_ds = api.buscar("dataset", "table_name", vista, extra)
    if not id_ds:
        id_ds = api.post("dataset/", {"database": id_bd, "schema": ESQUEMA, "table_name": vista})["id"]
    else:
        api.put(f"dataset/{id_ds}/refresh", {})        # vuelve a leer las columnas de la vista
    ds = api.get(f"dataset/{id_ds}")["result"]

    columnas = []
    for c in ds["columns"]:
        c = {k: c[k] for k in CAMPOS_COLUMNA if k in c and c[k] is not None}
        nombre = c["column_name"]
        c["verbose_name"] = ETIQUETAS.get(nombre, c.get("verbose_name"))
        c["is_dttm"] = nombre in COLUMNAS_FECHA
        c["filterable"] = c["groupby"] = True
        columnas.append({k: v for k, v in c.items() if v is not None})

    if vista == "vw_ventas":
        existentes = {c["column_name"] for c in columnas}
        for nombre, (expr, etiqueta) in COLUMNAS_CALCULADAS.items():
            if nombre in existentes:
                c = next(c for c in columnas if c["column_name"] == nombre)
                c.update(expression=expr, verbose_name=etiqueta)
            else:
                columnas.append({"column_name": nombre, "expression": expr, "verbose_name": etiqueta, "type": "TEXT",
                                 "filterable": True, "groupby": True, "is_active": True, "is_dttm": False})

    metricas = {m["metric_name"]: {k: m[k] for k in CAMPOS_METRICA if k in m and m[k] is not None}
                for m in ds["metrics"]}
    if vista == "vw_ventas":
        for nombre, expr, fmt, etiqueta in METRICAS_VENTAS:
            m = metricas.get(nombre, {"metric_name": nombre})
            m.update(expression=expr, d3format=fmt, verbose_name=etiqueta)
            metricas[nombre] = m

    cuerpo = {"columns": columnas, "metrics": list(metricas.values())}
    if vista == "vw_ventas":
        cuerpo["main_dttm_col"] = "fecha"
    api.put(f"dataset/{id_ds}", cuerpo)
    print(f"  Dataset {ESQUEMA}.{vista} (id {id_ds}): {len(columnas)} columnas, {len(metricas)} métricas")
    return id_ds


def crear_grafico(api: Preset, g: dict, id_ds: int, id_dash: int) -> int:
    params = {"viz_type": g["viz_type"], "datasource": f"{id_ds}__table", **g["params"]}
    cuerpo = {"slice_name": g["titulo"], "viz_type": g["viz_type"], "datasource_id": id_ds,
              "datasource_type": "table", "params": json.dumps(params, ensure_ascii=False), "dashboards": [id_dash]}
    id_g = api.buscar("chart", "slice_name", g["titulo"])
    if id_g:
        api.put(f"chart/{id_g}", cuerpo)
    else:
        id_g = api.post("chart/", cuerpo)["id"]
    return id_g


def consulta_prueba(g: dict, id_ds: int) -> dict:
    """Query context equivalente al grafico, para comprobar que su SQL funciona."""
    p = g["params"]
    if g["viz_type"] == "pivot_table_v2":
        q = {"columns": p["groupbyRows"] + p["groupbyColumns"], "metrics": p["metrics"]}
    elif g["viz_type"] == "big_number_total":
        q = {"columns": [], "metrics": [p["metric"]]}
    elif g["viz_type"] == "table":
        q = {"columns": p["all_columns"], "metrics": []}
    else:
        q = {"columns": [p["x_axis"], *p["groupby"]], "metrics": p["metrics"]}
    q.update(filters=[], extras={"where": " AND ".join(f["sqlExpression"] for f in p.get("adhoc_filters", []))},
             row_limit=5, orderby=[])
    return {"datasource": {"id": id_ds, "type": "table"}, "queries": [q], "result_format": "json",
            "result_type": "full", "force": True}


def armar_layout(ids: dict[str, int], uuids: dict[str, str]) -> dict:
    pos = {"DASHBOARD_VERSION_KEY": "v2",
           "ROOT_ID": {"type": "ROOT", "id": "ROOT_ID", "children": ["TABS-principal"]},
           "GRID_ID": {"type": "GRID", "id": "GRID_ID", "children": [], "parents": ["ROOT_ID"]},
           "HEADER_ID": {"id": "HEADER_ID", "type": "HEADER", "meta": {"text": DASHBOARD_TITULO}},
           "TABS-principal": {"type": "TABS", "id": "TABS-principal", "children": [], "parents": ["ROOT_ID"],
                              "meta": {}}}
    for t, (pestana, filas) in enumerate(GRAFICOS.items()):
        id_tab = f"TAB-{t}"
        pos["TABS-principal"]["children"].append(id_tab)
        pos[id_tab] = {"type": "TAB", "id": id_tab, "children": [], "parents": ["ROOT_ID", "TABS-principal"],
                       "meta": {"text": pestana, "defaultText": "Tab title", "placeholder": "Tab title"}}
        for f, fila in enumerate(filas):
            id_fila = f"ROW-{t}-{f}"
            padres = ["ROOT_ID", "TABS-principal", id_tab]
            pos[id_tab]["children"].append(id_fila)
            pos[id_fila] = {"type": "ROW", "id": id_fila, "children": [], "parents": padres,
                            "meta": {"background": "BACKGROUND_TRANSPARENT"}}
            for c, g in enumerate(fila):
                id_c = f"CHART-{t}-{f}-{c}"
                pos[id_fila]["children"].append(id_c)
                alto = 30 if g["viz_type"] == "big_number_total" else 70 if g["viz_type"] == "pivot_table_v2" else 50
                pos[id_c] = {"type": "CHART", "id": id_c, "children": [], "parents": [*padres, id_fila],
                             "meta": {"chartId": ids[g["titulo"]], "width": g.get("ancho", 12 // len(fila)),
                                      "height": alto, "sliceName": g["titulo"], "uuid": uuids.get(g["titulo"])}}
    return pos


def armar_filtros(ids: dict[str, int], ds_por_grafico: dict[str, str], ds_ids: dict[str, int],
                  columnas_por_ds: dict[str, set]) -> list[dict]:
    filtros = []
    for col, nombre in FILTROS_NATIVOS:
        # el filtro no aplica a los graficos cuyo dataset no tiene esa columna
        excluidos = [ids[t] for t, ds in ds_por_grafico.items() if col not in columnas_por_ds[ds]]
        filtros.append({
            "id": f"NATIVE_FILTER-{col}", "name": nombre, "filterType": "filter_select", "type": "NATIVE_FILTER",
            "targets": [{"datasetId": ds_ids["vw_ventas"], "column": {"name": col}}],
            "defaultDataMask": {"filterState": {}, "extraFormData": {}, "ownState": {}},
            "controlValues": {"enableEmptyFilter": False, "multiSelect": True, "searchAllOptions": False,
                              "inverseSelection": False, "defaultToFirstItem": False},
            "cascadeParentIds": [], "scope": {"rootPath": ["ROOT_ID"], "excluded": excluidos},
            "chartsInScope": [i for i in ids.values() if i not in excluidos], "description": "",
        })
    return filtros


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="arma los payloads sin conectarse a Preset")
    args = ap.parse_args()

    graficos = [g for filas in GRAFICOS.values() for fila in filas for g in fila]
    if args.dry_run:
        ids = {g["titulo"]: i for i, g in enumerate(graficos, start=1)}
        ds_ids = {v: i for i, v in enumerate(DATASETS, start=1)}
        cols = {"vw_ventas": {"periodo", "segmento", "canal", "marca"}, "vw_kpi_periodo": {"periodo"},
                "vw_kpi_avance_meta": set(), "vw_cliente_canal": {"periodo", "segmento"}}
        pos = armar_layout(ids, {})
        fil = armar_filtros(ids, {g["titulo"]: g["dataset"] for g in graficos}, ds_ids, cols)
        for g in graficos:
            json.dumps(consulta_prueba(g, 1))
        print(f"OK (dry-run): {len(graficos)} gráficos, {len(pos)} nodos de layout, {len(fil)} filtros nativos")
        for f in fil:
            print(f"  filtro {f['name']:9s} excluye {len(f['scope']['excluded'])} gráficos")
        return

    faltan = [v for v in ("PRESET_API_TOKEN", "PRESET_API_SECRET", "PRESET_WORKSPACE_URL") if not os.getenv(v)]
    if faltan:
        sys.exit(f"Faltan en .env: {', '.join(faltan)} (ver .env.example)")
    api = Preset(os.environ["PRESET_WORKSPACE_URL"], os.environ["PRESET_API_TOKEN"], os.environ["PRESET_API_SECRET"])
    print("Autenticado en Preset")

    print("[1/4] Conexión")
    id_bd = crear_bd(api)

    print("[2/4] Datasets")
    ds_ids = {v: crear_dataset(api, id_bd, v) for v in DATASETS}
    columnas_por_ds = {v: {c["column_name"] for c in api.get(f"dataset/{i}")["result"]["columns"]}
                       for v, i in ds_ids.items()}

    print("[3/4] Gráficos")
    id_dash = api.buscar("dashboard", "slug", DASHBOARD_SLUG)
    if not id_dash:
        id_dash = api.post("dashboard/", {"dashboard_title": DASHBOARD_TITULO, "slug": DASHBOARD_SLUG,
                                          "published": True})["id"]
    ids, uuids, errores = {}, {}, []
    for g in graficos:
        ids[g["titulo"]] = crear_grafico(api, g, ds_ids[g["dataset"]], id_dash)
        uuids[g["titulo"]] = api.get(f"chart/{ids[g['titulo']]}").get("result", {}).get("uuid")
        try:
            res = api.post("chart/data", consulta_prueba(g, ds_ids[g["dataset"]]))["result"][0]
            estado = f"{res.get('rowcount', len(res.get('data', [])))} filas de prueba"
            if g["viz_type"] == "big_number_total" and res.get("data"):
                estado = f"valor = {list(res['data'][0].values())[0]}"
        except ErrorAPI as e:
            estado = "ERROR"
            errores.append(f"{g['titulo']}: {e}")
        print(f"  {g['titulo'][:55]:55s} (id {ids[g['titulo']]:>4}) {estado}")

    print("[4/4] Dashboard")
    metadata = {"native_filter_configuration": armar_filtros(
        ids, {g["titulo"]: g["dataset"] for g in graficos}, ds_ids, columnas_por_ds),
        "color_scheme": "supersetColors", "refresh_frequency": 0, "cross_filters_enabled": True}
    cuerpo = {"dashboard_title": DASHBOARD_TITULO, "slug": DASHBOARD_SLUG, "published": True,
              "position_json": json.dumps(armar_layout(ids, uuids), ensure_ascii=False),
              "json_metadata": json.dumps(metadata, ensure_ascii=False)}
    try:
        api.put(f"dashboard/{id_dash}", cuerpo)
        print("  Dashboard con 3 pestañas y filtros nativos")
    except ErrorAPI as e:
        print(f"  No se aceptaron los filtros nativos ({str(e)[:200]}); se guarda sin filtros")
        cuerpo["json_metadata"] = json.dumps({k: v for k, v in metadata.items() if k != "native_filter_configuration"})
        api.put(f"dashboard/{id_dash}", cuerpo)

    print(f"\nListo: {api.base}/superset/dashboard/{DASHBOARD_SLUG}/")
    if errores:
        print("\nGráficos con error en la consulta de prueba:")
        for e in errores:
            print("  -", e)
        sys.exit(1)


if __name__ == "__main__":
    main()
