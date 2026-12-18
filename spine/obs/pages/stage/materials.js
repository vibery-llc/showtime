// Streamer Kit, Stage look: the renderer, the camera, the lights, the materials and the small
// parts every piece is made from. Stage.init(canvas) sets them up once.
(function () {
  var S = window.Stage;

  // The frame is 1920 x 1080. The camera looks down -z at the plane z = 0, where one world unit
  // is about 102 px.
  var FOV = 35, DIST = 16.8;
  S.W = 1920; S.H = 1080;
  S.unit = 2 * DIST * Math.tan(FOV * Math.PI / 360) / S.H;       // world units in one pixel at z = 0
  S.CREAM = '#fbf8f1'; S.GOLD = '#f0c873';
  S.GROUND = '#0b1c40';                                          // the enamel ground words are painted on
  S.SOFT = 0.4; S.SOFT_X = 0.4; S.SOFT_Y = -0.5;                 // the soft, wide shadow: how dark it is, and how far right and down of its piece it sits
  S.TURN = 0.09;                                                 // how far a piece turns toward the middle of the frame, in radians
  S.TEXT = '"Hanken Grotesk", "Helvetica Neue", Arial, sans-serif';
  S.DISPLAY = 'Newsreader, Georgia, serif';
  // Where a pixel of the frame is in the world, at z = 0.
  S.at = function (px, py) { return { x: (px - S.W / 2) * S.unit, y: (S.H / 2 - py) * S.unit }; };

  S.init = function (canvas, ratio) {
    var renderer = new THREE.WebGLRenderer({ canvas: canvas, antialias: true, alpha: true, premultipliedAlpha: true });
    renderer.setClearColor(0x000000, 0);
    renderer.setSize(Math.round(S.W * ratio), Math.round(S.H * ratio), false);
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFShadowMap;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.2;

    var scene = new THREE.Scene();
    var camera = new THREE.PerspectiveCamera(FOV, S.W / S.H, 0.1, 80);
    camera.position.set(0, 0, DIST); camera.lookAt(0, 0, 0);
    S.renderer = renderer; S.scene = scene; S.camera = camera;

    // Reflections: a small lit room, baked into an environment map, so the brass has something to
    // reflect. Baked once, and again if the WebGL context is lost and comes back.
    S.room = function () {
      var room = new THREE.Scene();
      room.background = new THREE.Color(0x060b18);
      function panel(color, strength, x, y, z, w, h) {
        var m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ color: new THREE.Color(color).multiplyScalar(strength), side: THREE.DoubleSide }));
        m.position.set(x, y, z); m.lookAt(0, 0, 0); room.add(m);
      }
      panel(0xfff1d0, 9, 0, 9, 4, 14, 5);     // warm key softbox overhead
      panel(0xffe2a8, 5, -9, 3, 5, 4, 8);     // warm side
      panel(0x7fa6ff, 4, 9, 2, 3, 4, 8);      // cool side
      panel(0xffffff, 2, 0, -2, 10, 18, 3);   // low fill from the front
      var pm = new THREE.PMREMGenerator(renderer);
      if (scene.environment) scene.environment.dispose();
      scene.environment = pm.fromScene(room, 0.03).texture;
      scene.environmentIntensity = 0.45;
      pm.dispose();
    };
    S.room();

    // Textures drawn on canvases.
    S.canvasTex = function (w, h, draw) {
      var c = document.createElement('canvas'); c.width = w; c.height = h;
      draw(c.getContext('2d'), w, h);
      var t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; return t;
    };
    var brushed = S.canvasTex(512, 512, function (g, w, h) {       // brushed metal: horizontal streaks
      g.fillStyle = '#808080'; g.fillRect(0, 0, w, h);
      for (var i = 0; i < 2600; i++) {
        var v = 96 + Math.random() * 80 | 0;
        g.strokeStyle = 'rgba(' + v + ',' + v + ',' + v + ',0.35)';
        var y = Math.random() * h, x = Math.random() * w, len = 60 + Math.random() * 300;
        g.beginPath(); g.moveTo(x, y); g.lineTo(x + len, y); g.stroke();
      }
    });
    brushed.colorSpace = THREE.NoColorSpace; brushed.wrapS = brushed.wrapT = THREE.RepeatWrapping; brushed.repeat.set(3, 3);

    var brass = S.brass = new THREE.MeshPhysicalMaterial({ color: 0xcfa24e, metalness: 1, roughness: 0.32, roughnessMap: brushed, clearcoat: 0.3, clearcoatRoughness: 0.4 });
    var enamel = S.enamel = new THREE.MeshPhysicalMaterial({ color: 0x0a1b3d, metalness: 0, roughness: 0.5, clearcoat: 0.7, clearcoatRoughness: 0.25, envMapIntensity: 0.5 });
    var recess = S.recess = new THREE.MeshStandardMaterial({ color: 0x060b16, roughness: 0.9 });

    S.roundedShape = function (w, h, r) {
      var s = new THREE.Shape(), x = -w / 2, y = -h / 2;
      s.moveTo(x + r, y); s.lineTo(x + w - r, y); s.quadraticCurveTo(x + w, y, x + w, y + r);
      s.lineTo(x + w, y + h - r); s.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
      s.lineTo(x + r, y + h); s.quadraticCurveTo(x, y + h, x, y + h - r);
      s.lineTo(x, y + r); s.quadraticCurveTo(x, y, x + r, y); return s;
    };
    // A rounded plate with a bevelled edge.
    S.slab = function (w, h, r, depth, bevel, material) {
      var g = new THREE.ExtrudeGeometry(S.roundedShape(w, h, r), { depth: depth, bevelEnabled: true, bevelThickness: bevel, bevelSize: bevel, bevelSegments: 6, curveSegments: 24 });
      var m = new THREE.Mesh(g, material); m.castShadow = m.receiveShadow = true; return m;
    };
    // A round brass rod between two points.
    S.rod = function (ax, ay, az, bx, by, bz, radius) {
      var a = new THREE.Vector3(ax, ay, az), b = new THREE.Vector3(bx, by, bz), len = a.distanceTo(b);
      var m = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, len, 16), brass);
      m.position.copy(a).add(b).multiplyScalar(0.5);
      m.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), b.sub(a).normalize());
      m.castShadow = true; return m;
    };
    // A collar that clamps a piece to its rod.
    S.collar = function (x, y, z, axis) {
      var c = new THREE.Mesh(new THREE.TorusGeometry(0.13, 0.04, 12, 28), brass);
      if (axis === 'x') c.rotation.y = Math.PI / 2; else c.rotation.x = Math.PI / 2;
      c.position.set(x, y, z); c.castShadow = true; return c;
    };
    // A slotted screw head.
    S.screw = function (parent, x, y, z) {
      var s = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.07, 0.05, 24), brass); s.rotation.x = Math.PI / 2; s.position.set(x, y, z); s.castShadow = true; parent.add(s);
      var slot = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.018, 0.02), recess); slot.position.set(x, y, z + 0.03); slot.rotation.z = Math.abs(x * 7 + y * 3) % 1.5; parent.add(slot);
    };

    // An enamel face with words on it. redraw(draw) paints it again when the words change.
    S.textFace = function (w, h, draw) {
      var tex = S.canvasTex(1024, Math.round(1024 * h / w), draw);
      var mat = new THREE.MeshPhysicalMaterial({ map: tex, metalness: 0, roughness: 0.45, clearcoat: 0.7, clearcoatRoughness: 0.25, envMapIntensity: 0.5 });
      mat.userData.redraw = function (again) { again(tex.image.getContext('2d'), tex.image.width, tex.image.height); tex.needsUpdate = true; };
      return mat;
    };
    // A brass tag with a word on it: cream letters on an enamel face set into the brass, the same
    // ink and ground as the signs. Letters cut into bare brass could not be read in a small
    // picture, so a label is sized by its letters: size is the letters' height as a share of the
    // tag's, and a tag is made tall enough that they stay 5 px tall in a picture 390 px wide.
    var RIM = 0.035;                                               // brass left showing around the enamel
    // Words that are too long for their room are made smaller to fit, but never smaller than
    // floor times their full size; past that they are cut and end with an ellipsis. Each floor is
    // the smallest scale at which the words still measure 5 px tall in a picture 390 px wide, the
    // bar the 390 px check in test/e2e/stage-overlay.e2e.ts holds every label to. A tag's letters
    // measure 7 px at full size there and 5 px at about 0.6 of it, so its floor is 0.7.
    S.TAG_FLOOR = 0.7;
    // The longest start of text, ended with an ellipsis, that is at most room wide on g.
    S.cut = function (g, text, room) {
      if (g.measureText(text).width <= room) return text;
      var chars = Array.from(text), lo = 0, hi = chars.length;
      while (lo < hi) {                                            // the most characters that fit
        var mid = Math.ceil((lo + hi) / 2);
        if (g.measureText(chars.slice(0, mid).join('').trimEnd() + '\u2026').width <= room) lo = mid; else hi = mid - 1;
      }
      return chars.slice(0, lo).join('').trimEnd() + '\u2026';
    };
    function letter(g, W, H, text, size, weight, track) {
      g.fillStyle = S.GROUND; g.fillRect(0, 0, W, H);
      var px = Math.round(H * size); g.font = weight + ' ' + px + 'px ' + S.TEXT;
      if (g.letterSpacing !== undefined) g.letterSpacing = Math.round(px * track) + 'px';
      g.textAlign = 'center'; g.textBaseline = 'middle';
      var room = W * 0.9;
      if (g.measureText(text).width * S.TAG_FLOOR > room) text = S.cut(g, text, room / S.TAG_FLOOR);
      var fit = Math.min(1, room / Math.max(1, g.measureText(text).width));
      g.save(); g.translate(W / 2 + px * track * fit / 2, H / 2 + px * 0.04); g.scale(fit, fit);
      g.fillStyle = S.CREAM; g.fillText(text, 0, 0); g.restore();
    }
    S.tag = function (text, w, h, size, weight, track, depth) {
      depth = depth || 0.05;
      var fw = w - RIM * 2, fh = h - RIM * 2;
      var tex = S.canvasTex(1024, Math.round(1024 * fh / fw), function (g, W, H) { letter(g, W, H, text, size, weight, track); });
      // Matt, so the lights do not wash the ground out behind the letters.
      var face = new THREE.MeshStandardMaterial({ map: tex, metalness: 0, roughness: 0.85, envMapIntensity: 0.15 });
      var m = new THREE.Mesh(new THREE.BoxGeometry(w, h, depth), brass);
      var inset = new THREE.Mesh(new THREE.PlaneGeometry(fw, fh), face); inset.position.z = depth / 2 + 0.004; m.add(inset);
      m.castShadow = true;
      m.userData.engrave = function (word) { letter(tex.image.getContext('2d'), tex.image.width, tex.image.height, word, size, weight, track); tex.needsUpdate = true; };
      return m;
    };

    // The soft, wide shadow under a piece: a blurred dark shape on a sheet just in front of the
    // video. The tight shadow beside it is cast by the key light onto S.sheet (below).
    // ring > 0 draws only a band that wide, for a frame with a hole in it.
    S.softShadow = function (w, h, ring) {
      var spread = 1.3, tw = w + spread * 2, th = h + spread * 2, k = 256 / tw;
      var tex = S.canvasTex(256, Math.max(8, Math.round(th * k)), function (g, W, H) {
        g.shadowColor = '#000'; g.shadowBlur = spread * k * 0.9; g.shadowOffsetX = W * 2;
        var x = spread * k - W * 2, y = spread * k;
        if (ring) {
          g.lineWidth = ring * k; g.strokeStyle = '#000';
          g.strokeRect(x + ring * k / 2, y + ring * k / 2, w * k - ring * k, h * k - ring * k);
        } else { g.fillStyle = '#000'; g.fillRect(x, y, w * k, h * k); }
      });
      var m = new THREE.Mesh(new THREE.PlaneGeometry(tw, th), new THREE.MeshBasicMaterial({ map: tex, color: 0x000000, transparent: true, opacity: S.SOFT, depthWrite: false, toneMapped: false }));
      m.renderOrder = -2;
      return m;
    };

    // Shadows fall on the video itself: an invisible sheet that only shows where shadow lands.
    var sheet = S.sheet = new THREE.Mesh(new THREE.PlaneGeometry(40, 24), new THREE.ShadowMaterial({ opacity: 0.5, depthWrite: false }));
    sheet.position.z = S.SHEET_Z = -0.3; sheet.receiveShadow = true; sheet.renderOrder = -1; scene.add(sheet);

    scene.add(new THREE.HemisphereLight(0xbcd0ff, 0x1a1f2e, 0.9));
    var kick = new THREE.DirectionalLight(0xffc27a, 1.1); kick.position.set(10, 2, 6); scene.add(kick);
    var key = new THREE.SpotLight(0xe9eeff, 1500, 70, 0.5, 0.8, 1.6); key.position.set(-14, 14, 16); key.target.position.set(0, 0, 0); key.castShadow = true;
    // The shadow camera starts just in front of the pieces. With its default near plane the depth
    // steps are coarser than the gap between a piece and the video, and a piece close to the
    // sheet casts no shadow at all.
    key.shadow.camera.near = 12;
    key.shadow.mapSize.set(4096, 4096); key.shadow.bias = -0.0006; key.shadow.normalBias = 0.04; key.shadow.radius = 3; scene.add(key, key.target);
  };
})();
