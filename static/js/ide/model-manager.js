/*
 * KronCode — gestor de modelos: memoria del equipo, avance de las descargas,
 * comprobación de proveedores y campos de cada tarea.
 * Es progresivo: sin JavaScript todo se hace con los mismos formularios.
 */
(function () {
  'use strict';

  var UNITS = ['bytes', 'KB', 'MB', 'GB', 'TB'];
  var HARDWARE_INTERVAL = 15000;

  function size(bytes) {
    var value = bytes;
    var unit = 0;
    while (value >= 1024 && unit < UNITS.length - 1) {
      value /= 1024;
      unit += 1;
    }
    // Con un decimal fijo, como `filesizeformat` en la plantilla.
    var digits = unit ? 1 : 0;
    return value.toLocaleString('es', { minimumFractionDigits: digits, maximumFractionDigits: digits }) + ' ' + UNITS[unit];
  }

  function remaining(seconds) {
    if (seconds < 60) return 'menos de 1 min';
    if (seconds < 3600) return Math.round(seconds / 60) + ' min';
    return (seconds / 3600).toLocaleString('es', { maximumFractionDigits: 1 }) + ' h';
  }

  function setText(el, value) {
    if (el && el.textContent !== value) el.textContent = value;
  }

  /* ------------------------------------------------------ Memoria del equipo */
  function wireHardware() {
    var panel = document.querySelector('[data-hardware-url]');
    if (!panel) return;

    function show(key, free, total) {
      setText(panel.querySelector('[data-hardware="' + key + '"]'),
        free === null ? size(total) : size(free) + ' libres de ' + size(total));
      var meter = panel.querySelector('[data-hardware-meter="' + key + '"]');
      if (!meter || free === null) return;
      var percent = 100 * (total - free) / total;
      meter.value = percent;
      meter.className = 'meter' + (percent >= 90 ? ' meter--danger' : percent >= 70 ? ' meter--warning' : '');
    }

    function load() {
      if (document.hidden) return;
      fetch(panel.dataset.hardwareUrl, { headers: { Accept: 'application/json' } })
        .then(function (response) {
          if (!response.ok) throw new Error(response.status);
          return response.json();
        })
        .then(function (data) {
          show('ram', data.ram_available, data.ram_total);
          data.gpus.forEach(function (gpu, index) {
            if (gpu.memory_total) show('gpu-' + index, gpu.memory_free, gpu.memory_total);
          });
          if (data.disk_free !== null) setText(panel.querySelector('[data-hardware="disk"]'), size(data.disk_free));
        })
        .catch(function () { /* Se conservan los últimos datos y se reintenta después. */ });
    }

    load();
    setInterval(load, HARDWARE_INTERVAL);
  }

  /* --------------------------------------------------------------- Descargas */
  function wireDownloads() {
    var panel = document.querySelector('[data-downloads-url]');
    if (!panel) return;
    var last = {};

    function render(item) {
      var row = panel.querySelector('[data-download="' + item.id + '"]');
      if (!row) return;
      var active = ['queued', 'downloading', 'verifying'].indexOf(item.status) !== -1;
      var finished = item.status === 'completed' || item.status === 'cancelled';
      var detail = item.total_bytes ? ' · ' + size(item.downloaded_bytes) + ' de ' + size(item.total_bytes) : '';
      if (item.status === 'downloading' && item.bytes_per_second) {
        detail += ' · ' + size(item.bytes_per_second) + '/s';
        if (item.seconds_remaining) detail += ' · quedan ' + remaining(item.seconds_remaining);
      }
      setText(row.querySelector('[data-download-status]'), item.status_label);
      setText(row.querySelector('[data-download-detail]'), detail);
      var meter = row.querySelector('progress');
      meter.max = item.total_bytes || 1;
      meter.value = item.downloaded_bytes;
      var error = row.querySelector('[data-download-error]');
      error.hidden = !item.error;
      setText(error.querySelector('span'), item.error || '');
      row.querySelector('[data-download-action="pause"]').hidden = !active;
      row.querySelector('[data-download-action="resume"]').hidden = active || finished;
      row.querySelector('[data-download-action="cancel"]').hidden = finished;
      // Sólo se avisa de los cambios: el avance continuo sería ruido en un lector de pantalla.
      if (last[item.id] && last[item.id] !== item.status) {
        if (item.status === 'completed') {
          window.KronCode.toast('Descarga completada: ' + item.file_name + '. Actualiza la página para usar el modelo.', 'success');
        } else if (item.status === 'failed') {
          window.KronCode.toast('No se pudo descargar ' + item.file_name + '. ' + (item.error || ''), 'error');
        }
      }
      last[item.id] = item.status;
    }

    var source = new EventSource(panel.dataset.downloadsUrl);
    source.addEventListener('downloads', function (event) {
      JSON.parse(event.data).downloads.forEach(render);
    });
    // Sin cerrarla, el navegador volvería a conectar de inmediato.
    source.addEventListener('done', function () { source.close(); });
    window.addEventListener('pagehide', function () { source.close(); });
  }

  /* ------------------------------------------------------------- Proveedores */
  function check(url, form) {
    return fetch(url, {
      method: 'POST',
      headers: { Accept: 'application/json', 'X-CSRFToken': form.querySelector('[name="csrfmiddlewaretoken"]').value }
    }).then(function (response) {
      if (!response.ok) throw new Error(response.status);
      return response.json();
    }).catch(function () {
      return { ok: false, message: 'KronCode no pudo hacer la comprobación. Inténtalo de nuevo.', models: [] };
    });
  }

  function wireChecks() {
    document.querySelectorAll('[data-provider-check]').forEach(function (form) {
      var output = form.closest('.list__item').querySelector('[data-check-result]');
      var button = form.querySelector('button');
      form.addEventListener('submit', function (event) {
        event.preventDefault();
        if (button.getAttribute('aria-busy') === 'true') return;
        button.setAttribute('aria-busy', 'true');
        output.textContent = 'Comprobando…';
        check(form.action, form).then(function (result) {
          var name = result.ok === null ? 'info' : result.ok ? 'circle-check' : 'circle-alert';
          var count = result.models.length;
          output.replaceChildren(window.KronCode.icon(name, 'sm'),
            ' ' + result.message + (count ? ' Modelos disponibles: ' + count + '.' : ''));
          button.removeAttribute('aria-busy');
        });
      });
    });
  }

  function wireRoles() {
    var root = document.querySelector('[data-roles]');
    if (!root) return;
    root.querySelectorAll('[data-role-form]').forEach(function (form) {
      var fields = form.querySelector('[data-provider-fields]');
      if (!fields) return;
      var select = form.querySelector('select');
      var button = fields.querySelector('[data-provider-models]');
      var options = fields.querySelector('datalist');

      function provider() {
        var match = /^(?:local|remote):(\d+)$/.exec(select.value);
        return match && match[1];
      }

      function update() {
        fields.hidden = !provider();
        options.replaceChildren();
      }

      button.hidden = false;
      button.addEventListener('click', function () {
        var chosen = select.value;
        button.disabled = true;
        check(root.dataset.checkUrl.replace('/0/', '/' + provider() + '/'), form).then(function (result) {
          button.disabled = false;
          // Mientras respondía, la persona pudo elegir otro proveedor.
          if (select.value !== chosen) return;
          options.replaceChildren.apply(options, result.models.map(function (name) {
            var option = document.createElement('option');
            option.value = name;
            return option;
          }));
          if (result.models.length) {
            window.KronCode.toast('Modelos disponibles: ' + result.models.length + '. Escribe en el campo para elegir uno.', 'info');
            fields.querySelector('input').focus();
          } else {
            window.KronCode.toast(result.ok ? 'El proveedor no ofrece ningún modelo.' : result.message, result.ok ? 'info' : 'error');
          }
        });
      });
      select.addEventListener('change', update);
      update();
    });
  }

  wireHardware();
  wireDownloads();
  wireChecks();
  wireRoles();
})();
