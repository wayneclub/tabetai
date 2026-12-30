/* Shared theme manager for tabetai (main site + /about/* pages).
   Load synchronously in <head> to prevent light/dark flash on navigation. */
(function (win, doc) {
  'use strict';
  var KEY = 'tabetai_theme';
  var DARK_COLOR = '#0c0e12';
  var LIGHT_COLOR = '#f4f6f9';
  var listeners = [];
  var manual = false;

  function readSaved() {
    try {
      var v = win.localStorage.getItem(KEY);
      return v === 'dark' || v === 'light' ? v : null;
    } catch (e) {
      return null;
    }
  }

  function save(th) {
    try { win.localStorage.setItem(KEY, th); } catch (e) {}
  }

  function systemTheme() {
    return win.matchMedia && win.matchMedia('(prefers-color-scheme: dark)').matches
      ? 'dark' : 'light';
  }

  function syncMeta(th) {
    var color = th === 'dark' ? DARK_COLOR : LIGHT_COLOR;
    doc.querySelectorAll('meta[name="theme-color"]').forEach(function (m) {
      m.content = color;
    });
  }

  function syncButtons(th) {
    var dark = th === 'dark';
    doc.querySelectorAll('[data-theme-toggle], .nav-theme').forEach(function (btn) {
      btn.setAttribute('aria-pressed', dark ? 'true' : 'false');
    });
  }

  function apply(th, isManual) {
    if (isManual) {
      manual = true;
      save(th);
    }
    doc.documentElement.dataset.theme = th;
    syncMeta(th);
    syncButtons(th);
    listeners.forEach(function (fn) {
      try { fn(th); } catch (e) {}
    });
    return th;
  }

  var saved = readSaved();
  if (saved) manual = true;
  doc.documentElement.dataset.theme = saved || systemTheme();

  if (win.matchMedia) {
    var mq = win.matchMedia('(prefers-color-scheme: dark)');
    var onSys = function (e) {
      if (!manual) apply(e.matches ? 'dark' : 'light', false);
    };
    if (mq.addEventListener) mq.addEventListener('change', onSys);
    else if (mq.addListener) mq.addListener(onSys);
  }

  function bindAutoToggles() {
    syncMeta(doc.documentElement.dataset.theme);
    syncButtons(doc.documentElement.dataset.theme);
    doc.querySelectorAll('[data-theme-toggle], .nav-theme').forEach(function (btn) {
      if (btn._tabetaiThemeBound) return;
      btn._tabetaiThemeBound = true;
      btn.addEventListener('click', function () {
        apply(doc.documentElement.dataset.theme === 'dark' ? 'light' : 'dark', true);
      });
    });
  }

  if (doc.readyState === 'loading') {
    doc.addEventListener('DOMContentLoaded', bindAutoToggles);
  } else {
    bindAutoToggles();
  }

  win.TabetaiTheme = {
    get: function () { return doc.documentElement.dataset.theme || systemTheme(); },
    set: function (th, isManual) { return apply(th, isManual !== false); },
    toggle: function () { return apply(this.get() === 'dark' ? 'light' : 'dark', true); },
    isManual: function () { return manual; },
    onChange: function (fn) {
      if (typeof fn === 'function') listeners.push(fn);
    }
  };
})(window, document);
