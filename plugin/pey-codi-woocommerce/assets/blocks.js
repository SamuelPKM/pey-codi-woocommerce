/* CoDi en el checkout de bloques. Sin paso de compilación: usa los globales de WordPress. */
(function () {
  'use strict';

  var registry = window.wc && window.wc.wcBlocksRegistry;
  var settingsApi = window.wc && window.wc.wcSettings;
  var el = window.wp && window.wp.element;
  if (!registry || !settingsApi || !el) return;

  var h = el.createElement;
  var useState = el.useState;
  var useEffect = el.useEffect;
  var decode = (window.wp.htmlEntities && window.wp.htmlEntities.decodeEntities) || function (s) { return s; };
  var data = settingsApi.getSetting('pey_codi_data', {});
  var methods = data.methods && data.methods.length ? data.methods : [{ value: 'qr', label: 'QR' }];
  var title = decode(data.title || 'CoDi');

  function digits(value) {
    return String(value || '').replace(/\D/g, '').slice(-10);
  }

  function Content(props) {
    var _m = useState(methods[0].value);
    var method = _m[0];
    var setMethod = _m[1];
    var _p = useState('');
    var phone = _p[0];
    var setPhone = _p[1];
    var onPaymentSetup = props.eventRegistration.onPaymentSetup;
    var responseTypes = props.emitResponse.responseTypes;
    var billingPhone = props.billing && props.billing.billingAddress && props.billing.billingAddress.phone;

    useEffect(function () {
      return onPaymentSetup(function () {
        var number = digits(phone || billingPhone);
        if (method === 'push' && number.length !== 10) {
          return { type: responseTypes.ERROR, message: data.phoneError };
        }
        // Llega a process_payment() como $_POST['pey_codi_method'] / $_POST['pey_codi_phone'].
        return {
          type: responseTypes.SUCCESS,
          meta: { paymentMethodData: { pey_codi_method: method, pey_codi_phone: number } }
        };
      });
    }, [onPaymentSetup, method, phone, billingPhone]);

    return h('div', { className: 'pey-codi-fields' },
      data.description ? h('p', null, decode(data.description)) : null,
      methods.length > 1 ? h('fieldset', null,
        h('legend', { className: 'screen-reader-text' }, title),
        methods.map(function (m) {
          return h('label', { key: m.value },
            h('input', {
              type: 'radio', name: 'pey_codi_method', value: m.value,
              checked: method === m.value, onChange: function () { setMethod(m.value); }
            }),
            ' ', m.label);
        })
      ) : null,
      method === 'push' ? h('p', { className: 'pey-codi-phone' },
        h('label', { htmlFor: 'pey-codi-phone' }, data.phoneLabel),
        h('input', {
          id: 'pey-codi-phone', type: 'tel', inputMode: 'numeric', autoComplete: 'tel-national',
          placeholder: '55 1234 5678', value: phone, onChange: function (e) { setPhone(e.target.value); }
        }),
        h('small', null, data.phoneHelp)
      ) : null
    );
  }

  function Label() {
    return h('span', { style: { display: 'inline-flex', alignItems: 'center', gap: '0.5em' } },
      title, data.icon ? h('img', { src: data.icon, alt: '', width: 48, height: 18 }) : null);
  }

  registry.registerPaymentMethod({
    name: 'pey_codi',
    label: h(Label),
    ariaLabel: title,
    content: h(Content),
    // En el editor no hay checkout real: solo se muestra la descripción.
    edit: h('p', null, decode(data.description || title)),
    canMakePayment: function () { return true; },
    supports: { features: data.supports || ['products'] }
  });
})();
