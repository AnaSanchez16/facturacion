"""
Módulo de Comprobante Fiscal Electrónico (e-CF) - República Dominicana (DGII)

- Genera el XML del e-CF según la estructura del Formato e-CF v1.0 de la DGII.
- Firma el XML con el certificado digital (.p12) si está configurado (XMLDSig enveloped, RSA-SHA256).
- Calcula el Código de Seguridad (primeros 6 caracteres del SignatureValue).
- Genera la URL de consulta/timbre (QR) que va impresa en la representación impresa.

IMPORTANTE: Antes de producción, valide el XML contra los XSD oficiales publicados por la DGII
y complete el proceso de certificación como emisor electrónico.
"""
import hashlib
import io
import base64
from datetime import datetime
from urllib.parse import urlencode
import xml.etree.ElementTree as ET

TIPOS_ECF = {
    31: "Factura de Crédito Fiscal Electrónica",
    32: "Factura de Consumo Electrónica",
    33: "Nota de Débito Electrónica",
    34: "Nota de Crédito Electrónica",
    41: "Compras Electrónico",
    43: "Gastos Menores Electrónico",
    44: "Regímenes Especiales Electrónica",
    45: "Gubernamental Electrónico",
    46: "Comprobante de Exportaciones Electrónico",
    47: "Comprobante para Pagos al Exterior Electrónico",
}

FORMAS_PAGO = {1: "Efectivo", 2: "Cheque/Transferencia/Depósito", 3: "Tarjeta Débito/Crédito",
               4: "Venta a Crédito", 5: "Bonos o Certificados de regalo", 6: "Permuta",
               7: "Nota de crédito", 8: "Otras formas de pago"}

# Monto a partir del cual una Factura de Consumo (32) debe enviarse completa a la DGII
LIMITE_CONSUMO = 250000.00

URL_BASE = "https://ecf.dgii.gov.do"
URL_BASE_FC = "https://fc.dgii.gov.do"


def fmt_fecha(dt):
    return dt.strftime("%d-%m-%Y")


def fmt_fecha_hora(dt):
    return dt.strftime("%d-%m-%Y %H:%M:%S")


def m(v):
    """Formato monetario DGII: 2 decimales, punto decimal."""
    return f"{round(float(v) + 1e-9, 2):.2f}"


def indicador_facturacion(tasa):
    # 1 = ITBIS 18%, 2 = ITBIS 16%, 3 = ITBIS 0%, 4 = Exento
    return {18: 1, 16: 2, 0: 3}.get(int(tasa), 4)


def _sub(parent, tag, text=None):
    """Agrega una etiqueta. La DGII no acepta etiquetas vacias: si el valor viene vacio, no se agrega."""
    if text is not None and str(text).strip() == "":
        return None
    el = ET.SubElement(parent, tag)
    if text is not None:
        el.text = str(text).strip()
    return el


def es_resumen(factura):
    """Las Facturas de Consumo (32) menores de RD$250,000 se reportan a la DGII con un Resumen (RFCE)."""
    return int(factura["tipo_ecf"]) == 32 and float(factura["total"]) < LIMITE_CONSUMO


def construir_xml(factura, detalle, empresa, cliente, secuencia, ref=None, fecha_firma=None):
    """Construye el XML (sin firmar) del e-CF. Devuelve un string.
    fecha_firma debe ser la misma que se guarda y se imprime en el QR."""
    fecha = datetime.strptime(factura["fecha"], "%Y-%m-%d %H:%M:%S")
    fecha_firma = fecha_firma or datetime.now().replace(microsecond=0)
    tipo = int(factura["tipo_ecf"])

    ecf = ET.Element("ECF")
    enc = _sub(ecf, "Encabezado")
    _sub(enc, "Version", "1.0")

    iddoc = _sub(enc, "IdDoc")
    _sub(iddoc, "TipoeCF", tipo)
    _sub(iddoc, "eNCF", factura["encf"])
    if tipo not in (32, 34):
        venc = datetime.strptime(secuencia["vencimiento"], "%Y-%m-%d")
        _sub(iddoc, "FechaVencimientoSecuencia", fmt_fecha(venc))
    if tipo == 34:
        # 0 = la factura modificada tiene 30 dias o menos; 1 = mas de 30 dias
        dias = (fecha - datetime.strptime(ref["fecha"], "%Y-%m-%d %H:%M:%S")).days if ref is not None else 0
        _sub(iddoc, "IndicadorNotaCredito", "1" if dias > 30 else "0")
    _sub(iddoc, "IndicadorMontoGravado", "0")       # 0 = precios sin ITBIS incluido
    _sub(iddoc, "TipoIngresos", "01")               # 01 = Ingresos por operaciones
    _sub(iddoc, "TipoPago", factura["tipo_pago"])
    tfp = _sub(iddoc, "TablaFormasPago")
    fp = _sub(tfp, "FormaDePago")
    _sub(fp, "FormaPago", factura["forma_pago"])
    _sub(fp, "MontoPago", m(factura["total"]))

    em = _sub(enc, "Emisor")
    _sub(em, "RNCEmisor", empresa["rnc"])
    _sub(em, "RazonSocialEmisor", empresa["razon_social"])
    if empresa["nombre_comercial"]:
        _sub(em, "NombreComercial", empresa["nombre_comercial"])
    _sub(em, "DireccionEmisor", empresa["direccion"])
    if empresa["telefono"]:
        tt = _sub(em, "TablaTelefonoEmisor")
        _sub(tt, "TelefonoEmisor", empresa["telefono"])
    if empresa["correo"]:
        _sub(em, "CorreoEmisor", empresa["correo"])
    _sub(em, "FechaEmision", fmt_fecha(fecha))

    if cliente is not None and (cliente["documento"] or tipo == 31):
        co = _sub(enc, "Comprador")
        if cliente["tipo_doc"] in ("RNC", "CEDULA") and cliente["documento"]:
            _sub(co, "RNCComprador", cliente["documento"].replace("-", ""))
        elif cliente["documento"]:
            _sub(co, "IdentificadorExtranjero", cliente["documento"])
        _sub(co, "RazonSocialComprador", cliente["nombre"])
        if cliente["direccion"]:
            _sub(co, "DireccionComprador", cliente["direccion"])

    # Totales
    g18 = sum(d["monto"] for d in detalle if int(d["tasa_itbis"]) == 18)
    g16 = sum(d["monto"] for d in detalle if int(d["tasa_itbis"]) == 16)
    g0 = sum(d["monto"] for d in detalle if int(d["tasa_itbis"]) == 0)
    ex = sum(d["monto"] for d in detalle if int(d["tasa_itbis"]) < 0)
    i18 = sum(d["itbis"] for d in detalle if int(d["tasa_itbis"]) == 18)
    i16 = sum(d["itbis"] for d in detalle if int(d["tasa_itbis"]) == 16)

    tot = _sub(enc, "Totales")
    if g18 + g16 + g0 > 0:
        _sub(tot, "MontoGravadoTotal", m(g18 + g16 + g0))
    if g18: _sub(tot, "MontoGravadoI1", m(g18))
    if g16: _sub(tot, "MontoGravadoI2", m(g16))
    if g0:  _sub(tot, "MontoGravadoI3", m(g0))
    if ex:  _sub(tot, "MontoExento", m(ex))
    if g18: _sub(tot, "ITBIS1", "18")
    if g16: _sub(tot, "ITBIS2", "16")
    if g0:  _sub(tot, "ITBIS3", "0")
    if i18 + i16 > 0 or g0:
        _sub(tot, "TotalITBIS", m(i18 + i16))
    if g18: _sub(tot, "TotalITBIS1", m(i18))
    if g16: _sub(tot, "TotalITBIS2", m(i16))
    if g0:  _sub(tot, "TotalITBIS3", "0.00")
    _sub(tot, "MontoTotal", m(factura["total"]))

    items = _sub(ecf, "DetallesItems")
    for d in detalle:
        it = _sub(items, "Item")
        _sub(it, "NumeroLinea", d["linea"])
        tc = _sub(it, "TablaCodigosItem")
        ci = _sub(tc, "CodigosItem")
        _sub(ci, "TipoCodigo", "INTERNA")
        _sub(ci, "CodigoItem", d["codigo"])
        _sub(it, "IndicadorFacturacion", indicador_facturacion(d["tasa_itbis"]))
        _sub(it, "NombreItem", d["descripcion"][:80])
        _sub(it, "IndicadorBienoServicio", d["tipo"])
        _sub(it, "CantidadItem", f"{float(d['cantidad']):.2f}")
        _sub(it, "UnidadMedida", "43")  # 43 = Unidad (tabla DGII)
        _sub(it, "PrecioUnitarioItem", f"{float(d['precio']):.4f}")
        if d["descuento"]:
            _sub(it, "DescuentoMonto", m(d["descuento"]))
        _sub(it, "MontoItem", m(d["monto"]))

    if ref is not None:
        ir = _sub(ecf, "InformacionReferencia")
        _sub(ir, "NCFModificado", ref["encf"])
        fref = datetime.strptime(ref["fecha"], "%Y-%m-%d %H:%M:%S")
        _sub(ir, "FechaNCFModificado", fmt_fecha(fref))
        _sub(ir, "CodigoModificacion", "1")  # 1 = Anula el NCF modificado
        _sub(ir, "RazonModificacion", "Anulación de comprobante")

    _sub(ecf, "FechaHoraFirma", fmt_fecha_hora(fecha_firma))

    ET.indent(ecf)
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(ecf, encoding="unicode")


def firmar_xml(xml_str, ruta_p12, clave):
    """
    Firma el XML con el certificado digital (.p12) emitido por una entidad
    autorizada por INDOTEL. Devuelve (xml_firmado, signature_value).
    """
    from cryptography.hazmat.primitives.serialization import pkcs12
    from signxml import XMLSigner, methods
    from lxml import etree

    with open(ruta_p12, "rb") as f:
        key, cert, _ = pkcs12.load_key_and_certificates(f.read(), clave.encode() if clave else None)
    root = etree.fromstring(xml_str.encode("utf-8"))
    signer = XMLSigner(method=methods.enveloped, signature_algorithm="rsa-sha256",
                       digest_algorithm="sha256", c14n_algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315")
    # La DGII usa <Signature xmlns="http://www.w3.org/2000/09/xmldsig#"> (sin prefijo ds:)
    signer.namespaces = {None: "http://www.w3.org/2000/09/xmldsig#"}
    try:  # igual que los e-CF de la DGII: solo la transformacion enveloped-signature
        signed = signer.sign(root, key=key, cert=[cert], exclude_c14n_transform_element=True)
    except TypeError:  # versiones viejas de signxml
        signed = signer.sign(root, key=key, cert=[cert])
    xml_firmado = '<?xml version="1.0" encoding="utf-8"?>' + etree.tostring(signed, encoding="unicode")
    # leer el valor de la firma del XML final (igual que lo leera la DGII)
    final = etree.fromstring(xml_firmado.encode("utf-8"))
    sv = final.xpath("//*[local-name()='SignatureValue']")[0].text.strip()
    return xml_firmado, sv


def procesar(xml_str, empresa, fecha_firma=None):
    """Firma si hay certificado; si no, genera un código de seguridad de prueba.
    Devuelve dict con xml, codigo_seguridad, firmado, fecha_firma."""
    fecha_firma = (fecha_firma or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
    if empresa["certificado_p12"]:
        try:
            xml_f, sv = firmar_xml(xml_str, empresa["certificado_p12"], empresa["certificado_clave"])
            return {"xml": xml_f, "codigo_seguridad": sv[:6], "firmado": 1,
                    "fecha_firma": fecha_firma, "error": None}
        except Exception as e:  # certificado inválido, clave incorrecta, etc.
            err = str(e)
        else:
            err = None
    else:
        err = None
    h = base64.b64encode(hashlib.sha256(xml_str.encode()).digest()).decode()
    return {"xml": xml_str, "codigo_seguridad": h[:6], "firmado": 0,
            "fecha_firma": fecha_firma, "error": err}


def url_qr(factura, empresa, cliente):
    """URL de consulta de timbre que se codifica en el QR de la representación impresa."""
    fecha = datetime.strptime(factura["fecha"], "%Y-%m-%d %H:%M:%S")
    ff = datetime.strptime(factura["fecha_firma"], "%Y-%m-%d %H:%M:%S") if factura["fecha_firma"] else fecha
    amb = (empresa["ambiente_dgii"] or "TesteCF").lower()
    if int(factura["tipo_ecf"]) == 32 and float(factura["total"]) < LIMITE_CONSUMO:
        params = {"RncEmisor": empresa["rnc"], "ENCF": factura["encf"],
                  "MontoTotal": m(factura["total"]), "CodigoSeguridad": factura["codigo_seguridad"]}
        return f"{URL_BASE_FC}/{amb}/consultatimbrefc?" + urlencode(params)
    params = {"RncEmisor": empresa["rnc"]}
    if cliente is not None and cliente["documento"]:
        params["RncComprador"] = cliente["documento"].replace("-", "")
    params.update({"ENCF": factura["encf"], "FechaEmision": fmt_fecha(fecha),
                   "MontoTotal": m(factura["total"]), "FechaFirma": fmt_fecha_hora(ff),
                   "CodigoSeguridad": factura["codigo_seguridad"]})
    return f"{URL_BASE}/{amb}/consultatimbre?" + urlencode(params)


def qr_svg(texto):
    """Devuelve el QR como SVG en línea (no requiere internet)."""
    try:
        import qrcode
        import qrcode.image.svg
        img = qrcode.make(texto, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=1)
        buf = io.BytesIO()
        img.save(buf)
        return buf.getvalue().decode()
    except ImportError:
        return ""


def construir_rfce(xml_ecf32, codigo_seguridad):
    """Resumen de Factura de Consumo Electronica (RFCE) a partir del e-CF 32 ya firmado.
    Formato: 'Formato Resumen Factura Consumo Electronica v1.0' de la DGII."""
    from lxml import etree
    src = etree.fromstring(xml_ecf32.encode("utf-8"))

    def v(path):
        el = src.find(path)
        return el.text if el is not None and el.text else None

    rfce = ET.Element("RFCE")
    enc = _sub(rfce, "Encabezado")
    _sub(enc, "Version", v("Encabezado/Version") or "1.0")
    iddoc = _sub(enc, "IdDoc")
    for t in ("TipoeCF", "eNCF", "TipoIngresos", "TipoPago"):
        _sub(iddoc, t, v(f"Encabezado/IdDoc/{t}"))
    formas = src.findall("Encabezado/IdDoc/TablaFormasPago/FormaDePago")
    if formas:
        tfp = _sub(iddoc, "TablaFormasPago")
        for fp in formas:
            nfp = _sub(tfp, "FormaDePago")
            _sub(nfp, "FormaPago", fp.findtext("FormaPago"))
            _sub(nfp, "MontoPago", fp.findtext("MontoPago"))
    em = _sub(enc, "Emisor")
    for t in ("RNCEmisor", "RazonSocialEmisor", "FechaEmision"):
        _sub(em, t, v(f"Encabezado/Emisor/{t}"))
    if src.find("Encabezado/Comprador") is not None:
        co = _sub(enc, "Comprador")
        for t in ("RNCComprador", "IdentificadorExtranjero", "RazonSocialComprador"):
            if v(f"Encabezado/Comprador/{t}"):
                _sub(co, t, v(f"Encabezado/Comprador/{t}"))
    tot = _sub(enc, "Totales")
    for t in ("MontoGravadoTotal", "MontoGravadoI1", "MontoGravadoI2", "MontoGravadoI3", "MontoExento",
              "TotalITBIS", "TotalITBIS1", "TotalITBIS2", "TotalITBIS3", "MontoImpuestoAdicional",
              "MontoTotal", "MontoNoFacturable", "MontoPeriodo"):
        if v(f"Encabezado/Totales/{t}") is not None:
            _sub(tot, t, v(f"Encabezado/Totales/{t}"))
    _sub(enc, "CodigoSeguridadeCF", codigo_seguridad)
    ET.indent(rfce)
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(rfce, encoding="unicode")
