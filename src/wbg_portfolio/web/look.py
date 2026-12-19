"""The dashboard's own rules and script, added to the kit's (kit.page css= and script=):
the slim top bar, the search icon that opens its box, the investment and policy marks,
the headline tiles, the lists of linked packages, and the phone (390 pixels wide): tiles two
to a row, a bar's label above it, rows instead of a wide table, controls a finger can tap
and a menu that closes once a view is chosen."""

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
.wbg-tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; }
.wbg-columns { columns: 2 440px; column-gap: 16px; }
.wbg-strength { font-size: var(--k-fs-s); color: var(--k-muted); }
.wbg-tap { cursor: pointer; }
/* ---- the coming-up list: one button per package, in columns on a wide screen */
.wbg-coming { display: flex; flex-direction: column; }
.wbg-coming-head, .wbg-coming-row { display: grid; grid-template-columns: 92px minmax(0, 1.3fr) minmax(0, 1fr) minmax(0, 1.6fr) 150px 110px;
  gap: 4px 12px; align-items: start; padding: 8px 4px; text-align: left; }
.wbg-coming-head { font-size: var(--k-fs-s); font-weight: 600; color: var(--k-muted); border-bottom: 1px solid var(--k-rule); }
.wbg-coming-row { width: 100%; background: none; border: 0; border-top: 1px solid var(--k-rule); font: inherit; color: inherit; font-size: var(--k-fs-b); }
.wbg-coming-row:hover { background: var(--k-mist); }
.wbg-coming-row .am { text-align: right; white-space: nowrap; }
.wbg-coming-row .ms, .wbg-coming-row .lk, .wbg-coming-row .am, .wbg-coming-row .dt { font-size: var(--k-fs-s); color: var(--k-ink2); }
.wbg-coming details > summary { padding: 10px 4px; }
/* ---- the phone */
@media (max-width: 576px) {
  .wbg-tiles { grid-template-columns: 1fr 1fr; gap: 8px; }
  .wbg-tiles .kit-tile { padding: 8px 10px; }
  .wbg-coming-head { display: none; }
  .wbg-coming-row { grid-template-columns: 1fr auto; padding: 10px 2px; }
  .wbg-coming-row .dt { grid-column: 1; font-weight: 600; color: var(--k-ink); }
  .wbg-coming-row .am { grid-column: 2; grid-row: 1; }
  .wbg-coming-row .pr, .wbg-coming-row .ds, .wbg-coming-row .ms, .wbg-coming-row .lk { grid-column: 1 / -1; }
  .wbg-coming-row .pr br, .wbg-coming-row .lk br { display: none; }
  .wbg-coming-row .pr b::after, .wbg-coming-row .lk .wbg-link::after { content: " · "; font-weight: 400; }
  /* a bar's label sits above it, so the bar keeps the width; the split marks wrap under the count */
  .kb-row { grid-template-columns: 1fr !important; gap: 0; padding: 4px 0; }
  .kb-l { text-align: left; font-weight: 600; }
  .kb-t { min-height: 44px; }
  .kb-v { display: contents; }
  .kb-v .wbg-split { flex-basis: 100%; }
  .kb-v .wbg-split .ip:first-child { margin-left: 0; }
  .kit-heat { --kh: 44px; }
  .kit-card, .kit-fold > summary, .wbg-tap, details > summary { min-height: 44px; }
  .btn, .form-select, .selectize-input, .wbg-find-btn, .collapse-toggle { min-height: 44px; }
  .wbg-find-btn { width: 44px; }
  .form-check { min-height: 44px; display: flex; align-items: center; gap: 6px; margin-right: 12px; }
  .wbg-crumb a { display: inline-block; padding: 12px 0; }
  .modebar-container { display: none; }
  .navbar .wbg-top .shiny-input-container { width: calc(50% - 4px) !important; }
  .navbar .wbg-top .shiny-input-container .form-select { width: 100%; }
  .navbar .navbar-nav .nav-link { padding-top: 10px; padding-bottom: 10px; }
}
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
  // the pages lay a bar chart out for a phone below charts.NARROW (576) pixels
  var narrow = function () { if (window.Shiny && Shiny.setInputValue) Shiny.setInputValue('wbg_narrow', window.innerWidth < 576); };
  document.addEventListener('shiny:connected', narrow);
  var nt; window.addEventListener('resize', function () { clearTimeout(nt); nt = setTimeout(narrow, 200); });
  // on a phone the menu folds the views and filters away: picking a view closes it again
  document.addEventListener('click', function (e) {
    var link = e.target.closest && e.target.closest('.navbar .nav-link');
    var open = document.querySelector('.navbar .navbar-collapse.show');
    if (link && open && window.bootstrap) bootstrap.Collapse.getOrCreateInstance(open).hide();
  });
  // plotly charts measure their box once: tell them when the side panel has moved the page
  var t; document.addEventListener('transitionend', function () {
    clearTimeout(t); t = setTimeout(function () { window.dispatchEvent(new Event('resize')); }, 80);
  });
})();
"""
