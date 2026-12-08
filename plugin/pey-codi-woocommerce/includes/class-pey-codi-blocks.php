<?php
/**
 * CoDi en el checkout de bloques (el que WooCommerce trae por defecto desde la 8.3).
 *
 * @package PeyCodi
 */

defined( 'ABSPATH' ) || exit;

use Automattic\WooCommerce\Blocks\Payments\Integrations\AbstractPaymentMethodType;

class Pey_Codi_Blocks extends AbstractPaymentMethodType {
	protected $name = PEY_CODI_ID;

	/** @var Pey_Codi_Gateway|null */
	private $gateway;

	public function initialize() {
		$this->settings = get_option( 'woocommerce_' . PEY_CODI_ID . '_settings', array() );
		$gateways       = WC()->payment_gateways()->payment_gateways();
		$this->gateway  = isset( $gateways[ PEY_CODI_ID ] ) ? $gateways[ PEY_CODI_ID ] : null;
	}

	public function is_active() {
		return $this->gateway && $this->gateway->is_available();
	}

	public function get_payment_method_script_handles() {
		wp_register_script(
			'pey-codi-blocks',
			PEY_CODI_URL . 'assets/blocks.js',
			array( 'wc-blocks-registry', 'wc-settings', 'wp-element', 'wp-html-entities' ),
			PEY_CODI_VERSION,
			true
		);
		return array( 'pey-codi-blocks' );
	}

	public function get_payment_method_data() {
		$methods = $this->gateway ? $this->gateway->enabled_methods() : array( 'qr' );
		$labels  = Pey_Codi_Gateway::method_labels();
		return array(
			'title'       => $this->get_setting( 'title' ),
			'description' => $this->get_setting( 'description' ),
			'icon'        => PEY_CODI_URL . 'assets/codi.svg',
			'methods'     => array_map(
				static function ( $method ) use ( $labels ) {
					return array(
						'value' => $method,
						'label' => $labels[ $method ],
					);
				},
				$methods
			),
			'phoneLabel'  => __( 'Celular con CoDi (10 dígitos)', 'pey-codi-woocommerce' ),
			'phoneHelp'   => __( 'Si lo dejas vacío usamos el teléfono de facturación.', 'pey-codi-woocommerce' ),
			'phoneError'  => __( 'Para la solicitud al celular escribe un número de 10 dígitos.', 'pey-codi-woocommerce' ),
			'supports'    => array( 'products' ),
		);
	}
}
