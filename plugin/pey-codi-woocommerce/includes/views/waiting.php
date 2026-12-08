<?php
/**
 * Pantalla de espera del pago en la página del pedido.
 *
 * Variables: $order (WC_Order), $view (array con lo último que dijo el backend), $paid (bool).
 *
 * @package PeyCodi
 */

defined( 'ABSPATH' ) || exit;

$pey_codi_method = isset( $view['method'] ) ? $view['method'] : '';
$pey_codi_status = $paid ? 'paid' : ( isset( $view['status'] ) ? $view['status'] : 'pending' );
?>
<section class="pey-codi-box"
	data-status-url="<?php echo esc_url( Pey_Codi_Rest::status_url( $order ) ); ?>"
	data-retry-url="<?php echo esc_url( Pey_Codi_Rest::retry_url( $order ) ); ?>"
	data-status="<?php echo esc_attr( $pey_codi_status ); ?>"
	data-expires-at="<?php echo esc_attr( isset( $view['expiresAt'] ) ? (int) $view['expiresAt'] : 0 ); ?>"
	aria-live="polite">

	<div class="pey-codi-state" data-show="paid">
		<h2><?php esc_html_e( '¡Pago recibido!', 'pey-codi-woocommerce' ); ?></h2>
		<p><?php esc_html_e( 'pey confirmó tu pago CoDi. Ya estamos preparando tu pedido.', 'pey-codi-woocommerce' ); ?></p>
	</div>

	<div class="pey-codi-state" data-show="pending">
		<h2><?php esc_html_e( 'Paga con CoDi para completar tu pedido', 'pey-codi-woocommerce' ); ?></h2>
		<?php if ( 'qr' === $pey_codi_method ) : ?>
			<ol class="pey-codi-steps">
				<li><?php esc_html_e( 'Abre la app de tu banco y busca CoDi o "Pagar con QR".', 'pey-codi-woocommerce' ); ?></li>
				<li><?php esc_html_e( 'Escanea este código y autoriza el pago.', 'pey-codi-woocommerce' ); ?></li>
			</ol>
			<?php if ( ! empty( $view['qrSvg'] ) ) : ?>
				<img class="pey-codi-qr" src="<?php echo esc_attr( $view['qrSvg'] ); ?>" width="240" height="240"
					alt="<?php esc_attr_e( 'Código QR CoDi para pagar el pedido', 'pey-codi-woocommerce' ); ?>">
			<?php elseif ( ! empty( $view['qrString'] ) ) : ?>
				<code class="pey-codi-qr-text"><?php echo esc_html( $view['qrString'] ); ?></code>
			<?php endif; ?>
		<?php elseif ( 'push' === $pey_codi_method ) : ?>
			<p class="pey-codi-push">
				<?php
				printf(
					/* translators: %s: últimos 4 dígitos del celular */
					esc_html__( 'Te mandamos la solicitud de pago al celular terminado en %s. Ábrela en la app de tu banco y acéptala.', 'pey-codi-woocommerce' ),
					'<strong>' . esc_html( isset( $view['phoneLast4'] ) ? $view['phoneLast4'] : '••••' ) . '</strong>'
				);
				?>
			</p>
		<?php elseif ( 'link' === $pey_codi_method && ! empty( $view['linkUrl'] ) ) : ?>
			<p><a class="button pey-codi-link" href="<?php echo esc_url( $view['linkUrl'] ); ?>"><?php esc_html_e( 'Ir a pagar', 'pey-codi-woocommerce' ); ?></a></p>
		<?php endif; ?>
		<p class="pey-codi-wait">
			<span class="pey-codi-spinner" aria-hidden="true"></span>
			<?php esc_html_e( 'Esperando tu pago… esta página se actualiza sola.', 'pey-codi-woocommerce' ); ?>
			<span class="pey-codi-countdown"></span>
		</p>
	</div>

	<div class="pey-codi-state" data-show="expired">
		<h2><?php esc_html_e( 'El cobro venció', 'pey-codi-woocommerce' ); ?></h2>
		<p><?php esc_html_e( 'No recibimos el pago a tiempo. Tu pedido sigue apartado: genera otro cobro para pagarlo.', 'pey-codi-woocommerce' ); ?></p>
		<p><button type="button" class="button pey-codi-retry"><?php esc_html_e( 'Generar otro cobro', 'pey-codi-woocommerce' ); ?></button></p>
	</div>

	<div class="pey-codi-state" data-show="review">
		<h2><?php esc_html_e( 'Estamos revisando tu pago', 'pey-codi-woocommerce' ); ?></h2>
		<p><?php esc_html_e( 'Recibimos un pago, pero el monto no coincide con el pedido. La tienda lo revisará y te contactará.', 'pey-codi-woocommerce' ); ?></p>
	</div>
</section>
