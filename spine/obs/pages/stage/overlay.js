// Streamer Kit, Stage look: puts the pieces in one canvas, holds the state they show, and draws
// a frame only while something is moving.
//
// The state. Every key is optional in the address and in apply():
//
//   pieces    which pieces are on. Address: ?pieces=sign,strip,tally,prompt,bezel,shutter
//             (without it: sign, strip, tally and shutter). apply: { pieces: { prompt: true } }
//             changes the ones named, and a list replaces them all.
//   name      the name on the sign.                          ?name=Charlie
//   handle    the handle on the sign's brass tag.            ?handle=sparklehat
//   sign      true: the sign hangs down. false: it is up.    ?sign=0
//   now       the part on air, up to 16 letters.             ?now=Scripture+%26+clip
//   next      the part after it, up to 16 letters.           ?next=Discuss
//   left      time left in the part: seconds, or "MM:SS".    ?left=02:46
//   run       true: the clock counts down from left by itself. false: it shows left.   ?run=1
//   live      true: the tally lamp is red.                   ?live=0
//   question  the words on the prompt plate.                 ?question=What+stood+out%3F
//   prompt    true: the plate is in. false: it is away.      ?prompt=0
//   bezel     the camera window the bezel surrounds, in frame pixels: { x, y, w, h }.
//             ?bezel=1376,748,448,252
//   shutter   a cue. Any change to its value closes the shutter and opens it again.
//   move      how far to move a piece from its own place, in frame pixels right and down, for a
//             scene whose windows are in the way. ?move=tally:0:820,prompt:0:95
//             apply: { move: { tally: [0, 820] } } moves the ones named. The bezel is placed
//             with bezel instead.
//
// With the kit's server running, a page opened from a file also takes these from the show's
// plan, live: see stage/feed.js.
//
// The interface, for whatever drives the show:
//
//   StageOverlay.apply(state)   changes the keys given and leaves the rest. Nothing is drawn if
//                               nothing changed. A value of a type it cannot use is ignored.
//   window.postMessage({ stage: state }, '*')   does the same from another frame or script.
//   StageOverlay.shown()        what the pieces show now, and which are moving.
//   StageOverlay.frames         how many frames have been drawn. It stops rising when the
//                               pieces come to rest.
//   StageOverlay.moving         true while frames are being drawn.
//   StageOverlay.ready          true once the set is built.
//   StageOverlay.snapshot(w)    a copy of the picture on a 2D canvas w pixels wide, for checks.
//
// Every motion starts from a change to this state or from the clock's one-second tick. There is
// no loop that runs while the pieces are at rest.
(function () {
  var S = window.Stage, q = S.query, api = window.StageOverlay;
  var NAMES = ['sign', 'strip', 'tally', 'prompt', 'bezel', 'shutter'];
  var GAMEPLAY_CAMERA = { x: 1376, y: 748, w: 448, h: 252 };

  // --- reading values
  // Each reader takes any value at all, of any type, and never throws. It returns undefined for a
  // value it cannot use, undefined itself included, and apply() then leaves that key as it was.
  // null clears a word and turns a switch off.
  var SKIP = undefined;
  function plain(value) { var t = typeof value; return t === 'string' || t === 'number' || t === 'boolean'; }
  function num(value) {
    if (typeof value === 'number') return value;
    if (typeof value === 'string' && value.trim() !== '') return Number(value);
    return NaN;
  }
  function text(value, max) {
    if (value === undefined) return SKIP;
    if (value === null) return '';
    return plain(value) ? String(value).slice(0, max) : SKIP;
  }
  function flag(value) {
    if (value !== null && !plain(value)) return SKIP;
    return !(value === false || value === 0 || value === '0' || value === 'false' || value === null);
  }
  function seconds(value) {
    if (!plain(value) || typeof value === 'boolean') return SKIP;
    var n = 0, parts = String(value).split(':');
    if (parts.length === 2) n = num(parts[0]) * 60 + num(parts[1]); else n = num(value);
    return isFinite(n) ? Math.max(0, Math.min(86400, Math.round(n))) : 0;     // up to a day, as a show's part may be
  }
  // The camera window, cut to the 1920 x 1080 frame. A window with no part in the frame at least
  // MIN px wide and high cannot be framed, and is ignored.
  var MIN = 40;
  function rect(value) {
    var r = value;
    if (typeof value === 'string') { var p = value.split(','); r = { x: p[0], y: p[1], w: p[2], h: p[3] }; }
    if (!r || typeof r !== 'object') return SKIP;
    var x = num(r.x), y = num(r.y), w = num(r.w), h = num(r.h);
    if (![x, y, w, h].every(isFinite) || w <= 0 || h <= 0) return SKIP;
    var left = Math.max(0, x), top = Math.max(0, y), right = Math.min(S.W, x + w), bottom = Math.min(S.H, y + h);
    if (right - left < MIN || bottom - top < MIN) return SKIP;               // measured before rounding
    left = Math.round(left); top = Math.round(top); right = Math.round(right); bottom = Math.round(bottom);
    return { x: left, y: top, w: right - left, h: bottom - top };
  }
  function pieces(value, current) {
    var out = {};
    if (typeof value === 'string') value = value.split(',');
    if (Array.isArray(value)) NAMES.forEach(function (n) { out[n] = value.indexOf(n) >= 0; });
    else if (value && typeof value === 'object') NAMES.forEach(function (n) { out[n] = n in value ? !!value[n] : current[n]; });
    else return SKIP;
    return out;
  }
  function moves(value, current) {
    var out = {};
    if (typeof value === 'string') {
      value.split(',').forEach(function (entry) { var p = entry.split(':'); out[p[0]] = [p[1], p[2]]; });
    } else if (value && typeof value === 'object' && !Array.isArray(value)) {
      NAMES.forEach(function (n) { if (current[n]) out[n] = current[n]; });
      Object.keys(value).forEach(function (n) { out[n] = value[n]; });
    } else return SKIP;
    var kept = {};
    NAMES.forEach(function (n) {
      var m = out[n];
      if (n === 'bezel' || !Array.isArray(m)) return;
      var dx = num(m[0]), dy = num(m[1]);
      if (isFinite(dx) && isFinite(dy) && (dx || dy)) kept[n] = [Math.round(dx), Math.round(dy)];
    });
    return kept;
  }
  var READ = {
    name: function (v) { return text(v, 60); }, handle: function (v) { return text(v, 40); },
    now: function (v) { return text(v, 16); }, next: function (v) { return text(v, 16); },
    question: function (v) { return text(v, 240); },
    sign: flag, prompt: flag, live: flag, run: flag, left: seconds,
    bezel: rect,
    shutter: function (v) { return text(v, 40); },
    pieces: function (v) { return pieces(v, state.pieces); },
    move: function (v) { return moves(v, state.move); }
  };

  var state = {
    pieces: { sign: true, strip: true, tally: true, prompt: false, bezel: false, shutter: true },
    name: 'Host name', handle: '', sign: true, now: '', next: '', left: 0, run: false, live: false,
    question: 'What stood out to you about this scene?', prompt: true, bezel: GAMEPLAY_CAMERA, shutter: '', move: {}
  };
  Object.keys(READ).forEach(function (key) {
    if (key === 'shutter' || q.get(key) === null) return;
    var value = READ[key](q.get(key));
    if (value !== SKIP) state[key] = value;
  });
  // What the address set, for stage/feed.js to go back to when the show stops giving a value.
  S.initial = JSON.parse(JSON.stringify(state));

  // --- the pieces and the loop
  var built = {}, busy = {}, frames = 0, running = false, prev = 0;

  function piece(name, fresh, changed, asked) {
    var on = state.pieces[name];
    if (on && !built[name]) { built[name] = S.build[name](); S.scene.add(built[name].group); fresh = true; }
    var p = built[name];
    if (!p) return false;
    var was = p.group.visible; p.group.visible = on;
    if (!on) { busy[name] = false; return was; }
    var moved = fresh || changed.move;
    if (moved) {
      var by = state.move[name] || [0, 0];
      p.group.position.set(by[0] * S.unit, -by[1] * S.unit, 0);
      if (p.hang) p.hang(by[1]);                                         // a piece moved to the bottom hangs from below
    }
    return p.set(state, changed, fresh || !was, asked || {}) || !was || !!changed.move;
  }

  // The report to the scene's own page (stage/boot.js): whether the last frame drew, and which
  // pieces are on screen, so that page hides only the parts they replace. It is sent only when it
  // changes; boot.js repeats it every second while it says ok.
  var told = '';
  function showing() {
    return NAMES.filter(function (n) {
      var p = built[n];
      return p && p.group.visible && (p.onScreen ? p.onScreen() : true);
    });
  }
  function tell(ok) {
    var shows = ok ? showing() : [], said = ok + ' ' + shows.join(' ');
    if (said !== told) { told = said; S.report(ok, shows); }
  }

  function draw(now) {
    var dt = Math.min(0.033, Math.max(0, (now - prev) / 1000)); prev = now;
    var any = false;
    try {
      NAMES.forEach(function (name) {
        var p = built[name];
        busy[name] = !!(p && p.group.visible && p.step(dt));
        any = any || busy[name];
      });
      S.renderer.render(S.scene, S.camera); frames++;
    } catch (e) {
      // Nothing more can be drawn now. Stop asking for frames, so the next change or tick tries
      // again, and tell the scene's page to show its own parts until a frame draws.
      running = false; S.failed = true; tell(false);
      console.error('Stage: a frame failed to draw.', e);
      return;
    }
    // While the context is lost three.js draws nothing, without an error.
    S.failed = false;
    tell(!S.renderer.getContext().isContextLost());
    if (any) requestAnimationFrame(draw); else running = false;          // at rest: stop asking for frames
  }
  // Asks for frames until everything is at rest again. Called on a change of state and on a clock tick.
  S.wake = function () {
    if (running) return;
    running = true; prev = performance.now();
    requestAnimationFrame(draw);
  };

  // Reads the whole patch first, into a separate object, and changes the state only if all of it
  // could be read. A key whose value cannot be used is left out; a patch that throws while it is
  // read (a getter, say) changes nothing. Each piece is then given the keys the patch named, so
  // the flaps can compare them with where they are going, which during a turn is not the state.
  function apply(patch) {
    if (!patch || typeof patch !== 'object') return;
    var read = {}, asked = {};
    try {
      Object.keys(READ).forEach(function (key) {
        if (!(key in patch)) return;
        var value = READ[key](patch[key]);
        if (value === SKIP) return;
        read[key] = value; asked[key] = true;
      });
    } catch (e) { console.warn('Stage: a change could not be read, so nothing was changed.', e); return; }
    var changed = {};
    Object.keys(read).forEach(function (key) {
      if (JSON.stringify(read[key]) === JSON.stringify(state[key])) return;
      state[key] = read[key]; changed[key] = true;
    });
    if (!Object.keys(asked).length) return;
    var redraw = false;
    NAMES.forEach(function (name) { if (piece(name, false, changed, asked)) { redraw = true; busy[name] = true; } });
    if (redraw) S.wake();
  }

  function shown() {
    var out = { pieces: JSON.parse(JSON.stringify(state.pieces)), moving: NAMES.filter(function (n) { return running && busy[n]; }) };
    NAMES.forEach(function (n) { if (built[n] && built[n].group.visible) built[n].shown(out); });
    if (!('shutter' in out)) out.shutter = 'open';
    return out;
  }

  function snapshot(width) {
    width = width || S.W;
    var copy = document.createElement('canvas'); copy.width = width; copy.height = Math.round(width * S.H / S.W);
    S.renderer.render(S.scene, S.camera);                                // drawn for the check, so it is left out of the frame count
    copy.getContext('2d').drawImage(S.renderer.domElement, 0, 0, copy.width, copy.height);
    return copy;
  }

  function start() {
    var ratio = Math.max(0.5, Math.min(1, Number(q.get('ratio')) || 1));   // ?ratio=0.75 draws fewer pixels on a slow machine
    try { S.init(document.getElementById('stage'), ratio); } catch (e) { S.fail(); return; }
    NAMES.forEach(function (name) { if (piece(name, true, {})) busy[name] = true; });
    api.apply = apply; api.shown = shown; api.snapshot = snapshot;
    Object.defineProperty(api, 'frames', { get: function () { return frames; } });
    Object.defineProperty(api, 'moving', { get: function () { return running; } });
    api.ready = true;
    S.wake();
    // A lost WebGL context draws nothing more, so the scene's page takes its parts back. three.js
    // sets itself up again when the context comes back; the reflections were drawn into the old
    // context, so they are baked again, and one frame is drawn, which reports ok.
    S.renderer.domElement.addEventListener('webglcontextlost', function () { tell(false); });
    S.renderer.domElement.addEventListener('webglcontextrestored', function () {
      setTimeout(function () { S.room(); S.wake(); }, 0);                // after three.js has set itself up
    });
    window.dispatchEvent(new Event('stageready'));
  }

  // A message is taken from this window, and from a page on this page's own origin. A page opened
  // from a file has no origin a message can be checked against, so there only this window and the
  // page that holds it in a frame are heard.
  window.addEventListener('message', function (event) {
    var file = location.protocol === 'file:';
    var from = event.source === window || (file ? event.source === window.parent : event.origin === location.origin);
    if (!from) return;
    var data = event.data;
    if (data && typeof data === 'object' && data.stage && typeof data.stage === 'object') api.apply(data.stage);
  });

  // The words are drawn onto textures, so the fonts have to be there first.
  if (document.fonts && document.fonts.load) {
    Promise.race([
      Promise.all([document.fonts.load('800 100px "Hanken Grotesk"'), document.fonts.load('400 100px Newsreader')]),
      new Promise(function (resolve) { setTimeout(resolve, 1500); })
    ]).then(start, start);
  } else start();
})();
