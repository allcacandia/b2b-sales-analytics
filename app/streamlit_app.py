"""
Dashboard publico de los 4 KPIs (Balanced Scorecard) sobre el data mart dw.

    streamlit run app/streamlit_app.py

La conexion se lee de st.secrets["DATABASE_URL"] (app/.streamlit/secrets.toml en local,
"Secrets" en Streamlit Community Cloud) o de la variable de entorno DATABASE_URL.
Usa un usuario de SOLO LECTURA (ver scripts/crear_usuario_lectura.py).
"""
from __future__ import annotations

import os

import altair as alt
import pandas as pd
import psycopg
import streamlit as st

st.set_page_config(page_title="B2B Sales Analytics", page_icon="📊", layout="wide")

# Paleta categorica validada (slots 1 y 2): 2026 azul, 2025 naranja
COLOR_ANIO = alt.Scale(domain=["2025", "2026"], range=["#f47230", "#257de0"])
MESES = {7: "Jul", 8: "Ago", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dic"}
ORDEN_MESES = list(MESES.values())
MESES_POR_DEFECTO = [7, 8, 9, 10, 11]  # meses completos en ambos anios


# ---------------------------------------------------------------------------
# Datos
# ---------------------------------------------------------------------------
def _url() -> str:
    try:
        # Acepta DATABASE_URL arriba del todo, en minusculas o dentro de una seccion [algo]
        for clave, valor in st.secrets.items():
            if clave.lower() == "database_url":
                return str(valor).strip()
            if hasattr(valor, "items"):
                for sub, subvalor in valor.items():
                    if sub.lower() in ("database_url", "url"):
                        return str(subvalor).strip()
    except Exception:
        pass
    return os.getenv("DATABASE_URL", "").strip()


def _claves_visibles() -> list[str]:
    """Solo los NOMBRES de los secrets (nunca los valores), para diagnosticar."""
    try:
        return [f"{k}.{s}" if hasattr(v, "items") else k
                for k, v in st.secrets.items() for s in (v.keys() if hasattr(v, "items") else [None])]
    except Exception as e:
        return [f"(no se pudieron leer los secrets: {type(e).__name__})"]


def consultar(sql: str, params: dict | None = None) -> pd.DataFrame:
    url = _url()
    if not url:
        st.error(
            "Falta DATABASE_URL en los secrets de la app. "
            f"Claves que la app ve: {_claves_visibles() or 'ninguna'}. "
            "En Streamlit Cloud: Settings → Secrets → pega `DATABASE_URL = \"postgresql://...\"` → Save, "
            "y luego Reboot app."
        )
        st.stop()
    try:
        with psycopg.connect(url, prepare_threshold=None, connect_timeout=20) as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                cols = [d.name for d in cur.description]
                df = pd.DataFrame(cur.fetchall(), columns=cols)
    except psycopg.Error as e:
        # El detalle (host, usuario) solo va a los logs, que ve el dueño en "Manage app";
        # el visitante ve un mensaje generico.
        print(f"Error de base de datos: {type(e).__name__}: {e}", flush=True)
        st.error("No se pudo consultar la base de datos en este momento. Intenta de nuevo en unos minutos.")
        st.stop()
    # NUMERIC llega como Decimal: a float para calcular y graficar
    for c in df.columns:
        if df[c].dtype == object and len(df) and hasattr(df[c].iloc[0], "as_tuple"):
            df[c] = df[c].astype(float)
    return df


@st.cache_data(ttl=3600, show_spinner=False)
def segmentos() -> list[str]:
    return consultar("SELECT DISTINCT segmento FROM dw.dim_cliente ORDER BY 1")["segmento"].tolist()


@st.cache_data(ttl=3600, show_spinner=False)
def avance_meta() -> pd.Series:
    return consultar("SELECT * FROM dw.vw_kpi_avance_meta").iloc[0]


@st.cache_data(ttl=3600, show_spinner=False)
def acumulado_diario() -> pd.DataFrame:
    """Ventas digitales por dia del 2S de cada anio (sin filtros: la meta es global)."""
    return consultar(
        """
        SELECT EXTRACT(YEAR FROM f.fecha)::int AS anio, f.fecha, SUM(f.monto_venta_neta) AS ventas
        FROM dw.fact_ventas_b2b f
        JOIN dw.dim_canal ca ON ca.id_canal = f.id_canal
        WHERE ca.es_digital AND EXTRACT(MONTH FROM f.fecha) >= 7
        GROUP BY 1, 2 ORDER BY 1, 2
        """
    )


@st.cache_data(ttl=3600, show_spinner=False)
def bases_kpi(meses: tuple[int, ...], segs: tuple[str, ...]) -> pd.DataFrame:
    """Componentes de los 4 KPIs por anio, y por anio x mes / segmento / categoria.
    Las razones se calculan despues sobre estos conteos: nunca se promedian."""
    return consultar(
        """
        SELECT anio, mes, segmento, categoria,
               GROUPING(mes)       AS g_mes,
               GROUPING(segmento)  AS g_seg,
               GROUPING(categoria) AS g_cat,
               SUM(monto_venta_neta)                                  AS ventas_total,
               SUM(monto_venta_neta) FILTER (WHERE es_digital)        AS ventas_dig,
               COUNT(DISTINCT id_cliente)                             AS clientes,
               COUNT(DISTINCT id_cliente) FILTER (WHERE es_digital)   AS clientes_dig,
               COUNT(DISTINCT id_pedido)  FILTER (WHERE es_digital)   AS pedidos_dig
        FROM dw.vw_ventas
        WHERE anio IN (2025, 2026) AND mes = ANY(%(meses)s) AND segmento = ANY(%(segs)s)
        GROUP BY GROUPING SETS ((anio), (anio, mes), (anio, segmento), (anio, categoria))
        """,
        {"meses": list(meses), "segs": list(segs)},
    )


@st.cache_data(ttl=3600, show_spinner=False)
def distribucion(vista: str, columna: str, meses: tuple[int, ...], segs: tuple[str, ...]) -> pd.DataFrame:
    assert vista in ("vw_frecuencia_cliente_mes", "vw_ticket_pedido")
    assert columna in ("tramo_pedidos", "rango_ticket")
    return consultar(
        f"""
        SELECT anio, {columna} AS tramo, COUNT(*) AS n
        FROM dw.{vista}
        WHERE anio IN (2025, 2026) AND mes = ANY(%(meses)s) AND segmento = ANY(%(segs)s)
        GROUP BY 1, 2
        """,
        {"meses": list(meses), "segs": list(segs)},
    )


def con_kpis(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["ventas_dig"] = df["ventas_dig"].fillna(0)
    df["kpi1"] = df["ventas_dig"]
    df["kpi2"] = 100 * df["clientes_dig"] / df["clientes"].where(df["clientes"] > 0)
    df["kpi3"] = df["pedidos_dig"] / df["clientes_dig"].where(df["clientes_dig"] > 0)
    df["kpi4"] = df["ventas_dig"] / df["pedidos_dig"].where(df["pedidos_dig"] > 0)
    df["anio"] = df["anio"].astype(int).astype(str)
    return df


# ---------------------------------------------------------------------------
# Formato y graficos
# ---------------------------------------------------------------------------
def soles(x: float) -> str:
    return f"S/ {x / 1e6:,.2f} M" if abs(x) >= 1e6 else f"S/ {x:,.2f}"


KPIS = {
    "kpi1": {"nombre": "Ventas netas digitales", "fmt": soles, "eje": "Ventas (S/)", "pp": False},
    "kpi2": {"nombre": "Tasa de adopción digital", "fmt": lambda x: f"{x:.2f} %", "eje": "Adopción (%)", "pp": True},
    "kpi3": {"nombre": "Frecuencia de compra digital", "fmt": lambda x: f"{x:.2f} pedidos", "eje": "Pedidos por cliente", "pp": False},
    "kpi4": {"nombre": "Ticket promedio digital", "fmt": lambda x: f"S/ {x:,.2f}", "eje": "Ticket (S/)", "pp": False},
}


def grafico_mensual(df_mes: pd.DataFrame, kpi: str, barras: bool = False, eje_cero: bool = True) -> alt.Chart:
    d = df_mes.assign(mes_txt=df_mes["mes"].astype(int).map(MESES))
    base = alt.Chart(d).encode(
        x=alt.X("mes_txt:N", sort=ORDEN_MESES, title=None, axis=alt.Axis(labelAngle=0)),
        color=alt.Color("anio:N", scale=COLOR_ANIO, title="Año", legend=alt.Legend(orient="top")),
        tooltip=[
            alt.Tooltip("anio:N", title="Año"),
            alt.Tooltip("mes_txt:N", title="Mes"),
            alt.Tooltip(f"{kpi}:Q", title=KPIS[kpi]["nombre"], format=",.2f"),
        ],
    )
    y = alt.Y(f"{kpi}:Q", title=KPIS[kpi]["eje"], scale=alt.Scale(zero=eje_cero),
              axis=alt.Axis(format="~s") if kpi == "kpi1" else alt.Axis())
    if barras:
        chart = base.mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4, width={"band": 0.38}).encode(
            y=y, xOffset=alt.XOffset("anio:N")
        )
    else:
        chart = base.mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=64, filled=True)).encode(y=y)
    return chart.properties(height=320)


def grafico(contenedor, chart: alt.Chart) -> None:
    """Ancho completo, compatible con Streamlit antiguo (use_container_width) y nuevo (width)."""
    try:
        contenedor.altair_chart(chart, width="stretch")
    except TypeError:
        contenedor.altair_chart(chart, use_container_width=True)


def tabla_comparativa(df: pd.DataFrame, dim: str, kpi: str, etiqueta: str) -> pd.DataFrame:
    t = df.pivot_table(index=dim, columns="anio", values=kpi, aggfunc="first").reindex(columns=["2025", "2026"])
    t = t.rename_axis(None, axis=1).rename_axis(etiqueta)
    if KPIS[kpi]["pp"]:
        t["Var (pp)"] = t["2026"] - t["2025"]
    t["Var %"] = 100 * (t["2026"] - t["2025"]) / t["2025"]
    return t.sort_values("2026", ascending=False)


def mostrar_tabla(t: pd.DataFrame, kpi: str) -> None:
    fmt = {c: (lambda v, f=KPIS[kpi]["fmt"]: "" if pd.isna(v) else f(v)) for c in ("2025", "2026")}
    fmt["Var %"] = lambda v: "" if pd.isna(v) else f"{v:+.2f} %"
    if "Var (pp)" in t:
        fmt["Var (pp)"] = lambda v: "" if pd.isna(v) else f"{v:+.2f} pp"
    st.dataframe(t.style.format(fmt), width="stretch")


def grafico_distribucion(dist: pd.DataFrame, titulo_eje: str) -> alt.Chart:
    d = dist.copy()
    d["anio"] = d["anio"].astype(int).astype(str)
    d["pct"] = 100 * d["n"] / d.groupby("anio")["n"].transform("sum")
    return (
        alt.Chart(d)
        .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4, width={"band": 0.38})
        .encode(
            x=alt.X("tramo:N", title=titulo_eje, sort="ascending", axis=alt.Axis(labelAngle=0, labelLimit=140)),
            xOffset="anio:N",
            y=alt.Y("pct:Q", title="% del total"),
            color=alt.Color("anio:N", scale=COLOR_ANIO, title="Año", legend=alt.Legend(orient="top")),
            tooltip=[
                alt.Tooltip("anio:N", title="Año"),
                alt.Tooltip("tramo:N", title="Tramo"),
                alt.Tooltip("pct:Q", title="% del total", format=".1f"),
                alt.Tooltip("n:Q", title="Cantidad", format=","),
            ],
        )
        .properties(height=300)
    )


# ---------------------------------------------------------------------------
# Pagina
# ---------------------------------------------------------------------------
st.title("📊 B2B Sales Analytics")
st.markdown(
    "Seguimiento de las **ventas B2B por canales digitales**. Meta: crecer **+5 %** en el 2S2026 "
    "frente al 2S2025. Los datos salen de un data mart en modelo estrella que llena un pipeline ETL en Python "
    "([código en GitHub](https://github.com/allcacandia/b2b-sales-analytics)). *Datos simulados.*"
)

with st.spinner("Consultando el data mart…"):
    meta = avance_meta()

# --- Franja de la meta (sin filtros) ---------------------------------------
st.subheader(f"Avance hacia la meta 2S2026 · corte al {pd.to_datetime(meta['fecha_corte']):%d/%m/%Y}")
m1, m2, m3, m4 = st.columns(4)
m1.metric("Meta 2S2026 (+5 %)", soles(float(meta["meta_2s2026"])),
          help=f"Línea base 2S2025: {soles(float(meta['linea_base_2s2025']))}")
m2.metric("Ventas digitales acumuladas", soles(float(meta["digital_2s2026_a_la_fecha"])))
m3.metric("Avance de la meta", f"{float(meta['avance_meta_pct']):.2f} %",
          help=f"Falta: {soles(float(meta['meta_2s2026']) - float(meta['digital_2s2026_a_la_fecha']))}")
m4.metric("Crecimiento vs mismo periodo 2025", f"{float(meta['crecimiento_vs_mismo_periodo_pct']):+.2f} %",
          delta="sobre la meta de +5 %" if float(meta["crecimiento_vs_mismo_periodo_pct"]) >= 5 else "bajo la meta de +5 %",
          delta_color="normal" if float(meta["crecimiento_vs_mismo_periodo_pct"]) >= 5 else "inverse")

st.divider()

# --- Filtros (una fila, encima de los graficos) ------------------------------
lista_segmentos = segmentos()
f1, f2 = st.columns([3, 2])
meses_sel = f1.multiselect(
    "Meses", options=list(MESES), default=MESES_POR_DEFECTO, format_func=lambda m: MESES[m],
    help="Por defecto, julio a noviembre: los meses completos en ambos años. Diciembre 2026 solo tiene el día 1.",
)
segs_sel = f2.multiselect("Segmento", options=lista_segmentos, default=lista_segmentos)

if not meses_sel or not segs_sel:
    st.info("Elige al menos un mes y un segmento.")
    st.stop()

meses_t, segs_t = tuple(sorted(meses_sel)), tuple(segs_sel)
with st.spinner("Calculando KPIs…"):
    df = con_kpis(bases_kpi(meses_t, segs_t))

total = df[(df.g_mes == 1) & (df.g_seg == 1) & (df.g_cat == 1)].set_index("anio")
por_mes = df[(df.g_mes == 0)]
por_seg = df[(df.g_seg == 0)]
por_cat = df[(df.g_cat == 0)]

# --- Tarjetas ----------------------------------------------------------------
st.subheader("Los 4 KPIs · " + ", ".join(MESES[m] for m in meses_t) + " · 2026 vs 2025")
cols = st.columns(4)
for col, kpi in zip(cols, KPIS):
    v26 = total[kpi].get("2026", float("nan"))
    v25 = total[kpi].get("2025", float("nan"))
    if KPIS[kpi]["pp"]:
        delta = f"{v26 - v25:+.2f} pp"
    else:
        delta = f"{100 * (v26 - v25) / v25:+.2f} %" if v25 else None
    col.metric(KPIS[kpi]["nombre"], KPIS[kpi]["fmt"](v26), delta=delta)
    col.caption(f"2025: {KPIS[kpi]['fmt'](v25)}")

# --- Detalle por KPI -----------------------------------------------------------
t1, t2, t3, t4 = st.tabs([f"{i}. {KPIS[k]['nombre']}" for i, k in enumerate(KPIS, 1)])

with t1:
    st.caption("Perspectiva financiera · `SUM(monto_venta_neta)` de los canales digitales. Es el único KPI aditivo.")
    a, b = st.columns(2)
    a.markdown("**Ventas digitales por mes**")
    grafico(a, grafico_mensual(por_mes, "kpi1", barras=True))

    b.markdown("**Acumulado del semestre vs meta** (sin filtros)")
    acu = acumulado_diario()
    acu["anio"] = acu["anio"].astype(str)
    acu["acumulado"] = acu.groupby("anio")["ventas"].cumsum()
    acu["dia"] = (pd.to_datetime(acu["fecha"]) - pd.to_datetime(acu["anio"] + "-07-01")).dt.days + 1
    lineas = alt.Chart(acu).mark_line(strokeWidth=2).encode(
        x=alt.X("dia:Q", title="Día del semestre (1 = 1 de julio)"),
        y=alt.Y("acumulado:Q", title="Ventas digitales acumuladas (S/)", axis=alt.Axis(format="~s")),
        color=alt.Color("anio:N", scale=COLOR_ANIO, title="Año", legend=alt.Legend(orient="top")),
        tooltip=[alt.Tooltip("anio:N", title="Año"), alt.Tooltip("fecha:T", title="Fecha", format="%d/%m/%Y"),
                 alt.Tooltip("acumulado:Q", title="Acumulado (S/)", format=",.0f")],
    )
    regla = alt.Chart(pd.DataFrame({"meta": [float(meta["meta_2s2026"])]})).mark_rule(
        strokeDash=[6, 4], strokeWidth=1.5, color="#666666"
    ).encode(y="meta:Q", tooltip=[alt.Tooltip("meta:Q", title="Meta 2S2026 (S/)", format=",.0f")])
    texto = regla.mark_text(align="left", dx=4, dy=-8, color="#666666").encode(
        x=alt.value(0), text=alt.value("Meta 2S2026")
    )
    grafico(b, (lineas + regla + texto).properties(height=320))

    st.markdown("**Por segmento**")
    mostrar_tabla(tabla_comparativa(por_seg, "segmento", "kpi1", "Segmento"), "kpi1")

with t2:
    st.caption("Perspectiva de clientes · clientes con ≥ 1 compra digital / clientes activos × 100. "
               "En una tasa, la variación se lee en puntos porcentuales (pp).")
    a, b = st.columns([3, 2])
    a.markdown("**Adopción digital por mes**")
    grafico(a, grafico_mensual(por_mes, "kpi2", eje_cero=False))
    b.markdown("**Por segmento**")
    with b:
        mostrar_tabla(tabla_comparativa(por_seg, "segmento", "kpi2", "Segmento"), "kpi2")

with t3:
    st.caption("Perspectiva de clientes · pedidos digitales / clientes digitales. "
               "En el total del periodo cada cliente se cuenta una sola vez, por eso es mayor que el valor mensual.")
    a, b = st.columns(2)
    a.markdown("**Frecuencia por mes**")
    grafico(a, grafico_mensual(por_mes, "kpi3"))
    b.markdown("**% de clientes digitales según pedidos al mes**")
    grafico(b,
        grafico_distribucion(distribucion("vw_frecuencia_cliente_mes", "tramo_pedidos", meses_t, segs_t), "Pedidos al mes"),
    )
    st.markdown("**Por segmento**")
    mostrar_tabla(tabla_comparativa(por_seg, "segmento", "kpi3", "Segmento"), "kpi3")

with t4:
    st.caption("Perspectiva de procesos internos · ventas digitales / pedidos digitales (promedio ponderado por pedido).")
    a, b = st.columns(2)
    a.markdown("**Ticket promedio por mes**")
    grafico(a, grafico_mensual(por_mes, "kpi4"))
    b.markdown("**% de pedidos digitales por rango de ticket**")
    grafico(b,
        grafico_distribucion(distribucion("vw_ticket_pedido", "rango_ticket", meses_t, segs_t), "Rango de ticket"),
    )
    st.markdown("**Por categoría de producto**")
    mostrar_tabla(tabla_comparativa(por_cat, "categoria", "kpi4", "Categoría"), "kpi4")

with st.expander("Sobre los datos y el cálculo"):
    st.markdown(
        """
- **Fuente:** el esquema `dw` (modelo estrella) que carga el ETL desde un ERP (SAP SD), un e-commerce B2B y un MDM de productos.
- **Venta efectiva:** solo pedidos *Entregado* y *En despacho*. Los anulados y pendientes se excluyen.
- **KPIs 2, 3 y 4 son razones:** las tarjetas y tablas recalculan la fórmula sobre el periodo filtrado; no promedian meses ni segmentos.
- **La franja de la meta y el acumulado no usan los filtros:** la meta es del semestre completo y de todos los segmentos.
- Todos los datos son **simulados** con fines académicos.
"""
    )
