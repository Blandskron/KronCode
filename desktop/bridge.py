"""Puente `js_api` compatible con la CSP de KronCode en motores WebKit.

pywebview crea las funciones del puente con `new Function` y devuelve los resultados
con `eval`. La CSP (`script-src 'self'`) bloquea ambos en WebKitGTK. Estas
sustituciones hacen lo mismo con funciones normales, sin añadir `unsafe-eval`.
"""

import sys


# Se añade después de `api.js`, que define `_checkValue` y `_jsApiCallback`.
CREATE_API = """
window.pywebview._createApi = function (functions) {
  functions.forEach(function (entry) {
    var name = entry.func;
    window.pywebview._returnValuesCallbacks[name] = {};
    window.pywebview.api[name] = function () {
      var args = Array.prototype.slice.call(arguments);
      var id = String(Math.random()).substring(2);
      var promise = new Promise(function (resolve, reject) {
        window.pywebview._checkValue(name, resolve, reject, id);
      });
      window.pywebview._jsApiCallback(name, args, id);
      return promise;
    };
  });
};
"""


def needs_eval_free_bridge():
    # WebView2 ejecuta los scripts del host fuera de la CSP de la página.
    return sys.platform != "win32"


def install(window):
    """Preparar la ventana antes de `webview.start()`."""
    from webview import util

    original = util.load_js_files
    if not getattr(original, "kroncode", False):
        def load_js_files(target, platform):
            code, finish = original(target, platform)
            return code + CREATE_API, finish

        load_js_files.kroncode = True
        util.load_js_files = load_js_files
    # `run_js` entrega el mismo script al motor sin envolverlo en `eval`.
    window.evaluate_js = window.run_js
