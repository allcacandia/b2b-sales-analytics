"""
Generador de datos simulados - Alicorp Soluciones B2B (Oportunidad 1)

Simula las extracciones de los sistemas de origen:
  - SAP S/4HANA (modulo SD): KNA1, VBAK, VBAP, T005U, T016T
  - Insuma (e-commerce B2B): usuarios, pedidos e items
  - Product MDM (Stibo Systems): maestro de productos

Los montos se calibran para reproducir la linea base del proyecto:
  - 2S2025 ventas netas B2B ........ S/ 1,685,300,000.00
  - 2S2025 ventas canales digitales  S/   556,149,000.00  (33 %)
  - 2S2026 (01/07 al 01/12/2026, corte al 1 de diciembre) con crecimiento
    digital de +6.2 % respecto al mismo periodo del 2025 (en camino a la meta
    de +5 %). Julio-octubre es identico al corte anterior; noviembre y el
    01/12 se agregan con generador y calibracion propios.

Tambien se inyectan problemas de calidad de datos reales para que el ETL
tenga algo que limpiar: pedidos anulados y pendientes, duplicados en la
exportacion de Insuma, RUC con formato inconsistente, nombres con espacios
y mayusculas, fechas en UTC y SKU sin ceros a la izquierda.

Uso:  python scripts/generar_datos.py            (genera en data/raw/)
"""
from __future__ import annotations

import csv
import random
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

SEED = 2026
random.seed(SEED)

BASE_DIR = Path(__file__).resolve().parents[1]
RAW_DIR = BASE_DIR / "data" / "raw"

# ---------------------------------------------------------------------------
# Parametros de negocio (linea base del documento del proyecto)
# ---------------------------------------------------------------------------
TOTAL_2S2025 = Decimal("1685300000.00")
DIGITAL_2S2025 = Decimal("556149000.00")
TRAD_2S2025 = TOTAL_2S2025 - DIGITAL_2S2025
CRECIMIENTO_DIGITAL_2026 = Decimal("1.062")   # jul-oct 2026 vs jul-oct 2025
CRECIMIENTO_TRAD_2026 = Decimal("1.010")

PERIODOS = [
    (date(2025, 7, 1), date(2025, 12, 31)),   # 2S2025 completo
    (date(2026, 7, 1), date(2026, 10, 31)),   # 2S2026 cerrado a octubre
]
# Extension del corte: 01/11/2026 al 01/12/2026. Se genera con su propio generador
# aleatorio y su propia calibracion, para que julio-octubre quede identico al corte anterior.
EXTENSION_2026 = (date(2026, 11, 1), date(2026, 12, 1))
EXTENSION_SEMILLA = SEED + 1201
INICIO_EN_DESPACHO_2026 = date(2026, 11, 24)  # ultima semana del corte: pedidos aun en transito
INICIO_2S2026 = date(2026, 7, 1)
LIMA = timezone(timedelta(hours=-5))

N_CLIENTES_BASE = 7600        # clientes existentes antes del 2S2026
N_CLIENTES_NUEVOS = 400       # clientes que aparecen en el 2S2026
QTY_SCALE = 3.4               # escala de volumen para aproximar la facturacion real

# ---------------------------------------------------------------------------
# Catalogos de referencia (SAP T005U / T016T)
# ---------------------------------------------------------------------------
REGIONES = [  # (REGIO, BEZEI, peso)
    ("15", "Lima", 45), ("04", "Arequipa", 8), ("13", "La Libertad", 7),
    ("20", "Piura", 6), ("14", "Lambayeque", 5), ("08", "Cusco", 5),
    ("12", "Junín", 5), ("11", "Ica", 4), ("02", "Áncash", 4),
    ("23", "Tacna", 3), ("06", "Cajamarca", 3), ("21", "Puno", 3), ("16", "Loreto", 2),
]
SEGMENTOS = {  # BRSCH: (texto, peso, pedidos/mes, escala de cantidad, prob. adopcion digital)
    "PANA": ("Panaderías y pastelerías", 34, 2.0, 1.0, 0.50),
    "REST": ("Restaurantes", 32, 1.8, 0.7, 0.52),
    "LAVA": ("Lavanderías", 9, 1.2, 0.6, 0.45),
    "HOTE": ("Hoteles y catering", 8, 1.5, 1.4, 0.48),
    "INDU": ("Industria alimentaria", 10, 1.6, 6.0, 0.40),
    "MAYO": ("Distribuidores mayoristas", 7, 2.2, 5.0, 0.36),
}
CANALES_SAP = {"10": 0.80, "30": 0.20}  # 10 Fuerza de ventas, 30 Televentas

# ---------------------------------------------------------------------------
# Maestro de productos (Product MDM - Stibo)
# (codigo, descripcion, categoria, marca, presentacion, unidad_base,
#  factor base/unidad venta, unidad venta, precio lista por unidad venta,
#  afinidad por segmento)
# ---------------------------------------------------------------------------
PRODUCTOS = [
    (100101, "Harina de trigo especial panadera", "Harinas", "Nicolini", "Bolsa de 50 kg", "kg", 50, "BOL", 158.0, "PANA INDU MAYO HOTE"),
    (100102, "Harina de trigo extra", "Harinas", "Nicolini", "Bolsa de 50 kg", "kg", 50, "BOL", 149.0, "PANA INDU MAYO"),
    (100103, "Harina pastelera", "Harinas", "Nicolini", "Bolsa de 25 kg", "kg", 25, "BOL", 86.0, "PANA HOTE INDU"),
    (100104, "Harina integral", "Harinas", "Nicolini", "Bolsa de 25 kg", "kg", 25, "BOL", 92.0, "PANA HOTE"),
    (100201, "Fideo spaghetti", "Pastas", "Nicolini", "Bolsa de 5 kg", "kg", 5, "BOL", 26.5, "REST HOTE MAYO"),
    (100202, "Fideo tallarín", "Pastas", "Nicolini", "Bolsa de 5 kg", "kg", 5, "BOL", 26.0, "REST HOTE MAYO"),
    (100203, "Fideo canuto", "Pastas", "Nicolini", "Bolsa de 5 kg", "kg", 5, "BOL", 25.0, "REST MAYO"),
    (100301, "Margarina multiuso", "Margarinas y mantecas", "Primavera", "Caja de 10 kg", "kg", 10, "CJA", 118.0, "PANA INDU HOTE MAYO"),
    (100302, "Margarina hojaldre", "Margarinas y mantecas", "Primavera", "Caja de 10 kg", "kg", 10, "CJA", 132.0, "PANA INDU"),
    (100303, "Manteca vegetal", "Margarinas y mantecas", "Primavera", "Caja de 20 kg", "kg", 20, "CJA", 205.0, "PANA INDU MAYO"),
    (100304, "Margarina para cremas", "Margarinas y mantecas", "Sello de Oro", "Balde de 10 kg", "kg", 10, "BAL", 112.0, "PANA HOTE"),
    (100305, "Margarina de mesa", "Margarinas y mantecas", "Sello de Oro", "Caja de 5 kg", "kg", 5, "CJA", 58.0, "REST HOTE"),
    (100401, "Aceite vegetal", "Aceites", "Crisol", "Bidón de 20 L", "L", 20, "BID", 189.0, "REST HOTE INDU MAYO"),
    (100402, "Aceite vegetal", "Aceites", "Crisol", "Caja 12 x 1 L", "L", 12, "CJA", 118.0, "REST HOTE MAYO"),
    (100403, "Aceite para fritura prolongada", "Aceites", "Crisol", "Bidón de 18 L", "L", 18, "BID", 198.0, "REST HOTE INDU"),
    (100501, "Detergente industrial", "Limpieza", "Sapolio Profesional", "Saco de 15 kg", "kg", 15, "SAC", 112.0, "LAVA HOTE REST"),
    (100502, "Lejía concentrada", "Limpieza", "Sapolio Profesional", "Galón de 4 L", "L", 4, "GLN", 13.5, "LAVA HOTE REST"),
    (100503, "Lavavajilla líquido", "Limpieza", "Sapolio Profesional", "Galón de 3.6 L", "L", 3.6, "GLN", 31.0, "REST HOTE"),
    (100504, "Desengrasante", "Limpieza", "Sapolio Profesional", "Galón de 3.8 L", "L", 3.8, "GLN", 36.0, "REST HOTE INDU"),
    (100505, "Suavizante textil", "Limpieza", "Sapolio Profesional", "Galón de 3.8 L", "L", 3.8, "GLN", 29.0, "LAVA HOTE"),
    (100601, "Levadura fresca", "Insumos de panificación", "Socios comerciales", "Caja de 10 kg", "kg", 10, "CJA", 98.0, "PANA INDU"),
    (100602, "Mejorador de masa", "Insumos de panificación", "Socios comerciales", "Bolsa de 10 kg", "kg", 10, "BOL", 145.0, "PANA INDU"),
    (100603, "Azúcar rubia", "Insumos de panificación", "Socios comerciales", "Bolsa de 50 kg", "kg", 50, "BOL", 185.0, "PANA INDU MAYO HOTE"),
    (100604, "Sal industrial", "Insumos de panificación", "Socios comerciales", "Bolsa de 25 kg", "kg", 25, "BOL", 28.0, "PANA INDU REST MAYO"),
]
PROD_BY_SEG = {seg: [p for p in PRODUCTOS if seg in p[9].split()] for seg in SEGMENTOS}

# Nombres para clientes
PREFIJOS = {
    "PANA": ["Panadería", "Pastelería", "Panificadora", "Bakery"],
    "REST": ["Restaurante", "Cevichería", "Pollería", "Chifa", "Picantería"],
    "LAVA": ["Lavandería", "Lavaseco", "Lavandería Industrial"],
    "HOTE": ["Hotel", "Catering", "Servicios de Alimentación"],
    "INDU": ["Industrias Alimentarias", "Corporación Alimentaria", "Agroindustrias"],
    "MAYO": ["Distribuidora", "Comercial", "Inversiones"],
}
NUCLEOS = ["San Martin", "Santa Rosa", "El Trigal", "La Esperanza", "Los Andes", "Don Lucho",
           "Mi Perú", "El Buen Sabor", "La Espiga", "Señor de Luren", "Virgen de Chapi",
           "El Molino", "Las Delicias", "Rey Inca", "Sol de Oro", "Nueva Era", "Los Olivos",
           "El Norteño", "Doña Rosa", "La Familia", "San Pedro", "Santa María", "El Puerto",
           "Mistura", "El Rocío", "Pachacútec", "Miraflores", "El Sauce", "Primavera Norte",
           "Las Palmeras", "Huascarán", "Misti", "Chan Chan", "Sipán", "Titicaca", "Amazonas"]
SUFIJOS = ["S.A.C.", "E.I.R.L.", "S.R.L.", "S.A."]

SEASON = {7: 1.00, 8: 1.00, 9: 0.98, 10: 1.03, 11: 1.05, 12: 1.12}  # estacionalidad 2S


def D(x) -> Decimal:
    return Decimal(str(x))


def q2(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def poisson(lam: float, rnd=random) -> int:
    # Knuth (lam pequeno)
    L, k, p = pow(2.718281828459045, -lam), 0, 1.0
    while True:
        k += 1
        p *= rnd.random()
        if p <= L:
            return k - 1


# ---------------------------------------------------------------------------
# 1. Clientes
# ---------------------------------------------------------------------------
def generar_clientes():
    clientes = []
    rucs = set()
    reg_pool = [r for r in REGIONES for _ in range(r[2])]
    seg_pool = [s for s, v in SEGMENTOS.items() for _ in range(v[1])]
    total = N_CLIENTES_BASE + N_CLIENTES_NUEVOS
    for i in range(total):
        seg = random.choice(seg_pool)
        reg = random.choice(reg_pool)
        while True:
            ruc = "20" + "".join(random.choice("0123456789") for _ in range(9))
            if ruc not in rucs:
                rucs.add(ruc)
                break
        nombre = f"{random.choice(PREFIJOS[seg])} {random.choice(NUCLEOS)} {random.choice(SUFIJOS)}"
        nuevo = i >= N_CLIENTES_BASE
        if nuevo:
            alta = INICIO_2S2026 + timedelta(days=random.randint(0, 100))
        else:
            alta = date(2015, 1, 1) + timedelta(days=random.randint(0, 3700))
        p_adop = SEGMENTOS[seg][4]
        digital_2025 = (not nuevo) and random.random() < p_adop
        # en 2026 adoptan nuevos clientes (efecto de las campanas de adopcion)
        if nuevo:
            digital_2026 = random.random() < 0.50
        else:
            digital_2026 = digital_2025 or random.random() < 0.035
        clientes.append({
            "kunnr": f"{1000001 + i:010d}",
            "ruc": ruc, "nombre": nombre, "seg": seg, "regio": reg[0],
            "alta": alta, "nuevo": nuevo,
            "digital": {2025: digital_2025, 2026: digital_2026},
            "share_dig": random.uniform(0.62, 0.95),          # % de pedidos via Insuma
            "intensidad": random.lognormvariate(0, 0.45),      # tamano relativo del negocio
        })
    return clientes


# ---------------------------------------------------------------------------
# 2. Pedidos (antes de calibrar montos)
# ---------------------------------------------------------------------------
def generar_pedidos(clientes):
    pedidos = []
    for ini, fin in PERIODOS:
        anio = ini.year
        d = ini
        meses = []
        while d <= fin:
            meses.append((d.year, d.month))
            d = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
        for c in clientes:
            if anio == 2025 and c["nuevo"]:
                continue
            seg = SEGMENTOS[c["seg"]]
            for (y, m) in meses:
                if c["nuevo"] and date(y, m, 1) < c["alta"].replace(day=1):
                    continue
                lam = seg[2] * SEASON[m] * min(c["intensidad"], 2.5)
                for _ in range(poisson(lam)):
                    ultimo = (date(y, m, 28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
                    f = date(y, m, random.randint(1, ultimo.day))
                    if c["nuevo"] and f < c["alta"]:
                        f = c["alta"]
                    es_dig = c["digital"][anio] and random.random() < c["share_dig"]
                    canal = "INSUMA" if es_dig else random.choices(list(CANALES_SAP), list(CANALES_SAP.values()))[0]
                    lineas = []
                    n_lin = max(1, min(7, poisson(2.6) + 1))
                    prods = random.sample(PROD_BY_SEG[c["seg"]], min(n_lin, len(PROD_BY_SEG[c["seg"]])))
                    for p in prods:
                        qty = max(1, int(round(QTY_SCALE * random.lognormvariate(1.6, 0.6) * seg[3] * c["intensidad"])))
                        desc = random.choice([0, 0, 0, 2, 3, 5, 8]) if not es_dig else random.choice([0, 2, 3, 5])
                        lineas.append({"prod": p, "qty": qty, "desc": desc})
                    # estado del pedido
                    r = random.random()
                    estado = "ENTREGADO"
                    if r < 0.025:
                        estado = "ANULADO"
                    elif r < 0.040:
                        estado = "PENDIENTE"
                    elif f >= date(2026, 10, 24) or (f >= date(2025, 12, 26) and f.year == 2025):
                        estado = "EN_DESPACHO" if random.random() < 0.6 else "ENTREGADO"
                    pedidos.append({"cliente": c, "fecha": f, "canal": canal, "lineas": lineas,
                                    "estado": estado, "entrega": f + timedelta(days=random.randint(1, 4))})
    pedidos.sort(key=lambda p: (p["fecha"], p["cliente"]["kunnr"]))
    return pedidos


def generar_pedidos_extension(clientes):
    """Pedidos del 01/11/2026 al 01/12/2026 (mismas reglas que generar_pedidos).

    Usa un generador aleatorio propio: asi no altera la secuencia aleatoria del corte
    anterior y julio-octubre conserva exactamente los mismos pedidos y montos."""
    rnd = random.Random(EXTENSION_SEMILLA)
    ini, fin = EXTENSION_2026
    tramos = []   # (anio, mes, dia_ini, dia_fin, dias_del_mes)
    d = ini
    while d <= fin:
        ultimo = (d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        hasta = min(ultimo, fin)
        tramos.append((d.year, d.month, d.day, hasta.day, ultimo.day))
        d = hasta + timedelta(days=1)
    pedidos = []
    for c in clientes:
        seg = SEGMENTOS[c["seg"]]
        for (y, m, d_ini, d_fin, dias_mes) in tramos:
            fraccion = (d_fin - d_ini + 1) / dias_mes
            lam = seg[2] * SEASON[m] * min(c["intensidad"], 2.5) * fraccion
            for _ in range(poisson(lam, rnd)):
                f = date(y, m, rnd.randint(d_ini, d_fin))
                if c["nuevo"] and f < c["alta"]:
                    f = c["alta"]
                es_dig = c["digital"][2026] and rnd.random() < c["share_dig"]
                canal = "INSUMA" if es_dig else rnd.choices(list(CANALES_SAP), list(CANALES_SAP.values()))[0]
                lineas = []
                n_lin = max(1, min(7, poisson(2.6, rnd) + 1))
                prods = rnd.sample(PROD_BY_SEG[c["seg"]], min(n_lin, len(PROD_BY_SEG[c["seg"]])))
                for p in prods:
                    qty = max(1, int(round(QTY_SCALE * rnd.lognormvariate(1.6, 0.6) * seg[3] * c["intensidad"])))
                    desc = rnd.choice([0, 0, 0, 2, 3, 5, 8]) if not es_dig else rnd.choice([0, 2, 3, 5])
                    lineas.append({"prod": p, "qty": qty, "desc": desc})
                r = rnd.random()
                estado = "ENTREGADO"
                if r < 0.025:
                    estado = "ANULADO"
                elif r < 0.040:
                    estado = "PENDIENTE"
                elif f >= INICIO_EN_DESPACHO_2026:
                    estado = "EN_DESPACHO" if rnd.random() < 0.6 else "ENTREGADO"
                pedidos.append({"cliente": c, "fecha": f, "canal": canal, "lineas": lineas,
                                "estado": estado, "entrega": f + timedelta(days=rnd.randint(1, 4))})
    pedidos.sort(key=lambda p: (p["fecha"], p["cliente"]["kunnr"]))
    return pedidos, rnd


# ---------------------------------------------------------------------------
# 3. Precios y calibracion a la linea base
# ---------------------------------------------------------------------------
def calcular_montos(pedidos, rnd=random):
    for p in pedidos:
        for ln in p["lineas"]:
            precio = D(ln["prod"][8]) * D(rnd.uniform(0.97, 1.03))
            ln["precio"] = precio
            ln["neto"] = D(ln["qty"]) * precio * (1 - D(ln["desc"]) / 100)


def calibrar(pedidos):
    """Escala los importes por grupo (periodo, digital) para cuadrar con la linea base."""
    validos = lambda p: p["estado"] in ("ENTREGADO", "EN_DESPACHO")
    grupos = defaultdict(list)
    for p in pedidos:
        sem = "2025" if p["fecha"].year == 2025 else "2026"
        grupos[(sem, p["canal"] == "INSUMA")].append(p)

    def suma(lst, solo_jul_oct=False):
        return sum((ln["neto"] for p in lst if validos(p) and (not solo_jul_oct or p["fecha"].month <= 10)
                    for ln in p["lineas"]), Decimal(0))

    objetivos = {("2025", True): DIGITAL_2S2025, ("2025", False): TRAD_2S2025}
    factores = {}
    for k in [("2025", True), ("2025", False)]:
        factores[k] = objetivos[k] / suma(grupos[k])
    # objetivos 2026 = mismo periodo 2025 (ya calibrado) x crecimiento
    for dig, crec in [(True, CRECIMIENTO_DIGITAL_2026), (False, CRECIMIENTO_TRAD_2026)]:
        base = suma(grupos[("2025", dig)], solo_jul_oct=True) * factores[("2025", dig)]
        objetivos[("2026", dig)] = q2(base * crec)
        factores[("2026", dig)] = objetivos[("2026", dig)] / suma(grupos[("2026", dig)])

    for k, lst in grupos.items():
        f = factores[k]
        for p in lst:
            for ln in p["lineas"]:
                ln["precio"] = q2(ln["precio"] * f)
                ln["neto"] = q2(D(ln["qty"]) * ln["precio"] * (1 - D(ln["desc"]) / 100))
        # ajuste de centavos en la linea mas grande para cuadre exacto
        dif = objetivos[k] - suma(lst)
        mayor = max((ln for p in lst if validos(p) for ln in p["lineas"]), key=lambda ln: ln["neto"])
        mayor["neto"] += dif
    return {f"{k[0]}-{'digital' if k[1] else 'tradicional'}": (objetivos[k], factores[k]) for k in objetivos}


def calibrar_extension(pedidos, extension):
    """Escala la extension (01/11-01/12/2026) contra la misma ventana de 2025 (01/11-01/12/2025),
    ya calibrada, con el mismo crecimiento: el acumulado del 2S2026 mantiene el +6.2 % digital."""
    validos = lambda p: p["estado"] in ("ENTREGADO", "EN_DESPACHO")
    ini, fin = EXTENSION_2026
    ini25, fin25 = ini.replace(year=2025), fin.replace(year=2025)
    suma = lambda lst: sum((ln["neto"] for p in lst if validos(p) for ln in p["lineas"]), Decimal(0))
    resultado = {}
    for dig, crec in [(True, CRECIMIENTO_DIGITAL_2026), (False, CRECIMIENTO_TRAD_2026)]:
        base = suma([p for p in pedidos if ini25 <= p["fecha"] <= fin25 and (p["canal"] == "INSUMA") == dig])
        grupo = [p for p in extension if (p["canal"] == "INSUMA") == dig]
        objetivo = q2(base * crec)
        f = objetivo / suma(grupo)
        for p in grupo:
            for ln in p["lineas"]:
                ln["precio"] = q2(ln["precio"] * f)
                ln["neto"] = q2(D(ln["qty"]) * ln["precio"] * (1 - D(ln["desc"]) / 100))
        mayor = max((ln for p in grupo if validos(p) for ln in p["lineas"]), key=lambda ln: ln["neto"])
        mayor["neto"] += objetivo - suma(grupo)
        resultado[f"2026-nov-01dic-{'digital' if dig else 'tradicional'}"] = (objetivo, f)
    return resultado


# ---------------------------------------------------------------------------
# 4. Escritura de archivos de origen
# ---------------------------------------------------------------------------
def write_csv(nombre, cabecera, filas):
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    with open(RAW_DIR / nombre, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cabecera)
        w.writerows(filas)
    print(f"  {nombre:<28} {len(filas):>9,} filas")


def ruc_sucio(ruc: str) -> str:
    r = random.random()
    if r < 0.04:
        return f" {ruc[:2]}-{ruc[2:]}"
    if r < 0.08:
        return f"{ruc} "
    return ruc


def escribir(clientes, pedidos):
    # --- SAP: catalogos
    write_csv("sap_t005u.csv", ["LAND1", "BLAND", "BEZEI"], [("PE", r[0], r[1]) for r in REGIONES])
    write_csv("sap_t016t.csv", ["BRSCH", "BRTXT"], [(k, v[0]) for k, v in SEGMENTOS.items()])
    # --- SAP: maestro de clientes (nombres a veces en MAYUSCULAS y con espacios)
    filas = []
    for c in clientes:
        nombre = c["nombre"].upper() if random.random() < 0.3 else c["nombre"]
        if random.random() < 0.1:
            nombre = f"  {nombre}  "
        filas.append((c["kunnr"], nombre, c["ruc"], "PE", c["regio"], c["seg"], c["alta"].strftime("%Y%m%d")))
    write_csv("sap_kna1.csv", ["KUNNR", "NAME1", "STCD1", "LAND1", "REGIO", "BRSCH", "ERDAT"], filas)
    # --- MDM: maestro de productos
    write_csv("mdm_productos.csv",
              ["product_code", "description", "category", "brand", "packaging", "base_uom", "conversion_factor", "sales_uom"],
              [(f"{p[0]:018d}", p[1], p[2], p[3], p[4], p[5], p[6], p[7]) for p in PRODUCTOS])

    # --- Pedidos SAP (VBAK / VBAP) e Insuma (orders / items)
    vbak, vbap, ins_orders, ins_items = [], [], [], []
    users = {}
    n_sap, n_ins = 0, 0
    gbstk = {"ENTREGADO": ("C", ""), "EN_DESPACHO": ("B", ""), "PENDIENTE": ("A", ""), "ANULADO": ("A", "C")}
    ins_status = {"ENTREGADO": "delivered", "EN_DESPACHO": "shipped", "PENDIENTE": "pending_payment", "ANULADO": "cancelled"}
    for p in pedidos:
        c = p["cliente"]
        if p["canal"] == "INSUMA":
            n_ins += 1
            if c["kunnr"] not in users:
                uid = f"USR-{len(users) + 1:06d}"
                razon = c["nombre"].lower() if random.random() < 0.5 else c["nombre"]
                reg = max(date(2021, 3, 1), c["alta"]) + timedelta(days=random.randint(0, 60))
                users[c["kunnr"]] = (uid, ruc_sucio(c["ruc"]), razon, reg.isoformat())
            uid = users[c["kunnr"]][0]
            oid = f"INS-{p['fecha'].year}-{n_ins:07d}"
            # hora local de Lima -> se exporta en UTC (las compras nocturnas cambian de dia en UTC)
            hora = random.choices([random.randint(7, 18), random.randint(19, 23)], [0.85, 0.15])[0]
            local = datetime(p["fecha"].year, p["fecha"].month, p["fecha"].day, hora, random.randint(0, 59), random.randint(0, 59), tzinfo=LIMA)
            created = local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            total = sum(ln["neto"] for ln in p["lineas"])
            row = (oid, uid, created, p["entrega"].isoformat(), ins_status[p["estado"]], f"{total:.2f}")
            items = [(oid, str(ln["prod"][0]), ln["qty"], f"{ln['precio']:.2f}", ln["desc"], f"{ln['neto']:.2f}") for ln in p["lineas"]]
            ins_orders.append(row)
            ins_items.extend(items)
            if random.random() < 0.008:          # duplicado en la exportacion
                ins_orders.append(row)
                ins_items.extend(items)
        else:
            n_sap += 1
            vbeln = f"{5000000 + n_sap:010d}"
            g, a = gbstk[p["estado"]]
            vbak.append((vbeln, "ZB2B", p["fecha"].strftime("%Y%m%d"), p["entrega"].strftime("%Y%m%d"),
                         c["kunnr"], p["canal"], g, a, "PEN"))
            for i, ln in enumerate(p["lineas"], start=1):
                vbap.append((vbeln, f"{i * 10:06d}", f"{ln['prod'][0]:018d}", ln["qty"], ln["prod"][7], f"{ln['neto']:.2f}"))

    # pedidos de Insuma de usuarios sin cliente en SAP (deben ir a rechazos)
    for k in range(25):
        uid = f"USR-9{k:05d}"
        users[f"X{k}"] = (uid, "20" + "".join(random.choice("0123456789") for _ in range(9)), "negocio sin registro sac", "2026-08-01")
        oid = f"INS-2026-9{k:06d}"
        f = date(2026, 8, 1) + timedelta(days=random.randint(0, 80))
        ins_orders.append((oid, uid, f"{f.isoformat()}T15:00:00Z", (f + timedelta(days=2)).isoformat(), "delivered", "450.00"))
        ins_items.append((oid, "100101", 3, "150.00", 0, "450.00"))

    write_csv("sap_vbak.csv", ["VBELN", "AUART", "AUDAT", "VDATU", "KUNNR", "VTWEG", "GBSTK", "ABSTK", "WAERK"], vbak)
    write_csv("sap_vbap.csv", ["VBELN", "POSNR", "MATNR", "KWMENG", "VRKME", "NETWR"], vbap)
    write_csv("insuma_users.csv", ["user_id", "ruc", "business_name", "registered_at"], list(users.values()))
    write_csv("insuma_orders.csv", ["order_id", "user_id", "created_at", "delivery_date", "status", "total_amount"], ins_orders)
    write_csv("insuma_order_items.csv", ["order_id", "sku", "quantity", "unit_price", "discount_pct", "line_total"], ins_items)


def main():
    print("Generando datos simulados (semilla", SEED, ")")
    clientes = generar_clientes()
    pedidos = generar_pedidos(clientes)
    # con el corte al 01/12/2026, los pedidos de fines de octubre ya se entregaron
    for p in pedidos:
        if p["estado"] == "EN_DESPACHO" and p["fecha"].year == 2026:
            p["estado"] = "ENTREGADO"
    extension, rnd_ext = generar_pedidos_extension(clientes)
    calcular_montos(pedidos)
    obj = calibrar(pedidos)
    calcular_montos(extension, rnd_ext)
    obj.update(calibrar_extension(pedidos, extension))
    escribir(clientes, pedidos + extension)   # la extension va despues: fechas posteriores al 31/10/2026
    print("\nObjetivos calibrados (solo pedidos validos):")
    for k, (v, f) in sorted(obj.items()):
        print(f"  {k:<18} S/ {v:>18,.2f}   (factor {f:.4f})")


if __name__ == "__main__":
    main()
