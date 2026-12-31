/* The top bar every SHOWTIME station shares: the five stations, the service order's now and next,
   OBS control or Practice, the stream, and Safe scene. A page puts <div id="showtime-bar" data-station="cameras"></div>
   where the bar goes and loads this file. Served by tools/spine.py; the state comes from GET /api/station
   (tools/station.py), which every station reads, so all of them agree on the mode and the service order.

   It tells the page what it read with a "showtime:station" event on window, whose detail is the whole
   answer of GET /api/station. window.ShowtimeBar.twoPress(button, armedLabel, run) guards
   rundown changes: the first press arms the button for a few seconds and
   says what the second press will do. */
(function () {
  'use strict';
  var ARMED_MS = 4000, EVERY_MS = 2000;
  var STATIONS = [
    { id: 'cameras', name: 'Cameras', page: 'panel.html', icon: '<rect x="2" y="6" width="14" height="12" rx="2"/><path d="M16 10l6-3v10l-6-3z"/>' },
    { id: 'presenter', name: 'Presenter', page: 'presenter.html', icon: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4M7 9h10M7 12h6"/>' },
    { id: 'tracks', name: 'Tracks', page: 'tracks.html', icon: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>' },
    { id: 'levels', name: 'Levels', page: 'mixer.html', icon: '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>' },
    { id: 'status', name: 'Status', page: 'status.html', icon: '<path d="M3 12h4l3-8 4 16 3-8h4"/>' },
  ];
  var holder = document.getElementById('showtime-bar');
  var token = location.hash.slice(1);
  try { if (token) localStorage.setItem('kit-remote:token', token); else token = localStorage.getItem('kit-remote:token') || ''; } catch (e) {}
  var view = null, changing = false, modeRevision = 0;

  // A station preference for this browser, independent of the shared OBS mode.
  var profileKey = 'showtime:production-profile';
  function profile() {
    try {
      var value = localStorage.getItem(profileKey);
      if (value === 'venue' || value === 'home') return value;
    } catch (e) {}
    return 'worship';
  }
  function refreshProfile() {
    var value = profile();
    var picker = document.getElementById('production-profile');
    if (picker) picker.value = value;
    var tracks = document.querySelector('.stb a[data-station="tracks"]');
    if (tracks) {
      var hide = value === 'home' && !tracks.hasAttribute('aria-current');
      // WebKit can activate a hidden link if it still owns keyboard focus.
      if (hide && document.activeElement === tracks) tracks.blur();
      tracks.hidden = hide;
    }
    drawOrder(view && view.service || {});
    window.dispatchEvent(new CustomEvent('showtime:profile', { detail: value }));
  }
  window.addEventListener('storage', function (event) {
    if (event.key === profileKey || event.key === null) refreshProfile();
  });
  window.addEventListener('pageshow', refreshProfile);
  document.addEventListener('DOMContentLoaded', function () {
    var picker = document.getElementById('production-profile');
    if (picker) picker.addEventListener('change', function () {
      try { localStorage.setItem(profileKey, picker.value); }
      catch (e) { say('Could not save this profile. Check browser storage.'); }
      refreshProfile();
    });
    refreshProfile();
  });

  function svg(path, size) {
    return '<svg width="' + (size || 18) + '" height="' + (size || 18) + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + path + '</svg>';
  }
  function ask(method, path, body) {
    var headers = { 'X-Kit-Token': token, 'X-Kit-Source': 'page' };
    if (body) headers['Content-Type'] = 'application/json';
    return fetch(path, { method: method, cache: 'no-store', headers: headers, body: body ? JSON.stringify(body) : undefined })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { return { status: r.status, data: d }; }); });
  }

  // Press once to arm, again within ARMED_MS to act. Anything else, or the time running out, disarms.
  function twoPress(button, armedLabel, run) {
    var timer = null, plain = null;
    function disarm() {
      clearTimeout(timer); timer = null;
      button.classList.remove('armed'); button.removeAttribute('data-armed');
      if (plain !== null) { button.innerHTML = plain; plain = null; }
    }
    button.addEventListener('click', function () {
      if (timer) { disarm(); run(); return; }
      var label = typeof armedLabel === 'function' ? armedLabel() : armedLabel;
      if (label === null) { run(); return; }   // nothing to guard this time
      plain = button.innerHTML;
      button.textContent = label;
      button.classList.add('armed'); button.setAttribute('data-armed', 'true');
      timer = setTimeout(disarm, ARMED_MS);
    });
    return disarm;
  }

  var css = [
    '#showtime-bar{font-family:system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif}',
    '.stb{display:flex;flex-wrap:wrap;align-items:center;gap:10px;padding:8px 16px;border-bottom:1px solid #3a4f69;background:#172230;color:#f6efe0}',
    '.stb .brand{font-size:16px;font-weight:600;margin-right:4px;white-space:nowrap}.stb .brand b{color:#6cb6f5;font-weight:600}',
    '.stb nav{display:flex;flex-wrap:wrap;gap:4px}',
    '.stb nav a{display:flex;align-items:center;gap:7px;min-height:40px;padding:0 12px;border-radius:10px;text-decoration:none;font-size:15px;color:#f6efe0;border:1px solid #3a4f69}',
    '.stb nav a[aria-current=page]{background:#2b5383;border-color:#f6efe0;font-weight:700}',
    '.stb nav a:focus-visible,.stb button:focus-visible{outline:2px solid #fff;outline-offset:2px}',
    '.stb .now{flex:1 1 200px;display:flex;flex-direction:column;min-width:0;padding-left:12px;border-left:1px solid #3a4f69}',
    '.stb .now small{font-size:13px;color:#a9b4c2}',
    '.stb .now span{font-size:16px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
    '.stb .now span i{font-style:normal;font-weight:400;color:#a9b4c2}',
    '.stb button{display:flex;align-items:center;gap:6px;min-height:44px;padding:0 14px;border-radius:10px;border:1px solid #7f93ad;background:transparent;color:#f6efe0;font:600 15px system-ui,-apple-system,sans-serif;cursor:pointer}',
    '.stb button.armed{background:#f5b83d;color:#0f1620;border-color:#f5b83d}',
    '.stb #mode{font-family:ui-monospace,"SF Mono",Menlo,monospace;font-size:13px;letter-spacing:.04em;text-transform:uppercase}',
    '.stb #mode.control{background:#163d40;border-color:#66e1bf;color:#a7f3dd}.stb #mode.practice{color:#f5b83d;border-color:#f5b83d}',
    '.stb .stream{display:flex;align-items:center;gap:6px;font:700 13px ui-monospace,"SF Mono",Menlo,monospace;letter-spacing:.04em;padding:5px 9px;border-radius:6px;border:1px solid #7f93ad;color:#a9b4c2}',
    '.stb .stream.on{border-color:#d5353b;color:#fff;background:#d5353b}',
    '.stb .needs{display:inline-flex;align-items:center;justify-content:center;min-width:20px;height:20px;padding:0 6px;border-radius:10px;background:#f5b83d;color:#0f1620;font-size:12px;font-weight:700}',
    '.stb .note{flex-basis:100%;color:#f5b83d;font-size:13px}',
    '.stb [hidden]{display:none!important}',
    // A laptop screen keeps the bar on one row, so a station's own page keeps its height.
    '@media (max-width:1400px){.stb .brand{display:none}.stb{gap:8px;padding:6px 12px}.stb nav a{padding:0 10px}.stb .now{flex-basis:150px}.stb button{padding:0 12px}}',
  ].join('');

  function draw() {
    // Inside another page's frame (the Stage app shows some stations in its tabs) the frame's own page
    // has the bar; this one still reads the state, so the page under it hears "showtime:station".
    if (!holder || window.self !== window.top) return;
    var here = holder.getAttribute('data-station');
    var style = document.createElement('style'); style.textContent = css; document.head.appendChild(style);
    var bar = document.createElement('header');
    bar.className = 'stb';
    bar.setAttribute('role', 'banner');
    var nav = STATIONS.map(function (s) {
      return '<a href="' + s.page + (token ? '#' + token : '') + '"' + (s.id === here ? ' aria-current="page"' : '') + ' data-station="' + s.id + '">'
        + svg(s.icon) + s.name + (s.id === 'status' ? '<span class="needs" id="stb-needs" hidden></span>' : '') + '</a>';
    }).join('');
    bar.innerHTML = '<span class="brand">vibery:<b>SHOWTIME</b></span>'
      + '<nav aria-label="Stations">' + nav + '</nav>'
      + '<div class="now" aria-live="polite"><small id="stb-where">Service order</small><span id="stb-now">Not started</span></div>'
      + '<span class="stream" id="stb-stream" title="Whether OBS is streaming">' + svg('<circle cx="12" cy="12" r="4" fill="currentColor"/>', 12) + '<span>NOT STREAMING</span></span>'
      + '<button type="button" id="mode" disabled>Checking…</button>'
      + '<button type="button" id="stb-safe" title="Put the Safe Scene on air at once">' + svg('<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/>', 16) + 'Safe scene</button>'
      + '<span class="note" id="stb-note" hidden></span>';
    holder.replaceChildren(bar);

    bindMode(document.getElementById('mode'));
    document.getElementById('stb-safe').addEventListener('click', function () {
      ask('POST', '/api/safe', {}).then(function (a) { say(a.status === 200 ? '' : (a.data.error || 'Safe scene did not go up.')); })
        .catch(function () { say('The spine did not answer. Put the safe scene up in OBS.'); });
    });
  }

  function say(text) {
    var n = document.getElementById('stb-note');
    if (!n) return;
    n.hidden = !text; n.textContent = text || '';
  }

  // Replacing a focused mode button sends further repeats to the page. Keep them
  // out of station shortcuts such as Presenter's Space to advance.
  var modeKeys = new Set();
  document.addEventListener('keydown', function (event) {
    if (event.key !== ' ' && event.key !== 'Enter') return;
    if (!event.repeat) {
      if (event.target.id === 'mode') modeKeys.add(event.key);
      else modeKeys.delete(event.key);
    } else if (event.target.id === 'mode' || modeKeys.has(event.key)) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);
  document.addEventListener('keyup', function (event) { modeKeys.delete(event.key); }, true);

  function bindMode(mode) {
    mode.addEventListener('click', function () {
      if (!view || changing) return;
      changing = true;
      mode.disabled = true;
      modeRevision++; // Ignore station polls started before this operator's request.
      var to = view.mode === 'live' ? 'rehearsal' : 'live';
      ask('POST', '/api/station', { command: 'mode', mode: to }).then(function (a) {
        if (a.status === 200) { say(''); apply(a.data); }
        else say(a.data.error || 'The mode did not change.');
      }).catch(function () { say('Cannot confirm the mode. Check the station before switching.'); })
        .finally(function () { changing = false; mode.disabled = false; });
    });
  }

  function drawOrder(s) {
    var where = document.getElementById('stb-where'), now = document.getElementById('stb-now');
    if (where && now) {
      if (s.now) {
        where.textContent = (profile() === 'venue' ? 'Cue · ' : 'Now · ') + s.now.number + ' of ' + s.count;
        now.innerHTML = '';
        now.appendChild(document.createTextNode(s.now.title));
        if (s.next) { var i = document.createElement('i'); i.textContent = ' · next: ' + s.next.title; now.appendChild(i); }
      } else {
        where.textContent = (profile() === 'venue' ? 'Cue list' : profile() === 'home' ? 'Run sheet' : 'Service order') + (s.count ? ' · ' + s.count + ' items' : '');
        now.textContent = s.over ? (profile() === 'worship' ? 'The service is over' : 'The show is over') : s.next ? 'Not started · first: ' + s.next.title : 'Not started';
      }
    }
  }

  function apply(data) {
    var remoteChange = !changing && view && view.mode !== data.mode;
    view = data;
    var mode = document.getElementById('mode');
    if (mode) {
      if (remoteChange) {
        // Cancel any held gesture before reversing what a click will do.
        var fresh = mode.cloneNode(false);
        bindMode(fresh);
        mode.replaceWith(fresh);
        mode = fresh;
      }
      var control = data.mode === 'live';
      mode.textContent = control ? 'OBS control' : 'Practice';
      mode.className = control ? 'control' : 'practice';
      mode.disabled = changing;
      mode.title = (control ? 'Switch to Practice to log panel takes only.' : 'Enable OBS control to send panel takes to OBS.')
        + ' Applies to all stations. Switching modes does not start or stop streaming. Safe scene, Presenter and lighting remain active.';
      mode.setAttribute('aria-label', mode.textContent + '. ' + mode.title);
    }
    drawOrder(data.service || {});
    var stream = document.getElementById('stb-stream');
    if (stream) {
      var on = data.stream && data.stream.streaming;
      stream.className = 'stream' + (on ? ' on' : '');
      stream.lastChild.textContent = !data.stream || !data.stream.known ? 'STREAM UNKNOWN' : on ? 'ON AIR' : 'NOT STREAMING';
    }
    var needs = document.getElementById('stb-needs'), count = (data.needs || []).length;
    if (needs) { needs.hidden = !count; needs.textContent = count; needs.setAttribute('aria-label', count + (count === 1 ? ' thing needs' : ' things need') + ' a person'); }
    window.dispatchEvent(new CustomEvent('showtime:station', { detail: data }));
  }

  function poll() {
    if (!token) return say('This page is not paired. Open it from the address the spine prints.');
    if (changing) return;
    var revision = modeRevision;
    ask('GET', '/api/station').then(function (a) {
      if (revision !== modeRevision) return;
      if (a.status === 401) return say('The pairing token was refused. Open the address the spine prints.');
      if (a.status !== 200) return say(a.data.error || '');
      say(''); apply(a.data);
    }).catch(function () { say('The spine is not answering.'); });
  }

  window.ShowtimeBar = {
    profile: profile,
    twoPress: twoPress,
    view: function () { return view; },
    refresh: poll,
    ask: ask,
  };
  draw();
  poll();
  setInterval(poll, EVERY_MS);
})();
