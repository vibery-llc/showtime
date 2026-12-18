'use strict';
const byId = id => document.getElementById(id);
const storageKey = 'kit-remote:token';
const token = location.hash.slice(1) || localStorage.getItem(storageKey) || '';
if (location.hash && token) {
  localStorage.setItem(storageKey, token);
  history.replaceState(null, '', location.pathname);
}
const api = '/api/presentation';
let state = {slides: [], live: null};
let selected = null;
let busy = false;
let importing = false;
let revision = 0;
let rendered;
let previewUrl;

async function request(path = '', body) {
  const headers = {'X-Kit-Token': token};
  if (body !== undefined) headers['Content-Type'] = body instanceof File ? 'application/octet-stream' : 'application/json';
  const response = await fetch(api + path, {method: body === undefined ? 'GET' : 'POST', headers, body});
  if (response.status === 401) throw new Error('Open your Stage pairing link on this device first.');
  if (!response.ok) throw new Error((await response.json()).error || 'The request failed.');
  return path.startsWith('/image') ? response.blob() : response.json();
}

function position() { return state.slides.findIndex(slide => slide.id === selected); }

function draw() {
  const index = position();
  const slide = state.slides[index];
  const live = state.slides.find(item => item.id === state.live);
  byId('live').textContent = live ? 'On output: ' + (live.title || 'Text slide') : 'Output blank';
  byId('back').disabled = busy || index <= 0;
  byId('next').disabled = busy || index >= state.slides.length - 1;
  byId('take').disabled = busy || !slide || selected === state.live;
  byId('blank').disabled = busy || !live;
  byId('new').disabled = busy || importing || !!live || !state.slides.length;
  byId('remove').disabled = busy || !slide || state.live === selected;
  byId('file').disabled = busy || importing || !token;
  byId('add').querySelector('button').disabled = busy || !token;
  const view = JSON.stringify([state, selected]);
  if (rendered === view) return;
  rendered = view;
  byId('slides').replaceChildren(...state.slides.map((item, number) => {
    const li = document.createElement('li');
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = (number + 1) + '. ' + (item.title || 'Text slide');
    button.setAttribute('aria-pressed', String(item.id === selected));
    button.onclick = () => { selected = item.id; draw(); };
    li.append(button);
    return li;
  }));
  byId('notes').textContent = slide?.notes || 'No speaker notes';
  const preview = byId('preview');
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  preview.replaceChildren();
  if (!slide) {
    preview.textContent = 'Choose a slide to preview';
  } else if (slide.image) {
    request('/image?image=' + slide.id).then(blob => {
      if (rendered !== view) return;
      const picture = new Image();
      picture.alt = 'Slide preview';
      picture.src = previewUrl = URL.createObjectURL(blob);
      preview.replaceChildren(picture);
    }).catch(error => { if (rendered === view) preview.textContent = error.message; });
  } else {
    const title = document.createElement('strong');
    title.textContent = slide.title;
    const text = document.createElement('p');
    text.textContent = slide.body;
    preview.append(title, text);
  }
}

async function act(body, message, selectAdded = false) {
  if (busy) return;
  busy = true;
  revision++;
  draw();
  byId('status').textContent = message;
  try {
    const previous = new Set(state.slides.map(slide => slide.id));
    state = await request('', JSON.stringify(body));
    if (selectAdded) selected = state.slides.find(slide => !previous.has(slide.id))?.id ?? selected;
    if (position() < 0) selected = state.slides[0]?.id ?? null;
    byId('status').textContent = importing ? 'Importing PowerPoint…' : '';
    return true;
  } catch (error) {
    byId('status').textContent = error.message;
    return false;
  } finally {
    revision++;
    busy = false;
    draw();
  }
}

byId('back').onclick = () => { selected = state.slides[position() - 1].id; draw(); };
byId('next').onclick = () => { selected = state.slides[position() + 1].id; draw(); };
byId('take').onclick = () => act({command: 'take', id: selected}, 'Taking slide…');
byId('blank').onclick = () => act({command: 'blank'}, 'Blanking output…');
byId('remove').onclick = () => act({command: 'remove', id: selected}, 'Removing slide…');
byId('new').onclick = () => {
  if (window.confirm('Clear these slides and start a new presentation?')) {
    act({command: 'new'}, 'Starting a new presentation…');
  }
};
byId('file').onchange = async event => {
  const file = event.target.files[0];
  if (!file || importing) return;
  importing = true;
  draw();
  const before = revision;
  byId('status').textContent = 'Importing PowerPoint…';
  try {
    const previous = new Set(state.slides.map(slide => slide.id));
    const snapshot = await request('/import', file);
    if (revision === before && !busy) {
      state = snapshot;
      revision++;
      selected = state.slides.find(slide => !previous.has(slide.id))?.id ?? selected;
    }
    if (!busy) byId('status').textContent = '';
  } catch (error) {
    byId('status').textContent = error.message;
  } finally {
    importing = false;
    event.target.value = '';
    draw();
  }
};
byId('add').onsubmit = async event => {
  event.preventDefault();
  const fields = Object.fromEntries(new FormData(event.target));
  if (await act({command: 'add', ...fields}, 'Adding slide…', true)) event.target.reset();
};

async function refresh() {
  try {
    if (!busy) {
      const before = revision;
      const snapshot = await request();
      if (!busy && before === revision) {
        state = snapshot;
        if (position() < 0) selected = state.slides[0]?.id ?? null;
        draw();
      }
    }
  } catch (error) {
    byId('status').textContent = error.message;
  } finally {
    if (token) setTimeout(refresh, 1500);
  }
}
draw();
refresh();
