# CoDi con pey para WooCommerce

Plugin de WooCommerce para cobrar con **CoDi** usando la API de [pey](https://pey.mx), con un backend
serverless en AWS (CDK, Lambda en Python, API Gateway y DynamoDB). Hecho para el bounty de WordPress del
Hackatón México 2026.

**Tienda de prueba:** https://3-132-229-176.sslip.io (pedidos reales desde $5 MXN, con inventario).

**Video de presentación:** https://cobrale-entrega-video.s3.us-east-2.amazonaws.com/PresentacionCobrale.mp4

## Por qué

WooCommerce es la forma más común de tener tienda en línea con WordPress, y las pasarelas de pago
normalmente cobran comisión por venta y tardan días en depositar. **CoDi es gratis y llega al instante**, pero no había forma
de ofrecerlo en el checkout. Con este plugin:

- **La tienda** recibe el dinero en su cuenta de pey al momento, sin comisión por venta, y el pedido se confirma solo.
- **El cliente** paga desde la app de su banco, sin capturar datos de tarjeta: escanea un QR en la computadora o
  acepta la solicitud en su celular.
- **pey** gana un canal directo hacia las tiendas que ya usan WordPress, con una instalación de minutos.

Se instala como cualquier plugin y un asistente guía la configuración paso a paso. El inventario lo lleva
WooCommerce: las piezas se descuentan cuando pey confirma el pago y se apartan 20 minutos mientras el cliente paga.

## Qué hace

- **QR CoDi** (compras desde la computadora), **solicitud al celular** (compras desde el teléfono) o
  **liga de pago de pey**.
- El pedido se marca pagado **solo cuando la API de pey confirma el pago**. Si el monto no coincide,
  queda "En espera" para revisión.
- Si el webhook de pey no llega, un barrido cada minuto revisa con pey los cobros pendientes.
- Checkout clásico y de bloques, compatible con HPOS.
- **Asistente de configuración** en los ajustes del plugin: revisa la moneda, la URL del backend, la conexión con
  pey, los avisos de pago y que CoDi esté activo, marca el siguiente paso y, si algo no se resuelve, lleva al buzón
  de ayuda de Cóbrale.
- **Conexión con Cóbrale (opcional):** un código de solo lectura (`lk_…`) para que el panel de Cóbrale muestre los
  QR de esta tienda que siguen vigentes. No puede crear ni cambiar cobros, y se revoca desde el plugin.

## Arquitectura

```
Cliente ──checkout──▶ WordPress + plugin ──HTTPS (token de la tienda)──▶ API Gateway (HTTP API)
                         ▲      │                                            │
                         │      └── pantalla de espera: consulta cada 3 s    ├─▶ λ api      ─┐
                         │                                                   ├─▶ λ webhook  ─┼─▶ DynamoDB
                         └──── aviso "revisa este cobro" ◀───────────────────┘               │   KMS
pey ──webhook firmado (Standard Webhooks)──▶ /webhooks/pey/{tienda} ─▶ λ webhook            │
EventBridge (cada minuto) ───────────────────────────────────────────▶ λ sweeper ───────────┘
                                         todas las λ ──▶ API de pey (fuente de verdad)
```

| Pieza | Tecnología |
|---|---|
| Infraestructura | **AWS CDK** (Python): todo el backend se despliega con `cdk deploy` |
| APIs | **API Gateway (HTTP API) + Lambda en Python 3.12** (arm64) |
| Datos | **DynamoDB** (una tabla, on-demand, TTL, PITR) |
| Secretos | **KMS**: la API key y el secreto del webhook de cada tienda se guardan cifrados, atados a su tienda |
| Barrido | **EventBridge** cada minuto |
| Plugin | PHP 7.4+, WooCommerce 8+, sin dependencias ni paso de compilación |

### Seguridad

- La **API key de pey no se guarda en WordPress**: el plugin la manda una vez al backend, que la cifra con KMS
  (contexto de cifrado = tienda). WordPress solo guarda un token de la tienda; el backend guarda su hash SHA-256.
- **Webhooks de pey verificados** con HMAC-SHA256 sobre el cuerpo crudo, con tolerancia de 5 minutos
  (anti-replay) y deduplicación por `webhook-id`.
- **Nadie se cree un "ya pagó"**: ni el webhook ni el aviso a la tienda marcan pagado; los dos solo disparan
  una consulta a la API de pey (o al backend, con el token de la tienda).
- **Sin cobros dobles**: cada cobro lleva `Idempotency-Key` (pedido + intento). Si pey no responde a tiempo
  la llave se conserva y no se reintenta a ciegas.
- La pantalla de espera solo responde con la llave del pedido (`wc_order_…`) y nunca expone el celular completo.
- API Gateway con límite de 20 peticiones/s (ráfaga de 40).

## Estructura

```
backend/
  app.py, cdk.json           app de CDK
  stack/codi_stack.py        DynamoDB, KMS, 3 Lambdas, HTTP API, EventBridge
  lambdas/codi/              núcleo: cliente de pey, firmas, reglas, DynamoDB, KMS, QR en SVG
  lambdas/handlers/          api.py, webhook.py, sweeper.py
  tests/                     pruebas (unittest, sin AWS)
plugin/pey-codi-woocommerce/ el plugin de WordPress
```

### API del backend

| Método y ruta | Auth | Para qué |
|---|---|---|
| `POST /stores` | — | Alta de la tienda: `{apiKey, name, callbackUrl}` → `{token, webhookUrl, …}` |
| `GET /stores/me` | token | Datos de la tienda y salud del webhook |
| `PATCH /stores/me` | token | `{webhookSecret?, callbackUrl?, apiKey?, name?}` |
| `POST /charges` | token | `{orderId, amount, method: qr\|push\|link, phone?, successUrl?, backUrl?}` + `Idempotency-Key` |
| `GET /charges/{id}` | token | Estado del cobro (si está pendiente consulta a pey, a lo más cada 10 s) |
| `GET /charges` | token o código lk_ | Cobros de la tienda (`?status=pending&method=qr`): solo los que siguen vigentes |
| `POST` / `DELETE /stores/me/link` | token | Genera o revoca el código de solo lectura para Cóbrale |
| `POST /webhooks/pey/{storeId}` | firma | Webhook de pey |

## Desplegar el backend

Requisitos: Python 3.12, Node.js 18+ y credenciales de AWS.

```bash
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
npx aws-cdk@2 bootstrap      # solo la primera vez por cuenta y región
npx aws-cdk@2 deploy         # imprime ApiUrl
```

`cdk deploy` corre antes `scripts/build_lambdas.py`, que arma el paquete de las Lambdas (con `segno` para el QR)
para arm64 sin necesidad de Docker. Para conservar datos y llave al destruir el stack: `-c retain=true`.

## Instalar el plugin

1. Copia `plugin/pey-codi-woocommerce` a `wp-content/plugins/` (o súbelo en un zip) y actívalo.
2. **WooCommerce → Ajustes → Pagos → CoDi (pey)**: pega la `ApiUrl` y tu API key de pey, y guarda.
3. En **pey → Desarrollador → Webhooks**, crea un webhook con la URL que muestra la página de ajustes y pega
   su secreto `whsec_…` en el plugin.
4. Elige qué métodos ofrecer (QR, celular, liga). La moneda de la tienda debe ser MXN.

## Pruebas

```bash
cd backend
python -m unittest discover -s tests -v
```

Las pruebas usan un pey falso y DynamoDB en memoria: cubren firmas de webhook, idempotencia, montos,
confirmación con pey, montos que no coinciden, vencimiento, reintentos de aviso y la plantilla de CDK.

## Tienda de prueba (demo pública)

`demo/tienda/` crea una tienda WooCommerce aparte en su propio EC2 (t3.small con MariaDB, WordPress y Caddy en
Docker, HTTPS en `https://<ip>.sslip.io`), con el plugin instalado y tres productos de muestra:

```bash
python scripts/empaquetar_plugin.py
API_URL=<ApiUrl de cdk deploy> MSYS_NO_PATHCONV=1 bash demo/tienda/crear.sh   # una vez
MSYS_NO_PATHCONV=1 bash demo/tienda/actualizar-plugin.sh                       # subir cambios del plugin
```

Las contraseñas (base de datos y admin de WordPress) se generan solas y viven en SSM Parameter Store bajo
`/pey-codi-tienda/`. La API key de pey y el secreto del webhook se capturan a mano en el admin de WordPress.
