<?php
/**
 * Asistente de configuración en los ajustes del plugin: revisa cada paso de
 * verdad (moneda, backend, conexión con pey, avisos de pago, activación) y dice
 * qué sigue. Sin IA: si algo no se resuelve, lleva al buzón de ayuda.
 *
 * @package PeyCodi
 */

defined( 'ABSPATH' ) || exit;

class Pey_Codi_Assistant {

	/** Página de ayuda (buzón) de Cóbrale. Se puede cambiar con el filtro pey_codi_help_url. */
	const HELP_URL = 'https://18-226-109-208.sslip.io/ayuda';

	public static function help_url() {
		$url = apply_filters( 'pey_codi_help_url', self::HELP_URL );
		return add_query_arg(
			array(
				'tema'   => 'plugin-woocommerce',
				'origen' => 'plugin',
			),
			$url
		);
	}

	/**
	 * Los pasos con su estado real. `me` es la respuesta del backend (o null si no
	 * hay conexión) y `error` el mensaje si el backend no respondió.
	 */
	public static function steps( Pey_Codi_Gateway $gateway, $me, $error ) {
		$field = static function ( $key ) use ( $gateway ) {
			return '#woocommerce_' . $gateway->id . '_' . $key;
		};
		$currency  = get_woocommerce_currency();
		$connected = is_array( $me ) && '' !== Pey_Codi_Client::token();
		$webhook   = $connected && ! empty( $me['webhookConfigured'] ) && empty( $me['lastWebhookRejection'] );

		return array(
			array(
				'title'  => __( 'La tienda cobra en pesos mexicanos', 'pey-codi-woocommerce' ),
				'done'   => 'MXN' === $currency,
				/* translators: %s: código de moneda actual */
				'detail' => 'MXN' === $currency ? __( 'La moneda es MXN.', 'pey-codi-woocommerce' ) : sprintf( __( 'Tu moneda es %s. CoDi solo cobra en pesos: cámbiala en WooCommerce → Ajustes → General.', 'pey-codi-woocommerce' ), $currency ),
				'link'   => admin_url( 'admin.php?page=wc-settings&tab=general' ),
				'action' => __( 'Cambiar moneda', 'pey-codi-woocommerce' ),
			),
			array(
				'title'  => __( 'Pegar la URL del backend', 'pey-codi-woocommerce' ),
				'done'   => '' !== trim( (string) $gateway->get_option( 'api_url' ) ),
				'detail' => __( 'Es la dirección del servicio en AWS que habla con pey (la salida ApiUrl al desplegarlo).', 'pey-codi-woocommerce' ),
				'link'   => $field( 'api_url' ),
				'action' => __( 'Ir al campo', 'pey-codi-woocommerce' ),
			),
			array(
				'title'  => __( 'Conectar tu cuenta de pey', 'pey-codi-woocommerce' ),
				'done'   => $connected,
				'detail' => $connected
					/* translators: %s: nombre de la tienda en el backend */
					? sprintf( __( 'Conectada como «%s». Tu API key quedó cifrada en el backend, no en WordPress.', 'pey-codi-woocommerce' ), $me['name'] )
					: ( $error ? $error : __( 'En portal.pey.mx → Desarrollador crea una API key, pégala abajo y guarda.', 'pey-codi-woocommerce' ) ),
				'link'   => $field( 'pey_api_key' ),
				'action' => __( 'Pegar API key', 'pey-codi-woocommerce' ),
			),
			array(
				'title'   => __( 'Activar los avisos de pago (webhook)', 'pey-codi-woocommerce' ),
				'done'    => $webhook,
				'detail'  => ! $connected
					? __( 'Primero conecta tu cuenta de pey.', 'pey-codi-woocommerce' )
					: ( ! empty( $me['lastWebhookRejection'] )
						? __( 'pey manda avisos, pero el último no pasó la revisión de firma: vuelve a copiar el secreto del webhook de esta URL.', 'pey-codi-woocommerce' )
						: ( $webhook
							? ( ! empty( $me['lastWebhookAt'] ) ? __( 'Activos: pey ya avisó de al menos un pago.', 'pey-codi-woocommerce' ) : __( 'Activos. El primer aviso llegará con tu primer pedido pagado.', 'pey-codi-woocommerce' ) )
							: __( 'Así los pedidos se marcan pagados en segundos. Sin ellos también se confirman, pero hasta un minuto después.', 'pey-codi-woocommerce' ) ) ),
				'webhook' => $connected ? $me['webhookUrl'] : null,
				'link'    => $field( 'webhook_secret' ),
				'action'  => __( 'Pegar secreto', 'pey-codi-woocommerce' ),
			),
			array(
				'title'  => __( 'Mostrar CoDi en el checkout', 'pey-codi-woocommerce' ),
				'done'   => 'yes' === $gateway->get_option( 'enabled' ),
				'detail' => 'yes' === $gateway->get_option( 'enabled' ) ? __( 'Tus clientes ya ven CoDi al pagar.', 'pey-codi-woocommerce' ) : __( 'Marca «Aceptar pagos con CoDi» y guarda.', 'pey-codi-woocommerce' ),
				'link'   => $field( 'enabled' ),
				'action' => __( 'Activar', 'pey-codi-woocommerce' ),
			),
		);
	}

	public static function render( Pey_Codi_Gateway $gateway ) {
		$me    = null;
		$error = null;
		if ( '' !== Pey_Codi_Client::token() ) {
			try {
				$me = $gateway->client()->me();
			} catch ( Pey_Codi_Error $e ) {
				$error = $e->getMessage();
			}
		}
		$steps = self::steps( $gateway, $me, $error );
		$done  = count( array_filter( wp_list_pluck( $steps, 'done' ) ) );
		$next  = null;
		foreach ( $steps as $i => $step ) {
			if ( ! $step['done'] ) {
				$next = $i;
				break;
			}
		}
		?>
		<div class="pey-codi-assistant" style="max-width:820px;margin:16px 0;padding:16px 20px;background:#fff;border:1px solid #dcdcde;border-radius:8px">
			<h3 style="margin-top:0">
				<?php esc_html_e( 'Asistente de configuración', 'pey-codi-woocommerce' ); ?>
				<span style="font-weight:normal;color:#646970">
					<?php
					/* translators: 1: pasos listos, 2: pasos en total */
					echo esc_html( sprintf( __( '· %1$d de %2$d pasos', 'pey-codi-woocommerce' ), $done, count( $steps ) ) );
					?>
				</span>
			</h3>
			<p style="margin-top:0;color:#646970">
				<?php esc_html_e( 'Revisamos tu configuración cada vez que abres esta página. Sigue el paso marcado y guarda.', 'pey-codi-woocommerce' ); ?>
			</p>
			<ol style="margin-left:0;list-style:none">
				<?php foreach ( $steps as $i => $step ) : ?>
					<li style="display:flex;gap:12px;padding:10px 0;border-top:1px solid #f0f0f1<?php echo $i === $next ? ';background:#f0f6fc;margin:0 -20px;padding-left:20px;padding-right:20px' : ''; ?>">
						<span aria-hidden="true" style="flex:none;width:22px;height:22px;border-radius:50%;text-align:center;line-height:22px;font-weight:700;<?php echo $step['done'] ? 'background:#00a32a;color:#fff' : 'border:2px solid #c3c4c7;color:transparent'; ?>">✓</span>
						<div style="flex:1">
							<strong>
								<?php echo esc_html( $step['title'] ); ?>
								<span class="screen-reader-text"><?php echo $step['done'] ? esc_html__( ': listo', 'pey-codi-woocommerce' ) : esc_html__( ': pendiente', 'pey-codi-woocommerce' ); ?></span>
								<?php if ( $i === $next ) : ?>
									<span style="margin-left:6px;padding:1px 8px;border-radius:10px;background:#2271b1;color:#fff;font-size:11px;font-weight:600"><?php esc_html_e( 'Siguiente paso', 'pey-codi-woocommerce' ); ?></span>
								<?php endif; ?>
							</strong>
							<br><span style="color:#3c434a"><?php echo esc_html( $step['detail'] ); ?></span>
							<?php if ( ! empty( $step['webhook'] ) && ! $step['done'] ) : ?>
								<ol style="margin:8px 0 0 18px;color:#3c434a">
									<li><?php esc_html_e( 'Entra a portal.pey.mx → Desarrollador → Webhooks y crea uno para tu API key.', 'pey-codi-woocommerce' ); ?></li>
									<li><?php esc_html_e( 'Pega esta URL:', 'pey-codi-woocommerce' ); ?> <input type="text" readonly class="regular-text code" onclick="this.select()" value="<?php echo esc_attr( $step['webhook'] ); ?>"></li>
									<li><?php esc_html_e( 'Copia el secreto que te da pey (empieza con whsec_), pégalo en el campo «Secreto del webhook» y guarda.', 'pey-codi-woocommerce' ); ?></li>
								</ol>
							<?php endif; ?>
						</div>
						<?php if ( ! $step['done'] ) : ?>
							<a class="button<?php echo $i === $next ? ' button-primary' : ''; ?>" style="align-self:center" href="<?php echo esc_url( $step['link'] ); ?>"><?php echo esc_html( $step['action'] ); ?></a>
						<?php endif; ?>
					</li>
				<?php endforeach; ?>
			</ol>
			<?php if ( null === $next ) : ?>
				<p style="padding:10px 12px;background:#edfaef;border-radius:6px">
					<strong><?php esc_html_e( '¡Todo listo!', 'pey-codi-woocommerce' ); ?></strong>
					<?php esc_html_e( 'Haz un pedido de prueba con un monto chico para verlo funcionar: el pedido pasa a «Procesando» solo cuando pey confirma el pago.', 'pey-codi-woocommerce' ); ?>
					<a href="<?php echo esc_url( wc_get_page_permalink( 'shop' ) ); ?>" target="_blank" rel="noopener"><?php esc_html_e( 'Abrir la tienda', 'pey-codi-woocommerce' ); ?></a>
				</p>
			<?php endif; ?>
			<?php if ( $me ) : ?>
				<?php $gateway->render_cobrale_link( $me ); ?>
			<?php endif; ?>
			<hr>
			<p style="margin-bottom:0">
				<strong><?php esc_html_e( '¿Necesitas ayuda?', 'pey-codi-woocommerce' ); ?></strong>
				<?php esc_html_e( 'Si algo no se resuelve con estos pasos, escríbenos y te contesta una persona.', 'pey-codi-woocommerce' ); ?>
				<a class="button" href="<?php echo esc_url( self::help_url() ); ?>" target="_blank" rel="noopener"><?php esc_html_e( 'Escribir al buzón de ayuda', 'pey-codi-woocommerce' ); ?></a>
			</p>
		</div>
		<?php
	}
}
