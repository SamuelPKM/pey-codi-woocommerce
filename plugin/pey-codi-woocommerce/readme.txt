=== CoDi con pey para WooCommerce ===
Tags: codi, pagos, mexico, spei, woocommerce
Requires at least: 6.4
Tested up to: 6.7
Requires PHP: 7.4
Stable tag: 1.0.0
License: GPLv2 or later
License URI: https://www.gnu.org/licenses/gpl-2.0.html

Cobra con CoDi en tu tienda WooCommerce: QR, solicitud al celular o liga de pago, con la API de pey.

== Description ==

Tu cliente paga desde la app de su banco, sin tarjeta. El dinero llega a tu cuenta de pey y el
pedido se marca pagado en cuanto pey confirma el pago.

* **QR CoDi** para quien compra desde la computadora: lo escanea con la app de su banco.
* **Solicitud al celular** para quien compra desde el teléfono: le llega a la app de su banco y la acepta.
* **Liga de pago de pey** (opcional): lo lleva a la página de pago de pey.
* La página del pedido espera el pago y se actualiza sola. Si el cobro vence, el cliente genera otro con un clic.
* Funciona con el checkout clásico y con el de bloques, y con el almacenamiento de pedidos HPOS.

El pedido solo pasa a "Procesando" cuando la API de pey confirma el pago. Si el monto pagado no
coincide, queda "En espera" con una nota para que lo revises.

== Installation ==

1. Despliega el backend (carpeta `backend` del repositorio) con `cdk deploy` y copia la salida `ApiUrl`.
2. Sube esta carpeta a `wp-content/plugins/` y activa el plugin.
3. WooCommerce → Ajustes → Pagos → CoDi (pey): pega la URL del backend y tu API key de pey, y guarda.
4. En pey → Desarrollador → Webhooks, crea un webhook con la URL que te muestra la página de ajustes
   y pega su secreto (whsec_…) en el plugin.

La moneda de la tienda debe ser pesos mexicanos (MXN).

== Frequently Asked Questions ==

= ¿Dónde queda mi API key de pey? =
Cifrada con AWS KMS en el backend. WordPress solo guarda un token de la tienda; la API key no se queda en tu base de datos.

= ¿Qué pasa si el webhook de pey no llega? =
El backend revisa con pey cada minuto los cobros pendientes, y la página del pedido también pregunta
mientras el cliente espera. El pedido se confirma igual, solo un poco después.

== Changelog ==

= 1.0.0 =
* Primera versión.
