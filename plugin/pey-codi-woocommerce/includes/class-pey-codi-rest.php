<?php
/**
 * Rutas REST del plugin:
 *
 *   GET  /wp-json/pey-codi/v1/orders/{id}?key=wc_order_...   estado (la pantalla de espera pregunta aquí)
 *   POST /wp-json/pey-codi/v1/orders/{id}/retry?key=...      otro cobro si el anterior venció
 *   POST /wp-json/pey-codi/v1/notify                         aviso del backend: "revisa este cobro"
 *
 * Ninguna ruta confía en lo que recibe: siempre se consulta al backend con el
 * token de la tienda, y el backend a su vez a pey.
 *
 * @package PeyCodi
 */

defined( 'ABSPATH' ) || exit;

class Pey_Codi_Rest {
	const NS = 'pey-codi/v1';

	public static function init() {
		add_action( 'rest_api_init', array( __CLASS__, 'routes' ) );
	}

	public static function notify_url() {
		return rest_url( self::NS . '/notify' );
	}

	public static function status_url( WC_Order $order ) {
		return add_query_arg( 'key', $order->get_order_key(), rest_url( self::NS . '/orders/' . $order->get_id() ) );
	}

	public static function retry_url( WC_Order $order ) {
		return add_query_arg( 'key', $order->get_order_key(), rest_url( self::NS . '/orders/' . $order->get_id() . '/retry' ) );
	}

	public static function routes() {
		$order_args = array(
			'id'  => array(
				'type'     => 'integer',
				'required' => true,
			),
			'key' => array(
				'type'     => 'string',
				'required' => true,
			),
		);
		register_rest_route(
			self::NS,
			'/orders/(?P<id>\d+)',
			array(
				'methods'             => 'GET',
				'callback'            => array( __CLASS__, 'order_status' ),
				'permission_callback' => '__return_true', // La llave del pedido hace de permiso (ver order_from).
				'args'                => $order_args,
			)
		);
		register_rest_route(
			self::NS,
			'/orders/(?P<id>\d+)/retry',
			array(
				'methods'             => 'POST',
				'callback'            => array( __CLASS__, 'retry' ),
				'permission_callback' => '__return_true',
				'args'                => $order_args,
			)
		);
		register_rest_route(
			self::NS,
			'/notify',
			array(
				'methods'             => 'POST',
				'callback'            => array( __CLASS__, 'notify' ),
				'permission_callback' => '__return_true', // Solo dispara una consulta autenticada al backend.
			)
		);
	}

	private static function gateway() {
		$gateways = WC()->payment_gateways()->payment_gateways();
		return isset( $gateways[ PEY_CODI_ID ] ) ? $gateways[ PEY_CODI_ID ] : null;
	}

	/** El pedido, solo si la llave coincide y se paga con CoDi. */
	private static function order_from( WP_REST_Request $request ) {
		$order = wc_get_order( (int) $request['id'] );
		if ( ! $order || PEY_CODI_ID !== $order->get_payment_method() || ! hash_equals( $order->get_order_key(), (string) $request['key'] ) ) {
			return null;
		}
		return $order;
	}

	public static function order_status( WP_REST_Request $request ) {
		$order   = self::order_from( $request );
		$gateway = self::gateway();
		if ( ! $order || ! $gateway ) {
			return new WP_REST_Response( array( 'status' => 'not_found' ), 404 );
		}
		try {
			$charge = Pey_Codi_Orders::sync( $order, $gateway->client() );
		} catch ( Pey_Codi_Error $error ) {
			return new WP_REST_Response( array( 'status' => 'unknown' ), 200 );
		}
		return self::view( $order, $charge );
	}

	public static function retry( WP_REST_Request $request ) {
		$order   = self::order_from( $request );
		$gateway = self::gateway();
		if ( ! $order || ! $gateway ) {
			return new WP_REST_Response( array( 'status' => 'not_found' ), 404 );
		}
		$client = $gateway->client();
		try {
			$charge = Pey_Codi_Orders::sync( $order, $client );
			if ( $order->is_paid() || ! $order->has_status( 'pending' ) || ! $charge || 'expired' !== $charge['status'] ) {
				return self::view( $order, $charge );
			}
			$method = (string) $order->get_meta( Pey_Codi_Orders::META_METHOD );
			$charge = Pey_Codi_Orders::start( $order, $client, 'link' === $method ? 'link' : $method, $order->get_billing_phone() );
		} catch ( Pey_Codi_Error $error ) {
			return new WP_REST_Response(
				array(
					'status'  => 'error',
					'message' => $error->getMessage(),
				),
				502
			);
		}
		return self::view( $order, $charge );
	}

	private static function view( WC_Order $order, $charge ) {
		if ( $order->is_paid() ) {
			return new WP_REST_Response(
				array(
					'status'   => 'paid',
					'redirect' => $order->get_checkout_order_received_url(),
				),
				200
			);
		}
		$charge = is_array( $charge ) ? $charge : array();
		$keep   = array_intersect_key( $charge, array_flip( array( 'status', 'method', 'expiresAt', 'qrSvg', 'linkUrl', 'phoneLast4' ) ) );
		return new WP_REST_Response( $keep + array( 'status' => 'unknown' ), 200 );
	}

	/**
	 * El backend avisa que un cobro cambió. No se cree en el aviso: se consulta.
	 * A lo más una consulta cada 5 segundos por pedido.
	 */
	public static function notify( WP_REST_Request $request ) {
		$order_id  = absint( $request->get_param( 'orderId' ) );
		$charge_id = sanitize_text_field( (string) $request->get_param( 'chargeId' ) );
		$order     = $order_id ? wc_get_order( $order_id ) : null;
		$gateway   = self::gateway();
		if ( ! $order || ! $gateway || $order->get_meta( Pey_Codi_Orders::META_CHARGE ) !== $charge_id ) {
			return new WP_REST_Response( array( 'ok' => false ), 404 );
		}
		$lock = 'pey_codi_notify_' . $order_id;
		if ( get_transient( $lock ) ) {
			return new WP_REST_Response( array( 'ok' => true, 'throttled' => true ), 200 );
		}
		set_transient( $lock, 1, 5 );
		try {
			Pey_Codi_Orders::sync( $order, $gateway->client() );
		} catch ( Pey_Codi_Error $error ) {
			// 5xx: el backend volverá a avisar en el siguiente barrido.
			return new WP_REST_Response( array( 'ok' => false ), 503 );
		}
		return new WP_REST_Response( array( 'ok' => true ), 200 );
	}
}
