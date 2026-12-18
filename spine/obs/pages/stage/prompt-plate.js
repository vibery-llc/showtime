// Streamer Kit, Stage look: the prompt plate. The discussion question on an enamel plate, carried
// on two rods that run off the right of the frame. It slides in while its cue is on
// (state.prompt) and out when the cue goes off. When the question changes it slides out, the
// words change out of sight, and it slides back in.
(function () {
  var S = window.Stage;
  S.build.prompt = function () {
    var G = new THREE.Group();
    var PW = 6.4, PH = 2.0, X = 5.2, Y = -3.1, OUT = 7.6;
    var arm = new THREE.Group(); arm.position.set(X, Y, 0.34); arm.rotation.set(-0.05, -S.TURN, 0); G.add(arm);
    var slide = new THREE.Group(); arm.add(slide);

    // The mount: two rods from beyond the frame edge, clamped behind the plate.
    [0.5, -0.5].forEach(function (y) {
      slide.add(S.rod(1, y, -0.13, 13, y, -0.13, 0.05));
      slide.add(S.collar(PW / 2 + 0.16, y, -0.13, 'x'));
    });
    var plate = S.slab(PW, PH, 0.24, 0.2, 0.06, S.brass); plate.position.z = -0.2; slide.add(plate);
    var FW = PW - 0.34, FH = PH - 0.34, question = '';
    function paint(g, W, H) {
      g.fillStyle = S.GROUND; g.fillRect(0, 0, W, H);
      g.fillStyle = S.CREAM; g.textBaseline = 'middle'; g.textAlign = 'left';
      // The largest type that fits the plate, as many lines as fit its height, down to FLOOR of
      // the plate's height. FLOOR is the smallest size whose words still measure 5 px tall in a
      // picture 390 px wide (see S.TAG_FLOOR in materials.js): 0.34 measures 9 px there and 0.16
      // measures 5. At FLOOR there is room for four lines; words beyond them are cut and the last
      // line ends with an ellipsis.
      var FLOOR = 0.18, room = W * 0.9;
      var words = question.split(/\s+/).filter(Boolean), lines = [], px = 0, size = 0.34;
      function wrap() {
        lines = []; var row = '';
        words.forEach(function (word) {
          if (g.measureText(word).width > room) word = S.cut(g, word, room);            // one word longer than a line
          var next = row ? row + ' ' + word : word;
          if (row && g.measureText(next).width > room) { lines.push(row); row = word; } else row = next;
        });
        if (row) lines.push(row);
      }
      for (; ; size -= 0.02) {
        if (size < FLOOR) size = FLOOR;
        px = Math.round(H * size); g.font = '400 ' + px + 'px ' + S.DISPLAY;
        wrap();
        var widest = Math.max.apply(null, lines.map(function (l) { return g.measureText(l).width; }).concat(0));
        if ((lines.length * px * 1.12 <= H * 0.82 && widest <= room) || size === FLOOR) break;
      }
      var most = Math.max(1, Math.floor(H * 0.82 / (px * 1.12)));
      if (lines.length > most) {
        lines = lines.slice(0, most);
        lines[most - 1] = S.cut(g, lines[most - 1] + '\u2026', room);
      }
      var top = H * 0.54 - (lines.length - 1) * px * 1.12 / 2;
      lines.forEach(function (l, i) { g.fillText(l, W * 0.05, top + i * px * 1.12); });
    }
    var faceMat = S.textFace(FW, FH, paint);
    var face = new THREE.Mesh(new THREE.BoxGeometry(FW, FH, 0.06), [S.enamel, S.enamel, S.enamel, S.enamel, faceMat, S.enamel]);
    face.position.z = 0.045; face.castShadow = true; slide.add(face);
    var tag = S.tag('QUESTION', 2.9, 0.6, 0.8, 800, 0.08); tag.position.set(-PW / 2 + 1.6, PH / 2 + 0.12, 0.11); slide.add(tag);
    [[-1, -1], [1, -1]].forEach(function (c) { S.screw(slide, c[0] * (PW / 2 - 0.17), c[1] * (PH / 2 - 0.17), 0.075); });

    var soft = S.softShadow(PW, PH); soft.position.set(X + S.SOFT_X, Y + S.SOFT_Y, S.SHEET_Z + 0.01); G.add(soft);

    var x = OUT, vel = 0, want = false, wanted = '', landed = false;
    function pose() { slide.position.x = x; soft.position.x = X + S.SOFT_X + x; }
    function words() { question = wanted; faceMat.userData.redraw(paint); }
    pose();

    return {
      group: G,
      set: function (state, changed, fresh) {
        if (fresh) { x = OUT; vel = 0; pose(); }
        want = !!state.prompt; wanted = state.question;
        if (x >= OUT - 0.01 && wanted !== question) words();
        return fresh || changed.question || Math.abs(x - (want ? 0 : OUT)) > 0.002;
      },
      // The plate on its rods: a spring with enough drag to stop in one small overshoot.
      step: function (dt) {
        var target = want && wanted === question ? 0 : OUT;       // out first if the words are stale
        var steps = 4, h = dt / steps;
        for (var i = 0; i < steps; i++) { vel += (-(x - target) * 90 - vel * 15) * h; x += vel * h; }
        var busy = Math.abs(vel) > 0.004 || Math.abs(x - target) > 0.004;
        if (!busy) { x = target; vel = 0; }
        if (target === OUT && x >= OUT - 0.05 && wanted !== question) { words(); busy = busy || want; }
        pose();
        return busy;
      },
      shown: function (out) { out.question = wanted; out.prompt = want; },
      // In place and showing the question it was given: only then is the question on screen.
      // The spring passes the resting place by about 0.1 and comes back, so once the plate has
      // reached it, it counts as in until it is sent away or its words change.
      onScreen: function () {
        if (!want || wanted !== question) landed = false;
        else if (Math.abs(x) < 0.05) landed = true;
        return landed;
      }
    };
  };
})();
