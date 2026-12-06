# Sistema de Facturación para Tienda — con Facturación Electrónica e-CF (DGII)

Sistema web completo para tienda: punto de venta, inventario, clientes, comprobantes fiscales electrónicos (e-CF), reportes y base de datos. Funciona en una sola computadora o en red local (otras cajas entran por el navegador).

## Instalación (5 minutos)

1. Instale **Python 3.10 o superior** desde https://www.python.org (en Windows marque *"Add Python to PATH"*).
2. Descomprima esta carpeta.
3. Ejecute:
   - **Windows:** doble clic en `iniciar_windows.bat`
   - **Mac / Linux:** `sh iniciar_mac_linux.sh`
4. Abra **http://localhost:5000** — usuario `admin`, contraseña `admin123`. **El sistema le obligará a cambiarla** la primera vez.

> **No instale la carpeta dentro de OneDrive, Google Drive ni Dropbox.** La base de datos se puede dañar si se sincroniza mientras el sistema la usa. Use, por ejemplo, `C:\Facturacion`.

Para usarlo desde otras computadoras de la tienda: abra `http://IP-DE-ESTA-PC:5000` en esas computadoras.

## Qué incluye

| Módulo | Funciones |
|---|---|
| **Punto de venta** | Búsqueda por nombre o lector de código de barras, descuentos por línea, cálculo de ITBIS, cambio, atajos F2/F9, impresión automática del ticket |
| **Comprobantes e-CF** | E31 Crédito Fiscal, E32 Consumo, E34 Nota de Crédito (anulaciones). Genera XML, firma digital, código de seguridad y QR. Las E32 menores de RD$250,000 se envían como **Resumen (RFCE)** |
| **Facturas** | Historial con filtros, reimpresión en formato carta o ticket 80 mm, descarga del XML, envío y consulta de estado en la DGII |
| **Productos** | Código, categoría, bien/servicio, costo, precio, ITBIS 18 % / 16 % / 0 % / exento, stock mínimo |
| **Inventario** | Entradas, salidas y ajustes con historial; descuento automático al vender y devolución con la nota de crédito; valor del inventario |
| **Clientes** | RNC, cédula o pasaporte, con validación de largo |
| **Reportes** | Ventas por día, por tipo de comprobante, por forma de pago, productos más vendidos con ganancia, ITBIS del período, **exportación del 607** |
| **Seguridad** | Usuarios con roles (administrador / cajero), contraseñas cifradas, cambio obligatorio de la clave inicial, bloqueo tras 5 intentos fallidos, clave de sesión única por instalación, respaldo de la base de datos con un clic |

## Base de datos

- Archivo `facturacion.db` (SQLite), se crea solo la primera vez con datos de ejemplo.
- La estructura completa está en `schema.sql`: empresa, usuarios, categorías, productos, clientes, secuencias, facturas, detalle de factura y movimientos de inventario.
- **Respaldo:** menú *Descargar respaldo*, o copie el archivo `facturacion.db`. Hágalo a diario.

## Pasos para facturar electrónicamente de verdad

El sistema viene en **modo prueba**: todo funciona, pero los comprobantes dicen *"sin validez fiscal"* hasta que complete esto:

1. **Postularse como emisor electrónico** en la Oficina Virtual de la DGII.
2. **Comprar un certificado digital** para procedimientos tributarios (persona física representante de la empresa) en una entidad autorizada por INDOTEL (p. ej., Avansi, Viafirma, Cámara de Comercio de Santo Domingo).
3. En **Empresa y DGII**: complete el RNC y la razón social, la ruta del archivo `.p12` y su clave. Ambiente: `TesteCF`.
4. En **Secuencias e-NCF**: desactive las secuencias de prueba y registre los rangos que le autorice la DGII.
5. Complete las **pruebas de certificación** de la DGII (ambientes `TesteCF` → `CerteCF`): emitir y enviar los comprobantes de prueba que le asignen.
6. Una vez aprobado, cambie el ambiente a **`eCF` (Producción)**.

### Notas técnicas importantes
- El XML sigue la estructura del formato e-CF v1.0 de la DGII. **Antes de certificarse, valídelo contra los XSD oficiales vigentes** que publica la DGII en su portal de documentación técnica; la DGII actualiza los formatos y puede pedir campos adicionales según su caso.
- **Facturas de consumo (E32) menores de RD$250,000:** el sistema genera y firma el *Resumen de Factura de Consumo (RFCE)* y lo envía al servicio de recepción de FC (`fc.dgii.gov.do`). El e-CF completo se conserva en el sistema y es el que se imprime. Las E32 desde RD$250,000, las E31 y las E34 se envían completas.
- La firma sigue el formato de los e-CF de la DGII: XMLDSig *enveloped*, RSA-SHA256, C14N, `<Signature>` sin prefijo y con el certificado en `X509Data`. La fecha de `FechaHoraFirma` es la misma que se imprime en el QR.
- El emisor también debe tener habilitados los servicios de **recepción de e-CF y aprobación comercial** si recibe e-CF de suplidores (no incluido: este sistema es de ventas).
- La anulación se hace con Nota de Crédito (E34): un e-CF emitido nunca se borra.

## Estructura de archivos

```
app.py            Aplicación (rutas, lógica de facturación, inventario, reportes)
ecf.py            Generación del XML e-CF, firma digital, código de seguridad y QR
dgii_client.py    Conexión con los servicios web de la DGII (token, envío, estado)
schema.sql        Estructura de la base de datos
templates/        Pantallas (HTML)
static/style.css  Diseño
```

## Personalizar
- **Precios con ITBIS incluido:** el sistema guarda el precio sin ITBIS y muestra el precio final en la lista de productos.
- **Cambiar a MySQL/PostgreSQL:** el SQL es estándar; cambie `get_db()` en `app.py`.
- **Clave secreta de sesiones:** se genera sola en el archivo `secret_key.txt` la primera vez (una distinta por instalación). No copie ese archivo de una tienda a otra. Si lo borra, todos deberán volver a iniciar sesión.
- **Servidor:** el sistema usa *waitress*, apto para varias cajas a la vez en la red local. Para usarlo por internet, póngalo detrás de un servidor con HTTPS.

## Historial de cambios

**Versión 2 (diciembre 2026)**
- Seguridad: clave de sesión única por instalación (antes era fija y permitía hacerse pasar por administrador), cambio obligatorio de la clave inicial, bloqueo tras 5 intentos fallidos, sin redirecciones a sitios externos, nombres de productos protegidos en el punto de venta.
- Ventas: el precio siempre sale del sistema; no se aceptan descuentos negativos; el inventario se valida sumando las líneas del mismo producto; el punto de venta solo emite E31/E32 (las notas de crédito salen de la anulación); una factura no se puede anular dos veces.
- Varias cajas a la vez: cada venta se guarda en una transacción exclusiva (sin e-NCF repetidos ni inventario negativo) y se usa el servidor *waitress*.
- e-CF: Resumen de Factura de Consumo (RFCE); firma igual al formato de la DGII; misma fecha de firma en el XML y en el QR; sin etiquetas vacías; IndicadorNotaCredito según los días; direcciones de los servicios según la documentación de la DGII; estados de la DGII unificados.
- Inicio: "Ventas de hoy" ya no resta dos veces las facturas anuladas.
- Empresa: validación del RNC y del ambiente. Respaldo consistente aunque haya ventas en curso.
