// Rehearsal only. Read one Presenter snapshot, then work entirely in this tab.
'use strict';
const $ = id => document.getElementById(id);
const lights = { 'Warm wash': 36, 'Open white': 42, 'Speaker': 48, 'Deep blue': 55, 'None': null };
const sample = [
  ['First light', 'Verse 1', 'Over the hills and valleys\nMorning breaks again', 'Worship'],
  ['First light', 'Chorus', 'Let the whole earth sing\nA new day has begun', 'Worship'],
  ['First light', 'Bridge', 'From the shore to the mountains\nWe lift our voices', 'Worship'],
  ['Message', 'Verse', 'Let there be light.\nGenesis 1:3', 'Message verse', 'Pause before reading.'],
  ['Message', 'Point', 'Make room for hope', 'Message point', 'Tell the story about the garden.'],
  ['Bumper', 'Video', '', 'Video'],
  ['Close', 'Clear', '', 'Clear']
].map(([title, label, text, preset, notes = '']) => ({ title, group:title, label, text, preset, notes }));
[
  '[G]Over the [D/F#]hills and [Em7]valleys\n[C]Morning breaks [G]again',
  '[C]Let the whole earth [G]sing\n[Em7]A new day has [D]begun',
  '[Em7]From the shore to the [C]mountains\n[G]We lift our [D]voices'
].forEach((chart, i) => Object.assign(sample[i], {chart, sourceKey:'G', key:'G'}));
const routes = {
  Worship: ['Aurora', 'Lower third', 'Current + next', 'Warm wash'],
  'Message verse': ['Twilight', 'Lower third', 'Speaker notes', 'Speaker'],
  'Message point': ['Black', 'Full text', 'Speaker notes', 'Speaker'],
  Video: ['Black', 'Off', 'Clock', 'Deep blue'],
  Clear: ['Off', 'Off', 'Off', 'None']
};
const layers = [
  ['shade', 'Shade', 48, 'normal'],
  ['dust', 'Particles', 83, 'screen'],
  ['glow', 'Light', 32, 'screen'],
  ['film', 'Video', 100, 'normal']
];
const drivers = {speed:'Particle speed', sparkle:'Particle glow', bloom:'Light bloom', videoLevel:'Video opacity'};
for (const [id, title] of Object.entries(drivers)) {
  const label = make('label', title), select = make('select');
  label.className = 'control';
  select.id = id;
  for (const [value, text] of Object.entries({off:'Off', mix:'Full mix', bass:'Bass', mid:'Mids', high:'Highs'})) {
    select.add(new Option(text, value));
  }
  label.append(select);
  $('assignments').append(label);
}
const fields = ['theme', 'band', 'layout', 'light', 'depth', ...Object.keys(drivers), 'attack', 'release', 'notes'];
let cues = [], index = 0, last = null, inhibited = false, bypass = false;
let drafts = new Map();
function defaults(cue, preset = cue.preset) {
  const [theme, band, layout, light] = routes[preset];
  const look = { preset, theme, band, layout, light, notes: cue.notes, speed:'bass', sparkle:'high', bloom:'mid', videoLevel:'off', depth:75, attack:60, release:350 };
  if (preset === 'Worship' && /chorus/i.test(cue.label)) Object.assign(look, {theme:'Embers', light:'Open white'});
  if (preset === 'Worship' && /bridge/i.test(cue.label)) Object.assign(look, {theme:'Orbit', light:'Deep blue'});
  for (const [id,, opacity, blend] of layers) look[id] = { enabled: true, opacity, blend };
  return look;
}
const look = () => drafts.get(index);
function notice(message) {
  $('notice').textContent = message;
  $('notice').hidden = !message;
}
function make(tag, text = '') {
  const el = document.createElement(tag);
  el.textContent = text;
  return el;
}
function loadService(service) {
  const list = [];
  const keyOf = value => typeof value === 'string' && /^[A-G][b#]?m?$/.test(value) ? value : '';
  for (const [group, item] of service.items.entries()) {
    for (const slide of item.slides || []) {
      if (typeof slide.text !== 'string' || (item.type !== 'song' && !slide.text.trim())) continue;
      list.push({group, title: String(item.title || 'Untitled'), label: String(slide.label || 'Slide'),
        key: keyOf(slide.key || item.key || item.song?.key),
        sourceKey: keyOf(slide.sourceKey || item.song?.key || item.key),
        chart: typeof slide.chart === 'string' ? slide.chart : '', text: slide.text, notes: String(slide.notes || ''), preset: item.type === 'song' ? 'Worship' : 'Message point'});
    }
  }
  if (!list.length) throw Error('No slides with text');
  loadCues(list, 'Service · text only');
}
const rehearsalKeys = new Map();
function musicCue(cue) {
  if (!cue) return null;
  return {...cue, key: rehearsalKeys.get(cue.group) ?? cue.key,
    chart: $('showChords').checked ? cue.chart : ''};
}
$('musicKey').onchange = () => {
  const cue = cues[index];
  rehearsalKeys.set(cue.group, $('musicKey').value || cue.sourceKey || '');
  render();
};
$('showChords').onchange = render;
function chartHint(cue) {
  const source = cue.sourceKey ? ' in ' + cue.sourceKey : '';
  $('musicHint').textContent = 'Place chords' + source + ' before syllables, like [G]Over. This cue only, until reload.';
}
$('chart').oninput = () => {
  const cue = cues[index], chart = $('chart').value;
  if (!Confidence.matches(chart, cue.text)) {
    $('musicHint').textContent = 'Keep the lyrics unchanged. Only add or remove chords in brackets.';
    return;
  }
  cue.chart = chart === cue.text ? '' : chart;
  if (cue.chart && !cue.sourceKey) cue.sourceKey = musicCue(cue).key;
  chartHint(cue);
  render();
};
function loadCues(list, source) {
  rehearsalKeys.clear();
  drafts = new Map();
  cues = list.map(cue => ({...cue}));
  last = null;
  $('history').replaceChildren();
  $('empty').hidden = false;
  $('source').textContent = source;
  $('count').textContent = '· ' + list.length;
  $('jump').replaceChildren();
  $('cues').replaceChildren();
  list.forEach((cue, n) => {
    $('jump').add(new Option((n + 1) + ' · ' + cue.title + ' / ' + cue.label, n));
    const button = make('button');
    const name = make('b', cue.label);
    name.append(make('i', cue.title));
    button.append(make('span', String(n + 1).padStart(2, '0')), name, make('em'));
    button.onclick = () => selectCue(n);
    $('cues').append(button);
  });
  selectCue(0);
}
function selectCue(n, setting) {
  index = n;
  const cue = cues[n];
  $('music').hidden = cue.preset !== 'Worship';
  Confidence.options($('musicKey'), cue.sourceKey, rehearsalKeys.get(cue.group) ?? cue.key);
  $('chart').defaultValue = cue.chart || cue.text;
  $('chart').value = $('chart').defaultValue;
  chartHint(cue);
  $('jump').value = String(n);
  if (setting || !drafts.has(n)) drafts.set(n, setting || defaults(cues[n]));
  const config = look();
  for (const key of ['preset', ...fields]) $(key).value = config[key];
  for (const [id] of layers) {
    $(id + 'Enabled').checked = config[id].enabled;
    $(id + 'Opacity').value = config[id].opacity;
    $(id + 'Blend').value = config[id].blend;
  }
  for (const [i, button] of Array.from($('cues').children).entries()) {
    button.setAttribute('aria-current', String(i === n));
    button.lastChild.textContent = last?.index === i ? 'Ran' : '';
  }
  render();
}
function fit() {
  for (const id of ['mainWords', 'onlineWords', 'stageNow', 'stageNext']) {
    const box = $(id);
    box.style.fontSize = '';
    if (!box.clientWidth) continue;
    let size = parseFloat(getComputedStyle(box).fontSize);
    while (size > 6 && (box.scrollHeight > box.clientHeight + 1 || box.scrollWidth > box.clientWidth + 1)) {
      size -= 0.5;
      box.style.fontSize = size + 'px';
    }
  }
}
// Compare the three rendered destinations independently. Keep private notes out of the summary.
function outputs() {
  const c = look();
  const text = c.preset === 'Video' ? '' : cues[index].text;
  const activeLayers = layers.filter(([id]) => !$(id).hidden).map(([id]) => [
    id, c[id].opacity, c[id].blend, !!c[id].manual, id === 'film' ? film.src : null,
    id === 'shade' ? null : [c.depth, c.attack, c.release,
      id === 'dust' ? [c.speed, c.sparkle] : id === 'glow' ? c.bloom : c.videoLevel]
  ]);
  const main = c.theme === 'Off' ? null : [c.theme, text, film.hidden ? null : film.src,
    bypass ? null : activeLayers, !bypass && follows() ? $('energy').value : null];
  const online = c.band === 'Off' ? null : [c.band, text];
  const stage = ['Clock', 'Off'].includes(c.layout) ? c.layout :
    [c.layout, $('part').textContent, $('stageNow').textContent, c.layout === 'Speaker notes' ? c.notes : $('stageNext').textContent];
  return { Main: JSON.stringify(main), Online: JSON.stringify(online), Confidence: JSON.stringify(stage) };
}
function pending() {
  const current = outputs();
  const changes = Object.keys(current).filter(key => current[key] !== last?.outputs[key]);
  $('pending').textContent = (changes.length ? 'Changes · ' + changes.join(' + ') : 'Screens unchanged') +
    (bypass ? ' · Effects bypassed' : '');
  const name = look().light;
  $('lightSummary').textContent = 'Lightkey · ' + (inhibited ? 'Inhibited' : name === 'None' ? 'No note' :
    (last?.light === name ? 'Hold ' : '') + name + ' · Note ' + lights[name]);
}
function render() {
  const cue = cues[index], cfg = look();
  const off = cfg.theme === 'Off', video = cfg.preset === 'Video';
  $('previewName').textContent = (index + 1) + ' · ' + cue.title + ' / ' + cue.label;
  $('recall').disabled = !last;
  $('last').textContent = last ? 'Last run · ' + (last.index + 1) + ' · ' + cues[last.index].label : 'No cue run yet';
  $('mainCaption').textContent = off ? 'Off' : profile && cfg.film.enabled ?
    (video || bypass ? 'Video' : 'Video + ' + cfg.theme) : video ? 'Choose video' : cfg.theme;
  $('onlineCaption').textContent = cfg.band;
  $('stageCaption').textContent = cfg.layout;
  $('mainWords').textContent = off || video ? '' : cue.text;
  $('onlineWords').textContent = cfg.band === 'Off' || video ? '' : cue.text;
  $('onlineWords').classList.toggle('full', cfg.band === 'Full text');
  $('stage').className = 'screen' + (cfg.layout === 'Off' ? ' off' : cfg.layout === 'Clock' ? ' clock' : '');
  const current = musicCue(cue), next = musicCue(cues[index + 1]);
  $('part').textContent = cue.label + (current.key ? ' · Key ' + current.key : '');
  Confidence.render($('stageNow'), current);
  const notes = cfg.layout === 'Speaker notes';
  $('notesRow').hidden = !notes;
  $('nextLabel').textContent = notes ? 'Stage only' : 'Next';
  if (!notes && next?.key && next.group !== cue.group) $('nextLabel').textContent += ' · Key ' + next.key;
  if (!notes && next?.chart) Confidence.render($('stageNext'), next);
  else $('stageNext').textContent = notes ? cfg.notes || 'No notes' : cues[index + 1]?.text || cues[index + 1]?.label || 'End of service';
  $('effects').hidden = bypass || off;
  $('scene').hidden = off || cfg.theme === 'Black';
  $('restoreMatch').hidden = !profile || !layers.some(([id])=>cfg[id].manual);
  drawScene(cfg.theme);
  $('zoomTheme').value = cfg.theme;
  $('songTarget').textContent = cue.title + ' · ' + cue.label;
  $('applySong').hidden = cue.preset !== 'Worship';
  $('reactive').textContent = Object.keys(drivers).filter(k => cfg[k] !== 'off').length + ' assigned';
  for (const button of $('styles').children) button.setAttribute('aria-pressed', String(button.dataset.theme === cfg.theme));
  for (const [id] of layers) {
    const layer = cfg[id];
    $(id).hidden = off || !layer.enabled || (video && id !== 'film') || (id === 'film' && !$('film').src);
    $(id).style.mixBlendMode = layer.blend;
    $(id + 'Opacity').nextElementSibling.value = layer.opacity + '%';
  }
  for (const name of ['depth', 'attack', 'release']) {
    $(name).nextElementSibling.value = cfg[name] + (name === 'depth' ? '%' : ' ms');
  }
  adapt();
  $('midi').textContent = cfg.light === 'None' ? 'No note assigned' : 'Channel 1 · Note ' + lights[cfg.light] + ' · Velocity 100';
  pending();
  fit();
}
function runCue() {
  const config = structuredClone(look());
  const current = outputs();
  if (last?.index === index && last.inhibited === inhibited &&
      JSON.stringify(last.config) === JSON.stringify(config) &&
      JSON.stringify(last.outputs) === JSON.stringify(current)) return;
  const name = config.light;
  const changed = last?.light !== name;
  last = { index, config, outputs: current, inhibited, light: inhibited ? last?.light : name };
  const event = inhibited ? 'Inhibited' : name === 'None' ? 'No note' :
    changed ? name + ' · Note ' + lights[name] : 'Scene held · ' + name;
  $('history').prepend(make('li', (index + 1) + ' · ' + event));
  $('empty').hidden = true;
  selectCue(index);
}
$('run').onclick = runCue;
$('recall').onclick = () => selectCue(last.index, structuredClone(last.config));
$('reset').onclick = () => selectCue(index, defaults(cues[index]));
$('preset').onchange = () => selectCue(index, defaults(cues[index], $('preset').value));
for (const name of Object.keys(lights)) $('light').add(new Option(name));
for (const field of fields) {
  $(field).oninput = () => {
    look()[field] = $(field).type === 'range' ? Number($(field).value) : $(field).value;
    render();
  };
}
for (const [id, title] of layers) {
  const row = make('div'), label = make('label'), enabled = make('input'), opacity = make('input'), blend = make('select');
  row.className = 'layer';
  enabled.type = 'checkbox';
  enabled.id = id + 'Enabled';
  label.append(enabled, title);
  opacity.type = 'range';
  opacity.id = id + 'Opacity';
  opacity.setAttribute('aria-label', title + ' opacity');
  blend.id = id + 'Blend';
  blend.setAttribute('aria-label', title + ' blend mode');
  for (const mode of ['Normal', 'Screen', 'Multiply', 'Overlay']) blend.add(new Option(mode, mode.toLowerCase()));
  row.append(label, opacity, make('output'), blend);
  $('layers').append(row);
  row.oninput = e => {
    const layer = look()[id];
    layer.enabled = enabled.checked;
    layer.blend = blend.value;
    if (e.target === opacity) {
      layer.opacity = Number(opacity.value);
      layer.manual = true;
    }
    render();
  };
}
$('bypass').onclick = () => {
  bypass = !bypass;
  $('bypass').setAttribute('aria-pressed', String(bypass));
  $('bypass').textContent = bypass ? 'Restore effects' : 'Bypass effects';
  render();
};
$('inhibit').onclick = () => {
  inhibited = !inhibited;
  $('inhibit').setAttribute('aria-pressed', String(inhibited));
  $('lightingState').textContent = inhibited ? 'Inhibited' : '';
  pending();
};
$('jump').onchange = () => selectCue(Number($('jump').value));
let sourceRevision = 0;
$('example').onclick = () => { sourceRevision++; notice(''); loadCues(sample, 'Sample service'); };
$('serviceFile').onchange = async e => {
  const revision = ++sourceRevision;
  const file = e.target.files[0];
  e.target.value = '';
  try {
    const data = JSON.parse(await file.text());
    if (revision !== sourceRevision) return;
    loadService(data.service || data);
    notice('');
  } catch { if (revision === sourceRevision) notice('Choose a Presenter snapshot with text slides. The current rehearsal is unchanged.'); }
};
const zoom = $('zoom');
let origin;
for (const button of document.querySelectorAll('.caption button')) {
  button.onclick = () => {
    origin = button.closest('article');
    $('audition').hidden = !origin.contains($('main'));
    zoom.append(origin.querySelector('.screen'));
    zoom.showModal();
    fit();
  };
}
$('close').onclick = () => zoom.close();
zoom.onclose = () => { origin.append(zoom.querySelector('.screen')); fit(); };
// Pin the actual Main screen over its sticky placeholder. No second renderer or media restart.
function pinMain() {
  const slot = $('mini').getBoundingClientRect();
  const pinned = slot.width > 0 && slot.top < innerHeight && slot.bottom > 48 && !zoom.open;
  const main = $('main');
  if (pinned) {
    main.style.setProperty('--mini-top', slot.top + 'px');
    main.style.setProperty('--mini-width', slot.width + 'px');
  }
  if (pinned !== main.classList.contains('pinned')) {
    main.classList.toggle('pinned', pinned);
    fit();
  }
}
window.addEventListener('scroll', pinMain, { passive:true });
window.addEventListener('resize', () => { pinMain(); fit(); });
new ResizeObserver(pinMain).observe($('stack'));
function clock() { $('clock').textContent = new Date().toLocaleTimeString([], {hour:'numeric', minute:'2-digit'}); }
clock();
setInterval(clock, 1000);

// Seeded landscape. Draw once per palette so lyric advances do not restart the scene.
let palette;
function drawScene(name) {
  if (palette === name) return;
  palette = name;
  const ctx = $('scene').getContext('2d');
  if (styles[name]) return paint(ctx, name);
  const dawn = name === 'Dawn';
  const sky = ctx.createLinearGradient(0, 0, 0, 720);
  const colors = dawn ? ['#24294c','#9c5474','#ec876d','#ffd19a'] : ['#06142e','#233b71','#4766a5','#cca6dc'];
  colors.forEach((c, i) => sky.addColorStop(i * .23, c));
  ctx.fillStyle = sky;
  ctx.fillRect(0, 0, 1280, 720);
  ctx.fillStyle = dawn ? '#ffe2a8' : '#e4eafe';
  ctx.beginPath(); ctx.arc(1002, 269, 85, 0, Math.PI * 2); ctx.fill();
  let seed = 41;
  const noise = () => (seed = seed * 16807 % 2147483647) / 2147483647;
  const ridges = dawn ? ['#bd6773','#884368','#51355a','#302b4b','#151d33'] : ['#655d99','#48497d','#323860','#20294d','#0c1530'];
  ridges.forEach((color, n) => {
    ctx.fillStyle = color; ctx.beginPath(); ctx.moveTo(0, 720);
    let bump = 0;
    for (let x = 0; x <= 1280; x++) {
      bump = bump * .99 + (noise() - .5) * 3.7;
      const y = 403 + n * 65 + 57 * Math.sin(x / 220 + 4.7 * n) +
        31 * Math.cos(x / 97 + n) + 8 * Math.sin(x / 24) + bump;
      ctx.lineTo(x, y);
    }
    ctx.lineTo(1280, 720); ctx.fill();
  });
}
// Paint the stationary light field once. Dark negative space protects the lyrics.
function paint(ctx, name) {
  ctx.save();
  ctx.scale(ctx.canvas.width / 1280, ctx.canvas.height / 720);
  ctx.fillStyle = '#05091a';
  ctx.fillRect(0, 0, 1280, 720);
  ctx.globalCompositeOperation = 'lighter';
  let seed = 991;
  const random = () => (seed = seed * 16807 % 2147483647) / 2147483647;
  function bloom(x, y, radius, color) {
    const g = ctx.createRadialGradient(x,y,0,x,y,radius);
    g.addColorStop(0, color); g.addColorStop(1, 'transparent');
    ctx.fillStyle = g; ctx.fillRect(x-radius,y-radius,2*radius,2*radius);
  }
  if (name === 'Aurora') {
    bloom(150, 100, 660, '#006879');
    bloom(1110, 655, 660, '#522079');
    for (let n = 0; n < 2; n++) {
      ctx.save();
      if (n) {ctx.translate(1280,720); ctx.rotate(Math.PI);}
      for (let i=0; i<290; i++) {
        const k = i/290;
        ctx.strokeStyle = n ? (k < .32 ? '#896fff' : '#3d56d2') : (k < .35 ? '#39ffd0' : '#3180ed');
        ctx.globalAlpha = (.014 + .066*Math.exp(-k*10)) * (.4+random());
        ctx.lineWidth = 1 + k*6;
        ctx.beginPath(); ctx.moveTo(-50, 510-520*k);
        ctx.bezierCurveTo(280+300*k, 25-340*k, 380+110*k, 25+260*k, 780, 116-225*k);
        ctx.bezierCurveTo(1050, 175-280*k, 1140, -20, 1320, -130);
        ctx.stroke();
      }
      ctx.restore();
    }
  } else if (name === 'Embers') {
    bloom(90,750,735,'#b52d0f'); bloom(1080,620,655,'#942715');
    bloom(430,965,700,'#fc7006'); bloom(1150,-120,570,'#532248');
    for (let i=0; i<52; i++) {
      const x = random()*1280, y = 720 - random()**2*550;
      bloom(x,y,18 + random()*90,'#ff740d18');
    }
  } else {
    bloom(1220,70,650,'#214580'); bloom(170,640,530,'#702363');
    ctx.translate(640,360); ctx.rotate(-.36);
    for (let i=0; i<740; i++) {
      const width = 495+random()**2*280;
      ctx.beginPath();
      ctx.ellipse(0,0,width,width*.47+Math.sin(i)*10,random()*.19,0,Math.PI*2);
      ctx.strokeStyle = i%3 ? '#4c7cfb' : '#ff8cca';
      ctx.globalAlpha = (.01+random()**8*.19)*(1-(width-495)/340);
      ctx.lineWidth=.4+random()*1.3;
      ctx.stroke();
    }
  }
  ctx.restore();
}
const styles = {
  Aurora: ['#22cca0', '#406cff'],
  Embers: ['#ff701a', '#ff2e05'],
  Orbit: ['#b046fa', '#30bcff']
};
for (const name of Object.keys(styles)) {
  const button = make('button');
  button.dataset.theme = name;
  const canvas = make('canvas');
  canvas.width = 256; canvas.height = 112;
  paint(canvas.getContext('2d'), name);
  button.append(canvas, name);
  button.onclick = () => changeTheme(name);
  $('styles').append(button);
}
function changeTheme(name) {
  look().theme = name;
  $('theme').value = name;
  render();
}
$('zoomTheme').replaceChildren(...Array.from($('theme').options, o => o.cloneNode(true)));
$('zoomTheme').onchange = () => changeTheme($('zoomTheme').value);
$('zoomPulse').onclick = () => $('pulse').click();
$('applySong').onclick = () => {
  const cue = cues[index];
  const keys = ['theme', ...Object.keys(drivers), 'depth', 'attack', 'release', ...layers.map(([id]) => id)];
  let count = 0;
  cues.forEach((other, n) => {
    if (other.preset !== 'Worship' || other.group !== cue.group) return;
    const config = drafts.get(n) || defaults(other);
    for (const key of keys) config[key] = structuredClone(look()[key]);
    drafts.set(n, config);
    count++;
  });
  notice('Main background applied to ' + count + ' cues in ' + cue.title + ' for this rehearsal.');
};

// Cached soft sprites keep the particle pass independent of screen resolution.
function spark(color) {
  const canvas = make('canvas');
  canvas.width = canvas.height = 64;
  const ctx = canvas.getContext('2d');
  const g = ctx.createRadialGradient(32,32,0,32,32,32);
  for (const [at,c] of [[0,'#ffffff'],[.09,'#fffade'],[.16,color],[.32,color+'5c'],[1,color+'00']]) g.addColorStop(at,c);
  ctx.fillStyle = g; ctx.fillRect(0,0,64,64);
  return canvas;
}
const sparks = [spark('#80ffe8'), spark('#afaaff'), spark('#ff9738'), spark('#ffca7b')];
const stars = Array.from({length:560}, () => ({
  u: Math.random(), v: Math.random(), phase: Math.random()*6.28, size: Math.random()**3, depth: Math.random()
}));
let travel = 0;
function particles(t, energy, ctx = $('dust').getContext('2d'), theme = look().theme, alpha = 1) {
  const sprites = follows() ? matchedSparks : null;
  const hot = theme === 'Embers' || theme === 'Dawn';
  if (ctx.canvas === $('dust')) ctx.clearRect(0,0,960,540);
  ctx.globalCompositeOperation = 'lighter';
  for (const s of stars) {
    let x, y, fade = 1;
    if (theme === 'Orbit') {
      const a = s.phase + t * (.03 + s.depth*.04);
      const r = 360 + s.u*210;
      const dx = Math.cos(a)*r, dy = Math.sin(a)*r*(.35+s.v*.26);
      x = 480 + dx*.96 + dy*.28; y = 270 - dx*.28 + dy*.96;
    } else if (hot) {
      const age = (s.v + t*(.035+s.depth*.045)) % 1;
      y = 558 - age*(140+400*s.depth);
      x = s.u*1000 - 20 + Math.sin(s.phase+t*.43+y*.009)*32 + 45*age;
      fade = (1-age*age) * Math.min(1, (y/430)**3);
    } else {
      y = 560 - (s.v*580 + t*5*(.2+s.depth)) % 580;
      x = s.u*1000 - 20 + Math.sin(s.phase+t*.4+y*.008)*12;
    }
    // Attenuate sparkle behind the center of the lyric field.
    const edge = Math.min(1, ((x-480)/410)**2 + ((y-270)/180)**2);
    const strength = fade * (.04 + .96*edge*edge);
    const radius = (2 + s.size*8 + (hot ? 3 : 0)) * (1 + energy*.92);
    ctx.globalAlpha = alpha * strength * (.26 + .26*s.depth + .12*Math.sin(s.phase+t) + energy*.36);
    const height = hot ? radius*(1.2+s.depth*.8) : radius;
    const sprite = sprites ? sprites[Number(s.u>.5)] : sparks[(hot ? 2 : 0) + Number(s.u>.5)];
    ctx.drawImage(sprite, x-radius, y-height, radius*2, height*2);
  }
}
// Sample only the visible, center-cropped portion of a local video. Never seek the player.
const probe = make('canvas');
probe.width = 64;
probe.height = 36;
const sampler = probe.getContext('2d', {willReadFrequently:true});
let film = $('film'), pendingFilm, profile, previousPixels, lastSample = 0, matchedSparks;
const follows = () => !!profile && $('match').checked && look().film.enabled &&
  look().theme !== 'Off' && look().preset !== 'Video';

function analyse(frame, previous) {
  const w = probe.width, h = probe.height;
  const scale = Math.max(w/frame.videoWidth, h/frame.videoHeight);
  const sw = w/scale, sh = h/scale;
  sampler.drawImage(frame, (frame.videoWidth-sw)/2, (frame.videoHeight-sh)/2, sw, sh, 0, 0, w, h);
  const pixels = sampler.getImageData(0,0,w,h).data;
  const luminance = [], rgb = [0,0,0];
  let delta = 0, weight = 0;
  for (let i=0; i<pixels.length; i+=4) {
    const r=pixels[i], g=pixels[i+1], b=pixels[i+2];
    const x=(i/4)%w, y=Math.floor(i/(4*w));
    if (x>=6 && x<58 && y>=9 && y<27) luminance.push((.213*r+.715*g+.072*b)/255);
    const chroma = Math.max(r,g,b)-Math.min(r,g,b);
    const importance = 1 + chroma*chroma/200;
    weight += importance;
    for (let k=0;k<3;k++) {
      rgb[k] += pixels[i+k]*importance;
      if (previous) delta += Math.abs(pixels[i+k]-previous[i+k]);
    }
  }
  luminance.sort((a,b)=>a-b);
  const bright = luminance[Math.floor(luminance.length*.92)];
  const motion = Math.min(1,delta/(w*h*3*38));
  return { pixels, bright, motion, rgb:rgb.map(v=>v/weight) };
}

function paletteFor(rgb) {
  const lo=Math.min(...rgb), range=Math.max(...rgb)-lo;
  if (range<12) return ['#b1bed2','#f8f2df'];
  const tone = floor => '#' + rgb.map(v=>Math.round(floor+(255-floor)*(v-lo)/range).toString(16).padStart(2,'0')).join('');
  return [tone(50),tone(163)];
}

function updateMatch(frame, fresh) {
  const sample = analyse(frame, fresh ? null : previousPixels);
  previousPixels = sample.pixels;
  if (fresh) profile = {rgb:sample.rgb, bright:sample.bright, motion:0};
  // Darken quickly on bright cuts. Relax slowly to avoid visible pumping.
  const smooth = (a,b,rise,fall) => a+(b-a)*(a<b ? rise : fall);
  profile.bright = smooth(profile.bright,sample.bright,.85,.14);
  profile.motion = smooth(profile.motion,sample.motion,.48,.12);
  profile.rgb = profile.rgb.map((v,i)=>smooth(v,sample.rgb[i],.18,.18));
  if (fresh || profile.rgb.some((v,i)=>Math.abs(v-profile.anchor[i])>9)) {
    profile.anchor = [...profile.rgb];
    profile.colors = paletteFor(profile.rgb);
    matchedSparks = profile.colors.map(spark);
  }
}

// Reuse a single decoded frame for all three thumbnails. The sampling canvas
// already has the same center crop as the audience view.
let thumbnailsUseVideo = false;
function updateThumbnails() {
  const active = !!profile && !film.hidden;
  if (!active && !thumbnailsUseVideo) return;
  thumbnailsUseVideo = active;
  for (const button of $('styles').children) {
    const canvas = button.firstElementChild, ctx = canvas.getContext('2d');
    const name = button.dataset.theme;
    if (!active) { paint(ctx,name); continue; }
    ctx.save();
    ctx.scale(canvas.width/960, canvas.height/540);
    ctx.drawImage(probe,0,0,960,540);
    if (!bypass && !$('dust').hidden) particles(travel, .45, ctx, name, levelFor('dust')/100);
    ctx.restore();
  }
}

function adapt() {
  updateThumbnails();
  const enabled = follows(), cfg = look();
  const [a,b] = enabled ? profile.colors : styles[cfg.theme] || ['#ffbc71','#fdb4a6'];
  const key = a+b;
  if ($('glow').dataset.palette !== key) {
    $('glow').dataset.palette = key;
    $('glow').style.background = 'radial-gradient(ellipse at 7% 25%,'+a+',transparent 44%),radial-gradient(ellipse at 89% 86%,'+b+',transparent 50%)';
  }
  $('energy').disabled = !enabled || bypass;
  if (profile) {
    $('swatch').style.background = 'linear-gradient(115deg,'+a+','+b+')';
    const status = bypass ? 'Effects bypassed' : !cfg.film.enabled ? 'Video hidden' :
      !enabled ? 'Manual mix' : (profile.bright>.65 ? 'Bright' : profile.bright<.33 ? 'Dark' : 'Medium') +
        ' · ' + (profile.motion>.36 ? 'High motion' : 'Low motion');
    if ($('reading').textContent !== status) $('reading').textContent = status;
  }
}
function levelFor(id) {
  const cfg = look(), layer = cfg[id];
  if (!follows() || layer.manual) return layer.opacity;
  const energy = Number($('energy').value);
  const room = 1-profile.motion*.83;
  if (id === 'shade') return Math.round(22+75*profile.bright);
  if (id === 'dust') return Math.round(Math.min(95,energy*room*78));
  if (id === 'glow') return Math.round(energy*room*(1-.74*profile.bright)*27);
  return layer.opacity;
}
function disposeVideo(video) {
  if (!video) return;
  video.pause();
  if (video.src) URL.revokeObjectURL(video.src);
  video.removeAttribute('src');
  video.load();
}
function removeVideo() {
  disposeVideo(pendingFilm);
  pendingFilm = null;
  disposeVideo(film);
  previousPixels = profile = matchedSparks = null;
  $('videoName').textContent = '';
  $('videoTools').hidden = $('removeVideo').hidden = true;
  $('pickText').textContent = 'Choose video';
  notice('');
  render();
}
$('removeVideo').onclick = removeVideo;
$('match').onchange = $('energy').onchange = render;
$('restoreMatch').onclick = () => {
  for (const [id] of layers) delete look()[id].manual;
  $('match').checked = true;
  render();
};
$('videoFile').onchange = async e => {
  const file = e.target.files[0];
  if (!file) return;
  e.target.value = '';
  disposeVideo(pendingFilm);
  const candidate = make('video');
  pendingFilm = candidate;
  candidate.muted = candidate.loop = candidate.playsInline = true;
  candidate.src = URL.createObjectURL(file);
  $('pickText').textContent = 'Loading…';
  try {
    await candidate.play();
    if (pendingFilm !== candidate) return;
    updateMatch(candidate,true);
  } catch {
    if (pendingFilm !== candidate) return;
    pendingFilm = null;
    disposeVideo(candidate);
    $('pickText').textContent = profile ? 'Replace video' : 'Choose video';
    notice('Video could not play. The current background is unchanged.');
    return;
  }
  const old = film;
  candidate.id = 'film';
  old.replaceWith(candidate);
  film = candidate;
  pendingFilm = null;
  disposeVideo(old);
  $('videoName').textContent = $('videoName').title = file.name;
  $('videoTools').hidden = $('removeVideo').hidden = false;
  $('pickText').textContent = 'Replace video';
  notice('');
  render();
};

// Analyse only a deliberately selected local file. No microphone or network audio.
const audio = new Audio();
let context, analyser, samples, pulse = false;
function setPulse(on) {
  pulse = on;
  $('pulse').setAttribute('aria-pressed', String(on));
  $('pulse').textContent = on ? 'Stop pulse' : 'Test pulse';
  $('zoomPulse').textContent = $('pulse').textContent;
  $('zoomPulse').setAttribute('aria-pressed', String(on));
  if (on) audio.pause();
}
$('pulse').onclick = () => setPulse(!pulse);
$('track').onchange = e => {
  const file = e.target.files[0];
  if (!file) return;
  setPulse(false);
  audio.pause();
  if (audio.src) URL.revokeObjectURL(audio.src);
  audio.src = URL.createObjectURL(file);
  $('trackName').textContent = file.name;
  $('zoomPlay').hidden = $('play').hidden = false;
  e.target.value = '';
};
$('zoomPlay').onclick = () => $('play').click();
audio.onplay = audio.onpause = audio.onended = () => {
  $('zoomPlay').textContent = $('play').textContent = audio.paused ? 'Play' : 'Pause';
};
$('play').onclick = async () => {
  if (!audio.paused) return audio.pause();
  setPulse(false);
  try {
    if (!context) {
      context = new AudioContext();
      analyser = context.createAnalyser();
      analyser.smoothingTimeConstant = 0;
      spectrum = new Float32Array(analyser.frequencyBinCount);
      samples = new Float32Array(analyser.fftSize);
      context.createMediaElementSource(audio).connect(analyser);
      // Deliberately omit the speakers. The meter and effects use a silent analysis bus.
    }
    await context.resume();
    await audio.play();
    notice('');
  } catch { notice('This browser could not decode the recording. Try a WAV file.'); }
};
const reduced = matchMedia('(prefers-reduced-motion: reduce)');
const envelope = { off: 0, mix: 0, bass: 0, mid: 0, high: 0 };
let previous = 0, spectrum;
function frequencyPeak(low, high) {
  const resolution = context.sampleRate / analyser.fftSize;
  let peak = -Infinity;
  for (let i=Math.ceil(low/resolution); i < Math.min(spectrum.length, Math.ceil(high/resolution)); i++) {
    peak = Math.max(peak, spectrum[i]);
  }
  return Math.min(1, Math.max(0,(peak+64)/48));
}
function readBands(ms) {
  if (pulse) {
    const beat = ms/640;
    return {mix:.5+.5*Math.sin(beat*2), bass:Math.exp(-5*(beat%1)),
      mid:(.5+.5*Math.sin(beat*1.6))**2, high:Math.exp(-5*((beat*2+.5)%1))};
  }
  if (!analyser || audio.paused || audio.readyState < 2) return {mix:0,bass:0,mid:0,high:0};
  analyser.getFloatTimeDomainData(samples);
  analyser.getFloatFrequencyData(spectrum);
  let power = 0;
  for (const x of samples) power += x*x;
  return {mix: Math.min(1, Math.max(0, Math.sqrt(power/samples.length) - .008)*4),
    bass:frequencyPeak(35,200), mid:frequencyPeak(200,3000), high:frequencyPeak(3000,14000)};
}
function frame(ms) {
  requestAnimationFrame(frame);
  if (ms-previous < 32) return;
  const dt = Math.min(100, ms-previous);
  previous = ms;
  const cfg = look(), signal = readBands(ms);
  for (const [band,value] of Object.entries(signal)) {
    const delta = value-envelope[band];
    envelope[band] += delta * (1 - Math.exp(-dt / (delta > 0 ? cfg.attack : cfg.release)));
    if (band !== 'mix') $(band+'Meter').value = envelope[band];
  }
  const status = (pulse ? 'Test' : audio.paused ? 'Idle' : 'Silent analysis') + ' · ' + Math.round(envelope.mix*100) + '%';
  if ($('level').textContent !== status) $('level').textContent = status;
  if (profile && ms-lastSample >= 200 && film.readyState >= 2 && !film.hidden && !film.paused) {
    lastSample = ms;
    updateMatch(film,false);
    adapt();
  }
  if ($('effects').hidden) {
    film.style.opacity = '1';
    film.style.mixBlendMode = 'normal';
    return;
  }
  const energy = follows() ? Number($('energy').value) * (1-profile.motion*.75) : 1;
  const drive = key => Math.min(1, envelope[cfg[key]] * cfg.depth / 100 * energy);
  for (const [id] of layers) {
    const amount = levelFor(id);
    const slider = $(id+'Opacity');
    if (Number(slider.value) !== amount) slider.value = amount;
    const label = amount + '%';
    const automatic = follows() && !cfg[id].manual && id !== 'film';
    slider.title = automatic ? 'Matched to video. Adjust to override.' : 'Manual opacity';
    if (slider.nextElementSibling.value !== label) slider.nextElementSibling.value = label;
    const base = amount / 100;
    const modulation = id === 'glow' ? drive('bloom') : id === 'film' ? drive('videoLevel') : 0;
    $(id).style.opacity = String(base + (1-base)*modulation);
  }
  if (!reduced.matches) {
    travel += dt/1000 * (.65*energy + drive('speed')*5);
    $('glow').style.transform = 'scale(' + (1 + drive('bloom')*.35) + ') rotate(' + (Math.sin(travel*.18)*7) + 'deg)';
  }
  if (!$('dust').hidden) particles(travel, drive('sparkle'));
}
loadCues(sample, 'Sample service');
particles(0,0);
requestAnimationFrame(frame);
if (location.hash === '#service' && location.protocol !== 'file:') {
  (async () => {
    try {
      const token = localStorage.getItem('kit-remote:token');
      if (!token) throw Error('Not paired');
      const response = await fetch('/api/presenter', {headers:{'X-Kit-Token':token}, cache:'no-store', redirect:'error'});
      if (!response.ok) throw Error('Unavailable');
      const data = await response.json();
      if (!sourceRevision) loadService(data.service);
    } catch { if (!sourceRevision) notice('Could not read any service text. Showing the sample instead.'); }
  })();
}
