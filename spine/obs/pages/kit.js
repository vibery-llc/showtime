// Fills a Streamer Kit page from its address, for example:
//   starting-soon.html?title=Sunday+stream&minutes=5
// Any element with data-q="name" takes the value of ?name=... and hides if it ends up empty.
//
// While the kit's own server (tools/remote.py) is running on this computer, a page opened from a
// file, as OBS opens it, also takes the show file's words from it, live. Those win over the
// address. With no server the address decides, as above. See "The show file" in obs/README.md.
(function () {
  var q = new URLSearchParams(location.search);
  var root = document.documentElement;
  var config = window.KIT_CONFIG || {};
  var local = location.protocol === 'file:' || /^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname);
  // Hope Digital Missions' look.
  root.dataset.look = 'hope';
  // ?cam=off: Gameplay leaves its camera window out. See kit.css.
  if (q.get('cam') === 'off') root.dataset.cam = 'off';
  // With the Stage look on, the Stage page in the same scene carries the Gameplay camera frame and
  // the Watch / Discuss question, so a part of a flat page marked data-flat="bezel" (or "prompt")
  // steps aside (kit.css), and a part marked data-clear="tally" moves out of the tally's way, but
  // only while that Stage page reports that it is drawing and that the piece named is on screen.
  //
  // The Stage page's report. stage/boot.js keeps it in localStorage under the scene's name, which
  // this page gives as <html data-scene="Host">: { ok, at, shows }, written again every second
  // while the Stage page's last frame drew, and with ok false at once when it cannot draw (three.js
  // or a Stage script missing, no WebGL, a frame that failed, a lost WebGL context). shows names
  // the pieces on screen; the prompt plate counts only while it is in place showing its question. This page takes the report
  // while it says ok and is under STALE ms old; a report dated in the future is taken as none.
  // Both pages are restarted each time their scene comes on, so for the first STALE ms after this
  // page opens an older ok report counts too; that keeps the parts from showing for a moment on
  // every scene change while the Stage page starts.
  //
  // The limit: this works only if both pages share localStorage, as pages opened from files in one
  // Chromium do. If OBS ever kept them apart, no report would reach this page and its parts would
  // simply stay, with the Stage pieces drawn over them, which is the safe way to fail. Without
  // WebGL 2, or with any other look, nothing is checked and the parts stay.
  var stage = (local && q.get('look') ? q.get('look') : config.look) === 'stage';
  if (stage) {
    try { var probe = document.createElement('canvas'); stage = !!probe.getContext('webgl2'); } catch (e) { stage = false; }
  }
  root.dataset.stage = 'off';
  root.dataset.shows = '';
  if (stage) {
    var STALE = 4000, opened = Date.now(), key = 'streamer-kit stage ' + (root.dataset.scene || '');
    var heard = function () {
      var report = null;
      try { report = JSON.parse(localStorage.getItem(key)); } catch (e) {}
      var now = Date.now(), age = report && typeof report.at === 'number' ? now - report.at : -1;
      var drawing = !!report && report.ok === true && age >= 0 && (age < STALE || now - opened < STALE);
      var shows = drawing && Array.isArray(report.shows) ? report.shows.filter(function (n) { return /^[a-z]+$/.test(n); }) : [];
      var on = drawing ? 'on' : 'off', listed = shows.join(' ');   // checked every second, so only a change is written
      if (root.dataset.stage !== on) root.dataset.stage = on;
      if (root.dataset.shows !== listed) root.dataset.shows = listed;
    };
    heard();
    window.addEventListener('storage', function (event) { if (event.key === key || event.key === null) heard(); });
    setInterval(heard, 1000);
  }

  run();

  function run() {
  var fill = {};

  // Run sheet: ?items=Welcome|Watch|Discuss|Play|Close&current=2 (current counts from 1).
  // The kit's server sends both for a show that has a plan: its parts and the one the run is on.
  function sheet(live) {
    var run = document.querySelector('[data-run]');
    if (!run) return;
    var sent = typeof live.items === 'string' && live.items !== '';
    var items = (sent ? live.items : q.get('items') || run.dataset.run).split('|');
    var current = Number((sent || typeof live.current === 'string' ? live.current : q.get('current') || run.dataset.current) || 0);
    run.textContent = '';
    items.forEach(function (label, i) {
      var row = document.createElement('li');
      row.className = 'run__row';
      if (i + 1 === current) row.setAttribute('aria-current', 'step');
      var num = document.createElement('span');
      num.className = 'run__num';
      num.textContent = (i + 1 < 10 ? '0' : '') + (i + 1);
      var title = document.createElement('span');
      title.className = 'run__title';
      title.textContent = label;
      row.append(num, title);
      var mark = i + 1 === current ? 'Now' : i === current && current > 0 ? 'Next' : '';
      if (mark) {
        var tag = document.createElement('span');
        tag.className = 'run__mark';
        tag.textContent = mark;
        row.append(tag);
      }
      run.append(row);
    });
    // A plan longer than the page: keep the current part and the one after it, and add the rows on
    // either side while they fit, so Now and Next are never cut off at the bottom. Each row is
    // measured, since a long name takes two lines. The rows keep their order and numbers.
    var rows = Array.prototype.slice.call(run.children), tall = rows.map(function (row) { return row.offsetHeight; });
    var used = tall.reduce(function (sum, height) { return sum + height; }, 0);
    var room = document.documentElement.clientHeight - 2 * run.offsetTop - (run.offsetHeight - used);
    if (rows.length && room > 0 && used > room) {
      var from = Math.max(0, Math.min(rows.length - 1, current - 1)), to = from, grew = true;
      used = tall[from];
      while (grew) {
        grew = false;
        if (to + 1 < rows.length && used + tall[to + 1] <= room) { used += tall[++to]; grew = true; }
        if (from > 0 && used + tall[from - 1] <= room) { used += tall[--from]; grew = true; }
      }
      rows.forEach(function (row, i) { if (i < from || i > to) row.remove(); });
    }
  }

  // live holds the show's words for this page, from the kit's server. It is empty until some arrive.
  function words(live) {
    document.querySelectorAll('[data-q]').forEach(function (el) {
      if (!el.kitOwn) el.kitOwn = { text: el.textContent, hidden: el.hidden };
      var value = typeof live[el.dataset.q] === 'string' ? live[el.dataset.q] : q.get(el.dataset.q);
      if (value === null && fill[el.dataset.q] !== undefined) value = fill[el.dataset.q];
      el.textContent = value !== null ? value : el.kitOwn.text;
      el.hidden = el.kitOwn.hidden || !el.textContent.trim();
    });

    // Long text gets a smaller size so it stays inside its box. See [data-len] in kit.css.
    document.querySelectorAll('[data-fit]').forEach(function (el) {
      var length = el.textContent.trim().length;
      if (length > 90) el.dataset.len = length > 180 ? 'longer' : 'long';
      else delete el.dataset.len;
    });
    sheet(live);
  }
  words({});

  if (q.get('tone')) root.dataset.tone = q.get('tone');
  // ?theme=light uses the light surfaces; ?theme=dark is the default elsewhere.
  if (q.get('theme')) root.dataset.theme = q.get('theme');
  // ?guide=1 labels the empty windows so you can see where the camera and content go.
  if (q.get('guide') === '1') root.classList.add('guide');

  // Countdown: ?minutes=5 counts down from page load; ?until=19:30 counts to a clock time today.
  // At zero it says "Soon" and winks. A GIF shows above it if
  // media/soon.gif is in this folder, or from ?soon_gif= (a file name here or an address).
  var clock = document.querySelector('[data-countdown]');
  var soon = function () {
    clock.textContent = '';
    clock.classList.add('is-soon');
    var gif = document.createElement('img');
    gif.className = 'soon__gif';
    gif.alt = '';
    gif.onerror = function () { gif.remove(); };
    gif.src = q.get('soon_gif') || 'media/soon.gif';
    var word = document.createElement('span');
    word.className = 'soon__word';
    word.textContent = 'Soon';
    var wink = document.createElement('span');
    wink.className = 'soon__wink';
    wink.textContent = '😉'; // winking face
    word.appendChild(wink);
    clock.appendChild(gif);
    clock.appendChild(word);
  };
  if (clock) {
    var end = null;
    if (q.get('until')) {
      var parts = q.get('until').split(':');
      end = new Date();
      end.setHours(Number(parts[0]) || 0, Number(parts[1]) || 0, 0, 0);
    } else if (q.get('minutes')) {
      end = new Date(Date.now() + Number(q.get('minutes')) * 60000);
    }
    if (end) {
      var timer;
      var tick = function () {
        var left = Math.max(0, Math.round((end - Date.now()) / 1000));
        if (!left) { clearInterval(timer); soon(); return; }
        var m = Math.floor(left / 60);
        var s = left % 60;
        clock.textContent = m + ':' + (s < 10 ? '0' : '') + s;
      };
      timer = setInterval(tick, 1000);
      tick();
    } else if (!clock.textContent.trim()) {
      clock.hidden = true;
    }
  }

  // Alerts: ?kind=joined|prayer|gift picks the word and icon.
  var alert = document.querySelector('[data-alert]');
  if (alert) {
    var kinds = { joined: 'Joined', prayer: 'Prayer request', gift: 'Gift' };
    var kind = kinds[q.get('kind')] ? q.get('kind') : 'joined';
    alert.querySelector('[data-alert-label]').textContent = kinds[kind];
    alert.querySelectorAll('[data-icon]').forEach(function (icon) { icon.hidden = icon.dataset.icon !== kind; });
  }

  // ?hold=6 removes the overlay after six seconds.
  var hold = Number(q.get('hold'));
  if (hold > 0) {
    setTimeout(function () {
      document.querySelectorAll('.lt, .prompt, .alert, .run').forEach(function (el) { el.classList.add('is-leaving'); });
    }, hold * 1000);
  }

  // The show's words, live. media/server.js, written by tools/remote.py each time it starts, names
  // the port it listens on and the pass it answers a kit page for. A page takes the words kept
  // under its file's name (starting-soon), or under another name with ?feed=name. ?feed=off does
  // not listen. Nor does a page marked <html data-feed="off">, whatever its address says: that is
  // the Safe Scene's own promise, and an address cannot take it back. When there is no server yet, or the feed ends or is
  // refused, the page keeps the words it has, reads server.js again a few seconds later and
  // listens again, so the server can be started or restarted later.
  if (location.protocol === 'file:' && window.EventSource && root.dataset.feed !== 'off' && q.get('feed') !== 'off') {
    var name = q.get('feed') || location.pathname.split('/').pop().replace(/\.html$/, '');
    var again = function () { setTimeout(listen, 3000); };
    var listen = function () {
      var found = document.createElement('script');
      window.KIT_SERVER = null;
      found.src = 'media/server.js?' + Date.now();
      found.onload = found.onerror = function () {
        found.remove();
        var server = window.KIT_SERVER || {};
        if (!Number(server.port) || typeof server.pass !== 'string') { again(); return; }
        var feed = new EventSource('http://127.0.0.1:' + Number(server.port) + '/api/events?pass=' + encodeURIComponent(server.pass));
        feed.onmessage = function (event) {
          var sent = {};
          try { sent = JSON.parse(event.data).words[name] || {}; } catch (e) {}
          words(sent);
        };
        // The browser would try the same address again by itself, but not after a refusal, and
        // a restarted server has a new pass and perhaps a new port. So start over from server.js.
        feed.onerror = function () { feed.close(); again(); };
      };
      document.head.appendChild(found);
    };
    listen();
  }
  }
})();
