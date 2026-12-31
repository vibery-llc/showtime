// A local audition bus. Only a deliberate music selection AND Monitor can reach
// the browser's default output. No MIDI, upload, or transport on the room spine.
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
  let audio, sources = [], started = null, offset = 0, loop, frame, monitoring = false, loading = false;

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
    if (offset >= song.duration) offset = loop?.at || 0;
    sources = song.stems.filter(s => !s.locked).map(s => {
      const source = audio.createBufferSource();
      source.buffer = s.buffer;
      source.loop = !!loop;
      if (loop) { source.loopStart = loop.at; source.loopEnd = loop.end; }
      s.gain = audio.createGain();
      source.connect(s.gain).connect(audio.destination);
      return source;
    });
    mix();
    started = audio.currentTime;
    sources.forEach(s => s.start(started, offset));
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
    $('editSection').disabled = started !== null;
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
    const step = buffer.length / canvas.width;
    for (let x = 0; x < canvas.width; x++) {
      let peak = 0;
      for (const channel of channels) {
        for (let i = Math.floor(x * step); i < Math.floor((x + 1) * step); i++)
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
    const text = manifest(song.parts.map(p => p.marker));
    $('songText').value = new Blob([text]).size <= manifestLimit ? text : song.original;
    for (const [i, part] of song.parts.entries()) {
      const button = el('button', '');
      button.append(el('span', part.label));
      const jump = el('button', '');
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
    $('sectionTime').disabled = first;
    $('removeSection').hidden = split;
    $('removeSection').disabled = first;
    $('editError').textContent = '';
    $('editHint').textContent = first ? 'The first section always starts at zero.'
      : 'Start after ' + before + 's and before ' + part.end + 's. Slide cues stay at their original times.';
    function commit(remove) {
      if (!dialog.open || started !== null || loading) return;
      const parts = song.parts.map(p => p.marker);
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
        parts.splice(index, split ? 0 : 1, { ...(split ? {} : part.marker), at: time, label });
      }
      const draft = manifest(parts);
      const file = new File([draft], 'song.json', { type: 'application/json' });
      if (file.size > manifestLimit) {
        $('editError').textContent = 'The edited song.json would exceed 1 MB. Shorten the file before editing.';
        return;
      }
      const saved = loaded.get(selected.id);
      saved.draft = draft;
      saved.files = [...saved.files.filter(f => f.name.toLowerCase() !== 'song.json'), file];
      song.parts = sections(parts, song.duration);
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
    if (audio) audio.close().catch(() => {});
    audio = null;
  });

  async function poll() {
    try {
      const { status, data } = await window.ShowtimeBar.ask('GET', '/api/presenter');
      if (status !== 200) throw Error(data.error || 'Presenter is not answering.');
      $('connection').textContent = '';
      updateSet(data.service.items);
      const m = data.settings?.midi || {}, s = data.midi || {}, h = s.heard;
      $('followmode').textContent = m.inputMode === 'index' ? 'Yes, each note picks a slide' + (m.inputChannel ? ' (channel ' + m.inputChannel + ')' : '') : 'No, following is off';
      $('input').textContent = m.input || 'None chosen';
      $('heard').textContent = h ? h.type + ' ' + h.number + ' (value ' + h.value + ') on channel ' + h.channel + (h.at ? ' at ' + h.at : '') : 'Nothing yet';
      $('why').textContent = s.why || '';
    } catch (e) {
      if (!selected) updateSet([]);
      for (const id of ['followmode', 'input', 'heard']) $(id).textContent = 'Unknown';
      $('why').textContent = '';
      $('connection').textContent = 'Set unavailable. ' + e.message;
    }
    setTimeout(poll, 3000);
  }
  updateSet([]);
  poll();
})();
