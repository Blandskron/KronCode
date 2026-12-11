(() => {
  'use strict';

  const form = document.getElementById('desktop-handshake');
  const status = document.getElementById('desktop-handshake-status');
  const nonce = new URLSearchParams(window.location.hash.slice(1)).get('nonce');
  window.history.replaceState(null, '', window.location.pathname);
  const showError = () => {
    status.textContent = 'No se pudo establecer la sesión. Vuelve a abrir KronCode Desktop.';
  };
  if (!nonce) {
    showError();
    return;
  }

  const data = new FormData(form);
  data.set('nonce', nonce);
  fetch(form.action, {
    method: 'POST',
    mode: 'same-origin',
    credentials: 'same-origin',
    cache: 'no-store',
    body: data,
  }).then((response) => {
    if (response.ok && response.redirected) {
      window.location.replace(response.url);
    } else {
      showError();
    }
  }).catch(showError);
})();
