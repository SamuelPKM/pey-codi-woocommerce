<?php
/**
 * Crea o actualiza los productos de muestra (wp eval-file productos.php <carpeta>).
 * La carpeta trae productos.json y las imágenes <slug>.png. Se puede correr varias
 * veces: busca cada producto por su nombre y no duplica imágenes.
 *
 * @package PeyCodi
 */

$dir      = isset( $args[0] ) ? rtrim( $args[0], '/' ) : '/tmp/productos';
$products = json_decode( file_get_contents( $dir . '/productos.json' ), true );
require_once ABSPATH . 'wp-admin/includes/media.php';
require_once ABSPATH . 'wp-admin/includes/file.php';
require_once ABSPATH . 'wp-admin/includes/image.php';

foreach ( $products as $i => $data ) {
	$term = term_exists( $data['category'], 'product_cat' );
	if ( ! $term ) {
		$term = wp_insert_term( $data['category'], 'product_cat' );
	}
	$category_id = (int) ( is_array( $term ) ? $term['term_id'] : $term );

	$existing = get_posts( array( 'post_type' => 'product', 'title' => $data['name'], 'post_status' => 'any', 'numberposts' => 1, 'fields' => 'ids' ) );
	$product  = $existing ? wc_get_product( $existing[0] ) : new WC_Product_Simple();
	$product->set_name( $data['name'] );
	$product->set_regular_price( $data['price'] );
	$product->set_short_description( $data['short'] . ' Producto de prueba para la demo de CoDi.' );
	$product->set_category_ids( array( $category_id ) );
	$product->set_status( 'publish' );
	$product->set_menu_order( $i );
	$product->set_virtual( true ); // sin envío: la demo va directo al pago
	// Inventario: 10 piezas de ejemplo. Solo al crearlo o si aún no lleva conteo; si ya lo lleva, no se toca
	// (así las ventas de prueba no se "reponen" solas al volver a correr este script).
	if ( ! $product->get_manage_stock() ) {
		$product->set_manage_stock( true );
		$product->set_stock_quantity( isset( $data['stock'] ) ? (int) $data['stock'] : 10 );
		$product->set_low_stock_amount( 3 );
	}
	$product->save();

	$slug  = sanitize_title( remove_accents( $data['name'] ) );
	$image = $dir . '/' . $slug . '.png';
	if ( ! $product->get_image_id() && file_exists( $image ) ) {
		$tmp = wp_tempnam( $slug . '.png' );
		copy( $image, $tmp );
		$attachment = media_handle_sideload( array( 'name' => $slug . '.png', 'tmp_name' => $tmp ), $product->get_id(), $data['name'] );
		if ( ! is_wp_error( $attachment ) ) {
			$product->set_image_id( $attachment );
			$product->save();
		}
	}
	WP_CLI::log( ( $existing ? 'actualizado: ' : 'creado: ' ) . $data['name'] );
}
WP_CLI::success( count( $products ) . ' productos listos' );
