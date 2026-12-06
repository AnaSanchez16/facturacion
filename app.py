"""
Sistema de Facturación para Tienda con Facturación Electrónica (e-CF DGII)
Ejecutar:  python app.py   ->  http://localhost:5000   (usuario: admin / clave: admin123)
"""
import csv
import io
import os
import secrets
import sqlite3
import threading
import time
from datetime import datetime, date, timedelta
from functools import wraps

from flask import (Flask, render_template, request, redirect, url_for, flash, session,
                   jsonify, g, Response, abort)
from werkzeug.security import generate_password_hash, check_password_hash

import ecf
import dgii_client

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("FACTURACION_DB", os.path.join(BASE_DIR, "facturacion.db"))

app = Flask(__name__)


def _clave_secreta():
    """Clave para firmar las sesiones. Se genera una al azar en cada instalacion y se guarda
    en secret_key.txt (nunca use una clave fija: con ella cualquiera podria hacerse pasar por admin)."""
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    ruta = os.path.join(os.path.dirname(DB_PATH) or BASE_DIR, "secret_key.txt")
    if os.path.exists(ruta):
        with open(ruta, encoding="utf-8") as f:
            k = f.read().strip()
        if len(k) >= 32:
            return k
    k = secrets.token_hex(32)
    with open(ruta, "w", encoding="utf-8") as f:
        f.write(k)
    return k


app.secret_key = _clave_secreta()
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  PERMANENT_SESSION_LIFETIME=timedelta(hours=12))
CLAVE_INICIAL = "admin123"


# ---------------------------------------------------------------- base de datos
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, timeout=20)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    nuevo = not os.path.exists(DB_PATH)
    db = sqlite3.connect(DB_PATH)
    with open(os.path.join(BASE_DIR, "schema.sql"), encoding="utf-8") as f:
        db.executescript(f.read())
    if nuevo:
        db.execute("INSERT INTO empresa (id) VALUES (1)")
        db.execute("INSERT INTO usuarios (usuario,nombre,clave_hash,rol) VALUES (?,?,?,?)",
                   ("admin", "Administrador", generate_password_hash("admin123"), "admin"))
        db.execute("INSERT INTO clientes (tipo_doc,documento,nombre) VALUES ('NINGUNO','','CONSUMIDOR FINAL')")
        venc = (date.today().replace(month=12, day=31) + timedelta(days=365)).isoformat()
        for t in (31, 32, 33, 34):
            db.execute("INSERT INTO secuencias (tipo_ecf,desde,hasta,actual,vencimiento) VALUES (?,1,10000,0,?)",
                       (t, venc))
        for c in ("General", "Alimentos", "Bebidas", "Limpieza"):
            db.execute("INSERT INTO categorias (nombre) VALUES (?)", (c,))
        demo = [("7460001", "Arroz Selecto 5 lb", 2, 1, 210, 250, 0, 50),
                ("7460002", "Aceite de soya 1 L", 2, 1, 160, 195, 18, 40),
                ("7460003", "Refresco cola 2 L", 3, 1, 70, 95, 18, 60),
                ("7460004", "Agua 20 oz", 3, 1, 12, 20, 18, 120),
                ("7460005", "Detergente 1 kg", 4, 1, 130, 175, 18, 30),
                ("SERV01", "Servicio de entrega", 1, 2, 0, 150, 18, 0)]
        for cod, nom, cat, tipo, costo, precio, tasa, stock in demo:
            db.execute("""INSERT INTO productos (codigo,nombre,categoria_id,tipo,costo,precio,tasa_itbis,stock,stock_minimo)
                          VALUES (?,?,?,?,?,?,?,?,5)""", (cod, nom, cat, tipo, costo, precio, tasa, stock))
    db.commit()
    db.close()


def empresa():
    return get_db().execute("SELECT * FROM empresa WHERE id=1").fetchone()


# ---------------------------------------------------------------- autenticación
def login_requerido(f):
    @wraps(f)
    def w(*a, **k):
        if "uid" not in session:
            return redirect(url_for("login", next=request.path))
        if session.get("debe_cambiar") and request.endpoint not in ("cambiar_clave", "logout"):
            flash("Por seguridad, cambie la contraseña inicial antes de continuar.", "error")
            return redirect(url_for("cambiar_clave"))
        return f(*a, **k)
    return w


def admin_requerido(f):
    @wraps(f)
    @login_requerido
    def w(*a, **k):
        if session.get("rol") != "admin":
            flash("Solo el administrador puede acceder a esta sección.", "error")
            return redirect(url_for("inicio"))
        return f(*a, **k)
    return w


@app.context_processor
def globales():
    return {"TIPOS_ECF": ecf.TIPOS_ECF, "FORMAS_PAGO": ecf.FORMAS_PAGO,
            "usuario_nombre": session.get("nombre"), "rol": session.get("rol"),
            "ahora": datetime.now()}


@app.template_filter("dinero")
def dinero(v):
    return f"RD$ {float(v or 0):,.2f}"


_intentos = {}
_intentos_lock = threading.Lock()


def _destino_seguro(nxt):
    """Solo permite volver a una pagina de este mismo sistema."""
    if nxt and nxt.startswith("/") and not nxt.startswith("//") and "\\" not in nxt:
        return nxt
    return url_for("inicio")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        usuario = request.form["usuario"].strip()
        llave = f"{request.remote_addr}|{usuario.lower()}"
        with _intentos_lock:
            n, hasta = _intentos.get(llave, (0, 0))
            if hasta > time.time():
                flash("Demasiados intentos fallidos. Espere 5 minutos.", "error")
                return render_template("login.html")
        u = get_db().execute("SELECT * FROM usuarios WHERE usuario=? AND activo=1", (usuario,)).fetchone()
        if u and check_password_hash(u["clave_hash"], request.form["clave"]):
            with _intentos_lock:
                _intentos.pop(llave, None)
            session.clear()
            session.permanent = True
            session.update(uid=u["id"], nombre=u["nombre"], rol=u["rol"],
                           debe_cambiar=request.form["clave"] == CLAVE_INICIAL)
            if session["debe_cambiar"]:
                return redirect(url_for("cambiar_clave"))
            return redirect(_destino_seguro(request.args.get("next")))
        with _intentos_lock:
            n += 1
            _intentos[llave] = (0, time.time() + 300) if n >= 5 else (n, 0)
        flash("Usuario o contraseña incorrectos.", "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------------------------------------------------------------- inicio
@app.route("/")
@login_requerido
def inicio():
    db = get_db()
    hoy = date.today().isoformat()
    mes = hoy[:7]
    # la factura anulada y su nota de credito se compensan (igual que en Reportes)
    q = "SELECT COUNT(*) n, COALESCE(SUM(CASE WHEN tipo_ecf=34 THEN -total ELSE total END),0) t FROM facturas WHERE fecha LIKE ?"
    v_hoy = db.execute(q, (hoy + "%",)).fetchone()
    v_mes = db.execute(q, (mes + "%",)).fetchone()
    bajo = db.execute("SELECT * FROM productos WHERE activo=1 AND tipo=1 AND stock<=stock_minimo ORDER BY stock").fetchall()
    ult = db.execute("""SELECT f.*, c.nombre cliente FROM facturas f LEFT JOIN clientes c ON c.id=f.cliente_id
                        ORDER BY f.id DESC LIMIT 8""").fetchall()
    pend = db.execute("SELECT COUNT(*) FROM facturas WHERE estado_dgii='PENDIENTE'").fetchone()[0]
    return render_template("inicio.html", v_hoy=v_hoy, v_mes=v_mes, bajo=bajo, ult=ult, pend=pend)


# ---------------------------------------------------------------- productos
@app.route("/productos")
@login_requerido
def productos():
    q = request.args.get("q", "").strip()
    sql = """SELECT p.*, c.nombre categoria FROM productos p LEFT JOIN categorias c ON c.id=p.categoria_id
             WHERE p.activo=1"""
    args = []
    if q:
        sql += " AND (p.nombre LIKE ? OR p.codigo LIKE ?)"
        args = [f"%{q}%", f"%{q}%"]
    rows = get_db().execute(sql + " ORDER BY p.nombre", args).fetchall()
    return render_template("productos.html", productos=rows, q=q)


@app.route("/productos/nuevo", methods=["GET", "POST"])
@app.route("/productos/<int:pid>", methods=["GET", "POST"])
@admin_requerido
def producto_form(pid=None):
    db = get_db()
    p = db.execute("SELECT * FROM productos WHERE id=?", (pid,)).fetchone() if pid else None
    if request.method == "POST":
        f = request.form
        datos = (f["codigo"].strip(), f["nombre"].strip(), f.get("categoria_id") or None, int(f["tipo"]),
                 f["unidad"] or "UND", float(f["costo"] or 0), float(f["precio"]), float(f["tasa_itbis"]),
                 float(f["stock_minimo"] or 0))
        try:
            if p:
                db.execute("""UPDATE productos SET codigo=?,nombre=?,categoria_id=?,tipo=?,unidad=?,costo=?,precio=?,
                              tasa_itbis=?,stock_minimo=? WHERE id=?""", datos + (pid,))
            else:
                cur = db.execute("""INSERT INTO productos (codigo,nombre,categoria_id,tipo,unidad,costo,precio,tasa_itbis,
                                    stock_minimo,stock) VALUES (?,?,?,?,?,?,?,?,?,?)""", datos + (float(f["stock"] or 0),))
                if float(f["stock"] or 0):
                    db.execute("INSERT INTO movimientos_inventario (producto_id,tipo,cantidad,referencia,usuario_id) VALUES (?,?,?,?,?)",
                               (cur.lastrowid, "ENTRADA", float(f["stock"]), "Inventario inicial", session["uid"]))
            db.commit()
            flash("Producto guardado.", "ok")
            return redirect(url_for("productos"))
        except sqlite3.IntegrityError:
            flash("Ya existe un producto con ese código.", "error")
    cats = db.execute("SELECT * FROM categorias ORDER BY nombre").fetchall()
    return render_template("producto_form.html", p=p, cats=cats)


@app.route("/productos/<int:pid>/eliminar", methods=["POST"])
@admin_requerido
def producto_eliminar(pid):
    get_db().execute("UPDATE productos SET activo=0 WHERE id=?", (pid,))
    get_db().commit()
    flash("Producto desactivado.", "ok")
    return redirect(url_for("productos"))


@app.route("/categorias", methods=["POST"])
@admin_requerido
def categoria_nueva():
    try:
        get_db().execute("INSERT INTO categorias (nombre) VALUES (?)", (request.form["nombre"].strip(),))
        get_db().commit()
        flash("Categoría creada.", "ok")
    except sqlite3.IntegrityError:
        flash("Esa categoría ya existe.", "error")
    return redirect(request.referrer or url_for("productos"))


# ---------------------------------------------------------------- inventario
@app.route("/inventario", methods=["GET", "POST"])
@login_requerido
def inventario():
    db = get_db()
    if request.method == "POST":
        if session.get("rol") != "admin":
            abort(403)
        pid = int(request.form["producto_id"])
        tipo = request.form["tipo"]
        cant = float(request.form["cantidad"])
        if tipo == "SALIDA":
            cant = -abs(cant)
        if tipo == "AJUSTE":  # fija el stock al valor indicado
            actual = db.execute("SELECT stock FROM productos WHERE id=?", (pid,)).fetchone()[0]
            cant = cant - actual
        db.execute("UPDATE productos SET stock=stock+? WHERE id=?", (cant, pid))
        db.execute("INSERT INTO movimientos_inventario (producto_id,tipo,cantidad,referencia,usuario_id) VALUES (?,?,?,?,?)",
                   (pid, tipo, cant, request.form.get("referencia", ""), session["uid"]))
        db.commit()
        flash("Movimiento registrado.", "ok")
        return redirect(url_for("inventario"))
    prods = db.execute("SELECT * FROM productos WHERE activo=1 AND tipo=1 ORDER BY nombre").fetchall()
    movs = db.execute("""SELECT m.*, p.nombre producto, p.codigo, u.nombre usuario FROM movimientos_inventario m
                         JOIN productos p ON p.id=m.producto_id LEFT JOIN usuarios u ON u.id=m.usuario_id
                         ORDER BY m.id DESC LIMIT 100""").fetchall()
    valor = db.execute("SELECT COALESCE(SUM(stock*costo),0) FROM productos WHERE activo=1 AND tipo=1").fetchone()[0]
    return render_template("inventario.html", prods=prods, movs=movs, valor=valor)


# ---------------------------------------------------------------- clientes
@app.route("/clientes")
@login_requerido
def clientes():
    q = request.args.get("q", "").strip()
    sql, args = "SELECT * FROM clientes WHERE activo=1", []
    if q:
        sql += " AND (nombre LIKE ? OR documento LIKE ?)"
        args = [f"%{q}%", f"%{q}%"]
    return render_template("clientes.html", clientes=get_db().execute(sql + " ORDER BY nombre", args).fetchall(), q=q)


@app.route("/clientes/nuevo", methods=["GET", "POST"])
@app.route("/clientes/<int:cid>", methods=["GET", "POST"])
@login_requerido
def cliente_form(cid=None):
    db = get_db()
    c = db.execute("SELECT * FROM clientes WHERE id=?", (cid,)).fetchone() if cid else None
    if request.method == "POST":
        f = request.form
        doc = f["documento"].strip().replace("-", "")
        if f["tipo_doc"] == "RNC" and len(doc) not in (9, 11):
            flash("El RNC debe tener 9 dígitos (o 11 si es cédula).", "error")
        elif f["tipo_doc"] == "CEDULA" and len(doc) != 11:
            flash("La cédula debe tener 11 dígitos.", "error")
        else:
            datos = (f["tipo_doc"], doc, f["nombre"].strip(), f["direccion"], f["telefono"], f["correo"])
            if c:
                db.execute("UPDATE clientes SET tipo_doc=?,documento=?,nombre=?,direccion=?,telefono=?,correo=? WHERE id=?",
                           datos + (cid,))
            else:
                db.execute("INSERT INTO clientes (tipo_doc,documento,nombre,direccion,telefono,correo) VALUES (?,?,?,?,?,?)", datos)
            db.commit()
            flash("Cliente guardado.", "ok")
            return redirect(url_for("clientes"))
    return render_template("cliente_form.html", c=c)


# ---------------------------------------------------------------- punto de venta
@app.route("/pos")
@login_requerido
def pos():
    db = get_db()
    clientes_ = db.execute("SELECT id,nombre,documento,tipo_doc FROM clientes WHERE activo=1 ORDER BY id=1 DESC, nombre").fetchall()
    return render_template("pos.html", clientes=clientes_)


@app.route("/api/productos")
@login_requerido
def api_productos():
    q = request.args.get("q", "").strip()
    rows = get_db().execute("""SELECT id,codigo,nombre,precio,tasa_itbis,stock,tipo FROM productos
                               WHERE activo=1 AND (nombre LIKE ? OR codigo=? OR codigo LIKE ?)
                               ORDER BY codigo=? DESC, nombre LIMIT 20""",
                            (f"%{q}%", q, f"{q}%", q)).fetchall()
    return jsonify([dict(r) for r in rows])


def siguiente_encf(db, tipo):
    s = db.execute("""SELECT * FROM secuencias WHERE tipo_ecf=? AND activo=1 AND actual<hasta
                      AND vencimiento>=date('now','localtime') ORDER BY id LIMIT 1""", (tipo,)).fetchone()
    if not s:
        raise ValueError(f"No hay secuencia e-NCF disponible para el tipo {tipo}. Regístrela en Secuencias.")
    num = s["actual"] + 1
    db.execute("UPDATE secuencias SET actual=? WHERE id=?", (num, s["id"]))
    return f"E{tipo}{num:010d}", s


def calcular_lineas(items, db, verificar_stock=True):
    lineas = []
    pedido = {}
    for i, it in enumerate(items, 1):
        p = db.execute("SELECT * FROM productos WHERE id=? AND activo=1", (int(it["producto_id"]),)).fetchone()
        if not p:
            raise ValueError("Producto no encontrado.")
        cant = float(it["cantidad"])
        if not cant > 0 or cant > 1e7:
            raise ValueError(f"Cantidad inválida para {p['nombre']}.")
        pedido[p["id"]] = pedido.get(p["id"], 0) + cant
        if verificar_stock and p["tipo"] == 1 and pedido[p["id"]] > p["stock"]:
            raise ValueError(f"Stock insuficiente de {p['nombre']} (disponible: {p['stock']:g}).")
        # el precio siempre sale del sistema (el navegador no puede cambiarlo)
        precio = float(p["precio"])
        bruto = round(cant * precio, 2)
        desc = float(it.get("descuento", 0) or 0)
        if desc < 0:
            raise ValueError(f"El descuento de {p['nombre']} no puede ser negativo.")
        desc = round(min(desc, bruto), 2)
        monto = round(bruto - desc, 2)
        tasa = p["tasa_itbis"]
        itbis = round(monto * tasa / 100, 2) if tasa > 0 else 0.0
        lineas.append({"linea": i, "producto_id": p["id"], "codigo": p["codigo"], "descripcion": p["nombre"],
                       "tipo": p["tipo"], "unidad": p["unidad"], "cantidad": cant, "precio": precio,
                       "descuento": desc, "tasa_itbis": tasa, "itbis": itbis, "monto": monto, "bruto": bruto})
    if not lineas:
        raise ValueError("La factura no tiene productos.")
    return lineas


def guardar_comprobante(db, tipo, cliente_id, lineas, forma_pago, recibido=0, ref=None, notas=""):
    emp = empresa()
    cliente = db.execute("SELECT * FROM clientes WHERE id=?", (cliente_id,)).fetchone()
    if not cliente:
        raise ValueError("Cliente no válido.")
    if tipo in (31, 33) and (cliente["tipo_doc"] != "RNC" or not cliente["documento"]):
        raise ValueError("La Factura de Crédito Fiscal requiere un cliente con RNC.")
    subtotal = round(sum(l["bruto"] for l in lineas), 2)
    descuento = round(sum(l["descuento"] for l in lineas), 2)
    gravado = round(sum(l["monto"] for l in lineas if l["tasa_itbis"] >= 0), 2)
    exento = round(sum(l["monto"] for l in lineas if l["tasa_itbis"] < 0), 2)
    itbis = round(sum(l["itbis"] for l in lineas), 2)
    total = round(gravado + exento + itbis, 2)
    if tipo == 32 and total >= ecf.LIMITE_CONSUMO and not cliente["documento"]:
        raise ValueError("Facturas de consumo desde RD$250,000 requieren identificar al comprador.")
    tipo_pago = 2 if forma_pago == 4 else 1
    recibido = float(recibido or 0)
    if forma_pago == 1 and tipo != 34 and recibido and recibido < total:
        raise ValueError("El monto recibido es menor que el total.")
    cambio = round(recibido - total, 2) if forma_pago == 1 and recibido else 0

    encf, sec = siguiente_encf(db, tipo)
    fecha = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur = db.execute("""INSERT INTO facturas (encf,tipo_ecf,fecha,cliente_id,usuario_id,forma_pago,tipo_pago,subtotal,
                        descuento,monto_gravado,monto_exento,itbis,total,monto_recibido,cambio,factura_ref_id,notas)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (encf, tipo, fecha, cliente_id, session.get("uid"), forma_pago, tipo_pago, subtotal, descuento,
                      gravado, exento, itbis, total, recibido, cambio, ref["id"] if ref else None, notas))
    fid = cur.lastrowid
    signo = 1 if tipo == 34 else -1  # nota de crédito devuelve inventario
    for l in lineas:
        db.execute("""INSERT INTO factura_detalle (factura_id,linea,producto_id,codigo,descripcion,tipo,unidad,cantidad,
                      precio,descuento,tasa_itbis,itbis,monto) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (fid, l["linea"], l["producto_id"], l["codigo"], l["descripcion"], l["tipo"], l["unidad"],
                    l["cantidad"], l["precio"], l["descuento"], l["tasa_itbis"], l["itbis"], l["monto"]))
        if l["tipo"] == 1 and tipo in (31, 32, 34):
            db.execute("UPDATE productos SET stock=stock+? WHERE id=?", (signo * l["cantidad"], l["producto_id"]))
            db.execute("INSERT INTO movimientos_inventario (producto_id,tipo,cantidad,referencia,usuario_id) VALUES (?,?,?,?,?)",
                       (l["producto_id"], "DEVOLUCION" if tipo == 34 else "SALIDA", signo * l["cantidad"], encf,
                        session.get("uid")))
    fac = db.execute("SELECT * FROM facturas WHERE id=?", (fid,)).fetchone()
    fecha_firma = datetime.now().replace(microsecond=0)
    xml = ecf.construir_xml(fac, lineas, emp, cliente, sec, ref, fecha_firma=fecha_firma)
    res = ecf.procesar(xml, emp, fecha_firma=fecha_firma)
    db.execute("UPDATE facturas SET xml=?, codigo_seguridad=?, firmado=?, fecha_firma=? WHERE id=?",
               (res["xml"], res["codigo_seguridad"], res["firmado"], res["fecha_firma"], fid))
    return fid, res.get("error")


@app.route("/api/facturar", methods=["POST"])
@login_requerido
def api_facturar():
    data = request.get_json(force=True, silent=True) or {}
    db = get_db()
    try:
        tipo = int(data.get("tipo", 32))
        if tipo not in (31, 32):
            raise ValueError("Desde el punto de venta solo se emiten E31 o E32. Las notas de crédito se hacen anulando la factura.")
        forma = int(data.get("forma_pago", 1))
        if forma not in ecf.FORMAS_PAGO:
            raise ValueError("Forma de pago no válida.")
        db.execute("BEGIN IMMEDIATE")  # una venta a la vez: evita e-NCF repetidos y stock negativo
        lineas = calcular_lineas(data.get("items", []), db)
        fid, err = guardar_comprobante(db, tipo, int(data.get("cliente_id", 1)), lineas,
                                       forma, data.get("recibido", 0), notas=str(data.get("notas", ""))[:500])
        db.commit()
    except (ValueError, TypeError, KeyError) as e:
        db.rollback()
        msg = str(e) if isinstance(e, ValueError) else "Datos de la venta no válidos."
        return jsonify({"ok": False, "error": msg}), 400
    except sqlite3.Error as e:
        db.rollback()
        return jsonify({"ok": False, "error": f"No se pudo guardar la venta, intente de nuevo ({e})."}), 500
    return jsonify({"ok": True, "id": fid, "url": url_for("factura_ver", fid=fid),
                    "aviso": f"No se pudo firmar: {err}" if err else None})


# ---------------------------------------------------------------- facturas
@app.route("/facturas")
@login_requerido
def facturas():
    desde = request.args.get("desde") or (date.today() - timedelta(days=30)).isoformat()
    hasta = request.args.get("hasta") or date.today().isoformat()
    q = request.args.get("q", "").strip()
    sql = """SELECT f.*, c.nombre cliente FROM facturas f LEFT JOIN clientes c ON c.id=f.cliente_id
             WHERE date(f.fecha) BETWEEN ? AND ?"""
    args = [desde, hasta]
    if q:
        sql += " AND (f.encf LIKE ? OR c.nombre LIKE ? OR c.documento LIKE ?)"
        args += [f"%{q}%"] * 3
    rows = get_db().execute(sql + " ORDER BY f.id DESC", args).fetchall()
    return render_template("facturas.html", facturas=rows, desde=desde, hasta=hasta, q=q)


def cargar_factura(fid):
    db = get_db()
    f = db.execute("SELECT * FROM facturas WHERE id=?", (fid,)).fetchone()
    if not f:
        abort(404)
    det = db.execute("SELECT * FROM factura_detalle WHERE factura_id=? ORDER BY linea", (fid,)).fetchall()
    c = db.execute("SELECT * FROM clientes WHERE id=?", (f["cliente_id"],)).fetchone()
    ref = db.execute("SELECT * FROM facturas WHERE id=?", (f["factura_ref_id"],)).fetchone() if f["factura_ref_id"] else None
    return f, det, c, ref


@app.route("/facturas/<int:fid>")
@login_requerido
def factura_ver(fid):
    f, det, c, ref = cargar_factura(fid)
    emp = empresa()
    url = ecf.url_qr(f, emp, c)
    usuario = get_db().execute("SELECT nombre FROM usuarios WHERE id=?", (f["usuario_id"],)).fetchone()
    nc = get_db().execute("SELECT * FROM facturas WHERE factura_ref_id=?", (fid,)).fetchone()
    return render_template("factura_ver.html", f=f, det=det, c=c, ref=ref, emp=emp, qr=ecf.qr_svg(url),
                           url_qr=url, usuario=usuario, nc=nc, ticket=request.args.get("ticket"))


@app.route("/facturas/<int:fid>/xml")
@login_requerido
def factura_xml(fid):
    f, *_ = cargar_factura(fid)
    return Response(f["xml"], mimetype="application/xml",
                    headers={"Content-Disposition": f"attachment; filename={empresa()['rnc']}{f['encf']}.xml"})


@app.route("/facturas/<int:fid>/anular", methods=["POST"])
@admin_requerido
def factura_anular(fid):
    db = get_db()
    f, det, c, _ = cargar_factura(fid)
    if f["estado"] != "EMITIDA" or f["tipo_ecf"] not in (31, 32):
        flash("Esta factura no se puede anular.", "error")
        return redirect(url_for("factura_ver", fid=fid))
    # Los e-CF no se eliminan: se anulan emitiendo una Nota de Crédito (34) por el total.
    lineas = [{**dict(d), "bruto": round(d["cantidad"] * d["precio"], 2)} for d in det]
    try:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT estado FROM facturas WHERE id=?", (fid,)).fetchone()[0] != "EMITIDA":
            raise ValueError("Esta factura ya fue anulada.")
        nid, _ = guardar_comprobante(db, 34, f["cliente_id"], lineas, f["forma_pago"], ref=f,
                                     notas=request.form.get("motivo", "Anulación"))
        db.execute("UPDATE facturas SET estado='ANULADA' WHERE id=?", (fid,))
        db.commit()
    except (ValueError, sqlite3.Error) as e:
        db.rollback()
        flash(str(e), "error")
        return redirect(url_for("factura_ver", fid=fid))
    flash("Factura anulada. Se emitió la Nota de Crédito correspondiente.", "ok")
    return redirect(url_for("factura_ver", fid=nid))


@app.route("/facturas/<int:fid>/enviar", methods=["POST"])
@admin_requerido
def factura_enviar(fid):
    db = get_db()
    f, *_ = cargar_factura(fid)
    emp = empresa()
    try:
        if ecf.es_resumen(f):
            r = dgii_client.enviar_rfce(emp, f)
            if r["ok"]:
                db.execute("UPDATE facturas SET estado_dgii=?, mensaje_dgii=? WHERE id=?",
                           (r["estado"], r["mensaje"], fid))
                flash(f"Resumen (RFCE) enviado a la DGII. Estado: {r['estado']}",
                                          "ok" if r["estado"] in ("ACEPTADA", "ACEPTADA CONDICIONAL") else "error")
            else:
                db.execute("UPDATE facturas SET mensaje_dgii=? WHERE id=?", (r["mensaje"], fid))
                flash(r["mensaje"], "error")
            db.commit()
            return redirect(url_for("factura_ver", fid=fid))
        r = dgii_client.enviar_ecf(emp, f)
        if r["ok"]:
            db.execute("UPDATE facturas SET estado_dgii='ENVIADA', track_id=?, mensaje_dgii=? WHERE id=?",
                       (r["trackId"], r["mensaje"], fid))
            flash(f"Enviada a la DGII. TrackId: {r['trackId']}", "ok")
        else:
            db.execute("UPDATE facturas SET mensaje_dgii=? WHERE id=?", (r["mensaje"], fid))
            flash(r["mensaje"], "error")
    except Exception as e:
        flash(f"Error de comunicación con la DGII: {e}", "error")
    db.commit()
    return redirect(url_for("factura_ver", fid=fid))


@app.route("/facturas/<int:fid>/estado", methods=["POST"])
@admin_requerido
def factura_estado(fid):
    db = get_db()
    f, *_ = cargar_factura(fid)
    try:
        r = dgii_client.consultar_estado(empresa(), f["track_id"])
        db.execute("UPDATE facturas SET estado_dgii=?, mensaje_dgii=? WHERE id=?",
                   (r["estado"] or f["estado_dgii"], str(r["mensajes"]), fid))
        db.commit()
        flash(f"Estado DGII: {r['estado']}", "ok")
    except Exception as e:
        flash(f"Error consultando estado: {e}", "error")
    return redirect(url_for("factura_ver", fid=fid))


# ---------------------------------------------------------------- reportes
@app.route("/reportes")
@login_requerido
def reportes():
    db = get_db()
    desde = request.args.get("desde") or date.today().replace(day=1).isoformat()
    hasta = request.args.get("hasta") or date.today().isoformat()
    r = (desde, hasta)
    sgn = "CASE WHEN f.tipo_ecf=34 THEN -1 ELSE 1 END"
    tot = db.execute(f"""SELECT COUNT(*) n, COALESCE(SUM({sgn}*f.monto_gravado),0) gravado,
                        COALESCE(SUM({sgn}*f.monto_exento),0) exento, COALESCE(SUM({sgn}*f.itbis),0) itbis,
                        COALESCE(SUM({sgn}*f.total),0) total FROM facturas f
                        WHERE date(f.fecha) BETWEEN ? AND ?""", r).fetchone()
    por_dia = db.execute(f"""SELECT date(f.fecha) dia, COUNT(*) n, SUM({sgn}*f.total) total FROM facturas f
                            WHERE date(f.fecha) BETWEEN ? AND ? GROUP BY dia ORDER BY dia""", r).fetchall()
    por_tipo = db.execute(f"""SELECT f.tipo_ecf, COUNT(*) n, SUM(f.total) total FROM facturas f
                             WHERE date(f.fecha) BETWEEN ? AND ? GROUP BY f.tipo_ecf""", r).fetchall()
    por_pago = db.execute(f"""SELECT f.forma_pago, COUNT(*) n, SUM({sgn}*f.total) total FROM facturas f
                             WHERE date(f.fecha) BETWEEN ? AND ? GROUP BY f.forma_pago""", r).fetchall()
    top = db.execute(f"""SELECT d.codigo, d.descripcion, SUM({sgn}*d.cantidad) cant, SUM({sgn}*(d.monto+d.itbis)) total,
                        SUM({sgn}*(d.monto - d.cantidad*COALESCE(p.costo,0))) ganancia
                        FROM factura_detalle d JOIN facturas f ON f.id=d.factura_id LEFT JOIN productos p ON p.id=d.producto_id
                        WHERE date(f.fecha) BETWEEN ? AND ? GROUP BY d.codigo ORDER BY total DESC LIMIT 15""", r).fetchall()
    return render_template("reportes.html", tot=tot, por_dia=por_dia, por_tipo=por_tipo, por_pago=por_pago,
                           top=top, desde=desde, hasta=hasta)


@app.route("/reportes/607.csv")
@admin_requerido
def reporte_607():
    """Formato 607 (Ventas de Bienes y Servicios) - base para el envío mensual a la DGII."""
    desde = request.args.get("desde")
    hasta = request.args.get("hasta")
    rows = get_db().execute("""SELECT f.*, c.documento, c.tipo_doc, r.encf ref_encf FROM facturas f
                               LEFT JOIN clientes c ON c.id=f.cliente_id LEFT JOIN facturas r ON r.id=f.factura_ref_id
                               WHERE date(f.fecha) BETWEEN ? AND ? ORDER BY f.fecha""", (desde, hasta)).fetchall()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["RNC/Cédula", "Tipo Id", "NCF", "NCF Modificado", "Tipo Ingreso", "Fecha Comprobante",
                "Monto Facturado", "ITBIS Facturado", "Efectivo", "Cheque/Transf.", "Tarjeta", "Crédito"])
    for f in rows:
        tid = {"RNC": 1, "CEDULA": 2}.get(f["tipo_doc"], 3) if f["documento"] else ""
        montos = {1: 0, 2: 0, 3: 0, 4: 0}
        montos[f["forma_pago"] if f["forma_pago"] in montos else 1] = f["total"]
        w.writerow([f["documento"] or "", tid, f["encf"], f["ref_encf"] or "", "01", f["fecha"][:10].replace("-", ""),
                    f"{f['monto_gravado'] + f['monto_exento']:.2f}", f"{f['itbis']:.2f}",
                    *[f"{montos[k]:.2f}" for k in (1, 2, 3, 4)]])
    return Response("﻿" + out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=607_{desde}_{hasta}.csv"})


# ---------------------------------------------------------------- configuración
@app.route("/secuencias", methods=["GET", "POST"])
@admin_requerido
def secuencias():
    db = get_db()
    if request.method == "POST":
        f = request.form
        desde, hasta = int(f["desde"]), int(f["hasta"])
        if hasta < desde:
            flash("El rango no es válido.", "error")
        else:
            db.execute("INSERT INTO secuencias (tipo_ecf,desde,hasta,actual,vencimiento) VALUES (?,?,?,?,?)",
                       (int(f["tipo_ecf"]), desde, hasta, desde - 1, f["vencimiento"]))
            db.commit()
            flash("Secuencia registrada.", "ok")
        return redirect(url_for("secuencias"))
    rows = db.execute("SELECT * FROM secuencias ORDER BY tipo_ecf, id").fetchall()
    return render_template("secuencias.html", secuencias=rows, hoy=date.today().isoformat())


@app.route("/secuencias/<int:sid>/toggle", methods=["POST"])
@admin_requerido
def secuencia_toggle(sid):
    get_db().execute("UPDATE secuencias SET activo=1-activo WHERE id=?", (sid,))
    get_db().commit()
    return redirect(url_for("secuencias"))


@app.route("/empresa", methods=["GET", "POST"])
@admin_requerido
def empresa_config():
    db = get_db()
    if request.method == "POST":
        f = request.form
        campos = ["rnc", "razon_social", "nombre_comercial", "direccion", "municipio", "provincia", "telefono",
                  "correo", "ambiente_dgii", "certificado_p12", "mensaje_factura"]
        vals = [f.get(k, "").strip() for k in campos]
        vals[0] = vals[0].replace("-", "")
        if not (vals[0].isdigit() and len(vals[0]) in (9, 11)):
            flash("El RNC de la empresa debe tener 9 dígitos (u 11 si es cédula).", "error")
            return redirect(url_for("empresa_config"))
        if vals[8] not in ("TesteCF", "CerteCF", "eCF"):
            flash("Ambiente DGII no válido.", "error")
            return redirect(url_for("empresa_config"))
        sql = "UPDATE empresa SET " + ",".join(f"{k}=?" for k in campos)
        if f.get("certificado_clave"):
            sql += ", certificado_clave=?"
            vals.append(f["certificado_clave"])
        db.execute(sql + " WHERE id=1", vals)
        db.commit()
        if vals[9] and not os.path.exists(vals[9]):
            flash("Atención: no se encontró el archivo del certificado en esa ruta.", "error")
        flash("Datos de la empresa guardados.", "ok")
        return redirect(url_for("empresa_config"))
    return render_template("empresa.html", e=empresa())


@app.route("/usuarios", methods=["GET", "POST"])
@admin_requerido
def usuarios():
    db = get_db()
    if request.method == "POST":
        f = request.form
        if len(f["clave"]) < 8 or f["rol"] not in ("admin", "cajero") or not f["usuario"].strip():
            flash("Revise los datos: usuario, rol y contraseña de al menos 8 caracteres.", "error")
            return redirect(url_for("usuarios"))
        try:
            db.execute("INSERT INTO usuarios (usuario,nombre,clave_hash,rol) VALUES (?,?,?,?)",
                       (f["usuario"].strip(), f["nombre"].strip(), generate_password_hash(f["clave"]), f["rol"]))
            db.commit()
            flash("Usuario creado.", "ok")
        except sqlite3.IntegrityError:
            flash("Ese nombre de usuario ya existe.", "error")
        return redirect(url_for("usuarios"))
    return render_template("usuarios.html", usuarios=db.execute("SELECT * FROM usuarios ORDER BY id").fetchall())


@app.route("/usuarios/<int:uid>/toggle", methods=["POST"])
@admin_requerido
def usuario_toggle(uid):
    if uid != session["uid"]:
        get_db().execute("UPDATE usuarios SET activo=1-activo WHERE id=?", (uid,))
        get_db().commit()
    return redirect(url_for("usuarios"))


@app.route("/cambiar-clave", methods=["GET", "POST"])
@login_requerido
def cambiar_clave():
    if request.method == "POST":
        db = get_db()
        u = db.execute("SELECT * FROM usuarios WHERE id=?", (session["uid"],)).fetchone()
        if not check_password_hash(u["clave_hash"], request.form["actual"]):
            flash("La contraseña actual no es correcta.", "error")
        elif len(request.form["nueva"]) < 8:
            flash("La nueva contraseña debe tener al menos 8 caracteres.", "error")
        elif request.form["nueva"] == CLAVE_INICIAL or request.form["nueva"] == request.form["actual"]:
            flash("Elija una contraseña distinta a la actual.", "error")
        else:
            db.execute("UPDATE usuarios SET clave_hash=? WHERE id=?",
                       (generate_password_hash(request.form["nueva"]), u["id"]))
            db.commit()
            session["debe_cambiar"] = False
            flash("Contraseña actualizada.", "ok")
            return redirect(url_for("inicio"))
    return render_template("cambiar_clave.html")


@app.route("/respaldo")
@admin_requerido
def respaldo():
    """Descarga una copia de la base de datos."""
    tmp = DB_PATH + ".respaldo.tmp"
    src, dst = sqlite3.connect(DB_PATH, timeout=20), sqlite3.connect(tmp)
    with dst:
        src.backup(dst)
    src.close(); dst.close()
    with open(tmp, "rb") as f:
        data = f.read()
    os.remove(tmp)
    nombre = f"respaldo_facturacion_{datetime.now():%Y%m%d_%H%M}.db"
    return Response(data, mimetype="application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename={nombre}"})


init_db()

if __name__ == "__main__":
    print("\n  Sistema de Facturación listo en  http://localhost:5000")
    print("  Primera vez: usuario admin / contraseña admin123 (el sistema le pedirá cambiarla)\n")
    try:
        from waitress import serve  # servidor estable para varias cajas a la vez
        serve(app, host="0.0.0.0", port=5000, threads=8)
    except ImportError:
        app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)
