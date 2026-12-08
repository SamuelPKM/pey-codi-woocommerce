<?php
/**
 * El método de pago "CoDi (pey)" de WooCommerce.
 *
 * @package PeyCodi
 */

defined( 'ABSPATH' ) || exit;

class Pey_Codi_Gateway extends WC_Payment_Gateway {

	public function __construct() {
		$this->id                 = PEY_CODI_ID;
		$this->method_title       = __( 'CoDi (pey)', 'pey-codi-woocommerce' );
		$this->method_description = __( 'Tu cliente paga desde la app de su banco con CoDi: escanea un QR, acepta una solicitud en su celular o usa una liga de pago. El dinero llega a tu cuenta de pey y el pedido se marca pagado cuando pey lo confirma.', 'pey-codi-woocommerce' );
		$this->has_fields         = true;
		$this->supports           = array( 'products' );
		$this->icon               = PEY_CODI_URL . 'assets/codi.svg';

		$this->init_form_fields();
		$this->init_settings();
		$this->title       = $this->get_option( 'title' );
		$this->description = $this->get_option( 'description' );

		add_action( 'woocommerce_update_options_payment_gateways_' . $this->id, array( $this, 'process_admin_options' ) );
		add_action( 'woocommerce_thankyou_' . $this->id, array( $this, 'thankyou_page' ) );
		add_action( 'woocommerce_receipt_' . $this->id, array( $this, 'thankyou_page' ) );
		add_action( 'wp_enqueue_scripts', array( $this, 'enqueue_assets' ) );
	}

	public function client() {
		return new Pey_Codi_Client( $this->get_option( 'api_url' ) );
	}

	/** Métodos que la tienda ofrece, en orden: qr, push, link. */
	public function enabled_methods() {
		$methods = array();
		foreach ( array( 'qr', 'push', 'link' ) as $method ) {
			if ( 'yes' === $this->get_option( 'method_' . $method, 'qr' === $method ? 'yes' : 'no' ) ) {
				$methods[] = $method;
			}
		}
		return $methods ? $methods : array( 'qr' );
	}

	public static function method_labels() {
		return array(
			'qr'   => __( 'Escanear un QR con la app de mi banco', 'pey-codi-woocommerce' ),
			'push' => __( 'Recibir la solicitud de pago en mi celular', 'pey-codi-woocommerce' ),
			'link' => __( 'Ir a la página de pago de pey', 'pey-codi-woocommerce' ),
		);
	}

	public function init_form_fields() {
		$this->form_fields = array(
			'enabled'        => array(
				'title'   => __( 'Activar', 'pey-codi-woocommerce' ),
				'type'    => 'checkbox',
				'label'   => __( 'Aceptar pagos con CoDi', 'pey-codi-woocommerce' ),
				'default' => 'no',
			),
			'title'          => array(
				'title'   => __( 'Nombre en el checkout', 'pey-codi-woocommerce' ),
				'type'    => 'text',
				'default' => __( 'CoDi: paga desde la app de tu banco', 'pey-codi-woocommerce' ),
			),
			'description'    => array(
				'title'   => __( 'Descripción', 'pey-codi-woocommerce' ),
				'type'    => 'textarea',
				'default' => __( 'Sin tarjeta y sin comisiones para ti. El pago llega al instante y es seguro: lo autorizas en la app de tu banco.', 'pey-codi-woocommerce' ),
			),
			'connection'     => array(
				'title' => __( 'Conexión', 'pey-codi-woocommerce' ),
				'type'  => 'title',
			),
			'api_url'        => array(
				'title'       => __( 'URL del backend', 'pey-codi-woocommerce' ),
				'type'        => 'text',
				'description' => __( 'La salida ApiUrl de `cdk deploy`, por ejemplo https://abc123.execute-api.us-east-2.amazonaws.com', 'pey-codi-woocommerce' ),
				'placeholder' => 'https://',
			),
			'pey_api_key'    => array(
				'title'       => __( 'API key de pey', 'pey-codi-woocommerce' ),
				'type'        => 'password',
				'description' => __( 'Créala en portal.pey.mx → Desarrollador. Se envía cifrada al backend y no se guarda en WordPress; deja el campo vacío para conservar la actual.', 'pey-codi-woocommerce' ),
				'default'     => '',
			),
			'webhook_secret' => array(
				'title'       => __( 'Secreto del webhook de pey', 'pey-codi-woocommerce' ),
				'type'        => 'password',
				'description' => __( 'Empieza con whsec_. Lo ves en pey al crear el webhook con la URL de abajo. Deja el campo vacío para conservar el actual.', 'pey-codi-woocommerce' ),
				'default'     => '',
			),
			'methods'        => array(
				'title' => __( 'Cómo puede pagar tu cliente', 'pey-codi-woocommerce' ),
				'type'  => 'title',
			),
			'method_qr'      => array(
				'title'   => __( 'QR CoDi', 'pey-codi-woocommerce' ),
				'type'    => 'checkbox',
				'label'   => __( 'Mostrar un QR que se escanea con la app del banco (ideal en computadora)', 'pey-codi-woocommerce' ),
				'default' => 'yes',
			),
			'method_push'    => array(
				'title'   => __( 'Solicitud al celular', 'pey-codi-woocommerce' ),
				'type'    => 'checkbox',
				'label'   => __( 'Mandar la solicitud de pago al celular del cliente (ideal en el celular)', 'pey-codi-woocommerce' ),
				'default' => 'yes',
			),
			'method_link'    => array(
				'title'   => __( 'Liga de pago de pey', 'pey-codi-woocommerce' ),
				'type'    => 'checkbox',
				'label'   => __( 'Llevar al cliente a la página de pago de pey', 'pey-codi-woocommerce' ),
				'default' => 'no',
			),
		);
	}

	/**
	 * Al guardar: da de alta la tienda (o la actualiza) en el backend. La API key y el
	 * secreto del webhook se mandan al backend y se borran de las opciones de WordPress.
	 */
	public function process_admin_options() {
		$saved = parent::process_admin_options();

		$api_key = trim( (string) $this->get_option( 'pey_api_key' ) );
		$secret  = trim( (string) $this->get_option( 'webhook_secret' ) );
		$this->update_option( 'pey_api_key', '' );
		$this->update_option( 'webhook_secret', '' );

		$client = $this->client();
		try {
			if ( '' === Pey_Codi_Client::token() ) {
				if ( '' !== $api_key ) {
					$store = $client->register_store( $api_key, get_bloginfo( 'name' ), Pey_Codi_Rest::notify_url() );
					Pey_Codi_Client::save_token( $store['token'] );
					if ( '' !== $secret ) {
						$client->update_store( array( 'webhookSecret' => $secret ) );
					}
					WC_Admin_Settings::add_message( __( 'Tienda conectada con pey. Si aún no lo haces, crea el webhook en pey con la URL que aparece arriba.', 'pey-codi-woocommerce' ) );
				}
			} else {
				$changes = array( 'callbackUrl' => Pey_Codi_Rest::notify_url() );
				if ( '' !== $api_key ) {
					$changes['apiKey'] = $api_key;
				}
				if ( '' !== $secret ) {
					$changes['webhookSecret'] = $secret;
				}
				$client->update_store( $changes );
			}
		} catch ( Pey_Codi_Error $error ) {
			WC_Admin_Settings::add_error( sprintf( /* translators: %s: mensaje del error */ __( 'CoDi: %s', 'pey-codi-woocommerce' ), $error->getMessage() ) );
		}
		return $saved;
	}

	/** Estado de la conexión arriba de los ajustes: URL del webhook y si ya llegan avisos. */
	public function admin_options() {
		echo '<h2>' . esc_html( $this->get_method_title() ) . '</h2>';
		echo wp_kses_post( wpautop( $this->get_method_description() ) );
		$this->render_connection_status();
		echo '<table class="form-table">';
		$this->generate_settings_html();
		echo '</table>';
	}

	private function render_connection_status() {
		if ( '' === Pey_Codi_Client::token() ) {
			echo '<div class="notice notice-info inline"><p>' . esc_html__( 'Para conectar: pega la URL del backend y tu API key de pey, y guarda.', 'pey-codi-woocommerce' ) . '</p></div>';
			return;
		}
		try {
			$me = $this->client()->me();
		} catch ( Pey_Codi_Error $error ) {
			echo '<div class="notice notice-error inline"><p>' . esc_html( $error->getMessage() ) . '</p></div>';
			return;
		}
		$ok = ! empty( $me['webhookConfigured'] );
		echo '<div class="notice ' . ( $ok ? 'notice-success' : 'notice-warning' ) . ' inline"><p><strong>' . esc_html__( 'Conectada con pey.', 'pey-codi-woocommerce' ) . '</strong> ';
		if ( $ok ) {
			echo esc_html__( 'Los avisos de pago están configurados.', 'pey-codi-woocommerce' );
			if ( ! empty( $me['lastWebhookAt'] ) ) {
				/* translators: %s: fecha del último aviso */
				echo ' ' . esc_html( sprintf( __( 'Último aviso: %s.', 'pey-codi-woocommerce' ), $me['lastWebhookAt'] ) );
			}
		} else {
			echo esc_html__( 'Falta el webhook: sin él los pedidos igual se confirman, pero tardan hasta un minuto.', 'pey-codi-woocommerce' );
		}
		echo '</p><p>' . esc_html__( 'En pey → Desarrollador → Webhooks, crea uno con esta URL y pega aquí su secreto:', 'pey-codi-woocommerce' ) . '<br><code>' . esc_html( $me['webhookUrl'] ) . '</code></p>';
		$this->render_cobrale_link( $me );
		if ( ! empty( $me['lastWebhookRejection'] ) ) {
			echo '<p>' . esc_html__( 'El último aviso de pey no pasó la verificación de firma: revisa que el secreto sea el del webhook de esta URL.', 'pey-codi-woocommerce' ) . '</p>';
		}
		echo '</div>';
	}

	/**
	 * Conectar con Cóbrale: un código de solo lectura para que el panel de Cóbrale
	 * muestre los QR de esta tienda que siguen vigentes. No puede crear ni cambiar cobros.
	 */
	private function render_cobrale_link( array $me ) {
		$url   = admin_url( 'admin-post.php' );
		$fresh = get_transient( 'pey_codi_link_code_' . get_current_user_id() );
		$error = get_transient( 'pey_codi_link_error_' . get_current_user_id() );
		echo '<hr><p><strong>' . esc_html__( 'Cóbrale', 'pey-codi-woocommerce' ) . '</strong><br>';
		if ( $error ) {
			delete_transient( 'pey_codi_link_error_' . get_current_user_id() );
			echo '<span style="color:#b32d2e">' . esc_html( $error ) . '</span><br>';
		}
		if ( $fresh ) {
			delete_transient( 'pey_codi_link_code_' . get_current_user_id() );
			echo esc_html__( 'Copia este código y pégalo en Cóbrale → Ajustes → Tienda en línea. Solo se muestra una vez:', 'pey-codi-woocommerce' );
			echo '<br><input type="text" readonly class="large-text code" onclick="this.select()" value="' . esc_attr( $fresh ) . '">';
		} elseif ( ! empty( $me['linked'] ) ) {
			echo esc_html__( 'Conectada con Cóbrale: su panel ve los QR vigentes de esta tienda (solo lectura).', 'pey-codi-woocommerce' );
		} else {
			echo esc_html__( '¿Usas Cóbrale en tu negocio? Conéctalos para ver en su panel los QR de esta tienda que siguen vigentes.', 'pey-codi-woocommerce' );
		}
		echo '</p><p>';
		foreach ( array( 'create' => ! empty( $me['linked'] ) ? __( 'Generar un código nuevo', 'pey-codi-woocommerce' ) : __( 'Generar código para Cóbrale', 'pey-codi-woocommerce' ), 'revoke' => __( 'Desconectar Cóbrale', 'pey-codi-woocommerce' ) ) as $op => $label ) {
			if ( 'revoke' === $op && empty( $me['linked'] ) ) {
				continue;
			}
			printf(
				'<a class="button" href="%s">%s</a> ',
				esc_url( wp_nonce_url( add_query_arg( array( 'action' => 'pey_codi_link', 'op' => $op ), $url ), 'pey_codi_link' ) ),
				esc_html( $label )
			);
		}
		echo '</p>';
	}

	/** admin-post.php?action=pey_codi_link&op=create|revoke */
	public static function handle_link_action() {
		if ( ! current_user_can( 'manage_woocommerce' ) ) {
			wp_die( esc_html__( 'No tienes permiso para esto.', 'pey-codi-woocommerce' ), 403 );
		}
		check_admin_referer( 'pey_codi_link' );
		$gateway = new self();
		$op      = isset( $_GET['op'] ) ? sanitize_key( wp_unslash( $_GET['op'] ) ) : '';
		try {
			if ( 'create' === $op ) {
				$result = $gateway->client()->create_link();
				set_transient( 'pey_codi_link_code_' . get_current_user_id(), $result['linkToken'], 10 * MINUTE_IN_SECONDS );
			} elseif ( 'revoke' === $op ) {
				$gateway->client()->revoke_link();
			}
		} catch ( Pey_Codi_Error $error ) {
			set_transient( 'pey_codi_link_error_' . get_current_user_id(), $error->getMessage(), MINUTE_IN_SECONDS );
		}
		wp_safe_redirect( admin_url( 'admin.php?page=wc-settings&tab=checkout&section=' . PEY_CODI_ID ) );
		exit;
	}

	public function is_available() {
		return parent::is_available() && '' !== Pey_Codi_Client::token() && 'MXN' === get_woocommerce_currency();
	}

	/** Checkout clásico: elegir cómo pagar y, para el push, el celular. */
	public function payment_fields() {
		if ( $this->description ) {
			echo wp_kses_post( wpautop( $this->description ) );
		}
		$methods = $this->enabled_methods();
		$labels  = self::method_labels();
		echo '<fieldset class="pey-codi-fields">';
		foreach ( $methods as $i => $method ) {
			printf(
				'<p><label><input type="radio" name="pey_codi_method" value="%1$s" %2$s> %3$s</label></p>',
				esc_attr( $method ),
				checked( 0, $i, false ),
				esc_html( $labels[ $method ] )
			);
		}
		if ( in_array( 'push', $methods, true ) ) {
			printf(
				'<p class="pey-codi-phone"><label for="pey_codi_phone">%1$s</label><input id="pey_codi_phone" name="pey_codi_phone" type="tel" inputmode="numeric" autocomplete="tel-national" placeholder="55 1234 5678"><small>%2$s</small></p>',
				esc_html__( 'Celular con CoDi (10 dígitos)', 'pey-codi-woocommerce' ),
				esc_html__( 'Si lo dejas vacío usamos el teléfono de facturación.', 'pey-codi-woocommerce' )
			);
		}
		echo '</fieldset>';
	}

	public function validate_fields() {
		$method = $this->posted_method();
		if ( 'push' === $method && 10 !== strlen( $this->posted_phone() ) ) {
			wc_add_notice( __( 'Para la solicitud al celular escribe un número de 10 dígitos.', 'pey-codi-woocommerce' ), 'error' );
			return false;
		}
		return true;
	}

	private function posted_method() {
		// phpcs:ignore WordPress.Security.NonceVerification.Missing -- WooCommerce ya verificó el nonce del checkout.
		$method = isset( $_POST['pey_codi_method'] ) ? sanitize_key( wp_unslash( $_POST['pey_codi_method'] ) ) : '';
		$valid  = $this->enabled_methods();
		return in_array( $method, $valid, true ) ? $method : $valid[0];
	}

	private function posted_phone( $order = null ) {
		// phpcs:ignore WordPress.Security.NonceVerification.Missing -- WooCommerce ya verificó el nonce del checkout.
		$phone = isset( $_POST['pey_codi_phone'] ) ? sanitize_text_field( wp_unslash( $_POST['pey_codi_phone'] ) ) : '';
		if ( '' === $phone ) {
			// phpcs:ignore WordPress.Security.NonceVerification.Missing
			$phone = $order ? $order->get_billing_phone() : ( isset( $_POST['billing_phone'] ) ? sanitize_text_field( wp_unslash( $_POST['billing_phone'] ) ) : '' );
		}
		return substr( preg_replace( '/\D/', '', (string) $phone ), -10 );
	}

	public function process_payment( $order_id ) {
		$order  = wc_get_order( $order_id );
		$method = $this->posted_method();
		try {
			$charge = Pey_Codi_Orders::start( $order, $this->client(), $method, $this->posted_phone( $order ) );
		} catch ( Pey_Codi_Error $error ) {
			wc_add_notice( $error->getMessage(), 'error' );
			return array( 'result' => 'failure' );
		}
		WC()->cart->empty_cart();
		$redirect = ( 'link' === $method && ! empty( $charge['linkUrl'] ) ) ? $charge['linkUrl'] : $order->get_checkout_order_received_url();
		return array(
			'result'   => 'success',
			'redirect' => $redirect,
		);
	}

	/** Página del pedido: QR, aviso de la solicitud o botón de la liga, y espera el pago. */
	public function thankyou_page( $order_id ) {
		$order = wc_get_order( $order_id );
		if ( ! $order || $order->get_payment_method() !== $this->id ) {
			return;
		}
		$view = $order->get_meta( Pey_Codi_Orders::META_VIEW );
		$view = is_array( $view ) ? $view : array();
		$paid = $order->is_paid();
		include PEY_CODI_DIR . 'includes/views/waiting.php';
	}

	public function enqueue_assets() {
		if ( ! is_checkout() && ! is_wc_endpoint_url( 'order-received' ) ) {
			return;
		}
		wp_enqueue_style( 'pey-codi', PEY_CODI_URL . 'assets/pey-codi.css', array(), PEY_CODI_VERSION );
		if ( is_wc_endpoint_url( 'order-received' ) || is_wc_endpoint_url( 'order-pay' ) ) {
			wp_enqueue_script( 'pey-codi-waiting', PEY_CODI_URL . 'assets/waiting.js', array(), PEY_CODI_VERSION, true );
		}
	}
}
