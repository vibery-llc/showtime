// Streamer Kit, Stage look: the scene-change shutter. Two brass leaves, each bolted to a pair of
// lifting rods, close over the whole frame from the top and the bottom, hold, and open again.
// The cue is state.shutter: any change to its value runs the shutter once. It is closed from
// 0.42 s to 0.92 s after the cue, which is when to change scene. The window gets a
// "stageshutter" event with detail "closed" and then "open".
(function () {
  var S = window.Stage;
  S.build.shutter = function () {
    var G = new THREE.Group(), Z = 2.4, LW = 21, LH = 5.8, PITCH = 0.58, CLOSE = 0.42, HOLD = 0.5, OPEN = 0.5;
    var AWAY = 4.8 + LH / 2, MET = LH / 2 - 0.15;                       // a leaf's centre when open, and when shut
    function leaf(dir) {                                               // dir 1 is the upper leaf
      var g = new THREE.Group(); g.position.z = Z + (dir > 0 ? 0.08 : 0);
      var plate = S.slab(LW, LH, 0.1, 0.1, 0.03, S.brass); plate.position.z = -0.1; g.add(plate);
      // The slats: ten convex ribs across the leaf, so each one catches the light along its own line.
      var ribs = new THREE.PlaneGeometry(LW - 0.1, LH - 0.1, 1, Math.round(LH / PITCH) * 8), at = ribs.attributes.position;
      for (var i = 0; i < at.count; i++) at.setZ(i, 0.06 * Math.abs(Math.sin(Math.PI * (at.getY(i) + LH / 2) / PITCH)));
      ribs.computeVertexNormals();
      var slats = new THREE.Mesh(ribs, S.brass); slats.position.z = 0.031; slats.receiveShadow = true; g.add(slats);
      var edge = new THREE.Mesh(new THREE.BoxGeometry(LW, 0.22, 0.14), S.brass); edge.position.set(0, -dir * (LH / 2 - 0.11), 0.07); edge.castShadow = true; g.add(edge);
      [-6.2, 6.2].forEach(function (x) {                                // the lifting rods and their clamps
        g.add(S.rod(x, -dir * (LH / 2 - 0.5), 0.17, x, dir * (LH / 2 + 3), 0.17, 0.07));
        [0.7, 2.6, 4.5].forEach(function (up) { g.add(S.collar(x, -dir * (LH / 2 - up), 0.17, 'y')); });
      });
      for (var x = -9; x <= 9; x += 3) S.screw(g, x, -dir * (LH / 2 - 0.11), 0.15);
      var soft = S.softShadow(LW, LH); soft.position.set(0, -dir * 0.5, S.SHEET_Z + 0.01 - g.position.z); g.add(soft);
      G.add(g); return g;
    }
    var upper = leaf(1), lower = leaf(-1);
    var cue = null, t = -1, phase = 'open';
    function pose(gap) { upper.position.y = MET + gap; lower.position.y = -MET - gap; }
    function tell(what) { phase = what; if (what === 'closed' || what === 'open') window.dispatchEvent(new CustomEvent('stageshutter', { detail: what })); }
    pose(AWAY - MET); upper.visible = lower.visible = false;

    return {
      group: G,
      set: function (state, changed, fresh) {
        if (fresh) { cue = state.shutter; return true; }                // the value it starts with is not a cue
        if (state.shutter === cue) return false;
        cue = state.shutter;
        if (t < 0) { t = 0; phase = 'closing'; upper.visible = lower.visible = true; }
        return true;
      },
      step: function (dt) {
        if (t < 0) return false;
        t += dt;
        var travel = AWAY - MET, gap;
        if (t < CLOSE) { var k = t / CLOSE; gap = travel * (1 - k * k); }                     // the leaves fall shut, fastest as they meet
        else if (t < CLOSE + HOLD) {
          if (phase !== 'closed') tell('closed');
          var s = t - CLOSE; gap = 0.1 * Math.exp(-s * 13) * Math.abs(Math.sin(s * 30));      // and rattle once against each other
        } else if (t < CLOSE + HOLD + OPEN) {
          phase = 'opening';
          var o = (t - CLOSE - HOLD) / OPEN; gap = travel * o * o * (3 - 2 * o);
        } else {
          t = -1; pose(travel); upper.visible = lower.visible = false; tell('open');
          return false;
        }
        pose(gap);
        return true;
      },
      shown: function (out) { out.shutter = phase; }
    };
  };
})();
