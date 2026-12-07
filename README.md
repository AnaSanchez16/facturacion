# 🧾 Facturación e-CF · Retail POS with Dominican E-Invoicing

**[Español](#español) · [English](#english)**

![Punto de venta](docs/img/pos.png)

---

## Español

Sistema web de **punto de venta e inventario** para tiendas y colmados. Emite **comprobantes fiscales
electrónicos (e-CF)** de la DGII de República Dominicana: genera el XML, lo **firma digitalmente** y lo envía a
los servicios web de la DGII.

### Funciones
- **Punto de venta:**
  - búsqueda por nombre o lector de código de barras;
  - descuentos por línea y cálculo del ITBIS (18 %, 16 %, 0 % y exento);
  - cálculo del cambio;
  - atajos de teclado;
  - ticket de 80 mm o factura tamaño carta.
- **Comprobantes e-CF:**
  - E31 Crédito Fiscal, E32 Consumo y E34 Nota de Crédito (anulaciones);
  - XML firmado con XMLDSig (RSA-SHA256), con código de seguridad y QR;
  - Resumen de Factura de Consumo (RFCE) para las E32 menores de RD$250,000.
- **Inventario:** entradas, salidas y ajustes con historial. Se descuenta al vender y vuelve con la nota de
  crédito.
- **Reportes:**
  - ventas por día, por tipo de comprobante y por forma de pago;
  - productos más vendidos con su ganancia;
  - **exportación del formato 607**.
- **Varias cajas a la vez:** cada venta se guarda en una transacción exclusiva, para que no se repitan e-NCF
  ni quede inventario negativo.
- **Seguridad:**
  - roles (administrador y cajero);
  - contraseñas con hash;
  - bloqueo por intentos fallidos;
  - el precio siempre sale del servidor, nunca del navegador.

### Tecnologías
| Parte | Tecnología |
|---|---|
| Servidor | Python · Flask 3 · SQLite · waitress |
| e-CF | `lxml` (XML) · `signxml` + `cryptography` (firma con certificado .p12) · `requests` (API de la DGII) · `qrcode` |
| Interfaz | Plantillas Jinja · JavaScript sin frameworks · CSS propio |

### Cómo correrlo
```bash
pip install -r requirements.txt
python app.py            # http://localhost:5000 · admin / admin123 (pide cambiarla)
```
Viene en **modo prueba**: todo funciona, pero los comprobantes dicen "sin validez fiscal". Los pasos para
certificarse con la DGII están en [LEEME.md](LEEME.md).

| Factura de Crédito Fiscal | Reportes |
|---|---|
| <img src="docs/img/factura.png" width="440"> | <img src="docs/img/reportes.png" width="440"> |

---

## English

A web **point-of-sale and inventory** system for shops and convenience stores. It issues **electronic tax
receipts (e-CF)** for the Dominican tax authority (DGII): it builds the XML, **digitally signs** it and sends
it to the DGII web services.

### Features
- **Point of sale:**
  - search by name or barcode scanner;
  - per-line discounts and ITBIS (VAT) at 18 %, 16 %, 0 % or exempt;
  - change calculation;
  - keyboard shortcuts;
  - 80 mm receipts or letter-size invoices.
- **E-invoices:**
  - E31 tax-credit invoices, E32 consumer invoices and E34 credit notes (voids);
  - XML signed with XMLDSig (RSA-SHA256), plus a security code and QR;
  - consumer-invoice summary (RFCE) for E32 invoices under RD$250,000.
- **Inventory:** stock in, stock out and adjustments with history. Stock is deducted on sale and restored
  by credit notes.
- **Reports:**
  - sales by day, by receipt type and by payment method;
  - top products with profit;
  - **DGII form 607 export**.
- **Several tills at once:** each sale runs in an exclusive transaction, so receipt numbers never repeat and
  stock never goes negative.
- **Security:**
  - roles (admin and cashier);
  - hashed passwords;
  - login lockout;
  - prices always come from the server, never from the browser.

### Tech stack
| Part | Technology |
|---|---|
| Server | Python · Flask 3 · SQLite · waitress |
| E-invoicing | `lxml` (XML) · `signxml` + `cryptography` (signing with a .p12 certificate) · `requests` (DGII API) · `qrcode` |
| UI | Jinja templates · vanilla JavaScript · hand-written CSS |

### Running it
```bash
pip install -r requirements.txt
python app.py            # http://localhost:5000 · admin / admin123 (forced change on first login)
```
