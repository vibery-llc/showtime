// The station and Storybook use the same glyphs and equipment readings.
const paths = {
  activity: 'M2 12h5l3-9 4 18 3-9h5',
  screen: 'M3 4h18v13H3z M8 21h8m-4-4v4',
  stream: 'M10 12a2 2 0 1 0 4 0a2 2 0 1 0-4 0 M8 8q-4 4 0 8m8-8q4 4 0 8M5 5q-7 7 0 14M19 5q7 7 0 14',
  record: 'M2 12a10 10 0 1 0 20 0a10 10 0 1 0-20 0 M8 12a4 4 0 1 0 8 0a4 4 0 1 0-8 0',
  camera: 'M2 6h13v12H2z M15 10l7-4v12l-7-4',
  mixer: 'M5 3v4m0 4v10M12 3v10m0 4v4M19 3v5m0 4v9M3 7h4v4H3z M10 13h4v4h-4z M17 8h4v4h-4z',
  follow: 'M8 3H3v5m13-5h5v5M8 21H3v-5m13 5h5v-5M8 12a4 4 0 1 0 8 0a4 4 0 1 0-8 0',
  slides: 'M2 3h20v3H2z M4 6v10h16V6M12 16v5m-4 0 4-3 4 3',
  light: 'M9 17c0-4-4-4-4-9a7 7 0 0 1 14 0c0 5-4 5-4 9z M10 21h4',
  calendar: 'M3 5h18v16H3z M8 3v5m8-5v5M3 11h18m-13 4h2m4 0h2',
  list: 'M3 5h1m5 0h12M3 12h1m5 0h12M3 19h1m5 0h12',
  file: 'M5 2h9l5 5v15H5z M13 2v6h6M9 12h6m-6 4h4',
  headset: 'M3 16v-4a9 9 0 0 1 18 0v4M3 13h5v7H5q-2 0-2-2zm18 0h-5v7h3q2 0 2-2z',
  backup: 'M12 2l8 3v7q0 6-8 10-8-4-8-10V5zM8 12l3 3 5-6',
  checks: 'M2 6l2 2 4-5M2 16l2 2 4-5M12 6h10m-10 10h10',
  clock: 'M2 12a10 10 0 1 0 20 0a10 10 0 1 0-20 0 M12 6v6l4 2',
  phone: 'M6 2h12v20H6z M11 18h2',
  done: 'M4 12l5 5L20 6',
  warn: 'M2 12a10 10 0 1 0 20 0a10 10 0 1 0-20 0M12 7v6m0 4v.1',
  fault: 'M12 3l10 18H2zM12 10v4m0 3v.1',
};

export function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS(svg.namespaceURI, 'path');
  path.setAttribute('d', paths[name] || paths.activity);
  svg.append(path);
  return svg;
}

const groups = {
  Broadcast: { OBS: 'activity', 'On Program': 'screen', Streaming: 'stream', Recording: 'record' },
  'Inputs & control': { Cameras: 'camera', Mixer: 'mixer', Following: 'follow', 'Light cues (MIDI)': 'light' },
  Service: { 'Presenter screens': 'slides', 'Planning Center': 'calendar', 'Service order': 'list', 'Show file': 'file' },
};

function tone(name, value) {
  if (name === 'OBS' && value === 'Not answering') return 'fault';
  if (name === 'Mixer' && value === 'Not heard') return 'warn';
  if (name === 'Streaming' && value.startsWith('On air')) return 'air';
  if (name === 'Recording' && value.startsWith('On ·')) return 'air';
  if (['OBS', 'Mixer', 'Planning Center'].includes(name) && ['Connected', 'Heard'].includes(value)) return 'ok';
  return '';
}

export function renderRows(target, rows) {
  const sections = new Map();
  for (const { name, state } of rows) {
    const heading = Object.keys(groups).find(group => Object.hasOwn(groups[group], name)) || 'Other';
    if (!sections.has(heading)) {
      const section = document.createElement('section');
      const title = document.createElement('h3');
      title.textContent = heading;
      const list = document.createElement('ul');
      list.setAttribute('aria-label', heading);
      section.append(title, list);
      sections.set(heading, { section, list });
    }
    const row = document.createElement('li');
    const label = document.createElement('span');
    const value = document.createElement('span');
    label.textContent = name;
    value.textContent = state;
    value.className = tone(name, state);
    row.append(icon(groups[heading]?.[name]), label, value);
    sections.get(heading).list.append(row);
  }
  target.replaceChildren(...Array.from(sections.values(), group => group.section));
}
