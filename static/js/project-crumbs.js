(function () {
  'use strict';
  var nav = document.querySelector('[data-crumbs]');
  if (!nav || !nav.dataset.crumbs) return;

  var base = nav.dataset.crumbsBase;
  var parts = nav.dataset.crumbs.split('/').filter(Boolean);
  nav.textContent = '';

  var root = document.createElement('a');
  root.href = base;
  root.textContent = 'raíz';
  nav.appendChild(root);

  parts.forEach(function (part, index) {
    var separator = document.createElement('span');
    separator.className = 'crumbs__sep';
    separator.textContent = '/';
    separator.setAttribute('aria-hidden', 'true');
    nav.appendChild(separator);

    var current = index === parts.length - 1;
    var item = document.createElement(current ? 'span' : 'a');
    if (current) {
      item.className = 'crumbs__current';
      item.setAttribute('aria-current', 'page');
    } else {
      item.href = base + '?path=' + encodeURIComponent(parts.slice(0, index + 1).join('/'));
    }
    item.textContent = part;
    nav.appendChild(item);
  });
})();
