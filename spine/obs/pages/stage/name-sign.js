// Streamer Kit, Stage look: the name sign. A brass and enamel sign on a hinge, hung from a rod
// that runs off the left of the frame. It swings down and settles when its cue is on
// (state.sign), and swings back up when the cue goes off.
(function () {
  var S = window.Stage;
  S.build.sign = function () {
    var G = new THREE.Group();
    var LW = 7.6, LH = 1.5, AX = -4.7, REST = -0.07, UP = -1.25;
    var arm = new THREE.Group(); arm.position.set(AX, -2.5, 0.29); arm.rotation.y = S.TURN; G.add(arm);
    var sign = new THREE.Group(); arm.add(sign);                       // turns about the hinge line

    // The mount: a rod from beyond the frame edge, two collars, and the hinge on it.
    arm.add(S.rod(-11.2, 0, -0.05, -1.7, 0, -0.05, 0.05));
    [-1, 1].forEach(function (side) { arm.add(S.collar(side * 2.2, 0, -0.05, 'x')); });
    [-1, 1].forEach(function (side) {                                  // two hinge knuckles on a pin
      var k = new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.1, 0.7, 20), S.brass); k.rotation.z = Math.PI / 2; k.position.set(side * (LW / 2 - 1.1), 0, -0.05); k.castShadow = true; sign.add(k);
    });
    var pin = new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.035, LW - 0.6, 12), S.brass); pin.rotation.z = Math.PI / 2; pin.position.z = -0.05; sign.add(pin);

    var cy = -LH / 2 - 0.12;
    var frame = S.slab(LW, LH, 0.26, 0.2, 0.06, S.brass); frame.position.set(0, cy, -0.2); sign.add(frame);
    // The name is made smaller to fit, but not below NAME_FLOOR of its full size (see S.TAG_FLOOR
    // in materials.js): the name measures 12 px tall at full size in a picture 390 px wide, and
    // 5 px at about 0.4 of it. A name too long to share the sign with the handle at that size
    // takes the whole sign and the handle's tag is left off. A name too long even for that is cut
    // and ends with an ellipsis.
    var NAME_FLOOR = 0.5;
    var name = '', handle = '', tagged = false;
    function paint(g, W, H) {
      g.fillStyle = S.GROUND; g.fillRect(0, 0, W, H);
      g.fillStyle = S.CREAM; g.textBaseline = 'middle'; g.textAlign = 'left';
      var px = Math.round(H * 0.6); g.font = '400 ' + px + 'px ' + S.DISPLAY;
      var wide = g.measureText(name).width, shared = W * 0.46, whole = W * 0.9;
      tagged = !!handle && wide * NAME_FLOOR <= shared;
      var room = tagged ? shared : whole, words = name;
      if (wide * NAME_FLOOR > room) words = S.cut(g, name, room / NAME_FLOOR);
      var fit = Math.min(1, room / Math.max(1, g.measureText(words).width));
      g.save(); g.translate(W * 0.045, H * 0.5); g.scale(fit, fit); g.fillText(words, 0, 0); g.restore();
    }
    var faceMat = S.textFace(LW - 0.34, LH - 0.34, paint);
    var face = new THREE.Mesh(new THREE.BoxGeometry(LW - 0.34, LH - 0.34, 0.06), [S.enamel, S.enamel, S.enamel, S.enamel, faceMat, S.enamel]);
    face.position.set(0, cy, 0.09); face.castShadow = true; sign.add(face);
    var tag = S.tag(' ', 3.3, 0.74, 0.62, 800, 0.06); tag.position.set(LW / 2 - 1.95, cy, 0.15); sign.add(tag);
    [[-1, 1], [1, 1], [-1, -1], [1, -1]].forEach(function (c) { S.screw(sign, c[0] * (LW / 2 - 0.2), cy + c[1] * (LH / 2 - 0.2), 0.1); });

    var soft = S.softShadow(LW, LH); soft.position.set(AX + S.SOFT_X, -2.5 + cy + S.SOFT_Y, S.SHEET_Z + 0.01); G.add(soft);

    var swing = UP, vel = 0, target = UP;
    function pose() {
      sign.rotation.x = swing;
      soft.material.opacity = S.SOFT * Math.max(0, 1 - Math.abs(swing - REST) / 1.1);   // the shadow lifts with the sign
    }
    pose();

    return {
      group: G,
      set: function (state, changed, fresh) {
        var draw = fresh;
        if (fresh) { swing = UP; vel = 0; pose(); }
        if (fresh || changed.name || changed.handle) {
          name = state.name; handle = state.handle.toUpperCase();
          faceMat.userData.redraw(paint);
          tag.visible = tagged; if (tagged) tag.userData.engrave(handle);
          draw = true;
        }
        target = state.sign ? REST : UP;
        return draw || Math.abs(swing - target) > 0.002;
      },
      // A hinged sign under gravity, with a stiff stop where it hangs.
      step: function (dt) {
        var steps = 4, h = dt / steps;
        for (var i = 0; i < steps; i++) { vel += (-(swing - target) * 46 - vel * 5.2) * h; swing += vel * h; }
        var busy = Math.abs(vel) > 0.002 || Math.abs(swing - target) > 0.002;
        if (!busy) { swing = target; vel = 0; }
        pose();
        return busy;
      },
      shown: function (out) { out.name = name; out.handle = handle; out.sign = target === REST; }
    };
  };
})();
