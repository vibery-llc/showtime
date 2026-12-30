import './presenter.css';

// Fictional service. These layouts never contact a station or send output.
const cues = [
  ['Welcome', 'Welcome', 'We’re glad you’re here'],
  ['Verse 1', 'Light spills over the hills', 'A new day begins'],
  ['Chorus', 'We carry the morning', 'Wherever we go'],
  ['Verse 2', 'Footsteps on the riverbank', 'The water runs clear'],
  ['Announcements', 'Community news', 'Lunch in the courtyard'],
  ['Closing', 'See you next week', 'Sunday at 10 am'],
];
const views = ['Focus', 'Rundown', 'Storyboard'];
const paths = {
  Focus: 'M4 8V4H8 M16 4H20V8 M20 16V20H16 M8 20H4V16 M8 12H16',
  Rundown: 'M8 6H21 M8 12H21 M8 18H21 M3 6H4 M3 12H4 M3 18H4',
  Storyboard: 'M3 3H10V10H3Z M14 3H21V10H14Z M3 14H10V21H3Z M14 14H21V21H14Z',
  Previous: 'M20 12H4 M11 5L4 12L11 19',
  Next: 'M4 12H20 M13 5L20 12L13 19',
  Clear: 'M3 4H21V18H3Z M8 21H16 M3 21L21 2',
  Restore: 'M3 4H21V18H3Z M8 21H16',
  song: 'M9 17V6L20 3V14 M9 17a3 3 0 1 1-3-3h3 M20 14a3 3 0 1 1-3-3h3',
  logo: 'M2 10V14 M7 5V19 M12 2V22 M17 7V17 M22 10V14',
};
const icon = name => `<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${paths[name]}"/></svg>`;
const song = i => i > 0 && i < 4;
const label = i => song(i) ? 'Morning Light · ' + cues[i][0] : cues[i][0];
const words = i => `${cues[i][1]}<br>${cues[i][2]}`;

export function presenter(view) {
  let index = 1;
  let cleared = false;
  const root = document.createElement('div');
  root.innerHTML = `
    <header>
      <strong>${icon('logo')} SHOWTIME</strong>
      <nav aria-label="Compare layouts">${views.map(name =>
        `<button data-view="${name}">${icon(name)}${name}</button>`).join('')}</nav>
      <span>Simulation · No output</span>
    </header>
    <main></main>
    <footer>
      <button data-action="clear"></button>
      <div class="position"></div>
      <button data-action="back">${icon('Previous')}Previous</button>
      <button data-action="next">Next ${icon('Next')}</button>
    </footer>`;
  const main = root.querySelector('main');
  const action = name => root.querySelector(`[data-action="${name}"]`);

  function draw() {
    root.className = 'presenter-demo ' + view.toLowerCase();
    root.querySelectorAll('[data-view]').forEach(button =>
      button.setAttribute('aria-pressed', button.dataset.view === view));
    const next = index + 1;
    const hasNext = next < cues.length;
    const screen = cleared ? 'Cleared' : words(index);
    const state = cleared ? 'Cleared' : 'On screen';
    const upcoming = hasNext ? words(next) : 'End of service';
    const list = cues.map(([name], i) => {
      const here = i === index;
      const tag = here ? (cleared ? 'Paused' : 'On screen') : i === next ? 'Up next' : '';
      return `<button data-cue="${i}" aria-label="Show ${name}" aria-current="${here}">
        ${view === 'Storyboard' ? `<span class="slide art-${i}">${words(i)}</span>` : ''}
        <span class="caption"><small>0${i + 1}</small>${name}${tag ? `<b>${tag}</b>` : ''}</span>
      </button>`;
    }).join('');

    if (view === 'Focus') {
      main.innerHTML = `<div class="reading">
        <div class="eyebrow">${state} &nbsp; / &nbsp; ${label(index)}</div>
        <div role="status">${screen}</div>
        <div class="peek"><div class="eyebrow">Up next ${hasNext ? ' · ' + cues[next][0] : ''}</div>
          <p>${upcoming}</p></div>
      </div>`;
    } else if (view === 'Rundown') {
      main.innerHTML = `<aside><div class="eyebrow">Service order</div><h1>Sunday morning</h1>
        <div class="sequence">${list}</div></aside>
        <article>
          <div class="screenlabel"><span class="eyebrow">${state}</span>${label(index)}</div>
          <div role="status" class="slide ${cleared ? 'blank' : 'art-' + index}">${screen}</div>
          <div class="peek"><div class="eyebrow">Up next</div><p>${upcoming}</p></div>
        </article>`;
    } else {
      main.innerHTML = `<div class="board-title"><h1>Sunday morning</h1>
        <div role="status">${state} · ${cleared ? label(index) : cues[index][1]}</div></div>
        <div class="gallery">${list}</div>`;
    }

    const toggle = cleared ? 'Restore' : 'Clear';
    action('clear').innerHTML = icon(toggle) + toggle;
    action('back').disabled = index === 0;
    action('next').disabled = !hasNext;
    root.querySelector('.position').innerHTML = `${song(index) ? icon('song') : icon('Restore')}
      ${label(index)} <span>${index + 1} of ${cues.length}</span>`;
  }

  root.onclick = event => {
    const button = event.target.closest('button');
    if (!button) return;
    const { view: layout, cue, action: command } = button.dataset;
    if (layout) view = layout;
    else if (command === 'clear') cleared = !cleared;
    else {
      index = cue !== undefined ? Number(cue) : index + (command === 'next' ? 1 : -1);
      cleared = false;
    }
    draw();
    const stacked = view === 'Rundown' && window.matchMedia('(max-width: 900px)').matches;
    const selected = main.querySelector('[aria-current=true]');
    if (cue !== undefined && !stacked) selected.focus({ preventScroll: true });
    if (button.disabled || (stacked && cue !== undefined)) {
      // Don't transfer repeated Space presses to a different command.
      const status = main.querySelector('[role=status]');
      status.tabIndex = -1;
      status.focus({ preventScroll: true });
    }
    // The stacked running order sits below the preview. Keep the output visible.
    if (layout || stacked) main.scrollTop = 0;
    if (view === 'Storyboard' && cue === undefined) selected.scrollIntoView({ block: 'nearest' });
  };
  draw();
  return root;
}
