/* Pantalla de espera: pregunta el estado cada 3 s hasta que el pago se confirme o venza. */
(function () {
  'use strict';

  var box = document.querySelector('.pey-codi-box');
  if (!box) return;

  var FINAL = { paid: true, expired: true, review: true };
  var POLL_MS = 3000;
  var timer = null;

  function show(status) {
    box.setAttribute('data-status', status);
  }

  function countdown() {
    var el = box.querySelector('.pey-codi-countdown');
    var expiresAt = Number(box.getAttribute('data-expires-at')) * 1000;
    if (!el || !expiresAt) return;
    var left = Math.max(0, Math.round((expiresAt - Date.now()) / 1000));
    el.textContent = left > 0
      ? '(' + Math.floor(left / 60) + ':' + String(left % 60).padStart(2, '0') + ')'
      : '';
  }

  function poll() {
    fetch(box.getAttribute('data-status-url'), { credentials: 'same-origin', cache: 'no-store' })
      .then(function (res) { return res.json(); })
      .then(function (data) {
        if (data && FINAL[data.status]) {
          show(data.status);
          return; // ya no hace falta seguir preguntando
        }
        schedule();
      })
      .catch(schedule);
  }

  function schedule() {
    clearTimeout(timer);
    // En segundo plano se pregunta menos; al volver a la pestaña se pregunta de inmediato.
    timer = setTimeout(poll, document.hidden ? POLL_MS * 4 : POLL_MS);
  }

  document.addEventListener('visibilitychange', function () {
    if (!document.hidden && !FINAL[box.getAttribute('data-status')]) poll();
  });

  var retry = box.querySelector('.pey-codi-retry');
  if (retry) {
    retry.addEventListener('click', function () {
      retry.disabled = true;
      fetch(box.getAttribute('data-retry-url'), { method: 'POST', credentials: 'same-origin' })
        .then(function () { window.location.reload(); })
        .catch(function () { retry.disabled = false; });
    });
  }

  if (!FINAL[box.getAttribute('data-status')]) {
    countdown();
    setInterval(countdown, 1000);
    poll();
  }
})();
