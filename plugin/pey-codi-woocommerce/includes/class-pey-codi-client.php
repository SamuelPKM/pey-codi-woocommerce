<?php
/**
 * Cliente del backend en AWS (API Gateway + Lambda). El plugin nunca habla
 * directo con pey: la API key de pey vive cifrada en el backend.
 *
 * @package PeyCodi
 */

defined( 'ABSPATH' ) || exit;

/**
 * Error del backend con un mensaje que se puede mostrar.
 */
class Pey_Codi_Error extends Exception {
	/** @var string */
	public $error_code;

	public function __construct( $message, $error_code = 'error', $status = 0 ) {
		parent::__construct( $message, (int) $status );
		$this->error_code = $error_code;
	}
}

class Pey_Codi_Client {
	const TOKEN_OPTION = 'pey_codi_store_token';

	/** @var string */
	private $base_url;

	public function __construct( $base_url ) {
		$this->base_url = untrailingslashit( (string) $base_url );
	}

	public static function token() {
		return (string) get_option( self::TOKEN_OPTION, '' );
	}

	public static function save_token( $token ) {
		// autoload = false: no se carga en cada página.
		update_option( self::TOKEN_OPTION, $token, false );
	}

	public function register_store( $api_key, $name, $callback_url ) {
		return $this->request( 'POST', '/stores', array(
			'apiKey'      => $api_key,
			'name'        => $name,
			'callbackUrl' => $callback_url,
		), false );
	}

	public function me() {
		return $this->request( 'GET', '/stores/me' );
	}

	public function update_store( array $changes ) {
		return $this->request( 'PATCH', '/stores/me', $changes );
	}

	/** Código de solo lectura para Cóbrale (reemplaza al anterior). */
	public function create_link() {
		return $this->request( 'POST', '/stores/me/link' );
	}

	public function revoke_link() {
		return $this->request( 'DELETE', '/stores/me/link' );
	}

	public function create_charge( array $charge, $idempotency_key ) {
		return $this->request( 'POST', '/charges', $charge, true, array( 'Idempotency-Key' => $idempotency_key ) );
	}

	public function get_charge( $charge_id ) {
		return $this->request( 'GET', '/charges/' . rawurlencode( $charge_id ) );
	}

	/**
	 * @throws Pey_Codi_Error Si el backend responde con error o no responde.
	 */
	private function request( $method, $path, $body = null, $auth = true, array $headers = array() ) {
		if ( '' === $this->base_url ) {
			throw new Pey_Codi_Error( __( 'Falta la URL del backend en los ajustes de CoDi.', 'pey-codi-woocommerce' ), 'not_configured' );
		}
		$headers['Accept'] = 'application/json';
		if ( null !== $body ) {
			$headers['Content-Type'] = 'application/json';
		}
		if ( $auth ) {
			$token = self::token();
			if ( '' === $token ) {
				throw new Pey_Codi_Error( __( 'La tienda todavía no está conectada con pey.', 'pey-codi-woocommerce' ), 'not_configured' );
			}
			$headers['Authorization'] = 'Bearer ' . $token;
		}

		$response = wp_remote_request(
			$this->base_url . $path,
			array(
				'method'  => $method,
				'headers' => $headers,
				'body'    => null === $body ? null : wp_json_encode( $body ),
				'timeout' => 30,
			)
		);
		if ( is_wp_error( $response ) ) {
			throw new Pey_Codi_Error( __( 'No pudimos conectar con el servicio de pagos. Intenta de nuevo.', 'pey-codi-woocommerce' ), 'unreachable' );
		}
		$status = (int) wp_remote_retrieve_response_code( $response );
		$data   = json_decode( wp_remote_retrieve_body( $response ), true );
		if ( $status >= 400 ) {
			$message = isset( $data['error']['message'] ) ? $data['error']['message'] : __( 'El servicio de pagos respondió con un error.', 'pey-codi-woocommerce' );
			$code    = isset( $data['error']['code'] ) ? $data['error']['code'] : 'error';
			throw new Pey_Codi_Error( $message, $code, $status );
		}
		if ( ! is_array( $data ) ) {
			throw new Pey_Codi_Error( __( 'El servicio de pagos respondió algo inesperado.', 'pey-codi-woocommerce' ), 'invalid_response', $status );
		}
		return $data;
	}
}
