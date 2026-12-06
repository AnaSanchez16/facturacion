"""
Cliente para los servicios web de Facturación Electrónica de la DGII.

Flujo oficial:
  1. GET  semilla                -> XML con valor aleatorio
  2. Firmar la semilla con el certificado digital
  3. POST validarsemilla         -> token (válido ~1 hora)
  4. POST recepción del e-CF     -> trackId
  5. GET  consulta de estado     -> Aceptado / Rechazado / Aceptado Condicional / En Proceso

Ambientes: TesteCF (pruebas), CerteCF (certificación), eCF (producción).

Requiere: estar registrado como emisor electrónico ante la DGII y tener un
certificado digital válido. Verifique las URLs vigentes en la documentación
técnica de la DGII antes de pasar a producción.
"""
import requests

BASE = "https://ecf.dgii.gov.do"
BASE_FC = "https://fc.dgii.gov.do"   # Facturas de Consumo < RD$250,000 (Resumen RFCE)
TIMEOUT = 30

# Estados de la DGII -> estados del sistema
ESTADOS = {"aceptado": "ACEPTADA", "rechazado": "RECHAZADA", "aceptado condicional": "ACEPTADA CONDICIONAL",
           "en proceso": "ENVIADA"}


def normalizar_estado(txt, por_defecto=""):
    return ESTADOS.get(str(txt or "").strip().lower(), str(txt or por_defecto).upper())


def _url(ambiente, servicio, base=BASE):
    return f"{base}/{(ambiente or 'TesteCF').lower()}/{servicio}"


def obtener_token(empresa):
    from ecf import firmar_xml
    amb = empresa["ambiente_dgii"]
    r = requests.get(_url(amb, "autenticacion/api/autenticacion/semilla"), timeout=TIMEOUT)
    r.raise_for_status()
    semilla_firmada, _ = firmar_xml(r.text, empresa["certificado_p12"], empresa["certificado_clave"])
    files = {"xml": ("semilla.xml", semilla_firmada.encode("utf-8"), "text/xml")}
    r = requests.post(_url(amb, "autenticacion/api/autenticacion/validarsemilla"),
                      files=files, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()["token"]


def enviar_ecf(empresa, factura):
    """Envía el e-CF firmado. Devuelve dict con trackId y mensaje."""
    if not factura["firmado"]:
        return {"ok": False, "mensaje": "El comprobante no está firmado. Configure el certificado digital."}
    token = obtener_token(empresa)
    nombre = f"{empresa['rnc']}{factura['encf']}.xml"
    files = {"xml": (nombre, factura["xml"].encode("utf-8"), "text/xml")}
    r = requests.post(_url(empresa["ambiente_dgii"], "recepcion/api/facturaselectronicas"),
                      files=files, headers={"Authorization": f"Bearer {token}"}, timeout=TIMEOUT)
    data = r.json() if r.content else {}
    if r.ok:
        return {"ok": True, "trackId": data.get("trackId", ""), "mensaje": str(data)}
    return {"ok": False, "mensaje": f"HTTP {r.status_code}: {data or r.text}"}


def consultar_estado(empresa, track_id):
    token = obtener_token(empresa)
    r = requests.get(_url(empresa["ambiente_dgii"], "consultaresultado/api/consultas/estado"),
                     params={"trackid": track_id},
                     headers={"Authorization": f"Bearer {token}"}, timeout=TIMEOUT)
    r.raise_for_status()
    data = r.json()
    return {"estado": normalizar_estado(data.get("estado", "")), "mensajes": data.get("mensajes", [])}


def enviar_rfce(empresa, factura):
    """Facturas de Consumo (E32) menores de RD$250,000: se envia el Resumen (RFCE) firmado
    al servicio de recepcion de FC. La respuesta trae el estado al momento (no hay trackId)."""
    from ecf import construir_rfce, firmar_xml
    if not factura["firmado"]:
        return {"ok": False, "mensaje": "El comprobante no está firmado. Configure el certificado digital."}
    rfce = construir_rfce(factura["xml"], factura["codigo_seguridad"])
    rfce_firmado, _ = firmar_xml(rfce, empresa["certificado_p12"], empresa["certificado_clave"])
    token = obtener_token(empresa)
    nombre = f"{empresa['rnc']}{factura['encf']}.xml"
    files = {"xml": (nombre, rfce_firmado.encode("utf-8"), "text/xml")}
    r = requests.post(_url(empresa["ambiente_dgii"], "recepcionfc/api/recepcion/ecf", BASE_FC),
                      files=files, headers={"Authorization": f"Bearer {token}"}, timeout=TIMEOUT)
    data = r.json() if r.content else {}
    if r.ok:
        return {"ok": True, "estado": normalizar_estado(data.get("estado"), "ENVIADA"), "mensaje": str(data)}
    return {"ok": False, "mensaje": f"HTTP {r.status_code}: {data or r.text}"}
