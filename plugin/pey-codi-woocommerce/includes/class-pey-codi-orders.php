<?php
/**
 * Liga cada pedido con su cobro CoDi y lo sincroniza con el backend.
 *
 * El pedido se marca pagado solo cuando el backend dice "paid", y el backend
 * solo lo dice cuando la API de pey lo confirmó.
 *
 * @package PeyCodi
 */

defined( 'ABSPATH' ) || exit;

class Pey_Codi_Orders {
	const META_CHARGE  = '_pey_codi_charge_id';
	const META_METHOD  = '_pey_codi_method';
	const META_ATTEMPT = '_pey_codi_attempt';
	const META_VIEW    = '_pey_codi_view';

	/**
	 * Crea el cobro en el backend y lo guarda en el pedido.
	 *
	 * @throws Pey_Codi_Error Si no se pudo crear.
	 */
	public static function start( WC_Order $order, Pey_Codi_Client $client, $method, $phone = '' ) {
		$attempt = (int) $order->get_meta( self::META_ATTEMPT ) + 1;
		$body    = array(
			'orderId' => (string) $order->get_id(),
			'amount'  => wc_format_decimal( $order->get_total(), 2 ),
			'method'  => $method,
			/* translators: %s: número de pedido */
			'concept' => sprintf( __( 'Pedido %s', 'pey-codi-woocommerce' ), $order->get_order_number() ),
		);
		if ( 'push' === $method ) {
			$body['phone'] = $phone;
		}
		if ( 'link' === $method ) {
			$body['successUrl'] = $order->get_checkout_order_received_url();
			$body['backUrl']    = wc_get_checkout_url();
		}
		// La misma llave si WooCommerce reintenta el mismo intento: no se cobra dos veces.
		$charge = $client->create_charge( $body, 'wc-' . $order->get_id() . '-' . $attempt );

		$order->update_meta_data( self::META_CHARGE, $charge['id'] );
		$order->update_meta_data( self::META_METHOD, $method );
		$order->update_meta_data( self::META_ATTEMPT, $attempt );
		self::remember_view( $order, $charge );
		$order->add_order_note( self::start_note( $method, $charge ) );
		$order->save();
		return $charge;
	}

	/**
	 * Pregunta al backend por el cobro del pedido y actualiza el pedido.
	 * Devuelve la vista del cobro (lo que necesita la pantalla de espera).
	 */
	public static function sync( WC_Order $order, Pey_Codi_Client $client ) {
		$charge_id = (string) $order->get_meta( self::META_CHARGE );
		if ( '' === $charge_id ) {
			return null;
		}
		if ( $order->is_paid() ) {
			return array( 'status' => 'paid' );
		}
		$charge = $client->get_charge( $charge_id );
		if ( ! isset( $charge['id'] ) || $charge['id'] !== $charge_id || (string) $order->get_id() !== (string) $charge['orderId'] ) {
			return null;
		}
		self::apply( $order, $charge );
		return $charge;
	}

	private static function apply( WC_Order $order, array $charge ) {
		switch ( $charge['status'] ) {
			case 'paid':
				// El aviso y la consulta de la pantalla de espera pueden llegar casi juntos.
				if ( ! $order->is_paid() && $order->payment_complete( isset( $charge['transactionId'] ) ? $charge['transactionId'] : '' ) ) {
					$note = __( 'Pago CoDi confirmado por pey.', 'pey-codi-woocommerce' );
					if ( ! empty( $charge['trackingKey'] ) ) {
						/* translators: %s: clave de rastreo SPEI */
						$note .= ' ' . sprintf( __( 'Clave de rastreo: %s.', 'pey-codi-woocommerce' ), $charge['trackingKey'] );
					}
					$order->add_order_note( $note );
				}
				break;
			case 'review':
				if ( ! $order->has_status( 'on-hold' ) ) {
					$order->update_status(
						'on-hold',
						/* translators: 1: monto pagado, 2: total del pedido */
						sprintf( __( 'pey registró un pago de $%1$s, pero el pedido es de $%2$s. Revísalo antes de enviarlo.', 'pey-codi-woocommerce' ), $charge['paidAmount'], $charge['amount'] )
					);
				}
				break;
			case 'expired':
				if ( $order->has_status( 'pending' ) && 'expired' !== $order->get_meta( '_pey_codi_last_status' ) ) {
					$order->add_order_note( __( 'El cobro CoDi venció sin pago. El cliente puede generar otro desde la página del pedido.', 'pey-codi-woocommerce' ) );
				}
				break;
		}
		$order->update_meta_data( '_pey_codi_last_status', $charge['status'] );
		self::remember_view( $order, $charge );
		$order->save();
	}

	/** Lo mínimo para volver a pintar la pantalla de espera sin llamar al backend. */
	private static function remember_view( WC_Order $order, array $charge ) {
		$keep = array_intersect_key( $charge, array_flip( array( 'status', 'method', 'amount', 'expiresAt', 'qrSvg', 'qrString', 'linkUrl', 'phoneLast4' ) ) );
		$order->update_meta_data( self::META_VIEW, $keep );
	}

	private static function start_note( $method, array $charge ) {
		$labels = array(
			'qr'   => __( 'QR CoDi', 'pey-codi-woocommerce' ),
			'push' => __( 'solicitud CoDi al celular', 'pey-codi-woocommerce' ),
			'link' => __( 'liga de pago de pey', 'pey-codi-woocommerce' ),
		);
		$note = sprintf(
			/* translators: 1: método de cobro, 2: id del cobro */
			__( 'Cobro creado: %1$s (id %2$s).', 'pey-codi-woocommerce' ),
			isset( $labels[ $method ] ) ? $labels[ $method ] : $method,
			$charge['id']
		);
		if ( ! empty( $charge['phoneLast4'] ) ) {
			/* translators: %s: últimos 4 dígitos del celular */
			$note .= ' ' . sprintf( __( 'Celular terminado en %s.', 'pey-codi-woocommerce' ), $charge['phoneLast4'] );
		}
		return $note;
	}
}
