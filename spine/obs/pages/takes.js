/* Suggested takes, for the Service Panel spike (obs/pages/panel.html).
 *
 * SHOWTIME listens to the service, and from what is said, the run sheet and the cameras it
 * suggests the next take: move the run sheet on, put a scene up, or cut to a camera. A person
 * takes it with one tap or lets it go. Nothing here acts on its own.
 *
 * This is rules only (the first tier of decide() in the plan: rules, then a model, then a person).
 * It runs in the page, and in Node for its tests (test/takes.test.mjs).
 *
 * suggest(line, context) -> [suggestion]   from one finished line of the transcript
 * timing(context)        -> [suggestion]   from the run sheet's clock alone
 * command(line, context) -> {do, target?}   a spoken command after "showtime", or null
 *
 * context: { current, next, parts, scenes, live, cameras: [{name, shows}], showing }
 *   current, next and parts as GET /api/rundown gives them; cameras as GET /api/health's follow.
 * suggestion: { key, action: "rundown.next" | "rundown.jump" | "scene" | "camera", target, label, why, heard, weight }
 */
(function (root) {
  'use strict';

  // What is said that tells where the service is going. words find the part or scene it points at.
  var CUES = [
    { id: 'welcome', re: /\b(good morning|good evening|welcome (to|everyone|church|home)|we'?re (so )?glad you'?re here)\b/i,
      words: ['welcome', 'host', 'hello', 'intro'], why: 'A welcome is starting' },
    { id: 'worship', re: /\b(please stand|would you stand|let'?s (sing|worship|stand)|sing (it )?with (us|me)|stand with us)\b/i,
      words: ['worship', 'song', 'sing', 'music', 'set'], why: 'Worship is starting' },
    { id: 'pray', re: /\b(let'?s pray|let us pray|pray with me|bow (your|our) heads|join me in prayer)\b/i,
      words: ['prayer', 'pray'], why: 'Prayer is starting' },
    { id: 'word', re: /\b(open (up )?your bibles?|turn (in your bibles )?to|chapter \d+|today'?s (message|sermon)|the (scripture|passage) (today|this morning))\b/i,
      words: ['sermon', 'message', 'scripture', 'word', 'teaching'], why: 'The message is starting' },
    { id: 'announce', re: /\b(announcements?|a few things (coming up|this week)|coming up this week|sign up (at|on|in))\b/i,
      words: ['announcement', 'news', 'notices'], why: 'Announcements are starting' },
    { id: 'give', re: /\b(giving|offering|tithes?|give online)\b/i,
      words: ['giving', 'offering', 'give'], why: 'Giving is starting' },
    { id: 'close', re: /\b(go in peace|have a (great|good) week|see you next (week|sunday)|you'?re dismissed|benediction)\b/i,
      words: ['closing', 'close', 'benediction', 'dismiss', 'end'], why: 'The service is closing' }
  ];
  // Words that point at a camera beyond its own name and what it shows.
  var CAMERA_WORDS = {
    wide: ['everyone', 'everybody', 'all of us', 'together', 'room', 'stand'],
    keys: ['keys', 'piano', 'keyboard', 'synth'],
    guitar: ['guitar', 'acoustic'],
    drums: ['drums', 'drummer', 'kit'],
    pulpit: ['pastor', 'preacher', 'pulpit', 'stage'],
    desk: ['desk', 'guitar']
  };
  var STOP = { the: 1, a: 1, an: 1, and: 1, of: 1, on: 1, at: 1, to: 1, in: 1, from: 1, with: 1, looking: 1, down: 1, close: 1, whole: 1, frame: 1, left: 1, right: 1 };

  // ---- call names, heard through speech recognition ----
  var NUMBER = { zero: '0', one: '1', won: '1', two: '2', to: '2', too: '2', three: '3', four: '4', for: '4', five: '5', six: '6', seven: '7', eight: '8', nine: '9', ten: '10' };
  function tokens(text) {
    return String(text || '').toLowerCase().replace(/[^a-z0-9 ]+/g, ' ').split(/\s+/).filter(Boolean);
  }
  function said(w) { return NUMBER[w] || w; }
  function soundex(w) {
    var codes = { b: 1, f: 1, p: 1, v: 1, c: 2, g: 2, j: 2, k: 2, q: 2, s: 2, x: 2, z: 2, d: 3, t: 3, l: 4, m: 5, n: 5, r: 6 };
    w = String(w).toLowerCase().replace(/[^a-z]/g, '');
    if (!w) return '';
    var out = w[0].toUpperCase(), last = codes[w[0]] || '';
    for (var i = 1; i < w.length; i++) { var c = codes[w[i]] || ''; if (c && c !== last) out += c; if ('hw'.indexOf(w[i]) === -1) last = c; }
    return (out + '000').slice(0, 4);
  }
  function near(a, b) {
    a = said(a); b = said(b);
    if (a === b) return 1;
    if (a.length < 3 || b.length < 3) return 0;
    if (soundex(a) === soundex(b) && a[0] === b[0]) return 0.85;
    var d = [], i, j;
    for (i = 0; i <= a.length; i++) d[i] = [i];
    for (j = 0; j <= b.length; j++) d[0][j] = j;
    for (i = 1; i <= a.length; i++) for (j = 1; j <= b.length; j++) d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    var r = 1 - d[a.length][b.length] / Math.max(a.length, b.length);
    return r >= 0.75 ? r : 0;
  }
  // How well the words heard hold this way of saying it: every word of it, each close enough, in order.
  function covers(heardWords, phrase) {
    var want = tokens(phrase), at = 0, total = 0;
    if (!want.length) return 0;
    for (var k = 0; k < want.length; k++) {
      var best = 0, bestAt = -1;
      for (var i = at; i < heardWords.length; i++) { var n = near(heardWords[i], want[k]); if (n > best) { best = n; bestAt = i; } }
      if (!best) return 0;
      total += best; at = bestAt + 1;
    }
    return total / want.length;
  }
  // The call (from GET /api/calls) the words name best, or null. kind limits it to scenes or cameras.
  function resolve(text, calls, kind) {
    var heardWords = tokens(text), found = null, top = 0;
    // A recognizer often splits one word in two ("pull pit"): try each pair joined, too.
    for (var i = 0, n = heardWords.length; i + 1 < n; i++) heardWords.push(heardWords[i] + heardWords[i + 1]);
    (calls || []).forEach(function (c) {
      if (kind && c.kind !== kind) return;
      [c.call, c.name].concat(c.say || []).forEach(function (way) {
        var score = covers(heardWords, way) + tokens(way).length * 0.01;
        if (score > top) { top = score; found = c; }
      });
    });
    return top >= 0.75 ? found : null;
  }

  function words(text) {
    return String(text || '').toLowerCase().replace(/[^a-z0-9' ]+/g, ' ').split(/\s+/).filter(function (w) { return w && !STOP[w]; });
  }
  function holds(text, list) {
    var t = ' ' + String(text || '').toLowerCase() + ' ';
    return list.some(function (w) { return t.indexOf(w) !== -1; });
  }
  function quote(line, re) {
    var m = re && String(line).match(re);
    if (!m) return line.length > 80 ? line.slice(0, 77) + '…' : line;
    var at = m.index, from = Math.max(0, at - 30), to = Math.min(line.length, at + m[0].length + 30);
    return (from ? '…' : '') + line.slice(from, to) + (to < line.length ? '…' : '');
  }

  // The part ahead that this cue points at: the next one first, then any later one still waiting.
  function partAhead(cue, context) {
    var ahead = [];
    if (context.next) ahead.push({ part: context.next, next: true });
    (context.parts || []).forEach(function (p) {
      if (p.state === 'waiting' && (!context.next || p.itemId !== context.next.itemId)) ahead.push({ part: p, next: false });
    });
    var found = null;
    ahead.some(function (a) { if (holds(a.part.title + ' ' + (a.part.viewersSee || ''), cue.words)) { found = a; return true; } return false; });
    return found;
  }

  function suggest(line, context) {
    context = context || {};
    line = String(line || '').trim();
    if (!line) return [];
    // A precise scene request should not also offer every camera sharing one word.
    // These are suggestions only. Direct commands still require the wake word.
    var phrase = tokens(line).join(' ').replace(/^(?:scene|go to|put up|preview) /, '');
    var named = (context.scenes || []).filter(function (name) {
      var entry = (context.calls || []).find(function (c) { return c.kind === 'scene' && c.name === name; });
      var ways = entry ? [name, entry.call].concat(entry.say || []) : [name];
      return phrase && ways.some(function (way) { return tokens(way).join(' ') === phrase; });
    });
    var out = [];
    CUES.forEach(function (cue) {
      if (!cue.re.test(line)) return;
      var current = context.current;
      if (current && holds(current.title, cue.words)) return;   // the run is already there
      var ahead = partAhead(cue, context);
      if (ahead) {
        out.push(ahead.next
          ? { key: 'rundown.next:' + ahead.part.itemId, action: 'rundown.next', target: ahead.part.itemId, label: 'Next: ' + ahead.part.title, why: cue.why, heard: quote(line, cue.re), weight: 0.8 }
          : { key: 'rundown.jump:' + ahead.part.itemId, action: 'rundown.jump', target: ahead.part.itemId, label: 'Jump to: ' + ahead.part.title, why: cue.why + ', skipping ahead', heard: quote(line, cue.re), weight: 0.55 });
        return;
      }
      var callOf = function (s) { var c = (context.calls || []).filter(function (x) { return x.kind === 'scene' && x.name === s; })[0]; return c ? c.call + ' ' + (c.say || []).join(' ') : ''; };
      var scene = (context.scenes || []).filter(function (s) { return s !== context.live && !/^LT: /.test(s) && holds(s + ' ' + callOf(s), cue.words); })[0];
      if (scene) out.push({ key: 'scene:' + scene, action: 'scene', target: scene, label: 'Scene: ' + scene, why: cue.why, heard: quote(line, cue.re), weight: 0.6 });
    });
    if (named.length === 1) {
      var target = named[0];
      if (phrase === tokens(line).join(' ') && out.some(function (s) { return s.action.startsWith('rundown.'); })) return out;
      return target === context.live ? [] : [{ key: 'scene:' + target, action: 'scene', target: target,
        label: 'Scene: ' + target, why: 'Scene named', heard: quote(line), weight: 0.95 }];
    }
    // A camera named, or something it shows, or a word that points at it.
    var said = ' ' + words(line).join(' ') + ' ';
    (context.cameras || []).forEach(function (camera) {
      if (camera.name === context.showing) return;
      var entry = (context.calls || []).filter(function (c) { return c.kind === 'camera' && c.name === camera.name; })[0];
      var own = words(camera.name).concat(words(camera.shows).filter(function (w) { return w.length > 3; }));
      if (entry) own = own.concat(words(entry.call)).concat((entry.say || []).map(function (x) { return x.toLowerCase(); }));
      Object.keys(CAMERA_WORDS).forEach(function (k) { if (holds(camera.name + ' ' + (camera.shows || ''), [k])) own = own.concat(CAMERA_WORDS[k]); });
      var hit = own.filter(function (w) { return said.indexOf(' ' + w + ' ') !== -1; })[0];
      if (hit) out.push({ key: 'camera:' + camera.name, action: 'camera', target: camera.name, label: 'Camera: ' + camera.name,
        why: '"' + hit + '" was said' + (camera.shows ? '; ' + camera.name + ' shows ' + camera.shows : ''), heard: quote(line, new RegExp('\\b' + hit + '\\b', 'i')), weight: 0.5 });
      else if (entry && /\b(camera|cam|cut to|shot|show me)\b/i.test(line) && resolve(line, [entry], 'camera'))
        out.push({ key: 'camera:' + camera.name, action: 'camera', target: camera.name, label: 'Camera: ' + entry.call, why: entry.call + ' was named', heard: quote(line), weight: 0.6 });
    });
    return out.sort(function (a, b) { return b.weight - a.weight; });
  }

  // The run sheet's clock: a part that has run long, or one about to end.
  function timing(context) {
    var c = context && context.current, n = context && context.next;
    if (!c || !n || typeof c.leftSeconds !== 'number') return [];
    if (c.leftSeconds <= -30) {
      return [{ key: 'rundown.next:' + n.itemId, action: 'rundown.next', target: n.itemId, label: 'Next: ' + n.title,
        why: c.title + ' is ' + Math.round(-c.leftSeconds / 60 * 10) / 10 + ' min over', heard: null, weight: 0.4 }];
    }
    if (c.leftSeconds <= 15) {
      return [{ key: 'rundown.next:' + n.itemId, action: 'rundown.next', target: n.itemId, label: 'Next: ' + n.title,
        why: c.title + ' is planned to end now', heard: null, weight: 0.35 }];
    }
    return [];
  }

  // A line that starts "showtime": "showtime next", "showtime take", "showtime camera keys", "showtime accept", "showtime safe".
  function command(line, context) {
    var m = String(line || '').toLowerCase().match(/^\s*show ?time[,.!]?\s+(.*)$/);   // only at the start of a line, so a sermon's \"it's showtime\" commands nothing
    if (!m) return null;
    var rest = m[1].replace(/[^a-z0-9 ]+/g, ' ').trim();
    if (/^(next|next part|move on)\b/.test(rest)) return { do: 'rundown.next' };
    if (/^(yes|accept|do it|go|go for it|take that)$/.test(rest)) return { do: 'accept' };
    if (/^(take|take it|cut)$/.test(rest)) return { do: 'take' };   // end-anchored, so "cut to keys" reaches the camera match
    if (/^(no|dismiss|skip|ignore)\b/.test(rest)) return { do: 'dismiss' };
    if (/^safe\b/.test(rest)) return { do: 'safe' };
    var calls = (context && context.calls) || [];
    if (!calls.length) {   // no call sheet: the camera list and the scene names, as they are
      calls = ((context && context.cameras) || []).map(function (c) { return { kind: 'camera', name: c.name, call: c.name, say: [] }; })
        .concat(((context && context.scenes) || []).map(function (x) { return { kind: 'scene', name: x, call: x, say: [] }; }));
    }
    var cam = rest.match(/^(camera|cam|cut to|show me)\s+(.+)$/), scene = rest.match(/^(scene|go to|put up)\s+(.+)$/), c;
    if (cam) { c = resolve(rest, calls, 'camera') || resolve(cam[2], calls, 'camera'); return c ? { do: 'camera', target: c.name, call: c.call } : { do: 'unknown', heard: rest }; }
    if (scene) { c = resolve(scene[2], calls, 'scene') || resolve(rest, calls, 'scene'); return c ? { do: 'scene', target: c.name, call: c.call } : { do: 'unknown', heard: rest }; }
    c = resolve(rest, calls);   // "showtime pulpit": a call name alone
    if (c) return { do: c.kind, target: c.name, call: c.call };
    return { do: 'unknown', heard: rest };
  }

  // A made-up service to play through when no one is talking, so the suggestions can be seen.
  var SAMPLE = [
    'Good morning church, welcome home, we are so glad you are here.',
    'If you are new with us today, grab a coffee in the lobby after the service.',
    'Would you stand with us, let\'s sing together.',
    'Come on, everybody, lift your voices.',
    'Listen to those keys, so good.',
    'And the guitar takes us into the bridge.',
    'Amen. You can be seated.',
    'Let\'s pray. Father, thank you for this morning.',
    'In Jesus name, amen.',
    'A few things coming up this week. Sign up in the lobby for the men\'s breakfast.',
    'Go ahead and open your bibles to John chapter 3.',
    'Today\'s message is about new beginnings.',
    'Pastor is going to come up and pray for us.',
    'As we close, we want to give you an opportunity for giving. You can give online.',
    'Go in peace, have a great week, we\'ll see you next Sunday.'
  ];

  var api = { suggest: suggest, timing: timing, command: command, resolve: resolve, near: near, SAMPLE: SAMPLE, CUES: CUES };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.Takes = api;
})(typeof window !== 'undefined' ? window : this);
