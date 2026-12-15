"""The dashboard's own rules and script, added to the kit's (kit.page css= and script=):
the slim top bar, the search icon that opens its box, the investment and policy marks,
and the list of linked packages."""

CSS = """
/* ---- the slim top bar: title, tabs, then the filters; the search is an icon that opens its box */
.navbar .navbar-brand { font-size: var(--k-fs-h); white-space: nowrap; margin-right: 8px; }
.navbar .nav-link { padding-left: .6rem; padding-right: .6rem; }
.navbar .navbar-nav { flex-wrap: nowrap; align-items: center; }
.navbar .wbg-top { display: flex; gap: 8px; align-items: center; }
.navbar .wbg-top .shiny-input-container { margin-bottom: 0; }
/* the count switch and the instrument filter apply to the Overview and Explore only */
.navbar:has(.nav-link.active[data-value="Home"]) .wbg-top .shiny-input-container:has(#unit, #instrument),
.navbar:has(.nav-link.active[data-value="About"]) .wbg-top .shiny-input-container:has(#unit, #instrument) { display: none; }
/* the cohort applies everywhere but About, whose counts are of every project */
.navbar:has(.nav-link.active[data-value="About"]) .wbg-top .shiny-input-container:has(#cohort) { display: none; }
.navbar .wbg-top .form-select, .navbar .wbg-top .btn { font-size: var(--k-fs-s); min-height: 34px; }
.wbg-find { position: relative; }
.wbg-find-btn { color: #fff; border: 1px solid rgba(255,255,255,.45); width: 36px; height: 34px; padding: 0; display: inline-flex;
  align-items: center; justify-content: center; }
.wbg-find-btn:hover, .wbg-find.open .wbg-find-btn { background: rgba(255,255,255,.12); color: #fff; border-color: #fff; }
.wbg-find .box { display: none; position: absolute; right: 0; top: calc(100% + 10px); z-index: 1050; background: #fff;
  border-radius: var(--k-radius-lg); box-shadow: 0 6px 24px rgba(0,0,0,.18); padding: 8px; }
.wbg-find.open .box { display: block; }
.wbg-find .box .shiny-input-container { margin: 0; }
@media (max-width: 991.98px) { .navbar .wbg-top { flex-wrap: wrap; padding: 8px 0; } }
/* ---- investment and policy: two quiet marks, told apart by colour and by word */
.ip { font-size: var(--k-fs-s); white-space: nowrap; padding: 0 6px; border-radius: var(--k-radius); margin-left: 4px; }
.ip-inv { background: var(--k-inv-bg); color: var(--k-inv); }
.ip-pol { background: var(--k-pol-bg); color: var(--k-pol); }
.wbg-split { display: inline-block; }
/* ---- a list of linked packages */
.wbg-pkgs { display: flex; flex-direction: column; }
.wbg-pkg { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 2px 16px; padding: 8px 4px; border-top: 1px solid var(--k-rule); }
.wbg-pkg:first-child { border-top: 0; }
.wbg-pkg .d { overflow-wrap: anywhere; }
.wbg-pkg .m { font-size: var(--k-fs-s); color: var(--k-ink2); grid-column: 1 / -1; display: flex; flex-wrap: wrap; gap: 2px 14px; align-items: center; }
.wbg-pkg .a { text-align: right; font-size: var(--k-fs-s); color: var(--k-ink2); white-space: nowrap; }
.wbg-link { font-weight: 600; }
.wbg-link.strong { color: var(--k-blue); }
.wbg-link.asset { color: var(--k-ink2); }
.wbg-lead { max-width: 110ch; }
.wbg-bar-note { font-size: var(--k-fs-s); color: var(--k-muted); margin: 6px 0 0; }
"""

SCRIPT = """
(function () {
  window.wbgFind = function (open) {
    var f = document.getElementById('wbg_find'); if (!f) return;
    var on = open === undefined ? !f.classList.contains('open') : open;
    f.classList.toggle('open', on);
    var s = document.getElementById('find'); s = s && s.selectize;
    if (s) { if (on) { s.clear(true); setTimeout(function () { s.focus(); }, 30); } else { s.blur(); } }
  };
  document.addEventListener('click', function (e) {
    var f = document.getElementById('wbg_find');
    if (f && f.classList.contains('open') && !f.contains(e.target)) wbgFind(false);
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') wbgFind(false); });
  if (window.jQuery) jQuery(document).on('change', '#find', function () {
    if (this.value) setTimeout(function () { wbgFind(false); }, 50);
  });
  // plotly charts measure their box once: tell them when the side panel has moved the page
  var t; document.addEventListener('transitionend', function () {
    clearTimeout(t); t = setTimeout(function () { window.dispatchEvent(new Event('resize')); }, 80);
  });
})();
"""
