<?php
/**
 * Plugin Name:       CoDi con pey para WooCommerce
 * Description:       Cobra con CoDi (QR, notificación al celular o liga de pago) a través de la API de pey. El pedido se marca pagado solo cuando pey confirma el pago.
 * Version:           1.0.0
 * Requires at least: 6.4
 * Requires PHP:      7.4
 * Requires Plugins:  woocommerce
 * WC requires at least: 8.0
 * WC tested up to:   9.5
 * License:           GPL-2.0-or-later
 * Text Domain:       pey-codi-woocommerce
 *
 * @package PeyCodi
 */

defined( 'ABSPATH' ) || exit;

define( 'PEY_CODI_VERSION', '1.0.0' );
define( 'PEY_CODI_FILE', __FILE__ );
define( 'PEY_CODI_DIR', plugin_dir_path( __FILE__ ) );
define( 'PEY_CODI_URL', plugin_dir_url( __FILE__ ) );
define( 'PEY_CODI_ID', 'pey_codi' );

// Compatible con el almacenamiento de pedidos en tablas propias (HPOS) y con el checkout de bloques.
add_action(
	'before_woocommerce_init',
	static function () {
		if ( class_exists( \Automattic\WooCommerce\Utilities\FeaturesUtil::class ) ) {
			\Automattic\WooCommerce\Utilities\FeaturesUtil::declare_compatibility( 'custom_order_tables', PEY_CODI_FILE, true );
			\Automattic\WooCommerce\Utilities\FeaturesUtil::declare_compatibility( 'cart_checkout_blocks', PEY_CODI_FILE, true );
		}
	}
);

add_action(
	'plugins_loaded',
	static function () {
		if ( ! class_exists( 'WC_Payment_Gateway' ) ) {
			return;
		}
		require_once PEY_CODI_DIR . 'includes/class-pey-codi-client.php';
		require_once PEY_CODI_DIR . 'includes/class-pey-codi-orders.php';
		require_once PEY_CODI_DIR . 'includes/class-pey-codi-gateway.php';
		require_once PEY_CODI_DIR . 'includes/class-pey-codi-assistant.php';
		require_once PEY_CODI_DIR . 'includes/class-pey-codi-rest.php';

		add_filter(
			'woocommerce_payment_gateways',
			static function ( $gateways ) {
				$gateways[] = 'Pey_Codi_Gateway';
				return $gateways;
			}
		);
		Pey_Codi_Rest::init();
		add_action( 'admin_post_pey_codi_link', array( 'Pey_Codi_Gateway', 'handle_link_action' ) );
	}
);

add_action(
	'woocommerce_blocks_loaded',
	static function () {
		if ( ! class_exists( \Automattic\WooCommerce\Blocks\Payments\Integrations\AbstractPaymentMethodType::class ) ) {
			return;
		}
		require_once PEY_CODI_DIR . 'includes/class-pey-codi-blocks.php';
		add_action(
			'woocommerce_blocks_payment_method_type_registration',
			static function ( $registry ) {
				$registry->register( new Pey_Codi_Blocks() );
			}
		);
	}
);

add_filter(
	'plugin_action_links_' . plugin_basename( PEY_CODI_FILE ),
	static function ( $links ) {
		$url = admin_url( 'admin.php?page=wc-settings&tab=checkout&section=' . PEY_CODI_ID );
		array_unshift( $links, '<a href="' . esc_url( $url ) . '">' . esc_html__( 'Ajustes', 'pey-codi-woocommerce' ) . '</a>' );
		return $links;
	}
);
