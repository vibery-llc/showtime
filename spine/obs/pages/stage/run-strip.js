// Streamer Kit, Stage look: the run sheet strip. Two rows of 16 flaps, NOW and NEXT, on a brass
// plate hung from two rods that run off the top of the frame. The flaps turn when
// state.now or state.next changes.
(function () {
  var S = window.Stage;
  S.build.strip = function () {
    var G = new THREE.Group();
    var SW = 7.4, SH = 1.96, K = 1.1, X = 4.325, Y = 3.65, ROWS = 0.77;
    var strip = new THREE.Group(); strip.position.set(X, Y, 0.42); strip.rotation.set(0.05, -S.TURN, 0); strip.scale.setScalar(K); G.add(strip);
    var plate = S.slab(SW, SH, 0.22, 0.2, 0.06, S.brass); plate.position.z = -0.2; strip.add(plate);
    var nowTag = S.tag('NOW', 1.4, 0.54, 0.8, 800, 0.08); nowTag.position.set(-SW / 2 + 0.93, 0.43, 0.09); strip.add(nowTag);
    var nextTag = S.tag('NEXT', 1.4, 0.54, 0.8, 800, 0.08); nextTag.position.set(-SW / 2 + 0.93, -0.43, 0.09); strip.add(nextTag);
    var nowRow = new S.Row(strip, 16, 0.29, 0.5, 0.028, 0.43, S.CREAM, null, ROWS);
    var nextRow = new S.Row(strip, 16, 0.29, 0.5, 0.028, -0.43, S.GOLD, null, ROWS);

    // The mount: two rods down from above the frame, each clamped behind the plate's top edge.
    [-2.3, 2.3].forEach(function (x) {
      strip.add(S.rod(x, 0.3, -0.13, x, 3.2, -0.13, 0.05));
      strip.add(S.collar(x, SH / 2 + 0.16, -0.13, 'y'));
    });

    var soft = S.softShadow(SW * K, SH * K); soft.position.set(X + S.SOFT_X, Y + S.SOFT_Y, S.SHEET_Z + 0.01); G.add(soft);

    function line(text) { return (String(text).toUpperCase() + '                ').slice(0, 16); }   // set from the left
    return {
      group: G,
      // asked holds the keys the patch named, changed or not: the rows compare them with where
      // their flaps will end up, which can differ from the state while a turn is under way.
      // With both rows empty the strip has nothing to say, and it is not drawn.
      set: function (state, changed, fresh, asked) {
        var a = (fresh || changed.now || asked.now) && nowRow.show(line(state.now), 7, 0.03);
        var b = (fresh || changed.next || asked.next) && nextRow.show(line(state.next), 7, 0.03);
        var was = strip.visible;
        strip.visible = soft.visible = !!(nowRow.text().trim() || nextRow.text().trim());
        return !!(fresh || a || b || was !== strip.visible);
      },
      step: function (dt) { var a = nowRow.update(dt), b = nextRow.update(dt); return a || b; },
      shown: function (out) { out.now = nowRow.text().trim(); out.next = nextRow.text().trim(); }
    };
  };
})();
