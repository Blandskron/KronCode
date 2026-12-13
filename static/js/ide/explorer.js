/*
 * KronCode IDE — explorador de archivos y resultados de búsqueda.
 * El árbol pide cada carpeta al abrirla. Publica `KronCode.ide.explorer`.
 */
(function () {
  'use strict';

  var ide = window.KronCode.ide;
  if (!ide) return;

  var KronCode = window.KronCode;
  var files = ide.files;
  var tree = document.getElementById('ide-tree');
  var empty = document.getElementById('ide-tree-empty');
  var buttons = Array.from(document.querySelectorAll('[data-explorer]'));
  var expanded = new Set();
  var selected = null; // Ruta elegida.
  var turn = 0;

  function parent(path) { return path.slice(0, Math.max(path.lastIndexOf('/'), 0)); }
  function baseName(path) { return path.slice(path.lastIndexOf('/') + 1); }
  function items() { return Array.from(tree.querySelectorAll('[role="treeitem"]')); }
  function find(path) { return items().find(function (item) { return item.dataset.path === path; }); }
  function isFolder(item) { return item.hasAttribute('aria-expanded'); }

  /* ------------------------------------------------------------------- Árbol */
  function build(entry) {
    var item = document.createElement('li');
    var row = document.createElement('div');
    var name = document.createElement('span');
    item.setAttribute('role', 'treeitem');
    item.setAttribute('aria-selected', 'false');
    item.setAttribute('aria-label', entry.name + (entry.sensitive ? ', excluido del contexto de la IA' : ''));
    item.dataset.path = entry.rel_path;
    item.tabIndex = -1;
    row.className = 'tree__row';
    name.className = 'tree__name';
    name.textContent = entry.name;
    if (entry.is_dir) {
      item.setAttribute('aria-expanded', 'false');
      row.append(KronCode.icon('chevron-right', 'sm'));
    }
    row.append(KronCode.icon(entry.is_dir ? 'folder' : 'file', 'sm'), name);
    if (entry.sensitive) {
      row.title = 'Excluido del contexto de la IA';
      row.append(KronCode.icon('lock', 'sm'));
    }
    item.append(row);
    return item;
  }

  /* Elementos de una carpeta, con las que ya estaban abiertas dentro de ella. */
  async function children(path) {
    var entries = (await files.tree(path)).entries;
    return Promise.all(entries.map(async function (entry) {
      var item = build(entry);
      if (entry.is_dir && expanded.has(entry.rel_path)) {
        try {
          fill(item, await children(entry.rel_path));
        } catch (e) {
          expanded.delete(entry.rel_path);
        }
      }
      return item;
    }));
  }

  function fill(item, nodes) {
    var group = document.createElement('ul');
    group.setAttribute('role', 'group');
    group.className = 'tree';
    group.append.apply(group, nodes);
    item.append(group);
    item.setAttribute('aria-expanded', 'true');
  }

  function select(path, focus) {
    selected = null;
    items().forEach(function (item) {
      var current = item.dataset.path === path;
      if (current) selected = path;
      item.setAttribute('aria-selected', String(current));
      item.tabIndex = current ? 0 : -1;
      if (current && focus) item.focus();
      if (current) item.firstElementChild.scrollIntoView({ block: 'nearest' });
    });
    if (selected === null && tree.firstElementChild) tree.firstElementChild.tabIndex = 0;
    buttons.forEach(function (button) {
      if (button.dataset.explorer === 'rename' || button.dataset.explorer === 'remove') button.disabled = selected === null;
    });
  }

  async function refresh(path, focus) {
    var mine = turn += 1;
    // Cualquier cambio de archivos pasa por aquí: la apertura rápida pedirá la lista otra vez.
    document.dispatchEvent(new CustomEvent('kroncode:files-changed'));
    var hadFocus = tree.contains(document.activeElement);
    var target = path === undefined ? selected : path;
    var nodes = [];
    var message = 'Esta carpeta está vacía.';
    try {
      nodes = await children('');
    } catch (error) {
      message = error.message;
    }
    if (mine !== turn) return;
    tree.replaceChildren.apply(tree, nodes);
    tree.hidden = !nodes.length;
    empty.hidden = Boolean(nodes.length);
    empty.querySelector('p').textContent = message;
    select(target, focus || hadFocus);
    if (focus && selected === null && nodes.length) nodes[0].focus();
  }

  /* Abre las carpetas que contienen una ruta. */
  function expandTo(path) {
    for (var folder = parent(path); folder; folder = parent(folder)) expanded.add(folder);
  }

  async function toggle(item, open) {
    var path = item.dataset.path;
    if ((item.getAttribute('aria-expanded') === 'true') === open || item.hasAttribute('aria-busy')) return;
    if (!open) {
      expanded.delete(path);
      item.setAttribute('aria-expanded', 'false');
      item.lastElementChild.remove();
      if (selected && selected.startsWith(path + '/')) select(path);
      return;
    }
    item.setAttribute('aria-busy', 'true');
    try {
      var nodes = await children(path);
      expanded.add(path);
      fill(item, nodes);
    } catch (error) {
      KronCode.toast(error.message, 'error');
    } finally {
      item.removeAttribute('aria-busy');
    }
  }

  function activate(item) {
    if (isFolder(item)) toggle(item, item.getAttribute('aria-expanded') !== 'true');
    else ide.tabs.open(item.dataset.path);
  }

  tree.addEventListener('click', function (e) {
    var item = e.target.closest('[role="treeitem"]');
    if (!item) return;
    select(item.dataset.path, true);
    activate(item);
  });

  tree.addEventListener('keydown', function (e) {
    var item = e.target.closest('[role="treeitem"]');
    if (!item || e.ctrlKey || e.metaKey || e.altKey) return;
    var all = items();
    var index = all.indexOf(item);
    var open = item.getAttribute('aria-expanded') === 'true';
    var target = null;
    if (e.key === 'ArrowDown') target = all[index + 1];
    else if (e.key === 'ArrowUp') target = all[index - 1];
    else if (e.key === 'Home') target = all[0];
    else if (e.key === 'End') target = all[all.length - 1];
    else if (e.key === 'ArrowRight') {
      if (open) target = all[index + 1] && item.contains(all[index + 1]) ? all[index + 1] : null;
      else if (isFolder(item)) toggle(item, true);
    } else if (e.key === 'ArrowLeft') {
      if (open) toggle(item, false);
      else target = item.parentElement.closest('[role="treeitem"]');
    } else if (e.key === 'Enter' || e.key === ' ') activate(item);
    else if (e.key === 'F2' || e.key === 'Delete') {
      select(item.dataset.path); // Con Tab se llega a un elemento sin elegirlo.
      actions[e.key === 'F2' ? 'rename' : 'remove']();
    } else return;
    e.preventDefault();
    if (target) select(target.dataset.path, true);
  });

  /* ---------------------------------------------------------------- Acciones */
  function create(kind) {
    var current = selected === null ? null : find(selected);
    var folder = !current ? '' : isFolder(current) ? selected : parent(selected);
    ide.askName({
      title: kind === 'file' ? 'Nuevo archivo' : 'Nueva carpeta',
      action: 'Crear',
      value: folder ? folder + '/' : '',
      submit: function (path) {
        return files.guarded(function (acknowledge) {
          return files.create({ path: path, kind: kind, acknowledge: acknowledge });
        });
      },
      done: async function (path) {
        expandTo(path);
        await refresh(path, true);
        if (kind === 'file') ide.tabs.open(path);
      }
    });
  }

  var actions = {
    file: function () { create('file'); },
    folder: function () { create('folder'); },
    refresh: function () { refresh(); },
    rename: function () {
      var from = selected;
      if (from === null) return;
      ide.askName({
        title: 'Renombrar o mover',
        action: 'Guardar',
        value: from,
        submit: async function (to) {
          if (to === from) return undefined;
          await ide.tabs.settle(from);
          return files.guarded(function (acknowledge) {
            return files.rename({ path: from, new_path: to, acknowledge: acknowledge });
          });
        },
        done: async function (to, result) {
          if (result) ide.tabs.renamed(from, to, result);
          expanded = new Set(Array.from(expanded, function (path) {
            return path === from || path.startsWith(from + '/') ? to + path.slice(from.length) : path;
          }));
          expandTo(to);
          await refresh(to, true);
        }
      });
    },
    remove: async function () {
      var path = selected;
      if (path === null) return;
      var folder = isFolder(find(path));
      var unsaved = ide.tabs.unsavedUnder(path);
      var name = '«' + baseName(path) + '»';
      if (!await ide.ask({
        title: folder ? 'Eliminar carpeta' : 'Eliminar archivo',
        text: name + ' se eliminará de forma permanente, sin pasar por la papelera.' +
          (unsaved ? ' También se perderán los cambios que no has guardado.' : ''),
        actions: [{ value: 'remove', label: 'Eliminar', tone: 'danger' }]
      })) return;
      try {
        await ide.tabs.settle(path);
        var result = await files.guarded(function (acknowledge) { return removePath(path, name, acknowledge); });
        if (!result) return;
        ide.tabs.removed(path);
        KronCode.announce('Eliminado: ' + baseName(path));
      } catch (error) {
        KronCode.toast(error.message, 'error');
      }
      await refresh(parent(path) || null, true);
    }
  };

  async function removePath(path, name, acknowledge) {
    try {
      return await files.remove({ path: path, acknowledge: acknowledge });
    } catch (error) {
      if (error.code !== 'not_empty') throw error;
      var count = (error.more ? 'al menos ' : '') + error.entries + (error.entries === 1 ? ' elemento' : ' elementos');
      var all = await ide.ask({
        title: 'La carpeta no está vacía',
        text: name + ' contiene ' + count + '. Se eliminará todo de forma permanente.',
        actions: [{ value: 'all', label: 'Eliminar todo', tone: 'danger' }]
      });
      return all && files.remove({ path: path, recursive: true, acknowledge: acknowledge });
    }
  }

  buttons.forEach(function (button) {
    button.addEventListener('click', function () { actions[button.dataset.explorer](); });
  });

  document.addEventListener('kroncode:file', function (e) {
    if (e.detail && find(e.detail)) select(e.detail);
  });

  /* ---------------------------------------------------------------- Búsqueda */
  /* La busca el servidor en esta misma dirección: sólo se cambia el panel, para
     no recargar la página ni perder las pestañas. */
  var search = document.getElementById('ide-view-search');
  var searchTurn = 0;

  async function runSearch(url) {
    var mine = searchTurn += 1;
    search.setAttribute('aria-busy', 'true');
    try {
      var response = await fetch(url);
      if (!response.ok || response.redirected) throw new Error();
      var page = new DOMParser().parseFromString(await response.text(), 'text/html');
      if (mine !== searchTurn) return;
      search.replaceChildren.apply(search, Array.from(page.getElementById(search.id).childNodes, function (node) {
        return document.importNode(node, true);
      }));
      page.querySelectorAll('#toasts .toast').forEach(function (toast) {
        KronCode.toast(toast.querySelector('.toast__text').textContent, toast.dataset.toast);
      });
      search.querySelector('[data-page-focus]').focus();
      var summary = search.querySelector('[data-search-summary]');
      if (summary) KronCode.announce(summary.textContent);
    } catch (e) {
      if (mine === searchTurn) KronCode.toast('No se pudo completar la búsqueda.', 'error');
    } finally {
      if (mine === searchTurn) search.removeAttribute('aria-busy');
    }
  }

  search.addEventListener('submit', function (e) {
    e.preventDefault();
    var url = new URL(location.pathname, location.href);
    url.search = new URLSearchParams(new FormData(e.target));
    runSearch(url);
  });

  search.addEventListener('click', function (e) {
    var clear = e.target.closest('[data-search-clear]');
    var result = e.target.closest('[data-open]');
    if (clear) {
      e.preventDefault();
      runSearch(clear.href);
    }
    if (result) ide.tabs.open(result.dataset.open, Number(result.dataset.line));
  });

  ide.explorer = { refresh: refresh };
  refresh();
  ide.restoreTabs();
})();
