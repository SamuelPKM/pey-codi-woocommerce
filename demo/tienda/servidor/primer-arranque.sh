#!/bin/bash
# User data de la tienda de prueba: Docker con MariaDB, WordPress y Caddy (HTTPS
# automático en https://<ip>.sslip.io), y luego WooCommerce, el plugin y unos
# productos con WP-CLI. crear.sh reemplaza __BUCKET__, __DOMAIN__, __PREFIX__ y
# __API_URL__ antes de mandarlo.
set -euo pipefail
exec > >(tee -a /var/log/tienda-arranque.log) 2>&1

dnf install -y docker
systemctl enable --now docker

imds="$(curl -sS -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60')"
export AWS_DEFAULT_REGION="$(curl -sS -H "X-aws-ec2-metadata-token: $imds" http://169.254.169.254/latest/meta-data/placement/region)"
param() {
  for _ in 1 2 3 4 5 6; do
    aws ssm get-parameter --name "__PREFIX__/$1" --with-decryption --query Parameter.Value --output text && return
    sleep 15  # por si IAM todavía no propagó el permiso
  done
  return 1
}
DB_PASSWORD="$(param db-password)"

mkdir -p /etc/tienda
cat > /etc/tienda/Caddyfile <<'CADDY'
__DOMAIN__ {
	encode gzip
	header X-Robots-Tag "noindex, nofollow"
	reverse_proxy tienda-wp:80
}
CADDY

# Se puede volver a correr: recrea los contenedores (los datos viven en volúmenes).
docker rm -f tienda-db tienda-wp tienda-caddy >/dev/null 2>&1 || true
docker network create tienda >/dev/null 2>&1 || true
docker run -d --name tienda-db --network tienda --restart unless-stopped \
  -e MARIADB_DATABASE=wordpress -e MARIADB_USER=wordpress -e MARIADB_PASSWORD="$DB_PASSWORD" \
  -e MARIADB_RANDOM_ROOT_PASSWORD=1 -v tienda-db:/var/lib/mysql --log-opt max-size=10m mariadb:11
docker run -d --name tienda-wp --network tienda --restart unless-stopped \
  -e WORDPRESS_DB_HOST=tienda-db -e WORDPRESS_DB_USER=wordpress -e WORDPRESS_DB_PASSWORD="$DB_PASSWORD" \
  -e WORDPRESS_DB_NAME=wordpress -v tienda-wp:/var/www/html --log-opt max-size=10m wordpress:php8.3-apache
docker run -d --name tienda-caddy --network tienda --restart unless-stopped -p 80:80 -p 443:443 \
  -v /etc/tienda/Caddyfile:/etc/caddy/Caddyfile:ro -v tienda-caddy:/data --log-opt max-size=10m caddy:2.10-alpine

# WordPress copia sus archivos al volumen al arrancar; se espera a que existan.
for _ in $(seq 1 60); do
  docker exec tienda-wp test -f /var/www/html/wp-config.php && break
  sleep 3
done

aws s3 cp s3://__BUCKET__/pey-codi-woocommerce.zip /tmp/pey-codi-woocommerce.zip
docker cp /tmp/pey-codi-woocommerce.zip tienda-wp:/tmp/pey-codi-woocommerce.zip

wp() {
  docker run --rm --network tienda --user 33:33 -v tienda-wp:/var/www/html -v /tmp:/tmp \
    -e WORDPRESS_DB_HOST=tienda-db -e WORDPRESS_DB_USER=wordpress -e WORDPRESS_DB_PASSWORD="$DB_PASSWORD" \
    -e WORDPRESS_DB_NAME=wordpress -e HOME=/tmp wordpress:cli-php8.3 php -d memory_limit=512M /usr/local/bin/wp "$@"
}
for _ in $(seq 1 30); do wp db check >/dev/null 2>&1 && break; sleep 3; done

if ! wp core is-installed 2>/dev/null; then
  wp core install --url="https://__DOMAIN__" --title="Tienda demo · CoDi con pey" --admin_user=admin \
    --admin_password="$(param admin-password)" --admin_email=admin@example.com --skip-email
fi
# La imagen puede traer una versión anterior de WordPress; WooCommerce pide la más reciente.
wp core update
wp core update-db
wp option update blog_public 0
wp rewrite structure '/%postname%/' --hard
wp language core install es_MX --activate || true
wp language core update || true

wp plugin install woocommerce --activate
wp language plugin install woocommerce es_MX || true
wp plugin install /tmp/pey-codi-woocommerce.zip --force --activate

wp option update woocommerce_currency MXN
wp option update woocommerce_default_country 'MX:CMX'
wp option update woocommerce_store_address 'Av. Reforma 222'
wp option update woocommerce_store_city 'Ciudad de México'
wp option update woocommerce_store_postcode '06600'
wp option update woocommerce_price_thousand_sep ','
wp option update woocommerce_price_decimal_sep '.'
wp option update woocommerce_coming_soon no
wp option update woocommerce_onboarding_profile '{"skipped":true}' --format=json
wp option update woocommerce_calc_taxes no
# Inventario: WooCommerce descuenta las piezas cuando el pedido queda pagado (pey lo confirma).
# Mientras el cliente paga, aparta las piezas 20 minutos (el QR CoDi vence en 15).
wp option update woocommerce_manage_stock yes
wp option update woocommerce_hold_stock_minutes 20
wp option update woocommerce_notify_low_stock_amount 3
wp option update woocommerce_notify_no_stock_amount 0
wp option update woocommerce_stock_format ''
wp wc tool run install_pages --user=admin || true

# Páginas en español y la tienda como inicio (WooCommerce las crea en inglés).
wp eval '
foreach (array("shop" => array("Tienda","tienda"), "cart" => array("Carrito","carrito"), "checkout" => array("Finalizar compra","finalizar-compra"), "my-account" => array("Mi cuenta","mi-cuenta")) as $slug => $new) {
  $p = get_page_by_path($slug);
  if ($p) { global $wpdb; $wpdb->update($wpdb->posts, array("post_title" => $new[0], "post_name" => $new[1]), array("ID" => $p->ID)); clean_post_cache($p->ID); }
}
$sample = get_page_by_path("sample-page"); if ($sample) { wp_delete_post($sample->ID, true); }
$shop = get_page_by_path("tienda");
if ($shop) { update_option("show_on_front", "page"); update_option("page_on_front", $shop->ID); }
update_option("woocommerce_permalinks", array("product_base" => "producto", "category_base" => "categoria", "tag_base" => "etiqueta", "attribute_base" => "", "use_verbose_page_rules" => false));
update_option("blogdescription", "Tienda de prueba del plugin CoDi con pey");
'
wp rewrite flush

# El plugin con la URL del backend. La API key y el secreto del webhook los pone la tienda desde el admin.
wp option update woocommerce_pey_codi_settings --format=json \
  '{"enabled":"yes","title":"CoDi: paga desde la app de tu banco","description":"Sin tarjeta. Autorizas el pago en la app de tu banco y llega al instante.","api_url":"__API_URL__","pey_api_key":"","webhook_secret":"","method_qr":"yes","method_push":"yes","method_link":"no"}'

# Productos de muestra (montos bajos para probar con dinero real).
if [ "$(wp wc product list --user=admin --format=count)" = "0" ]; then
  wp wc product create --user=admin --name="Café de Chiapas 250 g" --regular_price=12.00 \
    --short_description="Tueste medio, de altura. Producto de prueba para la demo de CoDi." --status=publish
  wp wc product create --user=admin --name="Taza de barro" --regular_price=10.00 \
    --short_description="Hecha a mano en Oaxaca. Producto de prueba para la demo de CoDi." --status=publish
  wp wc product create --user=admin --name="Salsa macha" --regular_price=5.00 \
    --short_description="Chile de árbol y cacahuate. Producto de prueba para la demo de CoDi." --status=publish
fi
echo "tienda lista"
