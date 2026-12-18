// Streamer Kit, Stage look: the tally lamp and the part clock. The lamp is red while state.live
// is true and dark when it is not. The clock shows the time left in the part on number-only
// drums, with a fixed colon. With state.run it counts down by itself, one flap a second, from
// state.left; without it, it shows state.left and waits to be told the next value.
(function () {
  var S = window.Stage;
  S.build.tally = function () {
    var G = new THREE.Group();
    var K = 1.1, X = -7.13, Y = 4.0, PW = 5.55, PX = 1.625, RED = 0xff3526, DARK = 0x3a1410;
    var tally = new THREE.Group(); tally.position.set(X, Y, 0.38); tally.rotation.set(0.05, S.TURN, 0); tally.scale.setScalar(K); G.add(tally);
    var base = S.slab(PW, 0.98, 0.22, 0.2, 0.06, S.brass); base.position.set(PX, 0, -0.2); tally.add(base);
    // The clock: its drums, colon and LEFT label. With no time to show (none left and not running)
    // it is not drawn, and a shorter plate carries the lamp alone.
    var clock = new THREE.Group(); tally.add(clock);
    var SW = 2.3, SX = -1.15 + SW / 2;                               // the short plate: from the lamp end to past the LIVE label
    var short = S.slab(SW, 0.98, 0.22, 0.2, 0.06, S.brass); short.position.set(SX, 0, -0.2); tally.add(short);
    var tMin = new S.Row(clock, 2, 0.3, 0.5, 0.03, 0, S.CREAM, '0123456789', 2.905), tSec = new S.Row(clock, 2, 0.3, 0.5, 0.03, 0, S.CREAM, '0123456789', 3.745);
    var dot = new THREE.CylinderGeometry(0.04, 0.04, 0.04, 16), dotMat = new THREE.MeshStandardMaterial({ color: S.CREAM, roughness: 0.5 });
    [0.1, -0.1].forEach(function (dy) {                              // the colon is fixed to the plate; it never flaps
      var d = new THREE.Mesh(dot, dotMat); d.rotation.x = Math.PI / 2; d.position.set(3.325, dy, 0.16); clock.add(d);
    });
    var leftTag = S.tag('LEFT', 1.34, 0.54, 0.8, 800, 0.08, 0.04); leftTag.position.set(1.69, 0, 0.08); clock.add(leftTag);
    var lamp = new THREE.Mesh(new THREE.SphereGeometry(0.17, 32, 24, 0, Math.PI * 2, 0, Math.PI / 2), new THREE.MeshPhysicalMaterial({ color: DARK, emissive: DARK, emissiveIntensity: 0.2, roughness: 0.15 }));
    lamp.rotation.x = Math.PI / 2; lamp.position.set(-0.72, 0, 0.07); tally.add(lamp);
    var bezel = new THREE.Mesh(new THREE.TorusGeometry(0.19, 0.035, 16, 48), S.brass); bezel.position.copy(lamp.position); tally.add(bezel);
    var liveTag = S.tag('LIVE', 1.34, 0.54, 0.8, 800, 0.08, 0.04); liveTag.position.set(0.25, 0, 0.08); tally.add(liveTag);
    var glow = new THREE.Sprite(new THREE.SpriteMaterial({ map: S.canvasTex(128, 128, function (g) { var r = g.createRadialGradient(64, 64, 0, 64, 64, 64); r.addColorStop(0, 'rgba(255,80,60,0.9)'); r.addColorStop(1, 'rgba(255,60,40,0)'); g.fillStyle = r; g.fillRect(0, 0, 128, 128); }), blending: THREE.AdditiveBlending, depthWrite: false, transparent: true }));
    glow.scale.set(1.3, 1.3, 1); glow.position.set(-0.72, 0, 0.25); tally.add(glow);
    var light = new THREE.PointLight(RED, 0, 3, 2); light.position.set(-0.72, 0, 0.5); tally.add(light);

    // The mount: two rods down from above the frame, each clamped behind the plate's top edge.
    // Moved to the bottom of the frame, it stands on two rods that come up from below instead.
    var above = new THREE.Group(), below = new THREE.Group(); below.visible = false; tally.add(above, below);
    // The second rod of each pair is under the clock, and goes with it.
    var far = [];
    [[above, 1], [below, -1]].forEach(function (mount) {
      [0.4, 2.85].forEach(function (x) {
        var into = mount[0];
        if (x > 2) { into = new THREE.Group(); mount[0].add(into); far.push(into); }
        into.add(S.rod(x, mount[1] * 0.1, -0.13, x, mount[1] * 2.4, -0.13, 0.05));
        into.add(S.collar(x, mount[1] * (0.49 + 0.16), -0.13, 'y'));
      });
    });

    var soft = S.softShadow(PW * K, 0.98 * K); soft.position.set(X + PX * K + S.SOFT_X, Y + S.SOFT_Y, S.SHEET_Z + 0.01); G.add(soft);
    var shortSoft = S.softShadow(SW * K, 0.98 * K); shortSoft.position.set(X + SX * K + S.SOFT_X, Y + S.SOFT_Y, S.SHEET_Z + 0.01); G.add(shortSoft);
    // Shows the clock or leaves it out. True if that changed.
    function clockOn(on) {
      if (clock.visible === on && base.visible === on && short.visible !== on) return false;
      clock.visible = base.visible = soft.visible = on;
      short.visible = shortSoft.visible = !on;
      far.forEach(function (g) { g.visible = on; });
      return true;
    }

    var live = null, timer = null, endAt = 0, state = null;
    function two(n) { return (n < 10 ? '0' : '') + n; }
    // The drums have two digits for minutes. With more than 99:59 left they hold at 99:59, and
    // the clock keeps the real time, so they count on from 99:58 when that much is left.
    function drums(seconds, spin, stagger) {
      seconds = Math.min(seconds, 5999);
      var a = tMin.show(two(Math.floor(seconds / 60)), spin, stagger), b = tSec.show(two(seconds % 60), spin, stagger);
      return a || b;
    }
    function lampTo(on) {
      live = on;
      lamp.material.color.setHex(on ? RED : DARK); lamp.material.emissive.setHex(on ? RED : DARK); lamp.material.emissiveIntensity = on ? 2.6 : 0.2;
      glow.visible = on; light.intensity = on ? 0.9 : 0;
    }
    // One tick a second while the clock runs. Each tick turns the drums and asks for frames.
    function tick() {
      timer = null;
      if (!state || !state.run) return;
      var left = Math.max(0, Math.ceil((endAt - Date.now()) / 1000));
      // A tick draws when the drums turn, or to try again after a frame that failed (S.failed).
      if (left !== state.left) { state.left = left; if ((drums(left, 0, 0) || S.failed) && G.visible) S.wake(); }
      schedule();
    }
    function schedule() {
      clearTimeout(timer); timer = null;
      if (!state || !state.run || state.left <= 0) return;
      timer = setTimeout(tick, Math.max(20, endAt - (state.left - 1) * 1000 - Date.now()));
    }

    return {
      group: G,
      hang: function (down) { below.visible = down > 300; above.visible = !below.visible; },
      set: function (now, changed, fresh, asked) {
        state = now;
        var draw = fresh;
        if (fresh || changed.live) { lampTo(!!now.live); draw = true; }
        if ((fresh || changed.left || asked.left) && drums(now.left, fresh ? 5 : 0, fresh ? 0.04 : 0)) draw = true;
        if (clockOn(now.left > 0 || !!now.run)) draw = true;
        if (fresh || changed.left || changed.run) { endAt = Date.now() + now.left * 1000; schedule(); }
        return draw;
      },
      step: function (dt) { var a = tMin.update(dt), b = tSec.update(dt); return a || b; },
      shown: function (out) { out.left = tMin.text() + ':' + tSec.text(); out.live = !!live; }
    };
  };
})();
