"""
Dashboard "Balanced Scorecard - 4 KPIs" (docs/Proyecto - BI 03.docx, seccion 3.6) en Preset.
Es la UNICA fuente de verdad de graficos, layout y filtros: la usan el modo API, el ZIP
(scripts/exportar_dashboard_kpis_zip.py) y la publicacion desde el navegador (--json).

    Meta    franja ancha: meta 2S2026, acumulado al corte, avance % y lo que falta (sin filtros)
    Fila 1  4 tarjetas: valor 2026, valor 2025 y variacion (respetan los filtros)
    KPI 1   Ventas netas digitales     tabla Var % | barras por mes | acumulado vs meta 2S2026
    KPI 2   Tasa de adopcion digital   tabla Var % y Var pp | lineas por mes (eje Y ajustado)
    KPI 3   Frecuencia de compra       tabla Var % | lineas por mes | distribucion por tramos de pedidos
    KPI 4   Ticket promedio digital    tabla Var % | lineas por mes | distribucion por rango de ticket

    python scripts/crear_dashboard_kpis_preset.py            crea / actualiza por API (plan con API)
    python scripts/crear_dashboard_kpis_preset.py --dry-run  valida los payloads sin conectarse
    python scripts/crear_dashboard_kpis_preset.py --json     imprime la especificacion para el navegador
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from crear_dashboard_preset import (  # noqa: E402
    ErrorAPI, Preset, SOLO_DIGITAL, _filtro_sql, _metrica_sql, crear_bd, crear_dataset, crear_grafico,
)

DASHBOARD_TITULO = "Balanced Scorecard - 4 KPIs (Oportunidad 1)"
DASHBOARD_SLUG = "bsc-4-kpis"
DATASET = "vw_ventas"
DATASET_FRECUENCIA = "vw_frecuencia_cliente_mes"
DATASET_TICKET = "vw_ticket_pedido"
DATASETS = [DATASET, DATASET_FRECUENCIA, DATASET_TICKET]
META_2S2026 = 583_956_450          # 556,149,000 (ventas digitales 2S2025) x 1.05
MESES_COMPARABLES = ["Julio", "Agosto", "Septiembre", "Octubre", "Noviembre"]   # meses completos en 2025 y 2026 (corte 01/12/2026)
EJE_MES = "mes_eje"                # columna calculada: "Jul", "Ago"... ordenadas (ver crear_dashboard_preset.py)

# ----------------------------------------------------------------------------- formulas por año
_ANIO = lambda a, e: f"CASE WHEN anio = {a} THEN {e} END"  # noqa: E731
KPI_SQL = {
    "ventas_netas": lambda a: f"SUM({_ANIO(a, 'monto_venta_neta')})",
    "tasa_adopcion_pct": lambda a: (f"100.0 * COUNT(DISTINCT CASE WHEN anio = {a} AND es_digital THEN id_cliente END)"
                                    f" / NULLIF(COUNT(DISTINCT {_ANIO(a, 'id_cliente')}), 0)"),
    "frecuencia_compra": lambda a: (f"COUNT(DISTINCT {_ANIO(a, 'id_pedido')})::numeric"
                                    f" / NULLIF(COUNT(DISTINCT {_ANIO(a, 'id_cliente')}), 0)"),
    "ticket_promedio": lambda a: (f"SUM({_ANIO(a, 'monto_venta_neta')})"
                                  f" / NULLIF(COUNT(DISTINCT {_ANIO(a, 'id_pedido')}), 0)"),
}


def _var(k):
    return f"({k(2026)} - {k(2025)}) / NULLIF({k(2025)}, 0)"


# ----------------------------------------------------------------------------- constructores
def _tabla_var(titulo, fila, metrica, filtros, formato, con_pp=False):
    """Tabla 2025 | 2026 | Var % (| Var pp). show_totals recalcula el KPI sin agrupar: total correcto en ratios."""
    k = KPI_SQL[metrica]
    metricas = [_metrica_sql(k(2025), "2025"), _metrica_sql(k(2026), "2026"), _metrica_sql(_var(k), "Var %")]
    config = {"2025": {"d3NumberFormat": formato}, "2026": {"d3NumberFormat": formato},
              "Var %": {"d3NumberFormat": "+.2%"}}
    if con_pp:   # en una tasa la variacion se lee en puntos porcentuales
        metricas.append(_metrica_sql(f"{k(2026)} - {k(2025)}", "Var pp"))
        config["Var pp"] = {"d3NumberFormat": "+.2f"}
    return {"titulo": titulo, "dataset": DATASET, "viz_type": "table", "params": {
        "query_mode": "aggregate", "groupby": [fila], "metrics": metricas, "all_columns": [], "percent_metrics": [],
        "adhoc_filters": [_filtro_sql(f) for f in filtros], "row_limit": 1000, "server_page_length": 10,
        "order_desc": True, "timeseries_limit_metric": metricas[0], "show_totals": True,
        "table_timestamp_format": "smart_date", "include_search": False, "show_cell_bars": False, "color_pn": True,
        "allow_rearrange_columns": False, "conditional_formatting": [], "column_config": config,
    }}


def _serie_mes(titulo, viz, metrica, filtros, formato, **extra):
    """Barras o lineas: eje X = mes (Jul..Dic), una serie por año."""
    params = {"x_axis": EJE_MES, "metrics": [metrica], "groupby": ["anio"],
              "adhoc_filters": [_filtro_sql(f) for f in filtros], "row_limit": 10000, "y_axis_format": formato,
              "show_value": True, "show_legend": True, "legendOrientation": "top", "rich_tooltip": True,
              "truncate_metric": True, "x_axis_title": "Mes", "color_scheme": "supersetColors",
              "markerEnabled": True, "markerSize": 6}
    params.update(extra)
    return {"titulo": titulo, "dataset": DATASET, "viz_type": viz, "params": params}


def _tarjeta(titulo, perspectiva, nombre, metrica, filtros, fmt_sql, con_pp=False):
    """Tarjeta Handlebars: valor 2026 grande, 2025 debajo y la variacion coloreada."""
    k = KPI_SQL[metrica]
    metricas = [_metrica_sql(fmt_sql(k(2026)), "v2026"), _metrica_sql(fmt_sql(k(2025)), "v2025"),
                _metrica_sql(f"to_char(100.0 * {_var(k)}, 'FMS990.00') || ' %'", "var"),
                _metrica_sql(f"CASE WHEN {k(2026)} >= {k(2025)} THEN 'up' ELSE 'down' END", "signo")]
    pp = ""
    if con_pp:
        metricas.append(_metrica_sql(f"to_char({k(2026)} - {k(2025)}, 'FMS990.00') || ' pp'", "pp"))
        pp = " ({{data.[0].pp}})"
    # el titulo visible (perspectiva + KPI) va en el layout como sliceNameOverride
    plantilla = (f'<div class="kpi {{{{data.[0].signo}}}}"><div class="val">{{{{data.[0].v2026}}}}</div>'
                 f'<div class="cmp">2026 &middot; en 2025: {{{{data.[0].v2025}}}}</div>'
                 f'<div class="var">{{{{data.[0].var}}}}{pp} vs 2025</div></div>')
    estilo = (".kpi{padding:2px 6px} .per{font-size:11px;color:#8a8a8a;text-transform:uppercase;letter-spacing:.5px}"
              " .tit{font-size:14px;font-weight:600;margin-top:2px} .val{font-size:30px;font-weight:700;margin:4px 0}"
              " .cmp{font-size:12px;color:#666} .var{font-size:15px;font-weight:700;margin-top:4px}"
              " .up .var{color:#1a7f37} .down .var{color:#c62828}")
    return {"titulo": titulo, "nombre_corto": f"{perspectiva} · {nombre}", "dataset": DATASET,
            "viz_type": "handlebars", "params": {
        "query_mode": "aggregate", "groupby": [], "metrics": metricas, "all_columns": [], "row_limit": 10,
        "adhoc_filters": [_filtro_sql(f) for f in filtros], "order_desc": True,
        "handlebarsTemplate": plantilla, "styleTemplate": estilo,
    }}


def _distribucion(titulo, dataset, tramo, etiqueta, titulo_x, rotacion=0):
    """Barras agrupadas: eje X = tramo, una barra por año; cada año suma 100 % (contributionMode=column)."""
    return {"titulo": titulo, "dataset": dataset, "viz_type": "echarts_timeseries_bar", "params": {
        "x_axis": tramo, "groupby": ["anio"], "metrics": [_metrica_sql("COUNT(*)", etiqueta)],
        "adhoc_filters": [], "row_limit": 10000, "contributionMode": "column", "orientation": "vertical",
        "y_axis_format": ".0%", "show_value": True, "show_legend": True, "legendOrientation": "top",
        "rich_tooltip": True, "x_axis_title": titulo_x, "color_scheme": "supersetColors",
        "xAxisLabelRotation": rotacion, "x_axis_title_margin": 30 if rotacion else 15,
    }}


_SOLES_M = lambda e: f"'S/ ' || to_char(({e}) / 1e6, 'FM999,990.00') || ' M'"  # noqa: E731
_SOLES = lambda e: f"'S/ ' || to_char({e}, 'FM999,999,990.00')"  # noqa: E731
_PCT = lambda e: f"to_char({e}, 'FM990.00') || ' %'"  # noqa: E731
_NUM = lambda e: f"to_char({e}, 'FM990.00')"  # noqa: E731
D = [SOLO_DIGITAL]

TARJETAS = [
    _tarjeta("BSC - Tarjeta KPI 1 Ventas netas digitales", "Financiera", "Ventas netas digitales",
             "ventas_netas", D, _SOLES_M),
    _tarjeta("BSC - Tarjeta KPI 2 Tasa de adopción digital", "Clientes", "Tasa de adopción digital",
             "tasa_adopcion_pct", [], _PCT, con_pp=True),
    _tarjeta("BSC - Tarjeta KPI 3 Frecuencia de compra digital", "Clientes", "Frecuencia de compra digital",
             "frecuencia_compra", D, _NUM),
    _tarjeta("BSC - Tarjeta KPI 4 Ticket promedio digital", "Procesos", "Ticket promedio digital",
             "ticket_promedio", D, _SOLES),
]

def _franja_meta():
    """Franja ancha arriba del dashboard: meta 2S2026, acumulado al corte, avance y lo que falta.
    No la afectan los filtros (se excluye de todos): siempre muestra el semestre completo al corte."""
    dig26 = "SUM(CASE WHEN anio = 2026 AND es_digital THEN monto_venta_neta END)"
    dig25 = ("SUM(CASE WHEN anio = 2025 AND es_digital AND fecha <= "
             "(SELECT MAX(fecha) FROM dw.fact_ventas_b2b) - INTERVAL '1 year' THEN monto_venta_neta END)")
    avance = f"100.0 * {dig26} / {META_2S2026}"
    metricas = [
        _metrica_sql(_SOLES_M(str(META_2S2026)), "meta"),
        _metrica_sql(_SOLES_M(dig26), "acumulado"),
        _metrica_sql(f"to_char({avance}, 'FM990.00')", "avance"),
        _metrica_sql(f"to_char(LEAST({avance}, 100), 'FM990.00')", "barra"),
        _metrica_sql(_SOLES_M(f"GREATEST({META_2S2026} - {dig26}, 0)"), "falta"),
        _metrica_sql(f"to_char(100.0 * ({dig26} - {dig25}) / NULLIF({dig25}, 0), 'FMS990.00') || ' %'", "crec"),
        _metrica_sql("to_char(MAX(fecha), 'DD/MM/YYYY')", "corte"),
    ]
    v = lambda k: "{{data.[0]." + k + "}}"  # noqa: E731
    plantilla = (
        '<div class="meta"><div class="izq"><div class="lbl">META 2S2026 · VENTAS DIGITALES (+5 % vs 2S2025)</div>'
        f'<div class="obj">{v("meta")}</div></div>'
        '<div class="der"><div class="fila">'
        f'<span>Acumulado al {v("corte")}: <b>{v("acumulado")}</b></span>'
        f'<span>Falta: <b>{v("falta")}</b></span>'
        f'<span>Crecimiento vs mismo periodo 2025: <b class="ok">{v("crec")}</b></span></div>'
        f'<div class="bar"><div class="fill" style="width:{v("barra")}%"></div>'
        f'<div class="txt">{v("avance")} % de la meta alcanzado</div></div></div></div>')
    estilo = (
        ".meta{display:flex;align-items:center;gap:28px;height:100%;padding:10px 22px;border-radius:12px;"
        "background:linear-gradient(90deg,#0b3d91,#1565c0);color:#fff;font-family:Helvetica,Arial,sans-serif}"
        " .izq{min-width:270px} .lbl{font-size:12px;letter-spacing:.8px;opacity:.85}"
        " .obj{font-size:40px;font-weight:800;line-height:1.1;margin-top:2px}"
        " .der{flex:1} .fila{display:flex;justify-content:space-between;flex-wrap:wrap;gap:12px;font-size:15px;"
        "margin-bottom:8px} .ok{color:#a5f3a1}"
        " .bar{position:relative;height:30px;border-radius:15px;background:rgba(255,255,255,.25);overflow:hidden}"
        " .fill{height:100%;background:#ffc107;border-radius:15px}"
        " .txt{position:absolute;top:0;left:0;right:0;line-height:30px;text-align:center;font-weight:800;"
        "font-size:15px;color:#0b2447}")
    return {"titulo": "BSC - Meta 2S2026 ventas digitales (avance al corte)", "dataset": DATASET,
            "viz_type": "handlebars", "params": {
                "query_mode": "aggregate", "groupby": [], "metrics": metricas, "all_columns": [], "row_limit": 10,
                "adhoc_filters": [], "order_desc": True, "handlebarsTemplate": plantilla, "styleTemplate": estilo}}


FRANJA_META = _franja_meta()

META = {"name": "Meta 2S2026 (S/ 583.96 M)", "annotationType": "FORMULA", "sourceType": "",
        "value": str(META_2S2026), "overrides": {"time_range": None}, "show": True, "showLabel": True,
        "titleColumn": "", "descriptionColumns": [], "timeColumn": "", "intervalEndColumn": "",
        "color": "#c62828", "opacity": "", "style": "dashed", "width": 2,
        "showMarkers": False, "hideLine": False}

KPI1 = [
    _tabla_var("BSC - KPI 1 Ventas netas digitales (Financiera)", "segmento", "ventas_netas", D, ",.0f"),
    _serie_mes("BSC - KPI 1 Ventas netas digitales por mes (2025 vs 2026)", "echarts_timeseries_bar",
               "ventas_netas", D, "SMART_NUMBER", only_total=True, orientation="vertical"),
    _serie_mes("BSC - KPI 1 Ventas digitales acumuladas vs meta 2S2026", "echarts_timeseries_line",
               "ventas_netas", D, "SMART_NUMBER", rolling_type="cumsum", annotation_layers=[META]),
]
KPI2 = [
    _tabla_var("BSC - KPI 2 Tasa de adopción digital % (Clientes)", "segmento", "tasa_adopcion_pct", [], ".2f",
               con_pp=True),
    _serie_mes("BSC - KPI 2 Tasa de adopción digital % por mes (2025 vs 2026)", "echarts_timeseries_line",
               "tasa_adopcion_pct", [], ".2f", truncateYAxis=True, y_axis_bounds=[None, None]),
]
KPI3 = [
    _tabla_var("BSC - KPI 3 Frecuencia de compra digital (Clientes)", "segmento", "frecuencia_compra", D, ".2f"),
    _serie_mes("BSC - KPI 3 Frecuencia de compra digital por mes (2025 vs 2026)", "echarts_timeseries_line",
               "frecuencia_compra", D, ".2f", truncateYAxis=False, y_axis_bounds=[0, None], show_value=False),
    _distribucion("BSC - KPI 3 Clientes digitales por N° de pedidos al mes", DATASET_FRECUENCIA, "tramo_pedidos",
                  "Clientes", "Pedidos digitales en el mes"),
]
KPI4 = [
    _tabla_var("BSC - KPI 4 Ticket promedio digital S/ (Procesos internos)", "categoria", "ticket_promedio", D,
               ",.2f"),
    _serie_mes("BSC - KPI 4 Ticket promedio digital S/ por mes (2025 vs 2026)", "echarts_timeseries_line",
               "ticket_promedio", D, "SMART_NUMBER", truncateYAxis=False, y_axis_bounds=[0, None],
               show_value=False),
    _distribucion("BSC - KPI 4 Pedidos digitales por rango de ticket", DATASET_TICKET, "rango_ticket", "Pedidos",
                  "Rango de ticket del pedido", rotacion=45),
]

# filas del dashboard: (grafico, ancho, alto); el ancho de cada fila suma 12
FILAS = [
    [(FRANJA_META, 12, 22)],
    [(g, 3, 30) for g in TARJETAS],
    [(KPI1[0], 4, 55), (KPI1[1], 4, 55), (KPI1[2], 4, 55)],
    [(KPI2[0], 5, 50), (KPI2[1], 7, 50)],
    [(KPI3[0], 4, 55), (KPI3[1], 4, 55), (KPI3[2], 4, 55)],
    [(KPI4[0], 4, 55), (KPI4[1], 4, 55), (KPI4[2], 4, 55)],
]
GRAFICOS = [g for fila in FILAS for g, _, _ in fila]
TABLAS_Y_TARJETAS = [g["titulo"] for g in TARJETAS] + [k[0]["titulo"] for k in (KPI1, KPI2, KPI3, KPI4)]
SIN_FILTROS = [FRANJA_META["titulo"]]   # la franja de meta siempre muestra el semestre completo

# (columna, nombre, valor por defecto, metrica para ordenar, titulos excluidos)
# Año no aplica a tarjetas ni tablas: ellas ya separan 2025 y 2026.
FILTROS = [
    ("anio", "Año", None, None, TABLAS_Y_TARJETAS + SIN_FILTROS),
    ("trimestre_nombre", "Trimestre", None, None, SIN_FILTROS),
    ("mes_nombre", "Mes", MESES_COMPARABLES, "orden_mes", SIN_FILTROS),
    ("segmento", "Segmento", None, None, SIN_FILTROS),
]


# ----------------------------------------------------------------------------- layout y filtros
def armar_layout(ids: dict[str, int], uuids: dict[str, str]) -> dict:
    pos = {"DASHBOARD_VERSION_KEY": "v2",
           "ROOT_ID": {"type": "ROOT", "id": "ROOT_ID", "children": ["GRID_ID"]},
           "GRID_ID": {"type": "GRID", "id": "GRID_ID", "children": [], "parents": ["ROOT_ID"]},
           "HEADER_ID": {"id": "HEADER_ID", "type": "HEADER", "meta": {"text": DASHBOARD_TITULO}}}
    for f, fila in enumerate(FILAS):
        id_fila = f"ROW-{f}"
        pos["GRID_ID"]["children"].append(id_fila)
        pos[id_fila] = {"type": "ROW", "id": id_fila, "children": [], "parents": ["ROOT_ID", "GRID_ID"],
                        "meta": {"background": "BACKGROUND_TRANSPARENT"}}
        for g, ancho, alto in fila:
            id_c = f"CHART-{ids[g['titulo']]}"
            pos[id_fila]["children"].append(id_c)
            pos[id_c] = {"type": "CHART", "id": id_c, "children": [], "parents": ["ROOT_ID", "GRID_ID", id_fila],
                         "meta": {"chartId": ids[g["titulo"]], "width": ancho, "height": alto,
                                  "sliceName": g["titulo"], "uuid": uuids.get(g["titulo"])}}
            if g.get("nombre_corto"):
                pos[id_c]["meta"]["sliceNameOverride"] = g["nombre_corto"]
    return pos


def armar_filtros(ids: dict[str, int], id_ds: int) -> list[dict]:
    filtros = []
    for col, nombre, defecto, orden, excluir in FILTROS:
        excluidos = [ids[t] for t in excluir]
        mask = {"filterState": {}, "extraFormData": {}, "ownState": {}}
        if defecto:
            mask = {"filterState": {"value": defecto, "label": ", ".join(defecto)},
                    "extraFormData": {"filters": [{"col": col, "op": "IN", "val": defecto}]}, "ownState": {}}
        f = {"id": f"NATIVE_FILTER-bsc-{col}", "name": nombre, "filterType": "filter_select",
             "type": "NATIVE_FILTER", "targets": [{"datasetId": id_ds, "column": {"name": col}}],
             "defaultDataMask": mask,
             "controlValues": {"enableEmptyFilter": False, "multiSelect": True, "searchAllOptions": False,
                               "inverseSelection": False, "defaultToFirstItem": False, "sortAscending": True},
             "cascadeParentIds": [], "scope": {"rootPath": ["ROOT_ID"], "excluded": excluidos},
             "chartsInScope": [i for i in ids.values() if i not in excluidos],
             "description": ("Por defecto julio a noviembre: los meses completos en 2025 y 2026 (comparación justa)"
                             if defecto else "")}
        if orden:
            f["sortMetric"] = orden
        filtros.append(f)
    return filtros


def consulta(g: dict, id_ds: int) -> dict:
    """Query context minimo equivalente al grafico, para probar que su SQL funciona."""
    p = g["params"]
    if g["viz_type"] in ("table", "handlebars"):
        cols = p.get("groupby", [])
    else:
        cols = [p["x_axis"], *p["groupby"]]
    where = " AND ".join(f["sqlExpression"] for f in p.get("adhoc_filters", []))
    return {"datasource": {"id": id_ds, "type": "table"}, "result_format": "json", "result_type": "full",
            "queries": [{"columns": cols, "metrics": p["metrics"], "filters": [], "extras": {"where": where},
                         "row_limit": 5, "orderby": []}]}


def especificacion() -> dict:
    """Todo lo que necesita el publicador del navegador (resuelve ids por nombre)."""
    return {"titulo": DASHBOARD_TITULO, "slug": DASHBOARD_SLUG, "dataset_filtros": DATASET,
            "graficos": GRAFICOS,
            "filas": [[{"titulo": g["titulo"], "ancho": a, "alto": h, "nombre_corto": g.get("nombre_corto")}
                       for g, a, h in fila] for fila in FILAS],
            "filtros": [{"col": c, "nombre": n, "defecto": d, "orden": o, "excluir": e} for c, n, d, o, e in FILTROS]}


# ----------------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="arma los payloads sin conectarse a Preset")
    ap.add_argument("--json", action="store_true", help="imprime la especificacion para publicar desde el navegador")
    args = ap.parse_args()

    titulos = [g["titulo"] for g in GRAFICOS]
    assert len(titulos) == len(set(titulos)), "titulos de graficos repetidos"
    assert all(sum(a for _, a, _ in fila) == 12 for fila in FILAS), "cada fila debe sumar 12 de ancho"

    if args.json:
        print(json.dumps(especificacion(), ensure_ascii=False, separators=(",", ":")))
        return
    if args.dry_run:
        ids = {t: i for i, t in enumerate(titulos, start=1)}
        pos, fil = armar_layout(ids, {}), armar_filtros(ids, 1)
        for g in GRAFICOS:
            json.dumps(consulta(g, 1))
        print(f"OK (dry-run): {len(GRAFICOS)} gráficos en {len(FILAS)} filas, {len(pos)} nodos de layout, "
              f"{len(fil)} filtros")
        return

    faltan = [v for v in ("PRESET_API_TOKEN", "PRESET_API_SECRET", "PRESET_WORKSPACE_URL") if not os.getenv(v)]
    if faltan:
        sys.exit(f"Faltan en .env: {', '.join(faltan)}")
    api = Preset(os.environ["PRESET_WORKSPACE_URL"], os.environ["PRESET_API_TOKEN"], os.environ["PRESET_API_SECRET"])
    print("Autenticado en Preset")

    print("[1/3] Conexión y datasets")
    id_bd = crear_bd(api)
    ds_ids = {v: crear_dataset(api, id_bd, v) for v in DATASETS}

    print("[2/3] Gráficos")
    id_dash = api.buscar("dashboard", "slug", DASHBOARD_SLUG)
    if not id_dash:
        id_dash = api.post("dashboard/", {"dashboard_title": DASHBOARD_TITULO, "slug": DASHBOARD_SLUG,
                                          "published": True})["id"]
    ids, uuids, errores = {}, {}, []
    for g in GRAFICOS:
        id_ds = ds_ids[g["dataset"]]
        ids[g["titulo"]] = crear_grafico(api, g, id_ds, id_dash)
        uuids[g["titulo"]] = api.get(f"chart/{ids[g['titulo']]}").get("result", {}).get("uuid")
        try:
            res = api.post("chart/data", consulta(g, id_ds))["result"][0]
            estado = f"{res.get('rowcount', len(res.get('data', [])))} filas de prueba"
        except ErrorAPI as e:
            estado = "ERROR"
            errores.append(f"{g['titulo']}: {e}")
        print(f"  {g['titulo'][:62]:62s} (id {ids[g['titulo']]:>4}) {estado}")

    print("[3/3] Dashboard")
    metadata = {"native_filter_configuration": armar_filtros(ids, ds_ids[DATASET]), "color_scheme": "supersetColors",
                "refresh_frequency": 0, "cross_filters_enabled": True}
    api.put(f"dashboard/{id_dash}", {"dashboard_title": DASHBOARD_TITULO, "slug": DASHBOARD_SLUG, "published": True,
                                     "position_json": json.dumps(armar_layout(ids, uuids), ensure_ascii=False),
                                     "json_metadata": json.dumps(metadata, ensure_ascii=False)})
    print(f"\nListo: {api.base}/superset/dashboard/{DASHBOARD_SLUG}/")
    if errores:
        print("\nGráficos con error en la consulta de prueba:")
        for e in errores:
            print("  -", e)
        sys.exit(1)


if __name__ == "__main__":
    main()
