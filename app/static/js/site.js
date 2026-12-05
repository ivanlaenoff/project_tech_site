/* ============================================================
   Общий JS сайта: мобильное меню, аккордеоны, кнопка «наверх»,
   режим для слабовидящих.
   ============================================================ */
(function () {
    'use strict';

    var MOBILE_BREAKPOINT = 1024;

    function isMobile() {
        return window.matchMedia('(max-width: ' + MOBILE_BREAKPOINT + 'px)').matches;
    }

    /* ---------------------------------------------------------
       МОБИЛЬНОЕ МЕНЮ
       --------------------------------------------------------- */
    var burger = document.getElementById('burger');
    var nav = document.getElementById('mainNav');
    var backdrop = document.createElement('div');
    backdrop.className = 'nav-backdrop';
    document.body.appendChild(backdrop);

    function setMenu(open) {
        if (!nav || !burger) return;
        nav.classList.toggle('is-open', open);
        document.body.classList.toggle('menu-open', open);
        burger.classList.toggle('is-open', open);
        burger.setAttribute('aria-expanded', open ? 'true' : 'false');
        burger.setAttribute('aria-label', open ? 'Закрыть меню' : 'Открыть меню');
        backdrop.classList.toggle('is-visible', open);
    }

    if (burger && nav) {
        burger.addEventListener('click', function () {
            setMenu(!nav.classList.contains('is-open'));
        });

        backdrop.addEventListener('click', function () {
            setMenu(false);
        });

        document.addEventListener('keydown', function (event) {
            if (event.key === 'Escape' && nav.classList.contains('is-open')) {
                setMenu(false);
                burger.focus();
            }
        });

        /* Клик по ссылке внутри меню закрывает панель */
        nav.addEventListener('click', function (event) {
            var link = event.target.closest('a');
            if (!link) return;
            var inDropdownHead = link.parentElement && link.parentElement.classList.contains('dropdown');
            if (inDropdownHead && isMobile()) return; /* обрабатывается ниже */
            if (isMobile()) setMenu(false);
        });

        /* Аккордеоны в мобильном меню */
        nav.querySelectorAll('.dropdown > a').forEach(function (link) {
            link.addEventListener('click', function (event) {
                if (!isMobile()) return;
                event.preventDefault();
                var dropdown = link.parentElement;
                var willOpen = !dropdown.classList.contains('is-open');

                nav.querySelectorAll('.dropdown.is-open').forEach(function (other) {
                    other.classList.remove('is-open');
                    var head = other.querySelector(':scope > a');
                    if (head) head.setAttribute('aria-expanded', 'false');
                });

                dropdown.classList.toggle('is-open', willOpen);
                link.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
            });
        });

        /* При ресайзе на десктоп убираем мобильные состояния */
        window.addEventListener('resize', function () {
            if (!isMobile()) {
                setMenu(false);
                nav.querySelectorAll('.dropdown.is-open').forEach(function (d) {
                    d.classList.remove('is-open');
                });
            }
        });
    }

    /* ---------------------------------------------------------
       КНОПКА «НАВЕРХ»
       --------------------------------------------------------- */
    var toTop = document.getElementById('toTop');
    if (toTop) {
        var toggleTop = function () {
            var show = window.scrollY > 480;
            if (show) {
                toTop.hidden = false;
                requestAnimationFrame(function () { toTop.classList.add('is-visible'); });
            } else {
                toTop.classList.remove('is-visible');
                toTop.hidden = true;
            }
        };

        window.addEventListener('scroll', toggleTop, { passive: true });
        toggleTop();

        toTop.addEventListener('click', function () {
            window.scrollTo({ top: 0, behavior: 'smooth' });
        });
    }

    /* ---------------------------------------------------------
       РЕЖИМ ДЛЯ СЛАБОВИДЯЩИХ
       --------------------------------------------------------- */
    var KEY = 'ktto-a11y';
    var root = document.documentElement;
    var toggle = document.getElementById('a11yToggle');
    var panel = document.getElementById('a11yPanel');
    var closeBtn = document.getElementById('a11yClose');

    var defaults = { fs: 'fs-1', contrast: false, noimg: false, spacing: false };

    function readSettings() {
        try {
            return Object.assign({}, defaults, JSON.parse(localStorage.getItem(KEY) || '{}'));
        } catch (e) {
            return Object.assign({}, defaults);
        }
    }

    function saveSettings(value) {
        try { localStorage.setItem(KEY, JSON.stringify(value)); } catch (e) { }
    }

    function applySettings(value) {
        root.classList.remove('a11y-fs-1', 'a11y-fs-2', 'a11y-fs-3');
        root.classList.add('a11y-' + (value.fs || 'fs-1'));
        root.classList.toggle('a11y-contrast', !!value.contrast);
        root.classList.toggle('a11y-noimg', !!value.noimg);
        root.classList.toggle('a11y-spacing', !!value.spacing);
        root.classList.toggle('a11y-on', true);
    }

    function markButtons(value) {
        if (!panel) return;
        panel.querySelectorAll('[data-a11y]').forEach(function (btn) {
            var key = btn.getAttribute('data-a11y');
            var active = false;
            if (key.indexOf('fs-') === 0) active = value.fs === key;
            else if (key === 'contrast') active = !!value.contrast;
            else if (key === 'noimg') active = !!value.noimg;
            else if (key === 'spacing') active = !!value.spacing;
            btn.classList.toggle('is-active', active);
            btn.setAttribute('aria-pressed', active ? 'true' : 'false');
        });
    }

    if (toggle && panel) {
        var settings = readSettings();

        if (root.classList.contains('a11y-contrast') || root.classList.contains('a11y-noimg')) {
            settings.on = true;
        }
        markButtons(settings);

        var openPanel = function (open) {
            panel.hidden = !open;
            toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
            document.body.classList.toggle('a11y-open', open);
            if (open) {
                var first = panel.querySelector('button');
                if (first) first.focus();
            }
        };

        toggle.addEventListener('click', function () {
            openPanel(panel.hidden);
        });

        if (closeBtn) closeBtn.addEventListener('click', function () { openPanel(false); });

        document.addEventListener('keydown', function (event) {
            if (event.key === 'Escape' && !panel.hidden) {
                openPanel(false);
                toggle.focus();
            }
        });

        panel.addEventListener('click', function (event) {
            var btn = event.target.closest('[data-a11y]');
            if (!btn) return;
            var action = btn.getAttribute('data-a11y');

            if (action === 'reset') {
                settings = { fs: 'fs-1', contrast: false, noimg: false, spacing: false };
            } else if (action.indexOf('fs-') === 0) {
                settings.fs = action;
            } else if (action === 'contrast') {
                settings.contrast = !settings.contrast;
            } else if (action === 'noimg') {
                settings.noimg = !settings.noimg;
            } else if (action === 'spacing') {
                settings.spacing = !settings.spacing;
            }

            applySettings(settings);
            markButtons(settings);
            saveSettings(settings);
        });
    }
})();
