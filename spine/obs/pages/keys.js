// Streamer Kit: the key grid, the kit's keys in a browser. The Stage app (stage.html) draws it on
// its Keys tab; this file is the one place the grid is written. tools/remote.py serves it and is
// the only thing it talks to. That program holds the connection to OBS; this script never sees the
// OBS password. It has the Stream Deck's keys (stream-deck/keys.json) plus Screen Share: scenes,
// overlays, Take and mic mute. A show file's own scene and overlay keys come after them, and a
// mute key for each audio input the show file names. The keys are laid out in the pages of
// stream-deck/pages.json, the same pages the Stream Deck has, one under another with a bar at the
// top that jumps to each. It has no key that starts or stops a stream or a recording.
//
// KitKeys(page) takes what the page gives it:
//   pages, jump, note   the elements the pages of keys, the bar that jumps to each, and the line
//                       for a press that failed are drawn in
//   token()             the pairing token the page holds now
//   showing()           whether the grid is on screen; it draws OBS's state only while it is
//   status(text, on)    writes what OBS is doing; on is true while OBS is connected
//   unpaired()          the remote refused the token
// and gives back open(), to call each time the grid comes on screen, and stop(). It does not ask
// for OBS's state: the page asks for the run once a second, and that answer says what OBS is doing.
// The page calls mark() as it asks, and state(mark, obs, revision) with the answer.
window.KitKeys = function (page) {
  // With no pages from the remote, the keys go in these three groups by what they do.
  var GROUPS = [{ id: 'scenes', title: 'Scenes', does: ['scene'] }, { id: 'overlays', title: 'Overlays', does: ['overlay'] }, { id: 'actions', title: 'Mic and Take', does: ['mic', 'input', 'take'] }];
  var buttons = [];      // one per key on a page; a key that is on two pages has two
  var latest = 0;        // only the newest answer is drawn
  var pressing = false, noteTimer = null, opened = false;
  var shown = null;      // the state the buttons were last drawn from
  // The remote names its key list with a revision, sent in the X-Kit-Keys header of the keys, the
  // run and a press. When the run's differs from the one these buttons were built from, the
  // show file's keys have changed, and the keys are loaded again.
  var revision = null, reloading = false;
  // A session is one pairing. It goes up when the page loses its pairing. A request belongs to the
  // session it started in: once that has passed, its answer is not drawn and its ending does not
  // touch pressing.
  var session = 0;
  var waiting = [];      // one function per request still waiting for its answer; calling it cancels the request
  function newSession() {
    session++;
    latest++;
    pressing = reloading = false;
    waiting.splice(0).forEach(function (cancel) { cancel(); });
  }

  function note(text) {
    page.note.textContent = text || '';
    clearTimeout(noteTimer);
    if (text) noteTimer = setTimeout(function () { page.note.textContent = ''; }, 5000);
  }
  function unpaired() {
    newSession();
    page.unpaired();
  }

  // Every call carries the token in a header. The answer is { status, data }.
  // With a limit (milliseconds), the call fails with { timedOut: true } if the whole answer, body
  // included, is not here by then. A timer decides that, so it holds in a browser that cannot
  // cancel a request; where it can, the request is cancelled too. An answer that comes later is ignored.
  function ask(method, path, body, limit) {
    var stop = typeof AbortController === 'function' ? new AbortController() : null;
    return new Promise(function (resolve, reject) {
      var over = false, timer = null;
      function cancel() { if (stop) stop.abort(); }
      function end(settle, value) {
        if (over) return;
        over = true;
        clearTimeout(timer);
        if (waiting.indexOf(cancel) >= 0) waiting.splice(waiting.indexOf(cancel), 1);
        settle(value);
      }
      waiting.push(cancel);
      if (limit) timer = setTimeout(function () { end(reject, { timedOut: true }); cancel(); }, limit);
      fetch(path, {
        method: method, cache: 'no-store', signal: stop ? stop.signal : undefined,
        headers: body ? { 'X-Kit-Token': page.token(), 'Content-Type': 'application/json' } : { 'X-Kit-Token': page.token() },
        body: body ? JSON.stringify(body) : undefined,
      }).then(function (response) {
        // A body that does not arrive is a failure. A body that arrives and is not JSON is an empty answer.
        return response.text().then(function (text) {
          var data = {};
          try { data = JSON.parse(text); } catch (e) {}
          end(resolve, { status: response.status, data: data && typeof data === 'object' ? data : {}, keys: response.headers.get('X-Kit-Keys') });
        });
      }).catch(function (error) { end(reject, error); });
    });
  }
  function unreachable() {
    draw(null);
    page.status('Cannot reach the computer. Check that the remote is still running there and that this device is on the same Wi-Fi.', false);
  }

  // ---- Drawing ----
  function mark(button, name, on, tag) {
    button.classList.toggle(name, !!on);
    if (on) button.querySelector('.tag').textContent = tag;
  }
  function draw(state) {
    shown = state;
    var on = !!(state && state.connected);
    buttons.forEach(function (button) {
      var does = button.dataset.does, target = button.dataset.target;
      button.querySelector('.tag').textContent = '';
      button.removeAttribute('aria-current');
      if (does === 'scene') {
        button.disabled = !on || state.scenes.indexOf(target) < 0;
        mark(button, 'preview', on && state.preview === target && state.live !== target, 'Preview');
        mark(button, 'live', on && state.live === target, 'On air');
        if (on && state.live === target) button.setAttribute('aria-current', 'true');
      } else if (does === 'overlay') {
        var showing = on ? state.overlays[target] : null;
        button.disabled = showing !== true && showing !== false;
        // "On" and not "Showing": the overlay is switched on, and it is seen only on scenes that include the overlays.
        mark(button, 'showing', showing === true, 'On');
        button.setAttribute('aria-pressed', String(showing === true));
      } else if (does === 'mic') {
        var muted = on ? state.mic.muted : null;
        button.querySelector('.name').textContent = (on && state.mic.name) || '';
        button.disabled = muted !== true && muted !== false;
        mark(button, 'muted', muted === true, 'Muted');
        button.setAttribute('aria-pressed', String(muted === true));
      } else if (does === 'input') {
        // null: this OBS has no input of that name, so the key is off.
        var quiet = on && state.inputs ? state.inputs[target] : null;
        button.disabled = quiet !== true && quiet !== false;
        mark(button, 'muted', quiet === true, 'Muted');
        button.setAttribute('aria-pressed', String(quiet === true));
      } else if (does === 'take') {
        // Take sends Preview to Program, so it is only there with Studio Mode on.
        button.hidden = !on || !state.studio;
        button.disabled = !on;
      }
    });
    if (!state) return;
    if (on) page.status('Connected to OBS. On air: ' + state.live + '.' + (state.studio ? ' Preview: ' + state.preview + '.' : ''), true);
    else if (state.reason === 'failed') page.status('OBS is open but cannot say what it is showing yet. It may still be starting. The remote keeps asking.', false);
    else if (state.reason === 'password') page.status('Not connected to OBS. OBS refused the password. On the computer, close OBS, run Install Streamer Kit again, then restart the remote.', false);
    else page.status('Not connected to OBS. Open OBS on the computer. The remote connects by itself.', false);
  }

  // ---- Keys ----
  // A press with no answer after six seconds is given up, so one lost press cannot hold up the
  // rest. It is not sent again: OBS may have done it already. The page's next look at the run draws what OBS shows.
  // The press says what this button shows it does. If the show file has since given the key's id to
  // something else, the remote does nothing and says the keys changed, and the keys are loaded again.
  function press(button) {
    if (pressing) return;
    pressing = true;
    var mine = ++latest, from = session;
    var asked = { key: button.dataset.key, does: button.dataset.does };
    if (button.dataset.target) asked.target = button.dataset.target;
    ask('POST', '/api/press', asked, 6000).then(function (r) {
      if (from !== session) return;
      if (r.status === 401) return unpaired();
      if (r.status === 409 && r.data.changed) return reload('The keys have changed, so that press was not done. Look at the key and press it again.');
      if (r.status === 200) { note(''); if (mine === latest) draw(r.data.state); }
      else if (r.status === 503) { if (mine === latest) draw({ connected: false, reason: r.data.reason }); }
      else note(r.data.error || 'That key did nothing.');
    }).catch(function (error) {
      if (from !== session) return;
      if (error && error.timedOut) note('The computer did not answer. That key may or may not have been applied.');
      else unreachable();
    }).then(function () {
      if (from === session) pressing = false;
    });
  }
  // The keys of one page, in its order. The remote has already worked out which keys each page
  // holds (stream-deck/pages.json, and any key no page names), and sends their ids.
  function keysOf(shown, keys) {
    var found = [];
    shown.keys.forEach(function (id) {
      var k = keys.filter(function (x) { return x.key === id; })[0];
      if (k) found.push(k);
    });
    return found;
  }
  // Each page of keys is a title and a grid. Their ids start with "page-", so a page of any name
  // cannot take an id the Stage app already uses.
  function build(keys, pages) {
    var scrolled = window.pageYOffset;  // the keys can change mid-show; the page stays where it was
    buttons = [];
    page.pages.textContent = '';
    page.jump.textContent = '';
    var sections = pages && pages.length
      ? pages.map(function (shown) { return { id: shown.id, title: shown.title, keys: keysOf(shown, keys) }; })
      : GROUPS.map(function (group) { return { id: group.id, title: group.title, keys: keys.filter(function (k) { return group.does.indexOf(k.does) >= 0; }) }; });
    sections = sections.filter(function (section) { return section.keys.length; });
    sections.forEach(function (section) {
      var title = document.createElement('h2');
      title.id = 'page-' + section.id + '-title';
      title.textContent = section.title;
      title.tabIndex = -1;  // so the bar can move focus here, and the next Tab goes to this page's first key
      var grid = document.createElement('div');
      grid.className = 'grid';
      grid.id = 'page-' + section.id;
      grid.setAttribute('role', 'group');
      grid.setAttribute('aria-labelledby', title.id);
      page.pages.appendChild(title);
      page.pages.appendChild(grid);
      section.keys.forEach(function (k) { grid.appendChild(keyButton(k)); });
      var jump = document.createElement('button');
      jump.type = 'button';
      jump.textContent = section.title;
      jump.onclick = function () {
        title.style.scrollMarginTop = (page.jump.parentNode.offsetHeight + 8) + 'px';  // clear of all that stays at the top with the bar, however many lines it takes
        title.scrollIntoView({ block: 'start' });
        title.focus({ preventScroll: true });
      };
      page.jump.appendChild(jump);
    });
    page.jump.hidden = !(pages && pages.length) || sections.length < 2;
    window.scrollTo(0, scrolled);
  }
  function keyButton(k) {
    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'key' + (k.does === 'take' ? ' take' : '');
    button.dataset.key = k.key;
    button.dataset.does = k.does;
    if (k.target) button.dataset.target = k.target;
    button.disabled = true;
    button.hidden = k.does === 'take';
    var label = document.createElement('span');
    label.className = 'label';
    label.textContent = k.title;
    var tag = document.createElement('span');
    tag.className = 'tag';
    button.appendChild(label);
    if (k.does === 'mic') {
      var name = document.createElement('span');
      name.className = 'name';
      button.appendChild(name);
    }
    button.appendChild(tag);
    button.onclick = function () { press(button); };
    buttons.push(button);
    return button;
  }

  // Loads the keys again and builds the buttons from them, without loading the page again. The
  // buttons stay as they are if the answer does not come. New buttons are drawn from the state the
  // old ones showed.
  function reload(message) {
    if (reloading) return;
    reloading = true;
    var from = session;
    ask('GET', '/api/keys', null, 4000).then(function (r) {
      if (from !== session) return;
      if (r.status === 401) return unpaired();
      if (r.status !== 200) return;
      build(r.data.keys, r.data.pages);
      revision = r.keys;
      draw(shown);
      if (message) note(message);
    }).catch(function () {}).then(function () {
      if (from === session) reloading = false;
    });
  }

  // Loads the keys with the token the page holds now. They are drawn from the state the page has
  // given by then, if it has given one.
  function start() {
    var from = session;
    ask('GET', '/api/keys').then(function (r) {
      if (from !== session) return;
      if (r.status !== 200) return unpaired();
      build(r.data.keys, r.data.pages);
      revision = r.keys;
      draw(shown);
    }).catch(function () {
      if (from !== session) return;
      // A token that cannot go in a header is not one the remote made.
      if (/[^\x21-\x7e]/.test(page.token())) return unpaired();
      unreachable();
      setTimeout(function () { if (from === session) start(); }, 2000);
    });
  }

  return {
    // The grid has come on screen: the first time, the keys are loaded.
    open: function () {
      if (opened) return;
      opened = true;
      start();
    },
    // The page lost its pairing: what is waiting is cancelled and nothing more is asked for.
    stop: newSession,
    // The page is about to ask for the run. The answer is given to state with what this gives
    // back. It gives null while a key press waits for its answer: the page asks for nothing then,
    // so the press does not wait behind a look at OBS.
    mark: function () { return pressing ? null : latest; },
    // What OBS is doing, from the run's answer, with the revision of the keys that answer carried.
    // obs is null when the computer did not answer. It is drawn only if no key has been pressed
    // since mark was taken: an answer from before a press may show OBS as it was before it.
    state: function (mark, obs, listed) {
      if (mark !== latest || !page.showing()) return;
      if (!obs) return unreachable();
      draw(obs);
      if (listed && revision && listed !== revision) reload('The show\'s keys have changed.');
    },
  };
};
