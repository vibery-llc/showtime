// Streamer Kit, Stage look: the split-flap engine. A Cell is one stack of cards that turns to a
// character; a Row is a line of cells between two brass rails.
//
// Cell.update is the mechanism, and the part to leave as it is: a card falls under gravity, the
// last card of a turn lands and bounces twice, the falling card shades the stack below it, and
// each cell runs at a slightly different speed.
(function () {
  var S = window.Stage;
  var CHARS = ' ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:!?&-/.';
  var cache = {};
  function glyph(ch, ink) {
    var key = ch + ink; if (cache[key]) return cache[key];
    var W = 256, H = 400;
    var full = S.canvasTex(W, H, function (g) {
      var grad = g.createLinearGradient(0, 0, 0, H);
      grad.addColorStop(0, '#11141b'); grad.addColorStop(0.5, '#0a0c11'); grad.addColorStop(0.5, '#07090d'); grad.addColorStop(1, '#0e1117');
      g.fillStyle = grad; g.fillRect(0, 0, W, H);
      g.fillStyle = ink; g.textAlign = 'center'; g.textBaseline = 'middle';
      g.font = '800 300px ' + S.TEXT;
      var m = g.measureText(ch), scale = Math.min(1, (W - 36) / Math.max(1, m.width));
      g.save(); g.translate(W / 2, H / 2 + 14); g.scale(scale, 1); g.fillText(ch, 0, 0); g.restore();
      g.fillStyle = 'rgba(0,0,0,0.55)'; g.fillRect(0, H / 2 - 3, W, 6);            // the hinge line
      g.fillStyle = 'rgba(255,255,255,0.06)'; g.fillRect(0, H / 2 + 3, W, 2);
    });
    var top = full.clone(); top.repeat.set(1, 0.5); top.offset.set(0, 0.5); top.needsUpdate = true;
    var bottom = full.clone(); bottom.repeat.set(1, 0.5); bottom.offset.set(0, 0); bottom.needsUpdate = true;
    return (cache[key] = { top: top, bottom: bottom });
  }
  var cardEdge = new THREE.MeshStandardMaterial({ color: 0x05070a, roughness: 0.8 });
  function flapMat(tex) { return new THREE.MeshStandardMaterial({ map: tex, roughness: 0.62, metalness: 0, envMapIntensity: 0.25, side: THREE.FrontSide }); }

  function Cell(w, h, ink, chars) {
    this.chars = chars || CHARS;
    var half = new THREE.PlaneGeometry(w, h / 2);
    var g = new THREE.Group();
    var well = new THREE.Mesh(new THREE.BoxGeometry(w + 0.07, h + 0.09, 0.08), S.recess); well.position.z = -0.045; well.castShadow = true; g.add(well);
    var blank = glyph(this.chars[0], ink);
    var topStatic = new THREE.Mesh(half, flapMat(blank.top)); topStatic.position.y = h / 4;
    var bottomStatic = new THREE.Mesh(half, flapMat(blank.bottom)); bottomStatic.position.y = -h / 4;
    var pivot = new THREE.Group(); pivot.position.z = 0.02;
    var T = 0.018;                                                     // card thickness
    var front = new THREE.Mesh(half, flapMat(blank.top)); front.position.set(0, h / 4, T / 2 + 0.0005);
    var back = new THREE.Mesh(half, flapMat(blank.bottom)); back.position.set(0, h / 4, -T / 2 - 0.0005); back.rotation.x = Math.PI;
    var card = new THREE.Mesh(new THREE.BoxGeometry(w, h / 2, T), cardEdge); card.position.y = h / 4; pivot.add(card);
    topStatic.position.z = -0.004; bottomStatic.position.z = 0.004;      // the two stacks sit a hair apart
    this.jitter = 0.88 + Math.random() * 0.24; this.wait = 0;
    pivot.add(front, back); g.add(topStatic, bottomStatic, pivot);
    this.group = g; this.ink = ink; this.current = this.chars[0]; this.queue = []; this.t = -1;
    this.parts = { topStatic: topStatic, bottomStatic: bottomStatic, front: front, back: back, pivot: pivot };
  }
  // The character the cell will show once it stops: the end of its queue, else the card in
  // flight, else the one it shows. While the last card of a turn falls, current is still the old
  // character, so current alone is not where the cell is going.
  Cell.prototype.end = function () {
    return this.queue.length ? this.queue[this.queue.length - 1] : (this.t >= 0 ? this.next : this.current);
  };
  Cell.prototype.setTarget = function (ch, spin) {
    var CH = this.chars; if (CH.indexOf(ch) < 0) ch = CH[0];
    if (ch === this.end()) return false;
    this.queue = [];
    // Cards run on from the one that will be on top when the card in flight lands.
    var at = this.t >= 0 ? this.next : this.current;
    var from = CH.indexOf(at), to = CH.indexOf(ch), steps = spin ? Math.min(spin, (to - from + CH.length) % CH.length || CH.length) : 1;
    for (var i = steps - 1; i >= 1; i--) this.queue.push(CH[(to - i + CH.length * 2) % CH.length]);
    this.queue.push(ch); this.wait = Math.random() * 0.045;
    return true;
  };
  Cell.prototype.update = function (dt) {
    var p = this.parts;
    if (this.t < 0) {
      if (!this.queue.length) return;
      if (this.wait > 0) { this.wait -= dt; return; }
      this.next = this.queue.shift();
      var n = glyph(this.next, this.ink);
      p.topStatic.material.map = n.top; p.back.material.map = n.bottom;
      this.last = !this.queue.length;
      this.fall = (this.last ? 0.19 : 0.07) * this.jitter;            // spinning cards are cut short by the next one
      this.t = 0; this.landed = false;
    }
    this.t += dt;
    var ang, done = false;
    if (this.t < this.fall) {
      var k = this.t / this.fall; ang = Math.PI * k * k;               // a card falls: slow off the hinge, fast at the bottom
    } else {
      if (!this.landed) {                                              // it lands on the lower stack
        var n2 = glyph(this.next, this.ink);
        p.bottomStatic.material.map = n2.bottom; this.landed = true;
        if (window.onFlapLand) window.onFlapLand(this.last);
      }
      var s2 = this.t - this.fall;
      ang = this.last ? Math.PI - 0.17 * Math.exp(-s2 * 13) * Math.abs(Math.sin(s2 * 34)) : Math.PI;   // and bounces twice, smaller each time
      done = !this.last || s2 > 0.34;
    }
    p.pivot.rotation.x = ang;
    var sn = Math.sin(ang), up = Math.max(0, -Math.cos(ang));
    p.bottomStatic.material.color.setScalar(1 - 0.78 * sn);            // the falling card shades the stack below it
    p.topStatic.material.color.setScalar(0.5 + 0.5 * Math.min(1, ang / 1.2));   // the card above comes into the light
    p.front.material.color.setScalar(1 + 0.55 * sn);                   // the card face tips up toward the key light
    p.back.material.color.setScalar(0.35 + 0.65 * up);
    if (done) {
      p.front.material.map = glyph(this.next, this.ink).top;
      p.pivot.rotation.x = 0; this.current = this.next; this.t = -1;
      p.bottomStatic.material.color.setScalar(1); p.topStatic.material.color.setScalar(1); p.front.material.color.setScalar(1);
      if (this.queue.length === 0) this.wait = 0;
    }
  };

  // A row of cells set into parent, centred on (x0, y).
  function Row(parent, count, w, h, gap, y, ink, chars, x0) {
    this.cells = [];
    var total = count * w + (count - 1) * gap;
    var strip = new THREE.Mesh(new THREE.BoxGeometry(total + 0.34, h + 0.3, 0.1), S.recess); strip.position.set(x0 || 0, y, 0.085); strip.receiveShadow = true; parent.add(strip);
    [1, -1].forEach(function (s) {
      var rail = new THREE.Mesh(new THREE.BoxGeometry(total + 0.44, 0.05, 0.07), S.brass); rail.position.set(x0 || 0, y + s * (h / 2 + 0.175), 0.12); rail.castShadow = true; parent.add(rail);
    });
    for (var i = 0; i < count; i++) {
      var c = new Cell(w, h, ink, chars);
      c.group.position.set((x0 || 0) - total / 2 + w / 2 + i * (w + gap), y, 0.15);
      parent.add(c.group); this.cells.push(c);
    }
  }
  // Turns the row to text. spin is how many cards each cell runs through before it lands; stagger
  // is the delay in seconds between one cell starting and the next. True if any cell has to turn.
  Row.prototype.show = function (text, spin, stagger) {
    var pad = Math.max(0, Math.floor((this.cells.length - text.length) / 2)), turned = false;
    this.cells.forEach(function (c, i) {
      var ch = text[i - pad] || ' ';
      if (!c.setTarget(ch, spin)) return;                    // already there, or already going there
      c.wait += (stagger || 0) * i;
      turned = true;
    });
    return turned;
  };
  // Moves every cell on by dt seconds. True while any card is still turning or waiting to.
  Row.prototype.update = function (dt) {
    var busy = false;
    this.cells.forEach(function (c) { c.update(dt); if (c.t >= 0 || c.queue.length) busy = true; });
    return busy;
  };
  // What the row reads once every card has landed.
  Row.prototype.text = function () {
    return this.cells.map(function (c) { return c.end(); }).join('');
  };

  S.CHARS = CHARS; S.Cell = Cell; S.Row = Row;
})();
