"""
TRANSFORM: lee staging, aplica las reglas del documento de mapeo y devuelve
las tablas del modelo estrella listas para cargar.

Reglas principales (ver docs/mapeo_datos.xlsx):
  - Limpieza ........ nombres sin espacios extra, RUC solo digitos, SKU con
                      el codigo del maestro, duplicados de Insuma eliminados.
  - Estandarizacion . fechas SAP (AAAAMMDD) e Insuma (UTC -> hora de Lima),
                      estados de pedido homologados, cantidades a unidad base.
  - Derivacion ...... Es_Digital, Tipo_Cliente, calendario de DIM_TIEMPO.
  - Integracion ..... pedidos de SAP + Insuma; el cliente de Insuma se
                      identifica por RUC contra el maestro de SAP (KNA1).
  - Validacion ...... solo pedidos validos (Entregado / En despacho); lo que no
                      cumple una regla de calidad va a staging.etl_rechazos.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

import pandas as pd
import psycopg

from . import config
from .db import leer_tabla

log = logging.getLogger(__name__)

# Homologacion de sectores SAP (BRSCH) a segmentos de negocio de Alicorp Soluciones
SEGMENTO_NEGOCIO = {
    "PANA": "Panificación",
    "REST": "Gastronomía",
    "LAVA": "Lavandería",
    "HOTE": "Hotelería y catering",
    "INDU": "Industrial",
    "MAYO": "Distribución mayorista",
}

# DIM_CANAL: catalogo de canales comerciales
CANALES = pd.DataFrame(
    [
        (1, "Insuma", "Digital", True),
        (2, "Fuerza de ventas", "Presencial", False),
        (3, "Televentas", "Presencial", False),
    ],
    columns=["id_canal", "canal", "tipo_canal", "es_digital"],
)
CANAL_SAP = {"10": 2, "30": 3}  # VBAK.VTWEG -> id_canal

ESTADO_SAP = {"C": "Entregado", "B": "En despacho", "A": "Pendiente"}  # VBAK.GBSTK
ESTADO_INSUMA = {"delivered": "Entregado", "shipped": "En despacho",
                 "pending_payment": "Pendiente", "cancelled": "Anulado"}


@dataclass
class Resultado:
    dim_cliente: pd.DataFrame
    dim_producto: pd.DataFrame
    dim_canal: pd.DataFrame
    dim_tiempo: pd.DataFrame
    dim_pedido: pd.DataFrame
    fact: pd.DataFrame
    rechazos: pd.DataFrame
    resumen: dict = field(default_factory=dict)


def _limpiar_texto(s: pd.Series) -> pd.Series:
    return s.astype("string").str.strip().str.replace(r"\s+", " ", regex=True)


def _nombre_propio(s: pd.Series) -> pd.Series:
    """'PANADERIA EL TRIGAL S.A.C.' -> 'Panaderia El Trigal S.A.C.'"""
    def fmt(x: str) -> str:
        return " ".join(p if p.upper() in ("S.A.C.", "S.A.", "S.R.L.", "E.I.R.L.") else p.capitalize()
                        for p in x.split(" "))
    return _limpiar_texto(s).map(fmt)


def _rechazo(fuente: str, claves: pd.Series, motivo: str) -> pd.DataFrame:
    return pd.DataFrame({"fuente": fuente, "clave": claves.astype(str), "motivo": motivo})


def _filtrar(df: pd.DataFrame, reglas: list[tuple[pd.Series, str]], fuente: str,
             claves: pd.Series, rechazos: list[pd.DataFrame]) -> pd.DataFrame:
    """Quita las filas que incumplen alguna regla y las registra en rechazos.
    Cada fila se rechaza una sola vez, con el motivo de la primera regla que incumple."""
    malo = pd.Series(False, index=df.index)
    for mascara, motivo in reglas:
        nuevo = mascara & ~malo
        if nuevo.any():
            rechazos.append(_rechazo(fuente, claves[nuevo], motivo))
        malo |= mascara
    return df[~malo]


def transformar(conn: psycopg.Connection) -> Resultado:
    rechazos: list[pd.DataFrame] = []
    resumen: dict = {}

    # ------------------------------------------------------------------ DIM_PRODUCTO
    mdm = leer_tabla(conn, "SELECT * FROM staging.mdm_productos")
    prod = pd.DataFrame({
        "id_producto": mdm["product_code"].str.strip().astype(int),          # '000000000000100101' -> 100101
        "producto": _limpiar_texto(mdm["description"]),
        "categoria": _limpiar_texto(mdm["category"]),
        "marca": _limpiar_texto(mdm["brand"]),
        "presentacion": _limpiar_texto(mdm["packaging"]),
        "unidad_medida": _limpiar_texto(mdm["base_uom"]),
        "factor": pd.to_numeric(mdm["conversion_factor"], errors="coerce"),
    }).drop_duplicates("id_producto")
    # el factor viaja en la misma fila que su producto: no depende del orden de las filas
    factor = prod.set_index("id_producto")["factor"]
    prod = prod.drop(columns="factor")

    # ------------------------------------------------------------------ DIM_CLIENTE (base)
    kna1 = leer_tabla(conn, "SELECT * FROM staging.sap_kna1")
    t005u = leer_tabla(conn, "SELECT bland, bezei FROM staging.sap_t005u WHERE land1 = 'PE'")
    region = dict(zip(t005u["bland"].str.strip(), _limpiar_texto(t005u["bezei"])))
    cli = pd.DataFrame({
        "id_cliente": kna1["kunnr"].str.strip().astype(int),                 # '0001000001' -> 1000001
        "cliente": _nombre_propio(kna1["name1"]),
        "segmento": kna1["brsch"].str.strip().map(SEGMENTO_NEGOCIO),
        "ubicacion": kna1["regio"].str.strip().map(region),
        "ruc": kna1["stcd1"].str.replace(r"\D", "", regex=True),
    }).drop_duplicates("id_cliente")
    ruc_a_cliente = dict(zip(cli["ruc"], cli["id_cliente"]))

    # ------------------------------------------------------------------ Pedidos SAP
    vbak = leer_tabla(conn, "SELECT vbeln, audat, vdatu, kunnr, vtweg, gbstk, abstk FROM staging.sap_vbak")
    vbap = leer_tabla(conn, "SELECT vbeln, posnr, matnr, kwmeng, netwr FROM staging.sap_vbap")
    vbak["vbeln"] = vbak["vbeln"].str.strip()
    vbap["vbeln"] = vbap["vbeln"].str.strip()
    sap = pd.DataFrame({
        "vbeln": vbak["vbeln"],
        "id_pedido": "SAP-" + vbak["vbeln"].astype(int).astype(str),
        "fecha": pd.to_datetime(vbak["audat"].str.strip(), format="%Y%m%d", errors="coerce").dt.date,
        "fecha_entrega_programada": pd.to_datetime(vbak["vdatu"], format="%Y%m%d", errors="coerce").dt.date,
        "id_cliente": vbak["kunnr"].str.strip().astype(int),
        "id_canal": vbak["vtweg"].str.strip().map(CANAL_SAP),
        "estado_pedido": vbak["gbstk"].str.strip().map(ESTADO_SAP),
    })
    sap.loc[vbak["abstk"].fillna("").str.strip() == "C", "estado_pedido"] = "Anulado"   # rechazo total = anulado
    sap = _filtrar(sap, [
        (sap["fecha"].isna(), "Fecha de pedido (AUDAT) invalida"),
        (sap["id_canal"].isna(), "Canal de distribucion (VTWEG) sin homologar"),
        (sap["estado_pedido"].isna(), "Estado del pedido (GBSTK) sin homologar"),
    ], "sap_vbak", sap["id_pedido"], rechazos)
    sap["id_canal"] = sap["id_canal"].astype(int)

    sin_cab_sap = ~vbap["vbeln"].isin(vbak["vbeln"])
    if sin_cab_sap.any():
        rechazos.append(_rechazo("sap_vbap", vbap.loc[sin_cab_sap, "vbeln"] + "-" + vbap.loc[sin_cab_sap, "posnr"],
                                 "Linea sin cabecera de pedido en VBAK"))
    lin_sap = vbap.merge(sap[["vbeln", "id_pedido"]], on="vbeln")
    lin_sap = pd.DataFrame({
        "id_pedido": lin_sap["id_pedido"],
        "linea": lin_sap["posnr"].astype(int),
        "id_producto": lin_sap["matnr"].str.strip().astype(int),
        "cantidad_venta": pd.to_numeric(lin_sap["kwmeng"], errors="coerce"),
        "monto_venta_neta": pd.to_numeric(lin_sap["netwr"], errors="coerce"),
    })

    # ------------------------------------------------------------------ Pedidos Insuma
    users = leer_tabla(conn, "SELECT user_id, ruc FROM staging.insuma_users")
    orders = leer_tabla(conn, "SELECT order_id, user_id, created_at, delivery_date, status FROM staging.insuma_orders")
    items = leer_tabla(conn, "SELECT order_id, sku, quantity, line_total FROM staging.insuma_order_items")
    orders["order_id"] = orders["order_id"].str.strip()
    items["order_id"] = items["order_id"].str.strip()

    # Duplicados de la exportacion (R13): un pedido es unico por order_id, aunque la
    # segunda copia traiga otro estado u otra hora; se conserva la ultima exportada.
    dup_ord = int(orders.duplicated("order_id").sum())
    dup_items = int(items.duplicated().sum())
    orders = orders.drop_duplicates("order_id", keep="last")
    items = items.drop_duplicates()
    resumen["duplicados_insuma_eliminados"] = dup_ord
    resumen["lineas_insuma_duplicadas_eliminadas"] = dup_items
    log.info("  Insuma: %s pedidos y %s lineas duplicadas eliminadas", dup_ord, dup_items)

    sin_cab_ins = ~items["order_id"].isin(orders["order_id"])
    if sin_cab_ins.any():
        rechazos.append(_rechazo("insuma_order_items",
                                 items.loc[sin_cab_ins, "order_id"] + "-" + items.loc[sin_cab_ins, "sku"].str.strip(),
                                 "Linea sin cabecera de pedido en Insuma"))

    users["ruc_limpio"] = users["ruc"].str.replace(r"\D", "", regex=True)          # ' 20-123...' -> '20123...'
    orders = orders.merge(users[["user_id", "ruc_limpio"]].drop_duplicates("user_id"), on="user_id", how="left")
    orders["id_cliente"] = orders["ruc_limpio"].map(ruc_a_cliente)
    orders = _filtrar(orders, [
        (orders["id_cliente"].isna(), "RUC del usuario de Insuma no existe en el maestro de clientes SAP (KNA1)"),
    ], "insuma_orders", orders["order_id"], rechazos)

    fecha_local = (pd.to_datetime(orders["created_at"], utc=True, errors="coerce")
                   .dt.tz_convert(config.ZONA_HORARIA).dt.date)                     # UTC -> hora de Lima
    ins = pd.DataFrame({
        "id_pedido": orders["order_id"],
        "fecha": fecha_local,
        "fecha_entrega_programada": pd.to_datetime(orders["delivery_date"], errors="coerce").dt.date,
        "id_cliente": orders["id_cliente"].astype(int),
        "id_canal": 1,
        "estado_pedido": orders["status"].str.strip().str.lower().map(ESTADO_INSUMA),
    })
    ins = _filtrar(ins, [
        (ins["fecha"].isna(), "Fecha de pedido (created_at) invalida"),
        (ins["estado_pedido"].isna(), "Estado del pedido (status) sin homologar"),
    ], "insuma_orders", ins["id_pedido"], rechazos)

    items = items[items["order_id"].isin(ins["id_pedido"])]
    lin_ins = pd.DataFrame({
        "id_pedido": items["order_id"],
        "linea": items.groupby("order_id").cumcount() + 1,
        "id_producto": pd.to_numeric(items["sku"].str.strip(), errors="coerce"),   # '100101' (sin ceros)
        "cantidad_venta": pd.to_numeric(items["quantity"], errors="coerce"),
        "monto_venta_neta": pd.to_numeric(items["line_total"], errors="coerce"),
    })

    # ------------------------------------------------------------------ Integracion SAP + Insuma
    pedidos = pd.concat([sap.drop(columns="vbeln"), ins], ignore_index=True)
    lineas = pd.concat([lin_sap, lin_ins], ignore_index=True)

    estados = pedidos["estado_pedido"].value_counts().to_dict()
    resumen["pedidos_por_estado"] = estados
    validos = pedidos[pedidos["estado_pedido"].isin(config.ESTADOS_VALIDOS)]
    log.info("  Pedidos integrados: %s | validos: %s | excluidos (anulados/pendientes): %s",
             f"{len(pedidos):,}", f"{len(validos):,}", f"{len(pedidos) - len(validos):,}")

    # Calidad de lineas: se evalua ANTES de cruzar con la cabecera, sobre las lineas tal cual
    lineas = lineas[lineas["id_pedido"].isin(validos["id_pedido"])].reset_index(drop=True)
    lineas = _filtrar(lineas, [
        (~lineas["id_producto"].isin(prod["id_producto"]), "Producto no existe en el maestro MDM"),
        (lineas["cantidad_venta"].isna() | lineas["monto_venta_neta"].isna() | (lineas["cantidad_venta"] <= 0),
         "Cantidad o monto invalido"),
    ], "lineas_pedido", lineas["id_pedido"] + "-" + lineas["linea"].astype(str), rechazos)

    # Control de totales: suma de las lineas de origen validas, calculada antes del cruce.
    # Si el cruce con la cabecera duplicara lineas, la carga no cuadraria contra este valor.
    resumen["control_total_fuentes"] = round(float(lineas["monto_venta_neta"].sum()), 2)

    # validate: un pedido valido debe tener una sola cabecera (si no, se duplicarian las ventas)
    lineas = lineas.merge(validos[["id_pedido", "id_cliente", "id_canal", "fecha"]],
                          on="id_pedido", validate="many_to_one")

    # Cantidad en unidad base (kg / L): unidades de venta x factor de conversion del MDM
    lineas["cantidad"] = (lineas["cantidad_venta"] * lineas["id_producto"].map(factor)).round(3)
    lineas["id_producto"] = lineas["id_producto"].astype(int)

    # ------------------------------------------------------------------ FACT_VENTAS_B2B
    fact = (lineas.sort_values(["fecha", "id_pedido", "linea"])
                  .reset_index(drop=True))
    fact.insert(0, "id_detalle_venta", range(1, len(fact) + 1))
    fact = fact[["id_detalle_venta", "id_pedido", "id_cliente", "id_producto", "id_canal",
                 "fecha", "cantidad", "monto_venta_neta"]]

    # ------------------------------------------------------------------ DIM_PEDIDO (solo pedidos con ventas)
    dim_pedido = (validos[validos["id_pedido"].isin(fact["id_pedido"])]
                  [["id_pedido", "fecha_entrega_programada", "estado_pedido"]])

    # ------------------------------------------------------------------ Tipo_Cliente (derivado)
    primera = fact.groupby("id_cliente")["fecha"].min()
    cli["tipo_cliente"] = cli["id_cliente"].map(
        lambda c: None if c not in primera.index
        else ("Nuevo" if primera[c] >= config.INICIO_PERIODO_EVALUADO else "Recurrente"))
    dim_cliente = cli[["id_cliente", "cliente", "tipo_cliente", "segmento", "ubicacion"]]

    # ------------------------------------------------------------------ DIM_TIEMPO (generada)
    # El calendario cubre al menos el rango configurado y se amplia si hay ventas fuera de el
    desde, hasta = config.CALENDARIO_DESDE, config.CALENDARIO_HASTA
    if len(fact):
        desde, hasta = min(desde, fact["fecha"].min()), max(hasta, fact["fecha"].max())
    fechas = pd.date_range(desde, hasta, freq="D")
    dim_tiempo = pd.DataFrame({
        "fecha": fechas.date,
        "anio": fechas.year,
        "mes": fechas.month,
        "trimestre": fechas.quarter,
        "semestre": (fechas.month > 6).astype(int) + 1,
    })

    df_rech = pd.concat(rechazos, ignore_index=True) if rechazos else pd.DataFrame(columns=["fuente", "clave", "motivo"])
    resumen["rechazos"] = len(df_rech)
    return Resultado(dim_cliente, prod, CANALES.copy(), dim_tiempo, dim_pedido, fact, df_rech, resumen)
