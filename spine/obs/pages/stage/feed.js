// Streamer Kit, Stage look: the plan, live. While the kit's own server (tools/remote.py) is
// running on this computer, a Stage page opened from a file, as OBS opens it, takes what it
// shows from the show file's plan. The server follows the scene OBS has on Program and sends:
//
//   name, handle   profile.host and profile.handle           -> the name sign
//   now, next      the part on air and the one after it      -> the run sheet strip
//   ends           when the part on air runs out             -> the part clock, counting down
//   question       the part's question, if it has one        -> the prompt plate, in while there is one
//   scene, since   the scene on Program and when it got there
//
// ?scene=Host tells the page which scene it sits in. With it, the tally lamp is red while that
// scene is on Program, and the shutter runs once when the scene comes on Program.
//
// With no server, or with ?feed=off, the address decides, as stage/overlay.js describes. When
// the feed ends or is refused the page keeps what it shows, reads media/server.js again a few
// seconds later and listens again, the same as kit.js does for the flat pages.
(function () {
  var S = window.Stage, q = S.query, api = window.StageOverlay;
  var scene = q.get('scene'), FRESH = 3000, cue = null;

  // What the server sent, as a change to the overlay's state. A value the feed gave before and
  // does not give now (the plan, or the whole show, was removed) goes back to what the address
  // set, so the page does not keep showing a part that is no longer in the show.
  var given = {}, KEPT = ['name', 'handle', 'now', 'next', 'question', 'prompt', 'left', 'run'];
  function take(sent) {
    var patch = {}, onAir = !!scene && sent.scene === scene;
    ['name', 'handle', 'now', 'next'].forEach(function (key) { if (typeof sent[key] === 'string') patch[key] = sent[key]; });
    if (typeof sent.question === 'string') {
      if (sent.question) patch.question = sent.question;
      patch.prompt = !!sent.question;
    }
    if ('ends' in sent) {
      // The server is on this computer, so its clock is this page's clock.
      patch.left = sent.ends ? Math.max(0, Math.ceil((sent.ends - Date.now()) / 1000)) : 0;
      patch.run = patch.left > 0;
    }
    KEPT.forEach(function (key) {
      if (key in patch) given[key] = true;
      else if (given[key]) { patch[key] = S.initial[key]; delete given[key]; }
    });
    if (scene) patch.live = onAir;
    // The scene has just come on Program: run the shutter once. A page that is reloaded later
    // in the same scene does not run it again.
    if (onAir && sent.since !== cue) {
      if (Date.now() - sent.since < FRESH) patch.shutter = String(sent.since);
      cue = sent.since;
    }
    api.apply(patch);
  }

  if (location.protocol === 'file:' && window.EventSource && q.get('feed') !== 'off') {
    var again = function () { setTimeout(listen, 3000); };
    var listen = function () {
      var found = document.createElement('script');
      window.KIT_SERVER = null;
      found.src = 'media/server.js?' + Date.now();
      found.onload = found.onerror = function () {
        found.remove();
        var server = window.KIT_SERVER || {};
        if (!Number(server.port) || typeof server.pass !== 'string') { again(); return; }
        var feed = new EventSource('http://127.0.0.1:' + Number(server.port) + '/api/events?stage=1&pass=' + encodeURIComponent(server.pass));
        feed.addEventListener('stage', function (event) {
          var sent = null;
          try { sent = JSON.parse(event.data); } catch (e) { console.warn('Stage: the server sent a plan that could not be read.', e); }
          if (sent && typeof sent === 'object') take(sent);
        });
        // A restarted server has a new pass and perhaps a new port, so start over from server.js.
        feed.onerror = function () { feed.close(); again(); };
      };
      document.head.appendChild(found);
    };
    if (api.ready) listen(); else window.addEventListener('stageready', listen);
  }
})();
