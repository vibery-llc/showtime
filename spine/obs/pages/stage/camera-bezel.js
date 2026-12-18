// Streamer Kit, Stage look: the camera bezel. A brass frame around the camera window, carried
// on two rods that run off the nearer side of the frame. state.bezel is the window it surrounds,
// in pixels of the 1920 x 1080 frame: { x, y, w, h }, for example the Gameplay scene's camera
// at { x: 1376, y: 748, w: 448, h: 252 }. Moving it is a cut: it is drawn once in its new place.
(function () {
  var S = window.Stage;
  S.build.bezel = function () {
    var G = new THREE.Group(), Z = -0.06, BAND = 0.22, LAP = 0.05, parts = [], rect = null;
    function clear() {
      parts.forEach(function (m) {
        G.remove(m);
        m.traverse(function (o) { if (o.geometry) o.geometry.dispose(); });
        if (m.material && m.material.map) { m.material.map.dispose(); m.material.dispose(); }
      });
      parts = [];
    }
    function make(r) {
      clear(); rect = r;
      // The frame stands a little in front of the video, so it is drawn that much smaller to
      // line up with the window behind it.
      var near = 1 - Z / S.camera.position.z;
      var c = S.at(r.x + r.w / 2, r.y + r.h / 2), w = r.w * S.unit * near, h = r.h * S.unit * near;
      var side = c.x >= 0 ? 1 : -1;                                    // the nearer side of the frame
      var frame = new THREE.Group(); frame.position.set(c.x * near, c.y * near, Z); frame.rotation.y = -side * 0.03; G.add(frame); parts.push(frame);
      var shape = S.roundedShape(w + BAND * 2 - 0.08, h + BAND * 2 - 0.08, 0.2);
      shape.holes.push(S.roundedShape(w - LAP * 2 + 0.08, h - LAP * 2 + 0.08, 0.06));
      var ring = new THREE.Mesh(new THREE.ExtrudeGeometry(shape, { depth: 0.12, bevelEnabled: true, bevelThickness: 0.04, bevelSize: 0.04, bevelSegments: 4, curveSegments: 16 }), S.brass);
      ring.position.z = -0.12; ring.castShadow = ring.receiveShadow = true; frame.add(ring);
      [[-1, 1], [1, 1], [-1, -1], [1, -1]].forEach(function (k) { S.screw(frame, k[0] * (w / 2 + BAND / 2 - 0.02), k[1] * (h / 2 + BAND / 2 - 0.02), 0.05); });
      // The mount: two rods to beyond the frame edge, clamped at the bezel's outer side.
      [0.3, -0.3].forEach(function (f) {
        var y = f * h, from = side * (w / 2 + BAND * 0.5), to = side * (w / 2 + 12);
        frame.add(S.rod(from, y, -0.06, to, y, -0.06, 0.05));
        frame.add(S.collar(side * (w / 2 + BAND + 0.14), y, -0.06, 'x'));
      });
      var soft = S.softShadow(w + BAND * 2, h + BAND * 2, BAND + LAP); soft.position.set(c.x + S.SOFT_X, c.y + S.SOFT_Y, S.SHEET_Z + 0.01); G.add(soft); parts.push(soft);
    }
    return {
      group: G,
      set: function (state, changed, fresh) {
        if (fresh || changed.bezel) { make(state.bezel); return true; }
        return false;
      },
      step: function () { return false; },
      shown: function (out) { out.bezel = rect; }
    };
  };
})();
