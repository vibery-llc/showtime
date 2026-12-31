// A local audition bus. Only a deliberate music selection AND Monitor can reach
// the browser's default output. Presenter transport requires an explicit lock for each song.
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const clock = s => Math.floor(s / 60) + ':' + String(Math.floor(s % 60)).padStart(2, '0');
  const colors = ['#77dacc', '#79baff', '#e0a3fa', '#f4b478', '#f493a8'];
  const el = (tag, text) => {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  };
  const manifestLimit = 1024 * 1024;
  const loaded = new Map(); // Retain file handles only. Decode one song at a time.
  let songs = [], selected, song, revision = 0;
  let transport = 0;
  let audio, sources = [], started = null, offset = 0, loop, frame, heartbeat, monitoring = false, loading = false;

  // Presenter owns the arrangement. The WAVs and their markers stay in recording order.
  const family = label => label.trim().replace(/\s+/g, ' ').toLowerCase();
  const palette = {
    prechorus: '#e08a2e', postchorus: '#c9572c', chorus: '#d9476b', refrain: '#d9476b',
    bridge: '#8a55d6', tag: '#2f9e6a', hook: '#2f9e6a', vamp: '#2f9e6a',
    intro: '#6b7686', outro: '#6b7686', ending: '#6b7686', interlude: '#6b7686',
    instrumental: '#6b7686', turnaround: '#6b7686', coda: '#6b7686', blank: '#3a4250'
  };
  function sectionColor(label) {
    const name = family(label).replace(/[\s-]/g, '');
    return palette[Object.keys(palette).find(k => name.startsWith(k))] || '#3f7bd9';
  }

  let presenter, link, sending = false, editing = false;
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  function arrangement(state) {
    const item = state?.service.items.find(i => i.id === selected?.id);
    if (!item?.songId) return null;
    const heads = item.slides.filter(s => s.piece === 0);
    if (!heads.length || heads.some((s, i) => s.part !== i)) return null;
    return { itemId: item.id, songId: item.songId, key: item.key || item.song?.key || '',
      repeats: item.recordingRepeats || [], sources: item.song?.sections?.map(s => s.label),
      order: heads.map(s => s.section), labels: heads.map(s => s.label) };
  }

  // Keep each occurrence's original audio range, even after removing another repeat.
  function align(source, plan) {
    const used = new Map();
    let at = 0;
    return plan.labels.map((label, i) => {
      const name = family(label);
      const matches = source.filter(p => family(p.label) === name);
      if (!matches.length) throw Error('Missing audio for “' + label + '”. Match the section names before locking.');
      const occurrence = used.get(name) || 0;
      used.set(name, occurrence + 1);
      const clip = matches[(plan.repeats[i] ?? occurrence) % matches.length];
      const part = { ...clip, label, section: plan.order[i], at, from: clip.at, end: at + (clip.end - clip.at) };
      at = part.end;
      return part;
    });
  }

  function showLink() {
    const plan = arrangement(presenter);
    $('lock').hidden = !plan && !link;
    $('lock').setAttribute('aria-pressed', !!link);
    $('lock').textContent = link ? 'Unlock Presenter' : 'Lock to Presenter';
    $('lock').disabled = editing || sending || (!link && started !== null);
    $('syncNote').hidden = !plan && !link;
    $('syncNote').textContent = link
      ? 'Linked · Play sends sections to Presenter outputs. Names and order are shared. WAV files stay unchanged.'
      : 'Lock to share edits and send section starts to Presenter outputs during playback.';
    $('orderTools').hidden = !link;
    $('split').hidden = !!link;
    $('editSection').textContent = link ? 'Rename section' : 'Edit section';
  }

  function unlock(reason) {
    if (!link) return;
    const original = link.source;
    link = null;
    $('sectionDialog').close();
    stop();
    song.parts = original;
    song.duration = original.at(-1).end;
    drawPlayer();
    if (reason) $('notice').textContent = reason;
  }

  function installOrder(plan, parts) {
    stop();
    link.plan = plan;
    link.last = -1;
    song.parts = parts;
    song.duration = parts.at(-1).end;
    drawPlayer();
  }

  $('lock').onclick = () => {
    if (link) return unlock('Unlinked. Showing the original recording order.');
    const plan = arrangement(presenter);
    if (!plan || !song || started !== null) return;
    try {
      const position = partAt(offset);
      const parts = align(song.parts, plan);
      const target = offset > 0 && parts.find(p => p.from === position.at);
      link = { plan, source: song.parts, last: -1 };
      installOrder(plan, parts);
      if (target) seek(target.at);
      $('notice').textContent = '';
    } catch (e) { $('notice').textContent = e.message; }
  };

  function saveRecording(parts, draft) {
    const saved = loaded.get(selected.id);
    saved.draft = draft;
    saved.files = [...saved.files.filter(f => f.name.toLowerCase() !== 'song.json'),
      new File([draft], 'song.json', { type: 'application/json' })];
    return sections(parts, link ? link.source.at(-1).end : song.duration);
  }

  function nameTaken(from, to) {
    return family(from) !== family(to) && link.source.some(p => family(p.label) === family(to));
  }

  function refreshLink(state) {
    const plan = arrangement(state);
    const old = link.plan;
    if (!plan || plan.songId !== old.songId || plan.key !== old.key) {
      unlock('Presenter changed the song or key. Check the set before locking again.');
      return;
    }
    if (same(old, plan)) return;
    $('sectionDialog').close();
    const replacements = new Map();
    // Reordering blocks in the words editor changes indices, not recording labels.
    const before = old.sources || old.labels;
    const after = plan.sources || plan.labels;
    const gone = [...new Set(before.filter(label => !after.includes(label)))];
    const added = [...new Set(after.filter(label => !before.includes(label)))];
    if (gone.length && added.length) {
      if (gone.length !== 1 || added.length !== 1 || before.length !== after.length ||
          before.some((label, i) => label !== after[i] && label !== gone[0])) {
        unlock('Presenter changed multiple sections. Check recording names before locking again.');
        return;
      }
      if (nameTaken(gone[0], added[0])) {
        unlock('Presenter used an existing recording name. Check the markers before linking.');
        return;
      }
      replacements.set(family(gone[0]), added[0]);
    }
    const parts = link.source.map(p => ({...p.marker, label: replacements.get(family(p.label)) || p.label}));
    const text = manifest(parts);
    if (new Blob([text]).size > manifestLimit) throw Error('Updated song.json exceeds 1 MB.');
    const aligned = align(sections(parts, link.source.at(-1).end), plan);
    if (replacements.size) link.source = saveRecording(parts, text);
    installOrder(plan, aligned);
    $('notice').textContent = 'Presenter arrangement updated. Check the sections before playing.';
  }

  async function command(action) {
    const { itemId, songId } = link.plan;
    const r = await window.ShowtimeBar.ask('POST', '/api/presenter', {itemId, songId, ...action});
    if (r.status !== 200) throw Error(r.data.error || 'Could not update Presenter.');
    return r.data;
  }

  async function changeOrder(direction) {
    if (!link || sending || editing || started !== null) return;
    const current = link;
    const {order, labels} = link.plan;
    const index = song.parts.indexOf(partAt(offset));
    const next = [...order];
    const clips = [...song.parts];
    const [clip] = clips.splice(index, 1);
    if (direction) clips.splice(index + direction, 0, clip);
    const [section] = next.splice(index, 1);
    if (direction) next.splice(index + direction, 0, section);
    editing = true;
    $('deck').inert = true;
    try {
      const state = await command({ command:'tracks.order', order, next, was:labels,
        places: clips.map(p => song.parts.indexOf(p)), recordingRepeats: link.plan.repeats });
      if (link !== current) return;
      presenter = state;
      refreshLink(state);
      if (link) seek(song.parts[Math.min(index + direction, song.parts.length - 1)].at);
    } catch (e) { if (link === current) $('notice').textContent = e.message; }
    finally { editing = false; $('deck').inert = loading; showLink(); }
  }
  $('earlier').onclick = () => changeOrder(-1);
  $('later').onclick = () => changeOrder(1);
  $('omit').onclick = () => changeOrder(0);

  // A single in-flight take prevents a late response from replacing a newer position.
  async function follow(index, t) {
    if (!link || editing || started === null) return;
    const wrapped = t < link.time;
    link.time = t;
    if (wrapped) link.last = -1;
    if (sending || link.last === index) return;
    const current = link;
    sending = true;
    const start = !!link.start;
    link.start = false;
    const outgoing = link.last;
    link.last = index;
    try {
      const state = await command({ command:'tracks.take', start, outgoing, parts:link.plan.labels, part:index,
        key:link.plan.key, rev:presenter.rev, take:presenter.live.take });
      if (link === current) presenter = state;
    } catch (e) {
      if (link === current) unlock('Presenter sync stopped. ' + e.message);
    } finally { sending = false; showLink(); if (started === null) tick(); }
  }

  function drawSet() {
    $('count').textContent = songs.length;
    $('setlist').replaceChildren(...songs.map((item, n) => {
      const button = el('button', '');
      const name = el('span', item.title);
      const saved = loaded.get(item.id);
      name.append(el('small', saved ? clock(saved.duration) + ' · ' + saved.count + ' stems' : 'No stems'));
      button.append(el('b', String(n + 1).padStart(2, '0')), name, el('em', item.key));
      button.setAttribute('aria-current', item === selected);
      button.onclick = () => { if (item !== selected) select(item); };
      return button;
    }));
  }

  function select(item) {
    link = null;
    $('sectionDialog').close();
    revision++;
    loading = false;
    stop();
    song = loop = null;
    selected = item;
    $('title').textContent = item.title;
    $('notice').textContent = '';
    drawSet();
    drawPlayer();
    if (loaded.has(item.id)) load(loaded.get(item.id).files);
  }

  // Keep only the edited text when the binding becomes invalid. Never reuse
  // stems or enable playback under a different Presenter key.
  function detach(saved) {
    if (!saved?.draft) return;
    const entry = el('details', '');
    const label = [saved.title, saved.key].filter(Boolean).join(' · ');
    entry.append(el('summary', 'Previous edits · ' + label));
    const text = el('textarea', '');
    text.readOnly = true;
    text.value = saved.draft;
    text.setAttribute('aria-label', label + ' song.json');
    text.onfocus = () => text.select();
    const download = el('button', 'Download song.json');
    download.onclick = () => downloadSong(text.value);
    entry.append(text, download);
    $('detached').prepend(entry);
  }

  function updateSet(items) {
    const next = items.filter(i => i.type === 'song').map(i => ({
      id: i.id, title: i.title, key: i.key || i.song?.key || ''
    }));
    if (selected && JSON.stringify(next) === JSON.stringify(songs)) return;
    songs = next;
    if (!songs.length) {
      $('connection').textContent = 'Add songs in Presenter or rehearse a local song.';
      songs = [{ id: null, title: 'Local rehearsal', key: '' }];
    }
    for (const [id, saved] of loaded) {
      if (!songs.some(i => i.id === id && i.title === saved.title && i.key === saved.key)) {
        detach(saved);
        loaded.delete(id);
      }
    }
    const same = songs.find(i => i.id === selected?.id && i.title === selected.title && i.key === selected.key);
    if (!same) select(songs[0]);
    else {
      selected = same;
      drawSet();
      metadata();
    }
  }

  function cue(name) {
    // Fail closed for joined labels such as CUEVOX and SpokenCues.
    return /click|guide|metronome|countin|cue|split/.test(name.toLowerCase().replace(/[^a-z]/g, ''));
  }

  function sections(markers, duration) {
    const list = markers.filter(m => m.slide == null).sort((a, b) => a.at - b.at);
    if (!list.length || list[0].at > 0) list.unshift({ at: 0, label: list.length ? 'Start' : 'Full song' });
    return list.map(({ at, label }, n) => {
      const end = list[n + 1]?.at ?? duration;
      if (!Number.isFinite(at) || at < 0 || at >= end || typeof label !== 'string' || !label.trim())
        throw Error('Check the labels and section times in song.json.');
      return { at, label, end, marker: list[n] };
    });
  }

  async function load(files) {
    unlock();
    const request = ++revision;
    loading = true;
    stop();
    $('notice').textContent = 'Reading local files…';
    $('play').disabled = $('stop').disabled = $('loop').disabled = true;
    $('deck').inert = true;
    try {
      const wav = files.filter(f => /\.wav$/i.test(f.name));
      const json = files.find(f => f.name.toLowerCase() === 'song.json');
      if (!wav.length) throw Error('Select at least one WAV file.');
      if (json && json.size > manifestLimit) throw Error('Choose a song.json under 1 MB.');
      const original = json ? await json.text() : '{}';
      const info = JSON.parse(original);
      if (selected.key && info.key && selected.key !== info.key)
        throw Error('File key ' + info.key + ' differs from Presenter (' + selected.key + '). Check the song.');
      const decoder = new OfflineAudioContext(1, 1, 24000);
      const stems = [];
      let duration, bytes = 0;
      for (const file of wav) {
        if (request !== revision) return;
        if (file.size > 192 * 1024 * 1024) throw Error('Use WAV files under 192 MB each.');
        const buffer = await decoder.decodeAudioData(await file.arrayBuffer());
        bytes += buffer.numberOfChannels * buffer.length * 4;
        if (bytes > 512 * 1024 * 1024) throw Error('Select fewer stems for this rehearsal.');
        if (duration && duration !== buffer.duration) throw Error('Stem lengths differ. Export the same range for all tracks.');
        duration = buffer.duration;
        const role = info.stems?.[file.name];
        const locked = cue(file.name) || String(role).toLowerCase() === 'cue';
        stems.push({ name: file.name, buffer, locked, included: !locked && role === 'music' });
      }
      if (request !== revision) return;
      song = { stems, duration, info, original, parts: sections(info.markers || [], duration) };
      const previous = loaded.get(selected.id);
      const reopening = previous?.files === files;
      if (!reopening) detach(previous);
      loaded.set(selected.id, { ...selected, files, duration, count: stems.length,
        draft: reopening ? previous.draft : null });
      loop = null;
      $('notice').textContent = '';
      drawSet();
      drawPlayer();
    } catch (e) {
      if (request === revision) {
        $('notice').textContent = e.message || 'Could not read the files. Check the WAVs and song.json.';
      }
    } finally {
      if (request === revision) {
        loading = false;
        $('deck').inert = false;
        $('play').disabled = $('stop').disabled = $('loop').disabled = !song;
        mix();
      }
    }
  }

  function position() {
    if (started === null) return offset;
    const now = offset + audio.currentTime - started;
    return loop ? loop.at + (now - loop.at) % (loop.end - loop.at) : Math.min(now, song.duration);
  }

  function halt() {
    transport++;
    cancelAnimationFrame(frame);
    clearInterval(heartbeat);
    sources.forEach(s => { s.stop(); s.disconnect(); });
    sources = [];
    started = null;
    $('play').setAttribute('aria-label', 'Play');
    $('play').querySelector('path').setAttribute('d', 'M6 4v16l13-8z');
  }

  function stop() {
    halt();
    offset = 0;
    loop = null;
    monitoring = false;
    mix();
    tick();
  }

  function mix() {
    $('sound').textContent = monitoring ? 'Monitor on' : 'Monitor off';
    $('monitor').setAttribute('aria-pressed', monitoring);
    const included = song?.stems.filter(s => s.included).length || 0;
    $('monitor').disabled = loading || (!included && !monitoring);
    song?.stems.forEach(s => {
      if (s.gain) s.gain.gain.value = monitoring && s.included && !s.locked ? 0.5 / included : 0;
    });
  }

  function play() {
    if (link) link.last = -1;
    if (offset >= song.duration) offset = loop?.at || 0;
    const schedule = [];
    const spans = loop ? [loop] : link ? song.parts.filter(p => p.end > offset) :
      [{ at: 0, end: song.duration }];
    for (const stem of song.stems.filter(s => !s.locked)) {
      stem.gain = audio.createGain();
      stem.gain.connect(audio.destination);
      for (const part of spans) {
        const source = audio.createBufferSource();
        const from = part.from ?? part.at;
        const start = Math.max(offset, part.at);
        source.buffer = stem.buffer;
        if (loop) {
          source.loop = true;
          source.loopStart = from;
          source.loopEnd = from + (part.end - part.at);
        }
        source.connect(stem.gain);
        schedule.push({source, delay: start - offset, at: from + (start - part.at), length: part.end - start});
      }
    }
    sources = schedule.map(s => s.source);
    mix();
    started = audio.currentTime;
    // Background tabs can play audio while the browser suspends visual frames.
    if (link) heartbeat = setInterval(() => {
      cancelAnimationFrame(frame);
      tick();
    }, 200);
    for (const s of schedule) {
      if (loop) s.source.start(started, s.at);
      else s.source.start(started + s.delay, s.at, s.length);
    }
    $('play').setAttribute('aria-label', 'Pause');
    $('play').querySelector('path').setAttribute('d', 'M6 4h4v16H6zM14 4h4v16h-4z');
    tick();
  }

  function partAt(t) {
    return song.parts.find(p => t < p.end) || song.parts.at(-1);
  }

  function seek(t) {
    const running = started !== null;
    halt();
    if (loop) loop = partAt(t);
    offset = t;
    if (running && t < song.duration) play();
    else tick();
  }

  function tick() {
    const t = position();
    $('elapsed').textContent = clock(t);
    $('loop').setAttribute('aria-pressed', !!loop);
    if (!song) return;
    if (t >= song.duration) { offset = t; halt(); }
    $('seek').value = t;
    $('cursor').style.left = (100 * t / song.duration) + '%';
    const part = partAt(t);
    const index = song.parts.indexOf(part);
    const at = Number(t.toFixed(3));
    $('editSection').disabled = started !== null || sending;
    $('earlier').disabled = started !== null || index === 0 || sending;
    $('later').disabled = started !== null || index === song.parts.length - 1 || sending;
    $('omit').disabled = started !== null || song.parts.length < 2 || sending;
    $('lock').disabled = editing || sending || (!link && started !== null);
    follow(index, t);
    $('split').disabled = started !== null || at <= part.at || at >= part.end;
    if ($('jump').selectedIndex !== index) $('jump').selectedIndex = index;
    $('current').textContent = part.label + ' · ' + clock(part.end - part.at) + (loop ? ' · Looping' : '');
    markCurrent(index);
    if (started !== null) frame = requestAnimationFrame(tick);
  }

  function lane(stem, n) {
    const row = el('div', '');
    row.className = 'lane';
    const color = stem.locked ? '#bec9d8' : colors[n % colors.length];
    row.style.setProperty('--color', color);
    const button = el('button', stem.name.replace(/\.wav$/i, ''));
    button.title = stem.name;
    button.disabled = stem.locked;
    const role = el('small', '');
    button.append(role);
    function label() {
      button.setAttribute('aria-pressed', stem.included);
      role.textContent = stem.locked ? 'Cue · locked' : stem.included ? 'Music' : 'Add to mix';
    }
    label();
    button.onclick = () => { stem.included = !stem.included; label(); mix(); };
    const canvas = document.createElement('canvas');
    canvas.width = 1800;
    canvas.height = 150;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = color;
    const buffer = stem.buffer;
    const channels = Array.from({ length: buffer.numberOfChannels }, (_, i) => buffer.getChannelData(i));
    const step = song.duration / canvas.width;
    let segment = 0;
    for (let x = 0; x < canvas.width; x++) {
      let peak = 0;
      while (segment + 1 < song.parts.length && song.parts[segment].end <= x * step) segment++;
      const part = song.parts[segment];
      const shift = (part.from ?? part.at) - part.at;
      const left = Math.max(0, Math.floor((x * step + shift) * buffer.sampleRate));
      const right = Math.min(buffer.length, Math.ceil((Math.min(part.end, (x + 1) * step) + shift) * buffer.sampleRate));
      for (const channel of channels) {
        for (let i = left; i < right; i++)
          peak = Math.max(peak, Math.abs(channel[i]));
      }
      const height = Math.max(1, Math.sqrt(peak) * 70);
      ctx.fillRect(x, 75 - height, 1, height * 2);
    }
    canvas.onclick = e => seek(song.duration * e.offsetX / canvas.getBoundingClientRect().width);
    row.append(button, canvas);
    return row;
  }

  function metadata() {
    const bpm = song?.info.bpm;
    const key = selected.key || song?.info.key;
    $('index').textContent = [selected.id ? 'Song ' + (songs.indexOf(selected) + 1) : 'Local session',
      key && 'Key ' + key, bpm && bpm + ' BPM'].filter(Boolean).join(' · ');
  }

  function drawPlayer() {
    metadata();
    showLink();
    $('deck').inert = loading;
    $('deck').hidden = !song;
    $('empty').hidden = !!song;
    $('addText').textContent = song ? 'Replace stems' : 'Load stems';
    $('play').disabled = $('stop').disabled = $('loop').disabled = !song;
    $('duration').textContent = clock(song?.duration || 0);
    $('songText').value = '';
    $('copySong').open = false;
    $('sectionMap').replaceChildren();
    $('sectionMap').hidden = true;
    $('lanes').replaceChildren();
    $('sections').replaceChildren();
    $('jump').replaceChildren();
    mix();
    if (!song) return;
    $('seek').max = song.duration;
    drawSections();
    $('lanes').replaceChildren(...song.stems.map(lane));
    tick();
  }

  function markCurrent(index) {
    const map = $('sectionMap');
    const strip = $('sections');
    if (strip.children[index]?.getAttribute('aria-current') === 'true') return;
    for (const group of [strip, map]) {
      group.querySelector('[aria-current=true]')?.removeAttribute('aria-current');
      group.children[index]?.setAttribute('aria-current', 'true');
    }
    followSection(index);
  }

  // Scroll just the map. Moving the page mid-song would hide the transport.
  function followSection(index) {
    const map = $('sectionMap');
    if (map.hidden) return;
    const box = map.getBoundingClientRect();
    const active = map.children[index].getBoundingClientRect();
    if (active.top < box.top) map.scrollTop += active.top - box.top;
    else if (active.bottom > box.bottom) map.scrollTop += active.bottom - box.bottom;
  }

  function fitSections() {
    if (!song) return;
    const strip = $('sections');
    const buttons = Array.from(strip.children);
    // Measure intrinsic label widths even when showing numbers, so resizing
    // back to a wide view can restore the original proportional labels.
    const crowded = buttons.some(b => b.firstElementChild.offsetWidth + 10 > b.clientWidth);
    strip.classList.toggle('numbered', crowded);
    $('sectionMap').hidden = !crowded;
    if (!crowded) return;
    const widths = buttons.map(b => b.clientWidth);
    buttons.forEach((button, i) => {
      const number = String(i + 1);
      button.dataset.number = widths[i] >= 8 + 9 * number.length ? number : '';
    });
    followSection(song.parts.indexOf(partAt(position())));
  }
  new ResizeObserver(fitSections).observe($('sections'));

  function drawSections() {
    $('sectionMap').replaceChildren();
    $('sections').replaceChildren();
    $('jump').replaceChildren();
    // Adding an implicit start, title or key may exceed the original byte budget.
    // Applied edits already passed the same limit before being cached.
    const text = manifest((link?.source || song.parts).map(p => p.marker));
    $('songText').value = new Blob([text]).size <= manifestLimit ? text : song.original;
    for (const [i, part] of song.parts.entries()) {
      const button = el('button', '');
      button.append(el('span', part.label));
      const jump = el('button', '');
      for (const node of [jump, button]) node.style.setProperty('--part-color', sectionColor(part.label));
      jump.append(el('b', String(i + 1)), el('span', part.label));
      jump.title = button.title = part.label + ' · ' + clock(part.at);
      button.setAttribute('aria-label', (i + 1) + ' · ' + button.title);
      $('sectionMap').append(jump);
      button.style.width = (100 * (part.end - part.at) / song.duration) + '%';
      jump.onclick = button.onclick = () => seek(part.at);
      $('sections').append(button);
      $('jump').append(new Option(clock(part.at) + ' · ' + part.label, part.at));
    }
    fitSections();
  }

  // Only edit section markers. Keep slide markers, routing, and other native fields intact.
  function manifest(parts) {
    const markers = [...parts, ...(song.info.markers || []).filter(m => m.slide != null)]
      .sort((a, b) => a.at - b.at);
    const info = { ...song.info, markers };
    if (!info.title && selected.id) info.title = selected.title;
    if (!info.key && selected.key) info.key = selected.key;
    // Browser audition locks are deliberately broader than native role assignments.
    // Leave even unassigned roles alone when editing the section markers.
    const pretty = JSON.stringify(info, null, 2) + '\n';
    return new Blob([pretty]).size <= manifestLimit ? pretty : JSON.stringify(info);
  }

  function downloadSong(text) {
    const link = el('a', '');
    link.href = URL.createObjectURL(new Blob([text], { type: 'application/json' }));
    link.download = 'song.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
  }
  $('exportSong').onclick = () => {
    downloadSong($('songText').value);
    $('notice').textContent = 'Save song.json beside the WAVs. If the download is unavailable, copy the text below.';
  };
  $('songText').onfocus = () => $('songText').select();

  function editSection(split) {
    if (!song || started !== null || loading) return;
    halt(); // Cancel any pending audio unlock before opening the editor.
    monitoring = false;
    mix();
    const dialog = $('sectionDialog');
    const part = partAt(offset);
    const index = song.parts.indexOf(part) + Number(split);
    const first = index === 0;
    const before = song.parts[index - 1]?.at;
    const at = split ? Number(offset.toFixed(3)) : part.at;
    $('editorTitle').textContent = split ? 'Split section' : 'Edit section';
    $('editorContext').textContent = selected.title + ' · ' + part.label;
    $('sectionName').value = split ? '' : part.label;
    $('sectionTime').value = at;
    const repeats = song.parts.filter(p => family(p.label) === family(part.label)).length;
    if (!split && repeats > 1) $('editorContext').textContent += ' · Rename all ' + repeats + ' repeats';
    $('sectionTime').disabled = first || !!link;
    $('removeSection').hidden = split || !!link;
    $('removeSection').disabled = first;
    $('editError').textContent = '';
    $('editHint').textContent = first ? 'The first section always starts at zero.'
      : 'Start after ' + before + 's and before ' + part.end + 's. Slide cues stay at their original times.';
    if (link) $('editHint').textContent = 'Rename this source section in Presenter and all repeats. Unlock to edit recording times.';
    async function commit(remove) {
      if (!dialog.open || started !== null || loading) return;
      const parts = (link?.source || song.parts).map(p => p.marker);
      const time = $('sectionTime').valueAsNumber;
      const label = $('sectionName').value.trim();
      if (remove) {
        if (split || first) return;
        parts.splice(index, 1);
      } else {
        if (!label || !Number.isFinite(time) || (first ? time !== 0 : time <= before || time >= part.end)) {
          $('editError').textContent = 'Enter a name and a start time within the section limits.';
          return;
        }
        if (!split) {
          for (const [i, marker] of parts.entries()) {
            if (family(marker.label) === family(part.label)) parts[i] = { ...marker, label };
          }
        }
        if (!link) parts.splice(index, split ? 0 : 1, { ...(split ? {} : part.marker), at: time, label });
      }
      const draft = manifest(parts);
      const file = new File([draft], 'song.json', { type: 'application/json' });
      if (file.size > manifestLimit) {
        $('editError').textContent = 'The edited song.json would exceed 1 MB. Shorten the file before editing.';
        return;
      }
      if (link) {
        if (editing || remove || split) return;
        if (nameTaken(part.label, label)) {
          $('editError').textContent = 'That name already belongs to another recording section.';
          return;
        }
        const current = link;
        editing = true;
        $('applySection').disabled = true;
        try {
          const state = await command({command:'section.rename', order:link.plan.order, section:part.section, was:part.label, label});
          if (link !== current) return;
          presenter = state;
          dialog.close();
          refreshLink(state);
          if (link) seek(song.parts[index].at);
        } catch (e) {
          if (link === current) $('editError').textContent = e.message;
        } finally { editing = false; $('applySection').disabled = false; showLink(); }
        return;
      }
      song.parts = saveRecording(parts, draft);
      loop = null;
      offset = remove ? part.at : time;
      dialog.close();
      drawSections();
      tick();
      $('notice').textContent = 'Sections updated in this tab. Download song.json to keep your changes.';
    }
    $('sectionForm').onsubmit = e => { e.preventDefault(); commit(false); };
    $('removeSection').onclick = () => commit(true);
    dialog.showModal();
    $('sectionName').select();
  }
  $('split').onclick = () => editSection(true);
  $('editSection').onclick = () => editSection(false);
  $('cancelSection').onclick = () => $('sectionDialog').close();
  $('sectionDialog').onclose = () => {
    if ($('sectionDialog').open) return;
    $('sectionForm').onsubmit = $('removeSection').onclick = null;
    $('sectionForm').reset();
    $('editorContext').textContent = '';
  };

  $('play').onclick = async () => {
    if (started !== null) { offset = position(); halt(); tick(); return; }
    const attempt = ++transport;
    try {
      if (!audio || audio.state === 'closed') audio = new AudioContext();
      await audio.resume();
      if (transport !== attempt) return;
      // Play can follow a Presenter edit or clear before the next background poll.
      if (link) {
        const { status, data } = await window.ShowtimeBar.ask('GET', '/api/presenter');
        if (transport !== attempt || !link) return;
        if (status !== 200 || !same(link.plan, arrangement(data))) {
          unlock('Check Presenter and the current song before linking again.');
          return;
        }
        presenter = data;
        link.start = true; // Only an explicit Play may restore a cleared output.
      }
      $('notice').textContent = '';
      play();
    } catch {
      if (transport !== attempt) return;
      stop();
      $('notice').textContent = 'Could not start audio. Check the output device and press Play again.';
    }
  };
  $('stop').onclick = stop;
  $('loop').onclick = () => {
    const t = position();
    loop = loop ? null : partAt(t);
    seek(t === song.duration && loop ? loop.at : t);
  };
  $('monitor').onclick = () => { monitoring = !monitoring; mix(); };
  $('jump').onchange = () => seek(Number($('jump').value));
  $('seek').oninput = () => seek(Number($('seek').value));
  $('choose').onclick = $('add').onclick = () => $('files').click();
  $('files').onchange = () => {
    const files = Array.from($('files').files);
    $('files').value = '';
    if (files.length) load(files);
  };
  window.addEventListener('pagehide', () => {
    loaded.clear();
    $('detached').replaceChildren();
    select(songs[0]);
    presenter = null;
    if (audio) audio.close().catch(() => {});
    audio = null;
  });

  async function poll() {
    try {
      const { status, data } = await window.ShowtimeBar.ask('GET', '/api/presenter');
      if (status !== 200) throw Error(data.error || 'Presenter is not answering.');
      $('connection').textContent = '';
      if (!sending && !editing && (!link || data.rev >= presenter.rev)) {
        const prior = presenter;
        presenter = data;
        updateSet(data.service.items);
        if (link) {
          if ((data.live.black || (prior.live.showing && !data.live.showing)) && started !== null) unlock('Presenter cleared. Playback stopped.');
          else refreshLink(data);
        }
        showLink();
      }
      const m = data.settings?.midi || {}, s = data.midi || {}, h = s.heard;
      $('followmode').textContent = m.inputMode === 'index' ? 'Yes, each note picks a slide' + (m.inputChannel ? ' (channel ' + m.inputChannel + ')' : '') : 'No, following is off';
      $('input').textContent = m.input || 'None chosen';
      $('heard').textContent = h ? h.type + ' ' + h.number + ' (value ' + h.value + ') on channel ' + h.channel + (h.at ? ' at ' + h.at : '') : 'Nothing yet';
      $('why').textContent = s.why || '';
    } catch (e) {
      unlock('Lost contact with Presenter.');
      presenter = null;
      if (!selected) updateSet([]);
      for (const id of ['followmode', 'input', 'heard']) $(id).textContent = 'Unknown';
      $('why').textContent = '';
      $('connection').textContent = 'Set unavailable. ' + e.message;
    }
    setTimeout(poll, link ? 650 : 3000);
  }
  updateSet([]);
  poll();
})();
