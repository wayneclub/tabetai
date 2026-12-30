/* Modular Mobile UX & Floating Chrome Controller for Tabetai.
   Zero hardcoded strings: reads localized labels dynamically from the page dictionary. */
(function (win, doc) {
  'use strict';

  var MOBILE_MQ = '(max-width: 760px)';
  var COPY_ICON_SVG =
    '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<rect x="9" y="9" width="11" height="11" rx="2.5"/>' +
    '<path d="M5 15H4.5A2.5 2.5 0 0 1 2 12.5v-8A2.5 2.5 0 0 1 4.5 2h8A2.5 2.5 0 0 1 15 4.5V5"/></svg>';

  var api = {
    init: init,
    syncInsets: syncInsets,
    renderWelcome: renderWelcome,
    showToast: showToast,
    bindCityScroll: bindCityScroll
  };

  var ctx = null;
  var toastEl = null;
  var toastTimer = null;
  var rafId = 0;

  function scheduleInsets() {
    if (rafId) return;
    rafId = win.requestAnimationFrame(function () {
      rafId = 0;
      syncInsets();
    });
  }

  function syncInsets() {
    var cw = doc.querySelector('.chatwrap');
    var ch = doc.querySelector('.chathead');
    var pb = doc.getElementById('pinBar');
    var cf = doc.querySelector('.chatfoot');
    if (!cw || !ch) return;

    var cwRect = cw.getBoundingClientRect();
    var chRect = ch.getBoundingClientRect();
    var headBottom = Math.max(76, Math.round(chRect.bottom - cwRect.top));
    var pinTop = headBottom + 8;
    var rootStyle = doc.documentElement.style;

    rootStyle.setProperty('--pin-top', pinTop + 'px');

    var topInset = headBottom + 16;
    if (doc.body.classList.contains('installed') && pb && pb.offsetHeight > 0) {
      topInset = pinTop + pb.offsetHeight + 14;
    }
    var topFade = Math.max(96, topInset + 8);

    var botInset = 104;
    var botFade = 94;
    if (cf && cf.offsetHeight > 0) {
      var cfRect = cf.getBoundingClientRect();
      var fromBottom = Math.max(68, Math.round(cwRect.bottom - cfRect.top));
      botInset = fromBottom + 20;
      botFade = fromBottom + 12;
    }

    rootStyle.setProperty('--chat-top-inset', topInset + 'px');
    rootStyle.setProperty('--chat-top-fade', topFade + 'px');
    rootStyle.setProperty('--chat-bot-inset', botInset + 'px');
    rootStyle.setProperty('--chat-bot-fade', botFade + 'px');
  }

  function initTopbarSlot(mq) {
    var actions = doc.getElementById('topbarActions');
    var langWrap = doc.querySelector('.langwrap');
    var themeBtn = doc.getElementById('themeBtn');
    var leftSide = doc.querySelector('.headside.left');
    var rightSide = doc.querySelector('.headside.right');
    if (!actions || !langWrap || !themeBtn || !leftSide || !rightSide) return;

    function sync() {
      if (mq.matches) {
        if (langWrap.parentNode !== actions) actions.appendChild(langWrap);
        if (themeBtn.parentNode !== actions) actions.appendChild(themeBtn);
      } else {
        if (langWrap.parentNode !== leftSide) leftSide.appendChild(langWrap);
        if (themeBtn.parentNode !== rightSide) rightSide.appendChild(themeBtn);
      }
      scheduleInsets();
    }

    sync();
    if (mq.addEventListener) mq.addEventListener('change', sync);
    else if (mq.addListener) mq.addListener(sync);
  }

  function initViewportKeyboard(mq) {
    if (!win.visualViewport) return;
    var vv = win.visualViewport;
    function onResize() {
      if (!mq.matches) {
        doc.body.classList.remove('kbd-open');
        doc.documentElement.style.removeProperty('height');
        scheduleInsets();
        return;
      }
      var kbdOpen = vv.height < win.innerHeight * 0.78;
      doc.body.classList.toggle('kbd-open', kbdOpen);
      if (kbdOpen) {
        doc.documentElement.style.height = vv.height + 'px';
      } else {
        doc.documentElement.style.removeProperty('height');
      }
      scheduleInsets();
    }
    vv.addEventListener('resize', onResize);
  }

  function bindCityScroll() {
    var hc = doc.querySelector('.herocities');
    if (!hc || hc._scrollBound) return;
    hc._scrollBound = true;
    function upd() {
      var atEnd = hc.scrollWidth <= hc.clientWidth + 2 ||
        (hc.scrollLeft + hc.clientWidth >= hc.scrollWidth - 4);
      hc.classList.toggle('at-end', atEnd);
    }
    hc.addEventListener('scroll', upd, { passive: true });
    win.addEventListener('resize', upd, { passive: true });
    win.requestAnimationFrame(upd);
  }

  function renderWelcome() {
    if (!ctx || ctx.getInstallState() !== 'pending') return;
    var chat = ctx.getChat();
    var dict = ctx.getDict();
    if (!chat || !dict) return;

    var existing = doc.getElementById('installWelcome');
    if (existing) existing.remove();

    var card = doc.createElement('div');
    card.id = 'installWelcome';
    card.className = 'install-welcome';

    var h2 = doc.createElement('h2');
    h2.textContent = dict.introTitle || '';
    card.appendChild(h2);

    var p = doc.createElement('p');
    p.textContent = dict.iwSub || '';
    card.appendChild(p);

    var allCities = (dict.cities || []).concat(dict.extraCities || []);
    if (allCities.length) {
      var citiesEl = doc.createElement('div');
      citiesEl.className = 'iw-cities';
      citiesEl.setAttribute('aria-label', dict.citiesLabel || 'Supported regions');
      allCities.forEach(function (city) {
        var chip = doc.createElement('span');
        chip.textContent = city;
        citiesEl.appendChild(chip);
      });
      card.appendChild(citiesEl);
    }

    var btn = doc.createElement('button');
    btn.type = 'button';
    btn.className = 'iw-btn';
    btn.id = 'iwCopyBtn';
    btn.innerHTML = COPY_ICON_SVG + '<span></span>';
    var labelEl = btn.querySelector('span');
    labelEl.textContent = dict.iwCopy || '';
    btn.addEventListener('click', function () {
      var pinBtn = doc.getElementById('pinCopy');
      if (pinBtn) pinBtn.click();
      labelEl.textContent = dict.iwCopied || dict.iwCopy || '';
      clearTimeout(btn._lblTimer);
      btn._lblTimer = setTimeout(function () {
        labelEl.textContent = dict.iwCopy || '';
      }, 1900);
    });
    card.appendChild(btn);

    chat.appendChild(card);
  }

  function showToast(msg) {
    if (!toastEl) {
      toastEl = doc.createElement('div');
      toastEl.className = 'copy-toast';
      toastEl.setAttribute('role', 'status');
      toastEl.setAttribute('aria-live', 'polite');
      doc.body.appendChild(toastEl);
    }
    var dict = ctx && ctx.getDict();
    toastEl.textContent = msg || (dict && dict.copyToast) || '';
    if (!toastEl.textContent) return;
    toastEl.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () {
      toastEl.classList.remove('show');
    }, 2000);
  }

  function initObservers() {
    if (win.ResizeObserver) {
      var ro = new win.ResizeObserver(scheduleInsets);
      ['.chathead', '#pinBar', '.chatfoot'].forEach(function (sel) {
        var el = doc.querySelector(sel);
        if (el) ro.observe(el);
      });
    }
    if (win.MutationObserver) {
      new win.MutationObserver(scheduleInsets).observe(doc.body, {
        attributes: true,
        attributeFilter: ['class']
      });
    }
    win.addEventListener('resize', scheduleInsets, { passive: true });
  }

  function init(options) {
    ctx = options || {};
    var mq = win.matchMedia(MOBILE_MQ);
    initTopbarSlot(mq);
    initViewportKeyboard(mq);
    initObservers();

    doc.addEventListener('click', function (e) {
      if (!e.target || !e.target.closest) return;
      if (e.target.closest('.pinbar .cmdtext')) scheduleInsets();
      if (e.target.closest('.copybtn') || e.target.closest('#iwCopyBtn')) {
        showToast();
      }
    });

    bindCityScroll();
    renderWelcome();
    scheduleInsets();
  }

  win.TabetaiMobileUI = api;
})(window, document);
