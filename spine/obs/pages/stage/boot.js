// Streamer Kit, Stage look: decides whether this page draws, then loads the rest.
//
// The Stage look is on when kit.config.js says look: "stage". To review it without editing that
// file, add ?look=stage to the address; that works only for a page opened on this
// computer. With any other look this page stays empty and transparent, loads no three.js, and
// the flat overlay pages carry the show. The same happens if the browser has no WebGL 2, which the
// pinned three.js needs.
//
// These are classic scripts, loaded in order, because OBS opens the page from file:// and module
// imports fail there.
(function () {
  var q = new URLSearchParams(location.search);
  var config = window.KIT_CONFIG || {};
  var local = location.protocol === 'file:' || /^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname);
  var asked = local && q.get('look') ? q.get('look') : config.look;
  var on = asked === 'stage';

  if (on) {
    try {
      var probe = document.createElement('canvas');
      if (!probe.getContext('webgl2')) on = false;                // the pinned three.js draws with WebGL 2 only
    } catch (e) { on = false; }
  }
  document.documentElement.dataset.stage = on ? 'on' : 'off';

  // Until the set is built (and for good with the flat look) the interface is here and does nothing.
  window.StageOverlay = {
    on: on, ready: false, frames: 0, moving: false,
    apply: function () {}, shown: function () { return {}; }, snapshot: function () { return null; }
  };
  window.Stage = { query: q, build: {}, report: report, fail: fail };
  if (!on) return;

  // The report to the flat page in the same scene. That page hides the parts this one replaces
  // only while this page says its last frame drew (see "The Stage page's report" in kit.js). The
  // report is kept in localStorage, which every page opened from a file on this computer shares,
  // under the scene's name from ?scene=: { ok, at, shows }, shows being the pieces on screen.
  // stage/overlay.js sends it when it changes; while it says ok, it is written again every second
  // with the time, so the flat page can tell a page that has stopped. A frame that fails, or a lost
  // context, writes ok false at once. Nothing is drawn for the repeat: it is a timer, not a frame loop.
  var KEY = 'streamer-kit stage ' + (q.get('scene') || ''), beat = null, warned = false;
  function write(ok, shows) {
    try { localStorage.setItem(KEY, JSON.stringify({ ok: ok, at: Date.now(), shows: shows })); } catch (e) {
      // Said once only, as this runs every second. Without the report the scene's page keeps its own parts.
      if (!warned) { warned = true; console.warn('Stage: the report to the scene\'s page could not be saved.', e); }
    }
  }
  function report(ok, shows) {
    clearInterval(beat); beat = null;
    shows = ok ? shows || [] : [];
    write(ok, shows);
    if (ok) beat = setInterval(function () { write(true, shows); }, 1000);
  }
  // The page cannot draw at all: a script is missing, or WebGL could not start.
  function fail() {
    report(false);
    document.documentElement.dataset.stage = 'off';
    window.StageOverlay.on = false;
  }

  // One script after another, each only once the one before it has run. If one is missing, or
  // three.js does not define THREE, the rest are not loaded and the page reports that it cannot draw.
  var scripts = ['vendor/three.iife.min.js', 'stage/materials.js', 'stage/flaps.js', 'stage/name-sign.js', 'stage/run-strip.js',
    'stage/tally-lamp.js', 'stage/prompt-plate.js', 'stage/camera-bezel.js', 'stage/shutter.js', 'stage/overlay.js', 'stage/feed.js'];
  (function next(i) {
    if (i === scripts.length) return;
    if (i === 1 && !window.THREE) { fail(); return; }
    var script = document.createElement('script');
    script.src = scripts[i];
    script.onload = function () { next(i + 1); };
    script.onerror = fail;
    document.head.appendChild(script);
  })(0);
})();
