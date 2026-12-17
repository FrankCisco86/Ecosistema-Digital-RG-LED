# -*- coding: utf-8 -*-
"""RG Led · Punto de venta e inventario — aplicación de escritorio (Tkinter).

Ventana nativa de Windows, sin navegador. Se conecta directo a la base de datos
PostgreSQL "rg_led". No necesita servidor ni internet, salvo para instalar las
librerías la primera vez.
"""
import csv
import json
import os
import tkinter as tk
import unicodedata
from decimal import Decimal, InvalidOperation
from tkinter import messagebox, filedialog, simpledialog
from tkinter import ttk

import psycopg
from psycopg.rows import dict_row

BASE = os.path.dirname(os.path.abspath(__file__))
UNIDADES = ("pza", "par", "juego", "rollo", "tira")
PZS = {"pza": 1, "par": 2, "juego": 2, "rollo": 1, "tira": 20}
TIPO_MOV = {"entrada": "Entrada", "salida": "Salida", "conteo": "Conteo"}
METODOS = {"efectivo": "Efectivo", "tarjeta": "Tarjeta", "transferencia": "Transferencia"}
PLACEHOLDER_PASSWORD = "ESCRIBE_AQUI_TU_CONTRASEÑA"
SONIDO_SEGUNDOS = 4   # cuánto suena el audio al entrar (el archivo completo dura 20 s)

# Paleta tomada del logo de RG Led
COLOR_NEGRO = "#03040a"      # fondo del logo
COLOR_FONDO = "#060a1f"      # fondo general (azul casi negro)
COLOR_PANEL = "#0b1550"      # paneles y barras
COLOR_PANEL2 = "#101f6e"     # campos de captura / filas alternas
COLOR_AZUL = "#1636e8"       # azul eléctrico del aro
COLOR_CIAN = "#19b8ff"       # brillo cian
COLOR_BLANCO = "#f2f7ff"     # aro blanco / texto
COLOR_PLATA = "#aeb8d8"      # cromo de las letras
COLOR_AMBAR = "#ffb81c"      # intermitentes del logo
COLOR_OK = "#3fd8ff"
COLOR_LOW = "#ffb81c"
COLOR_MUTED = "#8c99c9"
COLOR_INK = "#050a2e"
COLOR_BOARD = COLOR_FONDO

MIGRACION = """
CREATE TABLE IF NOT EXISTS movimientos (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    variante_codigo    varchar(9) NOT NULL REFERENCES variantes(codigo) ON UPDATE CASCADE,
    tipo               text    NOT NULL CHECK (tipo IN ('entrada', 'salida', 'conteo')),
    cantidad           integer NOT NULL CHECK (cantidad >= 0),
    existencias_antes  integer,
    existencias_despues integer NOT NULL CHECK (existencias_despues >= 0),
    nota               text,
    creado_en          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_mov_variante ON movimientos (variante_codigo, id DESC);
CREATE INDEX IF NOT EXISTS idx_mov_fecha ON movimientos (id DESC);
"""

MIGRACION_POS = """
CREATE TABLE IF NOT EXISTS clientes (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre    text NOT NULL,
    telefono  text,
    notas     text,
    activo    boolean NOT NULL DEFAULT true,
    creado_en timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS ventas (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    cliente_id   bigint REFERENCES clientes(id),
    metodo_pago  text NOT NULL CHECK (metodo_pago IN ('efectivo', 'tarjeta', 'transferencia')),
    total        numeric(10,2) NOT NULL CHECK (total >= 0),
    nota         text,
    creado_en    timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS venta_items (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    venta_id         bigint NOT NULL REFERENCES ventas(id) ON DELETE CASCADE,
    variante_codigo  varchar(9) NOT NULL REFERENCES variantes(codigo),
    cantidad         integer NOT NULL CHECK (cantidad > 0),
    piezas           integer NOT NULL CHECK (piezas > 0),
    precio_unitario  numeric(10,2) NOT NULL CHECK (precio_unitario >= 0),
    subtotal         numeric(10,2) NOT NULL CHECK (subtotal >= 0)
);
CREATE INDEX IF NOT EXISTS idx_venta_items_venta ON venta_items(venta_id);
CREATE INDEX IF NOT EXISTS idx_ventas_fecha ON ventas(id DESC);
CREATE TABLE IF NOT EXISTS proveedores (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre    text NOT NULL,
    telefono  text,
    notas     text,
    activo    boolean NOT NULL DEFAULT true,
    creado_en timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS compras (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    proveedor_id  bigint REFERENCES proveedores(id),
    total         numeric(10,2) NOT NULL CHECK (total >= 0),
    nota          text,
    creado_en     timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS compra_items (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    compra_id        bigint NOT NULL REFERENCES compras(id) ON DELETE CASCADE,
    variante_codigo  varchar(9) NOT NULL REFERENCES variantes(codigo),
    piezas           integer NOT NULL CHECK (piezas > 0),
    costo_unitario   numeric(10,2) NOT NULL CHECK (costo_unitario >= 0),
    subtotal         numeric(10,2) NOT NULL CHECK (subtotal >= 0)
);
CREATE INDEX IF NOT EXISTS idx_compra_items_compra ON compra_items(compra_id);
CREATE INDEX IF NOT EXISTS idx_compras_fecha ON compras(id DESC);
"""


class ErrorApp(Exception):
    """Error pensado para mostrarse tal cual en un mensaje al usuario."""


# ------------------------------------------------------------------ conexión y utilidades
def leer_config():
    with open(os.path.join(BASE, "config.json"), encoding="utf-8") as f:
        return json.load(f)


def get_conn():
    c = leer_config()
    return psycopg.connect(
        host=c.get("host", "localhost"), port=c.get("port", 5432), dbname=c.get("dbname", "rg_led"),
        user=c.get("user", "postgres"), password=c.get("password", ""), connect_timeout=5, row_factory=dict_row,
    )


def preparar_bd():
    with get_conn() as conn:
        faltan = [t for t in ("categorias", "subcategorias", "productos", "variantes")
                  if not conn.execute("SELECT to_regclass(%s)::text AS r", (f"public.{t}",)).fetchone()["r"]]
        if faltan:
            raise ErrorApp("Faltan tablas del catálogo: " + ", ".join(faltan) +
                            ".\nEjecuta primero base_de_datos\\rg_led_postgres.sql en la base rg_led.")
        conn.execute(MIGRACION)
        conn.execute(MIGRACION_POS)


def norm(s):
    s = unicodedata.normalize("NFD", str(s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def sql_norm(col):
    return f"lower(translate({col}, 'áéíóúüñÁÉÍÓÚÜÑ', 'aeiouunAEIOUUN'))"


def money(n):
    return f"${n:,.2f}" if n is not None else "—"


def a_decimal(texto, campo, minimo=0):
    texto = (texto or "").strip().replace(",", "")
    if not texto:
        raise ErrorApp(f"Falta capturar: {campo}.")
    try:
        n = Decimal(texto)
    except InvalidOperation:
        raise ErrorApp(f"{campo} debe ser un número.")
    if n < minimo:
        raise ErrorApp(f"{campo} no puede ser menor que {minimo}.")
    return n


def a_entero(texto, campo, minimo=0):
    texto = (texto or "").strip()
    if not texto:
        raise ErrorApp(f"Falta capturar: {campo}.")
    try:
        n = int(texto)
    except ValueError:
        raise ErrorApp(f"{campo} debe ser un número entero.")
    if n < minimo:
        raise ErrorApp(f"{campo} no puede ser menor que {minimo}.")
    return n


# ------------------------------------------------------------------ lógica de datos (una función = una operación)
def listar_categorias():
    with get_conn() as conn:
        cats = conn.execute("SELECT id, nombre, prefijo FROM categorias ORDER BY id").fetchall()
        subs = conn.execute("SELECT id, categoria_id, nombre FROM subcategorias ORDER BY id").fetchall()
    for c in cats:
        c["prefijo"] = c["prefijo"].strip()
        c["subcategorias"] = [s for s in subs if s["categoria_id"] == c["id"]]
    return cats


def listar_inventario(q="", categoria="", estado=""):
    where, params = [], []
    if q:
        cols = ["nombre", "item", "colores_variantes", "subcategoria", "categoria"]
        where.append("(" + " OR ".join(f"{sql_norm(c)} LIKE %s" for c in cols) + ")")
        params += [f"%{norm(q)}%"] * len(cols)
    if categoria:
        where.append("categoria = %s"); params.append(categoria)
    if estado:
        where.append("estado = %s"); params.append(estado)
    sql = "SELECT * FROM v_inventario"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY (SELECT c.id FROM categorias c WHERE c.nombre = v_inventario.categoria), item"
    with get_conn() as conn:
        return conn.execute(sql, params).fetchall()


def resumen_general():
    with get_conn() as conn:
        return conn.execute("""
            SELECT count(*) AS modelos, COALESCE(sum(existencias), 0)::int AS piezas,
                   count(*) FILTER (WHERE estado = 'Reordenar')  AS reordenar,
                   count(*) FILTER (WHERE estado = 'Sin conteo') AS sin_conteo,
                   count(*) FILTER (WHERE estado = 'OK')         AS ok
            FROM v_inventario""").fetchone()


def resumen_categorias():
    with get_conn() as conn:
        return conn.execute("""
            SELECT categoria, subcategoria, modelos, existencias, modelos_por_reordenar FROM v_resumen_categorias r
            ORDER BY (SELECT c.id FROM categorias c WHERE c.nombre = r.categoria),
                     (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id
                      WHERE c.nombre = r.categoria AND s.nombre = r.subcategoria)""").fetchall()


def detalle_producto(item):
    with get_conn() as conn:
        p = conn.execute("""
            SELECT p.item, p.nombre, c.nombre AS categoria, s.nombre AS subcategoria, s.id AS subcategoria_id,
                   p.descripcion, p.base_socket, p.num_leds, p.caracteristica, p.medida, p.voltaje, p.unidad_venta,
                   p.piezas_por_unidad, p.precio_venta, p.precio_mayoreo, p.costo, p.stock_minimo,
                   p.pagina_catalogo, p.notas, p.activo
            FROM productos p JOIN subcategorias s ON s.id = p.subcategoria_id JOIN categorias c ON c.id = s.categoria_id
            WHERE p.item = %s""", (item,)).fetchone()
        if not p:
            raise ErrorApp("Producto no encontrado.")
        p["variantes"] = conn.execute("""SELECT codigo, variante, codigo_barras, codigo_barras_proveedor, existencias
                                         FROM variantes WHERE item = %s ORDER BY codigo""", (item,)).fetchall()
    return p


def buscar_por_codigo(codigo):
    with get_conn() as conn:
        v = conn.execute("""
            SELECT v.codigo, v.item, p.nombre, v.variante, v.codigo_barras, v.existencias,
                   p.precio_venta, p.unidad_venta, p.piezas_por_unidad
            FROM variantes v JOIN productos p ON p.item = v.item
            WHERE p.activo AND (v.codigo_barras = %s OR v.codigo_barras_proveedor = %s OR v.codigo = upper(%s))
            LIMIT 1""", (codigo, codigo, codigo)).fetchone()
    if not v:
        raise ErrorApp(f"El código {codigo} no está registrado.")
    return v


def registrar_movimiento(codigo, tipo, cantidad, nota=None):
    with get_conn() as conn:
        v = conn.execute("""SELECT v.codigo, v.existencias FROM variantes v JOIN productos p ON p.item = v.item
                            WHERE v.codigo = %s AND p.activo FOR UPDATE OF v""", (codigo,)).fetchone()
        if not v:
            raise ErrorApp("Variante no encontrada, o el producto está dado de baja.")
        antes = v["existencias"]; base = antes or 0
        if tipo == "entrada":
            despues = base + cantidad
        elif tipo == "salida":
            if cantidad > base:
                raise ErrorApp(f"No hay suficientes piezas: hay {base} y la salida es de {cantidad}.")
            despues = base - cantidad
        else:
            despues = cantidad
        conn.execute("UPDATE variantes SET existencias = %s WHERE codigo = %s", (despues, codigo))
        conn.execute("""INSERT INTO movimientos (variante_codigo, tipo, cantidad, existencias_antes,
                        existencias_despues, nota) VALUES (%s, %s, %s, %s, %s, %s)""",
                     (codigo, tipo, cantidad, antes, despues, nota))
    return despues


def listar_movimientos(tipo="", limite=200):
    where, params = "", []
    if tipo:
        where, params = "WHERE m.tipo = %s", [tipo]
    with get_conn() as conn:
        return conn.execute(f"""
            SELECT m.id, m.creado_en, m.tipo, m.cantidad, m.existencias_antes, m.existencias_despues, m.nota,
                   m.variante_codigo, v.variante, p.item, p.nombre
            FROM movimientos m JOIN variantes v ON v.codigo = m.variante_codigo JOIN productos p ON p.item = v.item
            {where} ORDER BY m.id DESC LIMIT %s""", params + [limite]).fetchall()


def alta_producto(subcategoria_id, campos, variantes):
    with get_conn() as conn:
        s = conn.execute("""SELECT c.prefijo FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id
                            WHERE s.id = %s""", (subcategoria_id,)).fetchone()
        if not s:
            raise ErrorApp("La subcategoría no existe.")
        pref = s["prefijo"].strip()
        n = conn.execute("SELECT COALESCE(max(substr(item, 5)::int), 0) + 1 AS n FROM productos WHERE item LIKE %s",
                         (pref + "-%",)).fetchone()["n"]
        if n > 99:
            raise ErrorApp("Esta categoría ya llegó a 99 productos.")
        item = f"{pref}-{n:02d}"
        cols = ["item", "subcategoria_id"] + list(campos)
        conn.execute(f"INSERT INTO productos ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})",
                     [item, subcategoria_id] + list(campos.values()))
        vistos, unicas = set(), []
        for v in variantes:
            v = (v or "").strip()
            if v and norm(v) not in vistos:
                vistos.add(norm(v)); unicas.append(v)
        for i, v in enumerate(unicas or ["Único"], 1):
            conn.execute("INSERT INTO variantes (codigo, item, variante) VALUES (%s, %s, %s)",
                         (f"{item}-{i:02d}", item, v))
    return item


def editar_producto(item, campos):
    if not campos:
        return
    sets = ", ".join(f"{k} = %s" for k in campos)
    with get_conn() as conn:
        r = conn.execute(f"UPDATE productos SET {sets} WHERE item = %s RETURNING item",
                         list(campos.values()) + [item]).fetchone()
    if not r:
        raise ErrorApp("Producto no encontrado.")


def cambiar_activo_producto(item, activo):
    with get_conn() as conn:
        r = conn.execute("UPDATE productos SET activo = %s WHERE item = %s RETURNING item", (activo, item)).fetchone()
    if not r:
        raise ErrorApp("Producto no encontrado.")


def agregar_variante(item, nombre):
    with get_conn() as conn:
        if not conn.execute("SELECT 1 FROM productos WHERE item = %s", (item,)).fetchone():
            raise ErrorApp("Producto no encontrado.")
        if conn.execute("SELECT 1 FROM variantes WHERE item = %s AND lower(variante) = lower(%s)",
                        (item, nombre)).fetchone():
            raise ErrorApp("Esa variante ya existe en este producto.")
        n = conn.execute("SELECT COALESCE(max(substr(codigo, 8)::int), 0) + 1 AS n FROM variantes WHERE item = %s",
                         (item,)).fetchone()["n"]
        codigo = f"{item}-{n:02d}"
        conn.execute("INSERT INTO variantes (codigo, item, variante) VALUES (%s, %s, %s)", (codigo, item, nombre))
    return codigo


def listar_pos_productos(q="", categoria=""):
    where, params = ["p.activo"], []
    if q:
        cols = ["p.nombre", "p.item", "v.variante"]
        where.append("(" + " OR ".join(f"{sql_norm(c)} LIKE %s" for c in cols) + ")")
        params += [f"%{norm(q)}%"] * len(cols)
    if categoria:
        where.append("c.nombre = %s"); params.append(categoria)
    with get_conn() as conn:
        return conn.execute(f"""
            SELECT v.codigo, v.codigo_barras, p.item, p.nombre, c.nombre AS categoria, v.variante,
                   p.unidad_venta, p.piezas_por_unidad, p.precio_venta, v.existencias
            FROM variantes v JOIN productos p ON p.item = v.item
            JOIN subcategorias s ON s.id = p.subcategoria_id JOIN categorias c ON c.id = s.categoria_id
            WHERE {' AND '.join(where)} ORDER BY c.id, p.item, v.codigo""", params).fetchall()


def listar_clientes(q=""):
    with get_conn() as conn:
        if q:
            return conn.execute(f"""SELECT id, nombre, telefono, notas FROM clientes
                WHERE activo AND {sql_norm('nombre')} LIKE %s ORDER BY nombre""", (f"%{norm(q)}%",)).fetchall()
        return conn.execute("SELECT id, nombre, telefono, notas FROM clientes WHERE activo ORDER BY nombre").fetchall()


def agregar_cliente(nombre, telefono=None, notas=None):
    if not nombre or not nombre.strip():
        raise ErrorApp("El nombre del cliente es obligatorio.")
    with get_conn() as conn:
        return conn.execute("""INSERT INTO clientes (nombre, telefono, notas) VALUES (%s, %s, %s)
                               RETURNING id, nombre, telefono, notas""", (nombre.strip(), telefono, notas)).fetchone()


def listar_proveedores(q=""):
    with get_conn() as conn:
        if q:
            return conn.execute(f"""SELECT id, nombre, telefono, notas FROM proveedores
                WHERE activo AND {sql_norm('nombre')} LIKE %s ORDER BY nombre""", (f"%{norm(q)}%",)).fetchall()
        return conn.execute("SELECT id, nombre, telefono, notas FROM proveedores WHERE activo ORDER BY nombre").fetchall()


def agregar_proveedor(nombre, telefono=None, notas=None):
    if not nombre or not nombre.strip():
        raise ErrorApp("El nombre del proveedor es obligatorio.")
    with get_conn() as conn:
        return conn.execute("""INSERT INTO proveedores (nombre, telefono, notas) VALUES (%s, %s, %s)
                               RETURNING id, nombre, telefono, notas""", (nombre.strip(), telefono, notas)).fetchone()


def registrar_venta(cliente_id, metodo_pago, items, nota=None):
    """items: lista de {'codigo', 'cantidad'} en unidades de venta (pza, par, etc.)."""
    if metodo_pago not in METODOS:
        raise ErrorApp("Elige una forma de pago válida.")
    if not items:
        raise ErrorApp("Agrega al menos un producto a la venta.")
    fusion = {}
    for it in items:
        fusion[it["codigo"]] = fusion.get(it["codigo"], 0) + it["cantidad"]
    with get_conn() as conn:
        if cliente_id and not conn.execute("SELECT 1 FROM clientes WHERE id = %s", (cliente_id,)).fetchone():
            raise ErrorApp("El cliente no existe.")
        prep, total = [], Decimal("0")
        for cod, cant in fusion.items():
            v = conn.execute("""
                SELECT v.codigo, v.existencias, p.nombre, v.variante, p.precio_venta, p.piezas_por_unidad
                FROM variantes v JOIN productos p ON p.item = v.item
                WHERE v.codigo = %s AND p.activo FOR UPDATE OF v""", (cod,)).fetchone()
            if not v:
                raise ErrorApp(f"El producto {cod} no existe o está dado de baja.")
            piezas = cant * v["piezas_por_unidad"]
            disp = v["existencias"] or 0
            if piezas > disp:
                raise ErrorApp(f"No hay suficientes piezas de {v['nombre']} ({v['variante']}): hay {disp}, se piden {piezas}.")
            subtotal = (v["precio_venta"] * cant).quantize(Decimal("0.01"))
            total += subtotal
            prep.append(dict(codigo=cod, cantidad=cant, piezas=piezas, precio=v["precio_venta"], subtotal=subtotal,
                             existencias=disp))
        venta = conn.execute("""INSERT INTO ventas (cliente_id, metodo_pago, total, nota) VALUES (%s, %s, %s, %s)
                                RETURNING id, creado_en""", (cliente_id, metodo_pago, total, nota)).fetchone()
        for it in prep:
            conn.execute("""INSERT INTO venta_items (venta_id, variante_codigo, cantidad, piezas, precio_unitario, subtotal)
                            VALUES (%s, %s, %s, %s, %s, %s)""",
                         (venta["id"], it["codigo"], it["cantidad"], it["piezas"], it["precio"], it["subtotal"]))
            despues = it["existencias"] - it["piezas"]
            conn.execute("UPDATE variantes SET existencias = %s WHERE codigo = %s", (despues, it["codigo"]))
            conn.execute("""INSERT INTO movimientos (variante_codigo, tipo, cantidad, existencias_antes,
                            existencias_despues, nota) VALUES (%s, 'salida', %s, %s, %s, %s)""",
                         (it["codigo"], it["piezas"], it["existencias"], despues, f"Venta #{venta['id']}"))
    return venta["id"], total


def listar_ventas(limite=150):
    with get_conn() as conn:
        return conn.execute("""SELECT v.id, v.creado_en, v.metodo_pago, v.total, v.nota, c.nombre AS cliente
                               FROM ventas v LEFT JOIN clientes c ON c.id = v.cliente_id
                               ORDER BY v.id DESC LIMIT %s""", (limite,)).fetchall()


def registrar_compra(proveedor_id, items, nota=None):
    """items: lista de {'codigo', 'piezas', 'costo'} en piezas sueltas."""
    if not items:
        raise ErrorApp("Agrega al menos un producto a la compra.")
    fusion = {}
    for it in items:
        cod, piezas, costo = it["codigo"], it["piezas"], Decimal(str(it["costo"]))
        if cod in fusion:
            fusion[cod] = (fusion[cod][0] + piezas, fusion[cod][1] + piezas * costo)
        else:
            fusion[cod] = (piezas, piezas * costo)
    with get_conn() as conn:
        if proveedor_id and not conn.execute("SELECT 1 FROM proveedores WHERE id = %s", (proveedor_id,)).fetchone():
            raise ErrorApp("El proveedor no existe.")
        prep, total = [], Decimal("0")
        for cod, (piezas, costo_total) in fusion.items():
            costo = (costo_total / piezas).quantize(Decimal("0.01"))
            v = conn.execute("""SELECT v.codigo, v.existencias, p.nombre FROM variantes v JOIN productos p ON p.item = v.item
                                WHERE v.codigo = %s FOR UPDATE OF v""", (cod,)).fetchone()
            if not v:
                raise ErrorApp(f"El producto {cod} no existe.")
            subtotal = (costo * piezas).quantize(Decimal("0.01"))
            total += subtotal
            prep.append(dict(codigo=cod, piezas=piezas, costo=costo, subtotal=subtotal, existencias=v["existencias"] or 0))
        compra = conn.execute("""INSERT INTO compras (proveedor_id, total, nota) VALUES (%s, %s, %s)
                                 RETURNING id, creado_en""", (proveedor_id, total, nota)).fetchone()
        for it in prep:
            conn.execute("""INSERT INTO compra_items (compra_id, variante_codigo, piezas, costo_unitario, subtotal)
                            VALUES (%s, %s, %s, %s, %s)""",
                         (compra["id"], it["codigo"], it["piezas"], it["costo"], it["subtotal"]))
            despues = it["existencias"] + it["piezas"]
            conn.execute("UPDATE variantes SET existencias = %s WHERE codigo = %s", (despues, it["codigo"]))
            conn.execute("""INSERT INTO movimientos (variante_codigo, tipo, cantidad, existencias_antes,
                            existencias_despues, nota) VALUES (%s, 'entrada', %s, %s, %s, %s)""",
                         (it["codigo"], it["piezas"], it["existencias"], despues, f"Compra #{compra['id']}"))
    return compra["id"], total


def listar_compras(limite=150):
    with get_conn() as conn:
        return conn.execute("""SELECT co.id, co.creado_en, co.total, co.nota, pr.nombre AS proveedor
                               FROM compras co LEFT JOIN proveedores pr ON pr.id = co.proveedor_id
                               ORDER BY co.id DESC LIMIT %s""", (limite,)).fetchall()


def obtener_reportes(dias=30):
    with get_conn() as conn:
        hoy = conn.execute("SELECT COALESCE(sum(total), 0) AS ingresos, count(*) AS ventas FROM ventas "
                           "WHERE creado_en::date = current_date").fetchone()
        rango = conn.execute("SELECT COALESCE(sum(total), 0) AS ingresos, count(*) AS ventas FROM ventas "
                             "WHERE creado_en >= now() - (%s || ' days')::interval", (dias,)).fetchone()
        gastos = conn.execute("SELECT COALESCE(sum(total), 0) AS gastos FROM compras "
                              "WHERE creado_en >= now() - (%s || ' days')::interval", (dias,)).fetchone()
        top = conn.execute("""
            SELECT p.item, p.nombre, sum(vi.cantidad) AS unidades, sum(vi.subtotal) AS ingresos
            FROM venta_items vi JOIN ventas v ON v.id = vi.venta_id JOIN variantes vv ON vv.codigo = vi.variante_codigo
            JOIN productos p ON p.item = vv.item WHERE v.creado_en >= now() - (%s || ' days')::interval
            GROUP BY p.item, p.nombre ORDER BY ingresos DESC LIMIT 10""", (dias,)).fetchall()
    return dict(hoy=hoy, rango=rango, gastos=gastos["gastos"], top=top)


# ==================================================================  interfaz gráfica
def aplicar_tema(raiz):
    """Pinta toda la interfaz con los colores del logo (azul eléctrico, cian, blanco, negro y ámbar)."""
    st = ttk.Style(raiz)
    try:
        st.theme_use("clam")
    except tk.TclError:
        pass
    F = "Segoe UI"
    st.configure(".", background=COLOR_FONDO, foreground=COLOR_BLANCO, fieldbackground=COLOR_PANEL2,
                 bordercolor=COLOR_AZUL, lightcolor=COLOR_PANEL, darkcolor=COLOR_PANEL,
                 troughcolor=COLOR_NEGRO, focuscolor=COLOR_CIAN, insertcolor=COLOR_BLANCO,
                 selectbackground=COLOR_AZUL, selectforeground=COLOR_BLANCO, font=(F, 10))
    st.configure("TFrame", background=COLOR_FONDO)
    st.configure("TLabel", background=COLOR_FONDO, foreground=COLOR_BLANCO)
    st.configure("TLabelframe", background=COLOR_FONDO, bordercolor=COLOR_AZUL)
    st.configure("TLabelframe.Label", background=COLOR_FONDO, foreground=COLOR_CIAN, font=(F, 10, "bold"))
    st.configure("TSeparator", background=COLOR_AZUL)
    st.configure("TButton", background=COLOR_AZUL, foreground=COLOR_BLANCO, bordercolor=COLOR_CIAN,
                 padding=(10, 5), font=(F, 10, "bold"), relief="flat")
    st.map("TButton", background=[("pressed", COLOR_CIAN), ("active", "#2a52ff"), ("disabled", COLOR_PANEL)],
           foreground=[("disabled", COLOR_MUTED)])
    st.configure("Cobrar.TButton", background=COLOR_AMBAR, foreground=COLOR_NEGRO, bordercolor=COLOR_BLANCO,
                 font=(F, 11, "bold"))
    st.map("Cobrar.TButton", background=[("pressed", "#e09a00"), ("active", "#ffd05a")])
    st.configure("Inicio.TButton", background=COLOR_PANEL, foreground=COLOR_CIAN, bordercolor=COLOR_CIAN)
    st.map("Inicio.TButton", background=[("active", COLOR_AZUL)], foreground=[("active", COLOR_BLANCO)])
    st.configure("TEntry", fieldbackground=COLOR_PANEL2, foreground=COLOR_BLANCO, bordercolor=COLOR_AZUL,
                 insertcolor=COLOR_BLANCO, padding=4)
    st.map("TEntry", bordercolor=[("focus", COLOR_CIAN)])
    st.configure("TCombobox", fieldbackground=COLOR_PANEL2, background=COLOR_AZUL, foreground=COLOR_BLANCO,
                 arrowcolor=COLOR_BLANCO, bordercolor=COLOR_AZUL, padding=4)
    st.map("TCombobox", fieldbackground=[("readonly", COLOR_PANEL2)], foreground=[("readonly", COLOR_BLANCO)],
           background=[("active", "#2a52ff")], bordercolor=[("focus", COLOR_CIAN)])
    st.configure("TRadiobutton", background=COLOR_FONDO, foreground=COLOR_BLANCO, indicatorcolor=COLOR_PANEL2)
    st.map("TRadiobutton", background=[("active", COLOR_FONDO)], indicatorcolor=[("selected", COLOR_CIAN)])
    st.configure("TCheckbutton", background=COLOR_FONDO, foreground=COLOR_BLANCO, indicatorcolor=COLOR_PANEL2)
    st.map("TCheckbutton", background=[("active", COLOR_FONDO)], indicatorcolor=[("selected", COLOR_CIAN)])
    st.configure("TScrollbar", background=COLOR_AZUL, troughcolor=COLOR_NEGRO, bordercolor=COLOR_PANEL,
                 arrowcolor=COLOR_BLANCO)
    st.map("TScrollbar", background=[("active", COLOR_CIAN)])
    st.configure("Treeview", background=COLOR_PANEL, fieldbackground=COLOR_PANEL, foreground=COLOR_BLANCO,
                 bordercolor=COLOR_AZUL, rowheight=26, font=(F, 10))
    st.map("Treeview", background=[("selected", COLOR_AZUL)], foreground=[("selected", COLOR_BLANCO)])
    st.configure("Treeview.Heading", background=COLOR_NEGRO, foreground=COLOR_CIAN, relief="flat",
                 bordercolor=COLOR_AZUL, font=(F, 10, "bold"), padding=(6, 5))
    st.map("Treeview.Heading", background=[("active", COLOR_PANEL)])
    st.configure("TNotebook", background=COLOR_FONDO, bordercolor=COLOR_AZUL, tabmargins=(2, 4, 2, 0))
    st.configure("TNotebook.Tab", background=COLOR_PANEL, foreground=COLOR_PLATA, padding=(16, 8),
                 font=(F, 10, "bold"), bordercolor=COLOR_AZUL)
    st.map("TNotebook.Tab", background=[("selected", COLOR_AZUL), ("active", COLOR_PANEL2)],
           foreground=[("selected", COLOR_BLANCO), ("active", COLOR_BLANCO)])
    st.configure("Total.TLabel", font=(F, 20, "bold"), foreground=COLOR_CIAN)
    st.configure("Barra.TLabel", background=COLOR_NEGRO, foreground=COLOR_PLATA)
    st.configure("Titulo.TLabel", background=COLOR_NEGRO, foreground=COLOR_BLANCO, font=(F, 15, "bold"))
    st.configure("Sub.TLabel", background=COLOR_NEGRO, foreground=COLOR_CIAN, font=(F, 9))
    st.configure("Barra.TFrame", background=COLOR_NEGRO)
    # widgets clásicos de Tk (listas y cuadros de texto) y la lista desplegable de los combobox
    raiz.option_add("*Listbox.background", COLOR_PANEL2)
    raiz.option_add("*Listbox.foreground", COLOR_BLANCO)
    raiz.option_add("*Listbox.selectBackground", COLOR_AZUL)
    raiz.option_add("*Listbox.selectForeground", COLOR_BLANCO)
    raiz.option_add("*Listbox.highlightColor", COLOR_CIAN)
    raiz.option_add("*Listbox.borderWidth", 0)
    raiz.option_add("*Text.background", COLOR_PANEL2)
    raiz.option_add("*Text.foreground", COLOR_BLANCO)
    raiz.option_add("*Text.insertBackground", COLOR_BLANCO)
    raiz.option_add("*Text.selectBackground", COLOR_AZUL)
    raiz.option_add("*Text.highlightColor", COLOR_CIAN)
    raiz.option_add("*TCombobox*Listbox.background", COLOR_PANEL2)
    raiz.option_add("*TCombobox*Listbox.foreground", COLOR_BLANCO)
    raiz.option_add("*TCombobox*Listbox.selectBackground", COLOR_AZUL)
    raiz.option_add("*TCombobox*Listbox.selectForeground", COLOR_BLANCO)


# ------------------------------------------------------------------ sonido de inicio (sin librerías extra)
class Sonido:
    """Reproduce un mp3 con el reproductor integrado de Windows (MCI). Si algo falla, simplemente no suena."""
    def __init__(self, ruta):
        self.ruta, self.activo = ruta, False
        try:
            import ctypes
            self._mci = ctypes.windll.winmm.mciSendStringW
        except Exception:
            self._mci = None

    def _cmd(self, texto):
        try:
            self._mci(texto, None, 0, None)
        except Exception:
            pass

    def reproducir(self):
        if not self._mci or not os.path.exists(self.ruta):
            return
        self.detener()
        self._cmd(f'open "{self.ruta}" type mpegvideo alias rgsonido')
        self._cmd("play rgsonido")
        self.activo = True

    def detener(self):
        if self._mci and self.activo:
            self._cmd("stop rgsonido")
            self._cmd("close rgsonido")
        self.activo = False


class Dialogo(tk.Toplevel):
    """Base para ventanas emergentes: centradas, modales, con Escape para cerrar."""
    def __init__(self, master, titulo):
        super().__init__(master)
        self.title(titulo)
        self.configure(bg=COLOR_FONDO)
        self.transient(master)
        self.resizable(False, False)
        self.bind("<Escape>", lambda e: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        try:
            self.iconbitmap(os.path.join(BASE, "assets", "logo.ico"))
        except Exception:
            pass

    def centrar(self):
        self.update_idletasks()
        x = self.master.winfo_rootx() + (self.master.winfo_width() - self.winfo_width()) // 2
        y = self.master.winfo_rooty() + (self.master.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.grab_set()
        self.focus_set()


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("RG Led · Punto de venta e inventario")
        self.geometry("1180x720")
        self.minsize(980, 600)
        self.configure(bg=COLOR_NEGRO)
        self._estilo()
        self._icono_ventana()
        self.sonido = Sonido(os.path.join(BASE, "assets", "sonido_inicio.mp3"))
        self.protocol("WM_DELETE_WINDOW", self._cerrar)

        self.carrito = []          # [{codigo, nombre, variante, precio, unidad, pzs, existencias, cantidad}]
        self.cliente_venta = None  # {'id':..., 'nombre':...} o None

        # ---- programa principal (queda oculto detrás de la pantalla de inicio)
        self.principal = ttk.Frame(self)
        self.status = tk.StringVar(value="Conectando…")
        ttk.Label(self.principal, textvariable=self.status, anchor="w", padding=(10, 4),
                  style="Barra.TLabel").pack(side="bottom", fill="x")

        self._armar_encabezado()

        self.tabs = ttk.Notebook(self.principal)
        self.tabs.pack(fill="both", expand=True, padx=8, pady=8)
        self.tab_pos = ttk.Frame(self.tabs); self.tabs.add(self.tab_pos, text="Punto de venta")
        self.tab_inv = ttk.Frame(self.tabs); self.tabs.add(self.tab_inv, text="Inventario")
        self.tab_compras = ttk.Frame(self.tabs); self.tabs.add(self.tab_compras, text="Compras")
        self.tab_clientes = ttk.Frame(self.tabs); self.tabs.add(self.tab_clientes, text="Clientes")
        self.tab_reportes = ttk.Frame(self.tabs); self.tabs.add(self.tab_reportes, text="Reportes")
        self.tabs.bind("<<NotebookTabChanged>>", lambda e: self._refrescar_pestaña_actual())

        self.categorias = []
        self._armar_pos()
        self._armar_inventario()
        self._armar_compras()
        self._armar_clientes()
        self._armar_reportes()

        # ---- pantalla de inicio: el logo es el botón que abre el programa
        self.principal.pack(fill="both", expand=True)
        self._armar_inicio()

        self.after(50, self._inicio)

    # -------------------------------------------------- pantalla de inicio
    def _icono_ventana(self):
        try:
            self.iconbitmap(os.path.join(BASE, "assets", "logo.ico"))
        except Exception:
            try:
                self._icono = tk.PhotoImage(file=os.path.join(BASE, "assets", "logo_chico.png"))
                self.iconphoto(True, self._icono)
            except Exception:
                pass

    def _cargar_imagen(self, nombre):
        try:
            return tk.PhotoImage(file=os.path.join(BASE, "assets", nombre))
        except tk.TclError:
            return None

    def _armar_inicio(self):
        self.pantalla_inicio = tk.Frame(self, bg=COLOR_NEGRO)
        self.pantalla_inicio.place(x=0, y=0, relwidth=1, relheight=1)
        self.pantalla_inicio.lift()
        self._img_logo = self._cargar_imagen("logo.png")
        self._img_logo_hover = self._cargar_imagen("logo_hover.png")
        self._sobre_logo = False
        self._brillo = False

        centro = tk.Frame(self.pantalla_inicio, bg=COLOR_NEGRO)
        centro.place(relx=0.5, rely=0.5, anchor="center")
        if self._img_logo:
            self.btn_logo = tk.Label(centro, image=self._img_logo, bg=COLOR_NEGRO, bd=0, highlightthickness=0,
                                      cursor="hand2")
        else:   # si faltara la imagen, un botón de texto con los mismos colores
            self.btn_logo = tk.Label(centro, text="RG LED", font=("Segoe UI", 60, "bold"), fg=COLOR_CIAN,
                                      bg=COLOR_NEGRO, cursor="hand2")
        self.btn_logo.pack()
        self.lbl_entrar = tk.Label(centro, text="Toca el logo para entrar", font=("Segoe UI", 14, "bold"),
                                    fg=COLOR_CIAN, bg=COLOR_NEGRO, cursor="hand2")
        self.lbl_entrar.pack(pady=(10, 0))
        tk.Label(centro, text="Punto de venta e inventario", font=("Segoe UI", 10), fg=COLOR_MUTED,
                 bg=COLOR_NEGRO).pack(pady=(2, 0))
        for w in (self.btn_logo, self.lbl_entrar):
            w.bind("<Button-1>", lambda e: self._entrar())
            w.bind("<Enter>", lambda e: self._logo_sobre(True))
            w.bind("<Leave>", lambda e: self._logo_sobre(False))
        self.bind("<Return>", self._enter_inicio)
        self.after(900, self._pulso_inicio)

    def _enter_inicio(self, event=None):
        if self.pantalla_inicio.winfo_ismapped():
            self._entrar()

    def _logo_sobre(self, dentro):
        self._sobre_logo = dentro
        self._poner_brillo(dentro)

    def _poner_brillo(self, encendido):
        self._brillo = encendido
        if self._img_logo_hover and self._img_logo:
            self.btn_logo.configure(image=self._img_logo_hover if encendido else self._img_logo)
        self.lbl_entrar.configure(fg=COLOR_BLANCO if encendido else COLOR_CIAN)

    def _pulso_inicio(self):
        """Latido suave del logo mientras esperamos el clic."""
        if not self.pantalla_inicio.winfo_ismapped():
            return
        if not self._sobre_logo:
            self._poner_brillo(not self._brillo)
        self.after(900, self._pulso_inicio)

    def _entrar(self):
        self.sonido.reproducir()
        self.after(int(SONIDO_SEGUNDOS * 1000), self.sonido.detener)
        self.pantalla_inicio.place_forget()
        self.tabs.select(self.tab_pos)
        self.ent_pos_buscar.focus_set()

    def _volver_inicio(self):
        self._sobre_logo = False
        self._poner_brillo(False)
        self.pantalla_inicio.place(x=0, y=0, relwidth=1, relheight=1)
        self.pantalla_inicio.lift()
        self.after(900, self._pulso_inicio)

    def _cerrar(self):
        self.sonido.detener()
        self.destroy()

    def _armar_encabezado(self):
        barra = ttk.Frame(self.principal, style="Barra.TFrame")
        barra.pack(side="top", fill="x")
        self._img_chico = self._cargar_imagen("logo_chico.png")
        if self._img_chico:
            lg = tk.Label(barra, image=self._img_chico, bg=COLOR_NEGRO, bd=0, cursor="hand2")
            lg.pack(side="left", padx=(10, 8), pady=4)
            lg.bind("<Button-1>", lambda e: self._volver_inicio())
        cuadro = ttk.Frame(barra, style="Barra.TFrame"); cuadro.pack(side="left", pady=4)
        ttk.Label(cuadro, text="RG LED", style="Titulo.TLabel").pack(anchor="w")
        ttk.Label(cuadro, text="Punto de venta e inventario", style="Sub.TLabel").pack(anchor="w")
        ttk.Button(barra, text="⌂  Inicio", style="Inicio.TButton", command=self._volver_inicio).pack(
            side="right", padx=10)
        tk.Frame(self.principal, bg=COLOR_CIAN, height=2).pack(side="top", fill="x")

    # -------------------------------------------------- arranque y utilidades comunes
    def _estilo(self):
        aplicar_tema(self)

    def _inicio(self):
        cfg_path = os.path.join(BASE, "config.json")
        if not os.path.exists(cfg_path):
            messagebox.showerror("Falta config.json", "No encuentro el archivo config.json junto a app.py.")
            self.destroy(); return
        cfg = leer_config()
        if cfg.get("password") == PLACEHOLDER_PASSWORD:
            messagebox.showwarning("Falta la contraseña",
                "Abre config.json con el Bloc de notas y cambia ESCRIBE_AQUI_TU_CONTRASEÑA por la contraseña\n"
                "que definiste al instalar PostgreSQL. Guarda el archivo y vuelve a abrir el programa.")
            self.destroy(); return
        try:
            preparar_bd()
            self.categorias = listar_categorias()
        except ErrorApp as e:
            messagebox.showerror("No se pudo preparar la base", str(e)); self.destroy(); return
        except psycopg.OperationalError as e:
            detalle = str(e).strip().splitlines()[-1] if str(e).strip() else str(e)
            messagebox.showerror("No se pudo conectar con PostgreSQL",
                f"{detalle}\n\nRevisa que PostgreSQL esté iniciado, que la contraseña de config.json sea\n"
                f"correcta y que exista la base '{cfg.get('dbname', 'rg_led')}'.")
            self.destroy(); return
        self.status.set(f"Conectado a la base '{cfg.get('dbname', 'rg_led')}'")
        self._llenar_categorias()
        self._refrescar_pos()
        self._refrescar_inventario()
        self._refrescar_badge()

    def _refrescar_pestaña_actual(self):
        i = self.tabs.index(self.tabs.select())
        [self._refrescar_pos, self._refrescar_inventario, self._refrescar_compras,
         self._refrescar_clientes, self._refrescar_reportes][i]()

    def _refrescar_badge(self):
        try:
            r = resumen_general()
            texto = "Inventario" + (f" · {r['reordenar']} por reordenar" if r["reordenar"] else "")
            self.tabs.tab(self.tab_inv, text=texto)
        except Exception:
            pass

    def _error(self, e):
        if isinstance(e, ErrorApp):
            messagebox.showerror("No se pudo completar", str(e))
        elif isinstance(e, psycopg.Error):
            messagebox.showerror("Error de base de datos", "No se pudo conectar o guardar. Revisa que "
                                  "PostgreSQL siga abierto.\n\n" + str(e).strip().splitlines()[0])
        else:
            messagebox.showerror("Ocurrió un error", str(e))

    def _llenar_categorias(self):
        nombres = [c["nombre"] for c in self.categorias]
        self.cb_pos_cat["values"] = ["Todas las categorías"] + nombres
        self.cb_pos_cat.set("Todas las categorías")
        self.cb_inv_cat["values"] = ["Todas las categorías"] + nombres
        self.cb_inv_cat.set("Todas las categorías")

    # -------------------------------------------------- Punto de venta
    def _armar_pos(self):
        f = self.tab_pos
        top = ttk.Frame(f); top.pack(fill="x", padx=6, pady=6)
        ttk.Label(top, text="Escanea un código o busca:").pack(side="left")
        self.ent_pos_buscar = ttk.Entry(top, width=40)
        self.ent_pos_buscar.pack(side="left", padx=8)
        self.ent_pos_buscar.bind("<Return>", self._pos_enter)
        self.ent_pos_buscar.bind("<KeyRelease>", lambda e: self._refrescar_pos() if e.keysym not in
                                  ("Return", "Up", "Down") else None)
        self.cb_pos_cat = ttk.Combobox(top, state="readonly", width=28)
        self.cb_pos_cat.pack(side="left", padx=8)
        self.cb_pos_cat.bind("<<ComboboxSelected>>", lambda e: self._refrescar_pos())

        cuerpo = ttk.Frame(f); cuerpo.pack(fill="both", expand=True, padx=6, pady=(0, 6))
        izq = ttk.Frame(cuerpo); izq.pack(side="left", fill="both", expand=True)
        cols = ("nombre", "variante", "precio", "existencias")
        self.tv_pos = ttk.Treeview(izq, columns=cols, show="headings", selectmode="browse")
        for c, w, t in zip(cols, (300, 140, 90, 90), ("Producto", "Variante", "Precio", "Disponible")):
            self.tv_pos.heading(c, text=t); self.tv_pos.column(c, width=w, anchor="w" if c == "nombre" else "center")
        self.tv_pos.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(izq, command=self.tv_pos.yview); sb.pack(side="right", fill="y")
        self.tv_pos.configure(yscrollcommand=sb.set)
        self.tv_pos.bind("<Double-1>", lambda e: self._pos_agregar_seleccion())
        self.tv_pos.tag_configure("agotado", foreground=COLOR_MUTED)
        ttk.Button(izq, text="Agregar al carrito ▸", command=self._pos_agregar_seleccion).pack(fill="x", pady=(6, 0))

        der = ttk.Frame(cuerpo, width=360); der.pack(side="left", fill="y", padx=(10, 0)); der.pack_propagate(False)
        ttk.Label(der, text="Venta actual", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        cols2 = ("nombre", "cant", "subtotal")
        self.tv_carrito = ttk.Treeview(der, columns=cols2, show="headings", height=10)
        for c, w, t in zip(cols2, (170, 60, 90), ("Producto", "Cant.", "Subtotal")):
            self.tv_carrito.heading(c, text=t); self.tv_carrito.column(c, width=w, anchor="w" if c == "nombre" else "center")
        self.tv_carrito.pack(fill="both", expand=True, pady=6)
        fbtn = ttk.Frame(der); fbtn.pack(fill="x")
        ttk.Button(fbtn, text="− uno", command=lambda: self._carrito_ajustar(-1)).pack(side="left", expand=True, fill="x")
        ttk.Button(fbtn, text="+ uno", command=lambda: self._carrito_ajustar(1)).pack(side="left", expand=True, fill="x")
        ttk.Button(fbtn, text="Quitar", command=self._carrito_quitar).pack(side="left", expand=True, fill="x")

        self.btn_cliente = ttk.Button(der, text="Sin cliente (opcional)", command=self._elegir_cliente)
        self.btn_cliente.pack(fill="x", pady=(10, 4))
        fila_total = ttk.Frame(der); fila_total.pack(fill="x", pady=(6, 2))
        ttk.Label(fila_total, text="Total").pack(side="left")
        self.lbl_total = ttk.Label(fila_total, text="$0.00", style="Total.TLabel"); self.lbl_total.pack(side="right")
        ttk.Button(der, text="Cobrar venta", style="Cobrar.TButton", command=self._cobrar).pack(fill="x", pady=(6, 0), ipady=6)
        ttk.Button(der, text="Vaciar", command=self._vaciar_carrito).pack(fill="x", pady=(6, 0))

    def _pos_enter(self, event):
        texto = self.ent_pos_buscar.get().strip()
        if not texto:
            return
        es_codigo = (texto.isdigit() and len(texto) >= 8) or (len(texto) == 9 and texto.count("-") == 2)
        if es_codigo:
            try:
                v = buscar_por_codigo(texto)
                self._carrito_agregar(v["codigo"], v["nombre"], v["variante"], v["precio_venta"],
                                       v["unidad_venta"], v["piezas_por_unidad"], v["existencias"])
                self.ent_pos_buscar.delete(0, "end")
            except ErrorApp as e:
                self._error(e)
        self._refrescar_pos()

    def _refrescar_pos(self):
        q = self.ent_pos_buscar.get().strip()
        cat = self.cb_pos_cat.get()
        cat = "" if cat in ("", "Todas las categorías") else cat
        try:
            filas = listar_pos_productos(q, cat)
        except Exception as e:
            self._error(e); return
        self.tv_pos.delete(*self.tv_pos.get_children())
        for r in filas:
            disp = (r["existencias"] or 0) // r["piezas_por_unidad"]
            tag = "agotado" if disp < 1 else ""
            self.tv_pos.insert("", "end", iid=r["codigo"],
                values=(f"{r['nombre']}", r["variante"], money(r["precio_venta"]),
                        "Agotado" if disp < 1 else f"{disp} {r['unidad_venta']}"), tags=(tag,))
        self._pos_cache = {r["codigo"]: r for r in filas}

    def _pos_agregar_seleccion(self):
        sel = self.tv_pos.selection()
        if not sel:
            return
        r = self._pos_cache.get(sel[0])
        if not r:
            return
        self._carrito_agregar(r["codigo"], r["nombre"], r["variante"], r["precio_venta"],
                               r["unidad_venta"], r["piezas_por_unidad"], r["existencias"])

    def _carrito_agregar(self, codigo, nombre, variante, precio, unidad, pzs, existencias, cant=1):
        disp = (existencias or 0) // pzs
        ex = next((it for it in self.carrito if it["codigo"] == codigo), None)
        if ex:
            if ex["cantidad"] + cant > disp:
                messagebox.showwarning("Sin existencias", f"Solo hay {disp} disponibles de {nombre} ({variante}).")
                return
            ex["cantidad"] += cant
        else:
            if disp < cant:
                messagebox.showwarning("Sin existencias", f"No hay existencias de {nombre} ({variante}).")
                return
            self.carrito.append(dict(codigo=codigo, nombre=nombre, variante=variante, precio=precio,
                                     unidad=unidad, pzs=pzs, existencias=existencias, cantidad=cant))
        self._pintar_carrito()

    def _carrito_seleccion_idx(self):
        sel = self.tv_carrito.selection()
        return int(sel[0]) if sel else None

    def _carrito_ajustar(self, delta):
        i = self._carrito_seleccion_idx()
        if i is None or i >= len(self.carrito):
            return
        it = self.carrito[i]
        disp = (it["existencias"] or 0) // it["pzs"]
        if it["cantidad"] + delta > disp:
            messagebox.showwarning("Sin existencias", f"Solo hay {disp} disponibles."); return
        it["cantidad"] += delta
        if it["cantidad"] <= 0:
            self.carrito.pop(i)
        self._pintar_carrito()

    def _carrito_quitar(self):
        i = self._carrito_seleccion_idx()
        if i is not None and i < len(self.carrito):
            self.carrito.pop(i); self._pintar_carrito()

    def _vaciar_carrito(self):
        if self.carrito and messagebox.askyesno("Vaciar venta", "¿Vaciar la venta actual?"):
            self.carrito = []; self.cliente_venta = None; self._pintar_carrito()

    def _pintar_carrito(self):
        self.tv_carrito.delete(*self.tv_carrito.get_children())
        total = Decimal("0")
        for i, it in enumerate(self.carrito):
            sub = it["precio"] * it["cantidad"]; total += sub
            self.tv_carrito.insert("", "end", iid=str(i),
                values=(f"{it['nombre']} ({it['variante']})", it["cantidad"], money(sub)))
        self.lbl_total.config(text=money(total))
        nombre_btn = self.cliente_venta["nombre"] if self.cliente_venta else "Sin cliente (opcional)"
        self.btn_cliente.config(text=nombre_btn)

    def _elegir_cliente(self):
        d = DialogoClientes(self, permitir_elegir=True)
        self.wait_window(d)
        if getattr(d, "elegido", None) is not None:
            self.cliente_venta = d.elegido
            self._pintar_carrito()

    def _cobrar(self):
        if not self.carrito:
            return
        d = DialogoCobro(self, self.carrito, self.cliente_venta)
        self.wait_window(d)
        if not getattr(d, "ok", False):
            return
        try:
            vid, total = registrar_venta(self.cliente_venta["id"] if self.cliente_venta else None,
                                          d.metodo, [{"codigo": it["codigo"], "cantidad": it["cantidad"]}
                                                     for it in self.carrito], d.nota)
        except Exception as e:
            self._error(e); return
        messagebox.showinfo("Venta registrada", f"Venta #{vid} registrada por {money(total)}.")
        self.carrito = []; self.cliente_venta = None
        self._pintar_carrito(); self._refrescar_pos(); self._refrescar_badge()

    # -------------------------------------------------- Inventario
    def _armar_inventario(self):
        f = self.tab_inv
        top = ttk.Frame(f); top.pack(fill="x", padx=6, pady=6)
        ttk.Label(top, text="Buscar:").pack(side="left")
        self.ent_inv_buscar = ttk.Entry(top, width=32); self.ent_inv_buscar.pack(side="left", padx=6)
        self.ent_inv_buscar.bind("<KeyRelease>", lambda e: self._refrescar_inventario())
        self.cb_inv_cat = ttk.Combobox(top, state="readonly", width=26); self.cb_inv_cat.pack(side="left", padx=6)
        self.cb_inv_cat.bind("<<ComboboxSelected>>", lambda e: self._refrescar_inventario())
        self.cb_inv_estado = ttk.Combobox(top, state="readonly", width=16,
            values=["Todos los estados", "OK", "Reordenar", "Sin conteo"])
        self.cb_inv_estado.set("Todos los estados"); self.cb_inv_estado.pack(side="left", padx=6)
        self.cb_inv_estado.bind("<<ComboboxSelected>>", lambda e: self._refrescar_inventario())
        ttk.Button(top, text="Nuevo producto", command=self._nuevo_producto).pack(side="right")
        ttk.Button(top, text="Exportar a CSV", command=self._exportar_csv).pack(side="right", padx=6)

        cols = ("item", "nombre", "existencias", "minimo", "estado", "precio")
        self.tv_inv = ttk.Treeview(f, columns=cols, show="headings")
        for c, w, t in zip(cols, (80, 320, 90, 70, 100, 90),
                            ("ITEM", "Producto", "Existencias", "Mínimo", "Estado", "Precio")):
            self.tv_inv.heading(c, text=t); self.tv_inv.column(c, width=w, anchor="w" if c == "nombre" else "center")
        self.tv_inv.pack(fill="both", expand=True, padx=6, pady=(0, 6))
        self.tv_inv.tag_configure("ok", foreground=COLOR_OK)
        self.tv_inv.tag_configure("bajo", foreground=COLOR_LOW)
        self.tv_inv.tag_configure("sin", foreground=COLOR_MUTED)
        self.tv_inv.bind("<Double-1>", lambda e: self._abrir_producto())
        ttk.Label(f, text="Doble clic en un producto para registrar entradas, salidas o conteos, o para editarlo.",
                  foreground=COLOR_MUTED).pack(anchor="w", padx=6, pady=(0, 6))

    def _refrescar_inventario(self):
        q = self.ent_inv_buscar.get().strip()
        cat = self.cb_inv_cat.get(); cat = "" if cat in ("", "Todas las categorías") else cat
        estado = self.cb_inv_estado.get(); estado = "" if estado == "Todos los estados" else estado
        try:
            filas = listar_inventario(q, cat, estado)
        except Exception as e:
            self._error(e); return
        self.tv_inv.delete(*self.tv_inv.get_children())
        for r in filas:
            tag = {"OK": "ok", "Reordenar": "bajo", "Sin conteo": "sin"}[r["estado"]]
            ex = "—" if r["estado"] == "Sin conteo" else r["existencias"]
            self.tv_inv.insert("", "end", iid=r["item"],
                values=(r["item"], r["nombre"], ex, r["stock_minimo"], r["estado"], money(r["precio_venta"])),
                tags=(tag,))

    def _abrir_producto(self):
        sel = self.tv_inv.selection()
        if not sel:
            return
        self.wait_window(DialogoProducto(self, sel[0]))
        self._refrescar_inventario(); self._refrescar_badge(); self._refrescar_pos()

    def _nuevo_producto(self):
        self.wait_window(DialogoNuevoProducto(self))
        self._refrescar_inventario(); self._refrescar_badge(); self._refrescar_pos()

    def _exportar_csv(self):
        ruta = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")],
                                            initialfile="inventario_rg_led.csv")
        if not ruta:
            return
        q = self.ent_inv_buscar.get().strip()
        cat = self.cb_inv_cat.get(); cat = "" if cat in ("", "Todas las categorías") else cat
        estado = self.cb_inv_estado.get(); estado = "" if estado == "Todos los estados" else estado
        try:
            filas = listar_inventario(q, cat, estado)
        except Exception as e:
            self._error(e); return
        with open(ruta, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(["ITEM", "Producto", "Categoría", "Subcategoría", "Colores/variantes", "Unidad de venta",
                        "Precio de venta", "Existencias", "Stock mínimo", "Estado"])
            for r in filas:
                w.writerow([r["item"], r["nombre"], r["categoria"], r["subcategoria"], r["colores_variantes"],
                            r["unidad_venta"], r["precio_venta"], r["existencias"], r["stock_minimo"], r["estado"]])
        messagebox.showinfo("Exportado", f"Se guardó el archivo en:\n{ruta}")

    # -------------------------------------------------- Compras
    def _armar_compras(self):
        f = self.tab_compras
        top = ttk.Frame(f); top.pack(fill="x", padx=6, pady=6)
        ttk.Button(top, text="Nueva compra", command=self._nueva_compra).pack(side="right")
        cols = ("fecha", "proveedor", "total", "nota")
        self.tv_compras = ttk.Treeview(f, columns=cols, show="headings")
        for c, w, t in zip(cols, (150, 220, 100, 300), ("Fecha", "Proveedor", "Total", "Nota")):
            self.tv_compras.heading(c, text=t); self.tv_compras.column(c, width=w, anchor="w" if c != "total" else "e")
        self.tv_compras.pack(fill="both", expand=True, padx=6, pady=(0, 6))

    def _refrescar_compras(self):
        try:
            filas = listar_compras()
        except Exception as e:
            self._error(e); return
        self.tv_compras.delete(*self.tv_compras.get_children())
        for r in filas:
            self.tv_compras.insert("", "end", values=(r["creado_en"].strftime("%d/%m/%Y %H:%M"),
                r["proveedor"] or "Sin proveedor", money(r["total"]), r["nota"] or ""))

    def _nueva_compra(self):
        self.wait_window(DialogoCompra(self))
        self._refrescar_compras(); self._refrescar_inventario(); self._refrescar_pos(); self._refrescar_badge()

    # -------------------------------------------------- Clientes
    def _armar_clientes(self):
        f = self.tab_clientes
        top = ttk.Frame(f); top.pack(fill="x", padx=6, pady=6)
        ttk.Button(top, text="Nuevo cliente", command=self._nuevo_cliente).pack(side="right")
        cols = ("nombre", "telefono", "notas")
        self.tv_clientes = ttk.Treeview(f, columns=cols, show="headings")
        for c, w, t in zip(cols, (260, 160, 320), ("Nombre", "Teléfono", "Notas")):
            self.tv_clientes.heading(c, text=t); self.tv_clientes.column(c, width=w, anchor="w")
        self.tv_clientes.pack(fill="both", expand=True, padx=6, pady=(0, 6))

    def _refrescar_clientes(self):
        try:
            filas = listar_clientes()
        except Exception as e:
            self._error(e); return
        self.tv_clientes.delete(*self.tv_clientes.get_children())
        for r in filas:
            self.tv_clientes.insert("", "end", values=(r["nombre"], r["telefono"] or "", r["notas"] or ""))

    def _nuevo_cliente(self):
        d = DialogoClientes(self, permitir_elegir=False)
        self.wait_window(d)
        self._refrescar_clientes()

    # -------------------------------------------------- Reportes
    def _armar_reportes(self):
        f = self.tab_reportes
        top = ttk.Frame(f); top.pack(fill="x", padx=6, pady=6)
        ttk.Label(top, text="Periodo:").pack(side="left")
        self.cb_dias = ttk.Combobox(top, state="readonly", width=10, values=["7", "30", "90"])
        self.cb_dias.set("30"); self.cb_dias.pack(side="left", padx=6)
        self.cb_dias.bind("<<ComboboxSelected>>", lambda e: self._refrescar_reportes())
        ttk.Button(top, text="Ver resumen por categoría", command=self._ver_resumen_categorias).pack(side="right")

        kpis = ttk.Frame(f); kpis.pack(fill="x", padx=6, pady=6)
        self.lbl_kpi = {}
        for clave, texto in [("hoy", "Ingresos de hoy"), ("rango", "Ingresos del periodo"),
                              ("ventas", "Ventas del periodo"), ("gastos", "Compras a proveedor")]:
            box = ttk.Frame(kpis, relief="groove", borderwidth=1, padding=10)
            box.pack(side="left", fill="both", expand=True, padx=4)
            v = ttk.Label(box, text="—", font=("Segoe UI", 16, "bold")); v.pack(anchor="w")
            ttk.Label(box, text=texto, foreground=COLOR_MUTED).pack(anchor="w")
            self.lbl_kpi[clave] = v

        ttk.Label(f, text="Productos más vendidos", font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=6)
        cols = ("item", "nombre", "unidades", "ingresos")
        self.tv_top = ttk.Treeview(f, columns=cols, show="headings", height=10)
        for c, w, t in zip(cols, (90, 320, 90, 110), ("ITEM", "Producto", "Unidades", "Ingresos")):
            self.tv_top.heading(c, text=t); self.tv_top.column(c, width=w, anchor="w" if c == "nombre" else "center")
        self.tv_top.pack(fill="both", expand=True, padx=6, pady=6)

    def _refrescar_reportes(self):
        try:
            r = obtener_reportes(int(self.cb_dias.get()))
        except Exception as e:
            self._error(e); return
        self.lbl_kpi["hoy"].config(text=money(r["hoy"]["ingresos"]))
        self.lbl_kpi["rango"].config(text=money(r["rango"]["ingresos"]))
        self.lbl_kpi["ventas"].config(text=str(r["rango"]["ventas"]))
        self.lbl_kpi["gastos"].config(text=money(r["gastos"]))
        self.tv_top.delete(*self.tv_top.get_children())
        for t in r["top"]:
            self.tv_top.insert("", "end", values=(t["item"], t["nombre"], t["unidades"], money(t["ingresos"])))

    def _ver_resumen_categorias(self):
        try:
            filas = resumen_categorias()
        except Exception as e:
            self._error(e); return
        d = Dialogo(self, "Resumen por categoría"); d.geometry("560x420")
        cols = ("cat", "sub", "modelos", "piezas", "reordenar")
        tv = ttk.Treeview(d, columns=cols, show="headings")
        for c, w, t in zip(cols, (170, 170, 70, 70, 80), ("Categoría", "Subcategoría", "Modelos", "Piezas", "Reordenar")):
            tv.heading(c, text=t); tv.column(c, width=w, anchor="w" if c in ("cat", "sub") else "center")
        tv.pack(fill="both", expand=True, padx=10, pady=10)
        for r in filas:
            tv.insert("", "end", values=(r["categoria"], r["subcategoria"], r["modelos"], r["existencias"],
                                         r["modelos_por_reordenar"]))
        d.centrar()


# ------------------------------------------------------------------ ventanas de captura
class DialogoClientes(Dialogo):
    def __init__(self, master, permitir_elegir):
        super().__init__(master, "Elegir cliente" if permitir_elegir else "Clientes")
        self.elegido = None
        self.permitir_elegir = permitir_elegir
        frm = ttk.Frame(self, padding=14); frm.pack(fill="both", expand=True)
        if permitir_elegir:
            ttk.Button(frm, text="Sin cliente", command=self._sin_cliente).pack(fill="x", pady=(0, 8))
        cols = ("nombre", "telefono")
        self.tv = ttk.Treeview(frm, columns=cols, show="headings", height=8)
        self.tv.heading("nombre", text="Nombre"); self.tv.column("nombre", width=220)
        self.tv.heading("telefono", text="Teléfono"); self.tv.column("telefono", width=140)
        self.tv.pack(fill="both", expand=True)
        if permitir_elegir:
            self.tv.bind("<Double-1>", lambda e: self._elegir())
            ttk.Button(frm, text="Elegir seleccionado", command=self._elegir).pack(fill="x", pady=(6, 10))
        else:
            ttk.Label(frm, text=" ").pack()

        ttk.Separator(frm).pack(fill="x", pady=8)
        ttk.Label(frm, text="Nombre del cliente nuevo").pack(anchor="w")
        self.ent_nombre = ttk.Entry(frm, width=34); self.ent_nombre.pack(fill="x", pady=(0, 6))
        ttk.Label(frm, text="Teléfono (opcional)").pack(anchor="w")
        self.ent_tel = ttk.Entry(frm, width=34); self.ent_tel.pack(fill="x", pady=(0, 10))
        ttk.Button(frm, text="Agregar cliente", command=self._agregar).pack(fill="x")
        self._cargar()
        self.centrar()

    def _cargar(self):
        self.tv.delete(*self.tv.get_children())
        self._filas = listar_clientes()
        for i, c in enumerate(self._filas):
            self.tv.insert("", "end", iid=str(i), values=(c["nombre"], c["telefono"] or ""))

    def _sin_cliente(self):
        self.elegido = None; self.destroy()

    def _elegir(self):
        sel = self.tv.selection()
        if sel:
            self.elegido = self._filas[int(sel[0])]; self.destroy()

    def _agregar(self):
        try:
            c = agregar_cliente(self.ent_nombre.get(), self.ent_tel.get().strip() or None)
        except Exception as e:
            self.master._error(e); return
        if self.permitir_elegir:
            self.elegido = c; self.destroy()
        else:
            self.ent_nombre.delete(0, "end"); self.ent_tel.delete(0, "end"); self._cargar()


class DialogoCobro(Dialogo):
    def __init__(self, master, carrito, cliente):
        super().__init__(master, "Cobrar venta")
        self.ok = False
        total = sum((it["precio"] * it["cantidad"] for it in carrito), Decimal("0"))
        frm = ttk.Frame(self, padding=16); frm.pack()
        ttk.Label(frm, text=f"{cliente['nombre'] if cliente else 'Sin cliente'} · {len(carrito)} producto(s)",
                  foreground=COLOR_MUTED).pack(anchor="w")
        ttk.Label(frm, text=money(total), font=("Segoe UI", 22, "bold")).pack(anchor="w", pady=(2, 12))
        ttk.Label(frm, text="Forma de pago").pack(anchor="w")
        self.var_metodo = tk.StringVar(value="efectivo")
        fila = ttk.Frame(frm); fila.pack(fill="x", pady=(2, 12))
        for val, txt in METODOS.items():
            ttk.Radiobutton(fila, text=txt, value=val, variable=self.var_metodo).pack(side="left", padx=(0, 10))
        ttk.Label(frm, text="Nota (opcional)").pack(anchor="w")
        self.ent_nota = ttk.Entry(frm, width=36); self.ent_nota.pack(fill="x", pady=(0, 14))
        fbtn = ttk.Frame(frm); fbtn.pack(fill="x")
        ttk.Button(fbtn, text="Cancelar", command=self.destroy).pack(side="left", expand=True, fill="x", padx=(0, 6))
        ttk.Button(fbtn, text="Registrar venta", style="Cobrar.TButton", command=self._ok).pack(
            side="left", expand=True, fill="x")
        self.centrar()

    def _ok(self):
        self.metodo = self.var_metodo.get(); self.nota = self.ent_nota.get().strip() or None
        self.ok = True; self.destroy()


class DialogoCompra(Dialogo):
    def __init__(self, master):
        super().__init__(master, "Nueva compra")
        self.items = []  # [{'codigo','nombre','variante','piezas','costo'}]
        frm = ttk.Frame(self, padding=14); frm.pack(fill="both", expand=True)
        fila = ttk.Frame(frm); fila.pack(fill="x")
        ttk.Label(fila, text="Proveedor:").pack(side="left")
        self.cb_prov = ttk.Combobox(fila, state="readonly", width=26)
        self.cb_prov.pack(side="left", padx=6)
        self._proveedores = listar_proveedores()
        self.cb_prov["values"] = ["Sin proveedor"] + [p["nombre"] for p in self._proveedores]
        self.cb_prov.set("Sin proveedor")
        ttk.Button(fila, text="Nuevo proveedor", command=self._nuevo_proveedor).pack(side="left", padx=6)

        buscar = ttk.Frame(frm); buscar.pack(fill="x", pady=(10, 4))
        ttk.Label(buscar, text="Buscar producto:").pack(side="left")
        self.ent_buscar = ttk.Entry(buscar, width=30); self.ent_buscar.pack(side="left", padx=6)
        self.ent_buscar.bind("<Return>", lambda e: self._buscar())
        ttk.Button(buscar, text="Buscar", command=self._buscar).pack(side="left")

        self.lb_resultados = tk.Listbox(frm, height=4)
        self.lb_resultados.pack(fill="x", pady=(0, 6))
        self.lb_resultados.bind("<Double-1>", lambda e: self._agregar_resultado())

        cols = ("nombre", "piezas", "costo", "subtotal")
        self.tv = ttk.Treeview(frm, columns=cols, show="headings", height=6)
        for c, w, t in zip(cols, (240, 70, 80, 90), ("Producto", "Piezas", "Costo/pza", "Subtotal")):
            self.tv.heading(c, text=t); self.tv.column(c, width=w, anchor="w" if c == "nombre" else "center")
        self.tv.pack(fill="both", expand=True)
        fedit = ttk.Frame(frm); fedit.pack(fill="x", pady=6)
        ttk.Label(fedit, text="Piezas:").pack(side="left")
        self.ent_piezas = ttk.Entry(fedit, width=8); self.ent_piezas.pack(side="left", padx=(4, 12))
        ttk.Label(fedit, text="Costo por pieza:").pack(side="left")
        self.ent_costo = ttk.Entry(fedit, width=10); self.ent_costo.pack(side="left", padx=4)
        ttk.Button(fedit, text="Actualizar renglón", command=self._actualizar_renglon).pack(side="left", padx=8)
        ttk.Button(fedit, text="Quitar renglón", command=self._quitar_renglon).pack(side="left")
        self.tv.bind("<<TreeviewSelect>>", self._al_seleccionar)

        self.lbl_total = ttk.Label(frm, text="Total: $0.00", font=("Segoe UI", 13, "bold"))
        self.lbl_total.pack(anchor="e", pady=(6, 10))
        fbtn = ttk.Frame(frm); fbtn.pack(fill="x")
        ttk.Button(fbtn, text="Cancelar", command=self.destroy).pack(side="left", expand=True, fill="x", padx=(0, 6))
        ttk.Button(fbtn, text="Registrar compra", command=self._registrar).pack(side="left", expand=True, fill="x")
        self.centrar()

    def _nuevo_proveedor(self):
        nombre = simpledialog.askstring("Nuevo proveedor", "Nombre del proveedor:", parent=self)
        if not nombre:
            return
        try:
            p = agregar_proveedor(nombre)
        except Exception as e:
            self.master._error(e); return
        self._proveedores.append(p)
        self.cb_prov["values"] = ["Sin proveedor"] + [x["nombre"] for x in self._proveedores]
        self.cb_prov.set(p["nombre"])

    def _buscar(self):
        q = self.ent_buscar.get().strip()
        self.lb_resultados.delete(0, "end")
        self._resultados = listar_pos_productos(q) if q else []
        for r in self._resultados:
            self.lb_resultados.insert("end", f"{r['nombre']} — {r['variante']} (existencia {r['existencias'] or 0})")

    def _agregar_resultado(self):
        sel = self.lb_resultados.curselection()
        if not sel:
            return
        r = self._resultados[sel[0]]
        if any(it["codigo"] == r["codigo"] for it in self.items):
            messagebox.showinfo("Ya agregado", "Ese producto ya está en la compra."); return
        self.items.append(dict(codigo=r["codigo"], nombre=f"{r['nombre']} ({r['variante']})", piezas=1, costo=Decimal("0")))
        self._pintar()

    def _al_seleccionar(self, _e):
        sel = self.tv.selection()
        if not sel:
            return
        it = self.items[int(sel[0])]
        self.ent_piezas.delete(0, "end"); self.ent_piezas.insert(0, str(it["piezas"]))
        self.ent_costo.delete(0, "end"); self.ent_costo.insert(0, str(it["costo"]))

    def _actualizar_renglon(self):
        sel = self.tv.selection()
        if not sel:
            return
        i = int(sel[0])
        try:
            self.items[i]["piezas"] = a_entero(self.ent_piezas.get(), "Las piezas", minimo=1)
            self.items[i]["costo"] = a_decimal(self.ent_costo.get(), "El costo por pieza", minimo=0)
        except ErrorApp as e:
            self.master._error(e); return
        self._pintar()

    def _quitar_renglon(self):
        sel = self.tv.selection()
        if sel:
            self.items.pop(int(sel[0])); self._pintar()

    def _pintar(self):
        self.tv.delete(*self.tv.get_children())
        total = Decimal("0")
        for i, it in enumerate(self.items):
            sub = it["piezas"] * it["costo"]; total += sub
            self.tv.insert("", "end", iid=str(i), values=(it["nombre"], it["piezas"], money(it["costo"]), money(sub)))
        self.lbl_total.config(text=f"Total: {money(total)}")

    def _registrar(self):
        if not self.items:
            messagebox.showwarning("Compra vacía", "Agrega al menos un producto."); return
        prov = self.cb_prov.get()
        proveedor_id = None
        if prov != "Sin proveedor":
            proveedor_id = next((p["id"] for p in self._proveedores if p["nombre"] == prov), None)
        try:
            cid, total = registrar_compra(proveedor_id, self.items)
        except Exception as e:
            self.master._error(e); return
        messagebox.showinfo("Compra registrada", f"Compra #{cid} registrada por {money(total)}.")
        self.destroy()


class DialogoProducto(Dialogo):
    """Detalle de un producto: variantes con entrada/salida/conteo, datos y baja/reactivar."""
    def __init__(self, master, item):
        self.item = item
        self.p = detalle_producto(item)
        super().__init__(master, f"{item} · {self.p['nombre']}")
        self.geometry("760x560")
        nb = ttk.Notebook(self); nb.pack(fill="both", expand=True, padx=10, pady=10)
        self._tab_variantes(nb)
        self._tab_datos(nb)
        fbtn = ttk.Frame(self); fbtn.pack(fill="x", padx=10, pady=(0, 10))
        self.btn_baja = ttk.Button(fbtn, text="", command=self._alternar_baja)
        self.btn_baja.pack(side="right")
        self._actualizar_boton_baja()
        self.centrar()

    def _actualizar_boton_baja(self):
        self.btn_baja.config(text="Reactivar producto" if not self.p["activo"] else "Dar de baja")

    def _tab_variantes(self, nb):
        f = ttk.Frame(nb, padding=10); nb.add(f, text="Variantes y existencias")
        cols = ("variante", "codigo", "existencias")
        self.tv = ttk.Treeview(f, columns=cols, show="headings", height=8)
        for c, w, t in zip(cols, (160, 150, 90), ("Variante", "Código de barras", "Existencias")):
            self.tv.heading(c, text=t); self.tv.column(c, width=w, anchor="w" if c == "variante" else "center")
        self.tv.pack(fill="both", expand=True)
        self._pintar_variantes()

        cap = ttk.LabelFrame(f, text="Registrar movimiento (elige antes una variante de la lista)", padding=10)
        cap.pack(fill="x", pady=10)
        fila1 = ttk.Frame(cap); fila1.pack(fill="x")
        self.var_tipo = tk.StringVar(value="entrada")
        for val, txt in TIPO_MOV.items():
            ttk.Radiobutton(fila1, text=txt, value=val, variable=self.var_tipo).pack(side="left", padx=(0, 10))
        fila2 = ttk.Frame(cap); fila2.pack(fill="x", pady=(8, 0))
        ttk.Label(fila2, text="Cantidad:").pack(side="left")
        self.ent_cant = ttk.Entry(fila2, width=8); self.ent_cant.pack(side="left", padx=(4, 10))
        ttk.Button(fila2, text="Aplicar a la variante seleccionada", command=self._aplicar_movimiento).pack(side="left")

        agregar = ttk.Frame(f); agregar.pack(fill="x")
        ttk.Label(agregar, text="Nueva variante (color/medida/base):").pack(side="left")
        self.ent_variante = ttk.Entry(agregar, width=20); self.ent_variante.pack(side="left", padx=6)
        ttk.Button(agregar, text="Agregar variante", command=self._agregar_variante).pack(side="left")

    def _pintar_variantes(self):
        self.tv.delete(*self.tv.get_children())
        for v in self.p["variantes"]:
            self.tv.insert("", "end", iid=v["codigo"],
                values=(v["variante"], v["codigo_barras"], "—" if v["existencias"] is None else v["existencias"]))

    def _aplicar_movimiento(self):
        sel = self.tv.selection()
        if not sel:
            messagebox.showinfo("Elige una variante", "Selecciona primero una variante de la lista."); return
        try:
            cant = a_entero(self.ent_cant.get(), "La cantidad", minimo=0)
            registrar_movimiento(sel[0], self.var_tipo.get(), cant)
        except Exception as e:
            self.master._error(e); return
        self.p = detalle_producto(self.item)
        self._pintar_variantes(); self.ent_cant.delete(0, "end")

    def _agregar_variante(self):
        nombre = self.ent_variante.get().strip()
        if not nombre:
            return
        try:
            agregar_variante(self.item, nombre)
        except Exception as e:
            self.master._error(e); return
        self.p = detalle_producto(self.item)
        self._pintar_variantes(); self.ent_variante.delete(0, "end")

    def _tab_datos(self, nb):
        f = ttk.Frame(nb, padding=10); nb.add(f, text="Datos y precio")
        p = self.p
        self.campos = {}

        def fila(etq, valor, ancho=24):
            r = ttk.Frame(f); r.pack(fill="x", pady=3)
            ttk.Label(r, text=etq, width=18).pack(side="left")
            e = ttk.Entry(r, width=ancho); e.pack(side="left")
            e.insert(0, "" if valor is None else str(valor))
            return e

        ttk.Label(f, text=f"{p['categoria']} · {p['subcategoria']}", foreground=COLOR_MUTED).pack(anchor="w", pady=(0, 6))
        self.campos["nombre"] = fila("Nombre", p["nombre"], 40)
        self.campos["descripcion"] = fila("Descripción", p["descripcion"], 40)
        self.campos["base_socket"] = fila("Base o socket", p["base_socket"])
        self.campos["num_leds"] = fila("Número de LEDs", p["num_leds"])
        self.campos["caracteristica"] = fila("Característica", p["caracteristica"])
        self.campos["medida"] = fila("Medida", p["medida"])
        self.campos["voltaje"] = fila("Voltaje", p["voltaje"])
        self.campos["precio_venta"] = fila("Precio de venta", p["precio_venta"])
        self.campos["precio_mayoreo"] = fila("Precio de mayoreo", p["precio_mayoreo"])
        self.campos["costo"] = fila("Costo", p["costo"])
        self.campos["stock_minimo"] = fila("Stock mínimo", p["stock_minimo"])
        self.campos["notas"] = fila("Notas", p["notas"], 40)
        ttk.Button(f, text="Guardar cambios", command=self._guardar_datos).pack(anchor="e", pady=10)

    def _guardar_datos(self):
        try:
            campos = {
                "nombre": self.campos["nombre"].get().strip(),
                "descripcion": self.campos["descripcion"].get().strip() or None,
                "base_socket": self.campos["base_socket"].get().strip() or None,
                "num_leds": int(self.campos["num_leds"].get()) if self.campos["num_leds"].get().strip() else None,
                "caracteristica": self.campos["caracteristica"].get().strip() or None,
                "medida": self.campos["medida"].get().strip() or None,
                "voltaje": self.campos["voltaje"].get().strip() or None,
                "precio_venta": a_decimal(self.campos["precio_venta"].get(), "El precio de venta"),
                "precio_mayoreo": a_decimal(self.campos["precio_mayoreo"].get(), "El precio de mayoreo")
                    if self.campos["precio_mayoreo"].get().strip() else None,
                "costo": a_decimal(self.campos["costo"].get(), "El costo") if self.campos["costo"].get().strip() else None,
                "stock_minimo": a_entero(self.campos["stock_minimo"].get(), "El stock mínimo"),
                "notas": self.campos["notas"].get().strip() or None,
            }
            if not campos["nombre"]:
                raise ErrorApp("El nombre del producto es obligatorio.")
            editar_producto(self.item, campos)
        except Exception as e:
            self.master._error(e); return
        messagebox.showinfo("Guardado", "Los cambios se guardaron.")

    def _alternar_baja(self):
        nuevo_activo = not self.p["activo"]
        if nuevo_activo or messagebox.askyesno("Dar de baja",
                "El producto dejará de aparecer en ventas e inventario. No se borra: se puede reactivar.\n\n¿Continuar?"):
            try:
                cambiar_activo_producto(self.item, nuevo_activo)
            except Exception as e:
                self.master._error(e); return
            self.p["activo"] = nuevo_activo
            self._actualizar_boton_baja()


class DialogoNuevoProducto(Dialogo):
    def __init__(self, master):
        super().__init__(master, "Nuevo producto")
        self.geometry("480x560")
        frm = ttk.Frame(self, padding=14); frm.pack(fill="both", expand=True)

        def fila(etq):
            ttk.Label(frm, text=etq).pack(anchor="w", pady=(6, 0))
            e = ttk.Entry(frm, width=44); e.pack(fill="x")
            return e

        ttk.Label(frm, text="Categoría y subcategoría").pack(anchor="w")
        self.cb_sub = ttk.Combobox(frm, state="readonly", width=44)
        opciones = []
        self._subs = {}
        for c in master.categorias:
            for s in c["subcategorias"]:
                etiqueta = f"{c['nombre']} · {s['nombre']}"
                opciones.append(etiqueta); self._subs[etiqueta] = s["id"]
        self.cb_sub["values"] = opciones
        self.cb_sub.pack(fill="x")

        self.ent_nombre = fila("Nombre del producto")
        self.ent_desc = fila("Descripción (opcional)")
        self.ent_base = fila("Base o socket (opcional)")
        self.ent_leds = fila("Número de LEDs (opcional)")
        self.ent_car = fila("Característica (opcional)")
        self.ent_medida = fila("Medida (opcional)")
        self.ent_volt = fila("Voltaje (opcional)")

        ttk.Label(frm, text="Se vende por").pack(anchor="w", pady=(6, 0))
        self.cb_unidad = ttk.Combobox(frm, state="readonly", values=list(UNIDADES)); self.cb_unidad.set("pza")
        self.cb_unidad.pack(fill="x")
        self.ent_precio = fila("Precio de venta (MXN)")
        self.ent_minimo = fila("Stock mínimo (piezas)"); self.ent_minimo.insert(0, "10")
        ttk.Label(frm, text="Variantes, una por renglón (color, medida o base)").pack(anchor="w", pady=(6, 0))
        self.txt_variantes = tk.Text(frm, height=4, width=44); self.txt_variantes.pack(fill="x")

        ttk.Button(frm, text="Crear producto", command=self._crear).pack(anchor="e", pady=12)

    def _crear(self):
        try:
            etiqueta = self.cb_sub.get()
            if etiqueta not in self._subs:
                raise ErrorApp("Elige una categoría y subcategoría.")
            nombre = self.ent_nombre.get().strip()
            if not nombre:
                raise ErrorApp("El nombre del producto es obligatorio.")
            unidad = self.cb_unidad.get()
            campos = dict(
                nombre=nombre, descripcion=self.ent_desc.get().strip() or None,
                base_socket=self.ent_base.get().strip() or None,
                num_leds=int(self.ent_leds.get()) if self.ent_leds.get().strip() else None,
                caracteristica=self.ent_car.get().strip() or None, medida=self.ent_medida.get().strip() or None,
                voltaje=self.ent_volt.get().strip() or None, unidad_venta=unidad, piezas_por_unidad=PZS.get(unidad, 1),
                precio_venta=a_decimal(self.ent_precio.get(), "El precio de venta"),
                stock_minimo=a_entero(self.ent_minimo.get(), "El stock mínimo") if self.ent_minimo.get().strip() else 10,
            )
            variantes = [l.strip() for l in self.txt_variantes.get("1.0", "end").splitlines() if l.strip()] or ["Único"]
            item = alta_producto(self._subs[etiqueta], campos, variantes)
        except Exception as e:
            self.master._error(e); return
        messagebox.showinfo("Producto creado", f"Se creó el producto con el ITEM {item}.")
        self.destroy()


if __name__ == "__main__":
    app = App()
    app.mainloop()
