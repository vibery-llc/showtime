import './presenter.css';
import './workspace.css';

// These are editable SHOWTIME slides. Imported PowerPoint pages are rendered images.
const service = [
  ['Welcome', 'Opening', 'paper', ['Welcome\nWe’re glad you’re here']],
  ['Morning Light', 'Song', 'lake', [
    'Light spills over the hills\nA new day begins', 'We carry the morning\nWherever we go',
    'Footsteps on the riverbank\nThe water runs clear', 'We carry the morning\nWherever we go',
    'A thousand windows open\nA thousand lamps burn bright', 'We carry the morning\nWherever we go',
  ]],
  ['Announcements', 'Notices', 'forest', ['Community lunch\nToday in the courtyard', 'Food drive\nSaturday at 9 am']],
  ['A wider table', 'Sermon', 'clay', [
    'A wider table', '01\nMake room for a stranger', '02\nListen before you speak', 'Who will you invite\nthis week?',
  ]],
  ['Closing', 'Sending', 'paper', ['See you next week\nSunday at 10 am']],
];
const themes = { lake: 'Twilight', paper: 'Paper', clay: 'Terracotta', forest: 'Evergreen' };
const sections = ['Verse 1', 'Chorus', 'Verse 2', 'Chorus', 'Bridge', 'Chorus'];

function frame(text, theme) {
  const node = document.createElement('span');
  node.className = 'projection ' + theme;
  const words = document.createElement('span');
  words.textContent = text;
  node.append(words);
  return node;
}

export function workspace() {
  const items = service.map(([title, type, theme, slides]) => ({ title, type, theme, slides: [...slides] }));
  let selected = 1;
  let live = { item: 1, slide: 0, text: items[1].slides[0], theme: items[1].theme };
  let cleared = false;
  const root = document.createElement('div');
  root.className = 'sw-workspace';
  root.innerHTML = `
    <header><strong><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 10V14 M7 5V19 M12 2V22 M17 7V17 M22 10V14"/></svg>SHOWTIME</strong>
      <span>Presenter</span><small>Simulation · No output connected</small></header>
    <div class="sw-body">
      <aside><h2>Rundown</h2><h1>Sunday morning</h1><nav aria-label="Service order"></nav></aside>
      <main>
        <div class="sw-title"><div><h2></h2><h1></h1></div><button class="edit">Edit slides</button></div>
        <section aria-label="Storyboard"></section>
        <p class="hint">Select a slide to show it. Browsing the rundown leaves the screen unchanged.</p>
      </main>
      <article><h2>On screen</h2><div role="status"></div><p class="source"></p>
        <button class="locate">Find in rundown</button>
        <div class="following"><h2>Up next</h2><p></p></div>
        <div class="transport"><button class="clear">Clear</button><button class="next">Next</button></div>
      </article>
    </div>
    <dialog aria-label="Edit slides">
      <form><h2>Draft · Output unchanged</h2><h1></h1>
        <div class="draft"></div>
        <div class="inputs"><label>Slide<select class="index"></select></label>
          <label>Theme<select class="theme"></select></label></div>
        <label>Slide text<textarea required rows="4" maxlength="220"></textarea></label>
        <p class="hint">Theme applies to this item. Changes last until the example reloads.</p>
        <p class="warning" role="alert"></p>
        <div class="actions"><button type="button">Cancel</button><button type="submit">Save changes</button></div>
      </form>
    </dialog>`;
  const $ = selector => root.querySelector(selector);
  const nav = $('nav');
  const grid = $('section');
  const order = items.flatMap((item, i) => item.slides.map((_, slide) => ({ item: i, slide })));
  const rows = items.map((item, i) => {
    const row = document.createElement('button');
    row.innerHTML = `<small>0${i + 1}</small><span>${item.title}<small>${item.type} · ${item.slides.length} ${item.slides.length === 1 ? 'slide' : 'slides'}</small></span>`;
    row.onclick = () => { selected = i; draw(); };
    nav.append(row);
    return row;
  });

  function show(item, slide) {
    const current = items[item];
    live = { item, slide, text: current.slides[slide], theme: current.theme };
    cleared = false;
    selected = item;
    draw();
  }

  function draw() {
    const item = items[selected];
    const current = items[live.item];
    const next = order[order.findIndex(c => c.item === live.item && c.slide === live.slide) + 1];
    const changed = live.text !== current.slides[live.slide] || live.theme !== current.theme;
    rows.forEach((row, i) => {
      row.setAttribute('aria-pressed', i === selected);
      row.classList.toggle('air', !cleared && i === live.item);
    });
    $('main h1').textContent = item.title;
    $('main h2').textContent = item.type + ' / ' + themes[item.theme];
    grid.replaceChildren();
    item.slides.forEach((text, i) => {
      const tile = document.createElement('button');
      const active = selected === live.item && i === live.slide && !cleared;
      const queued = selected === next?.item && i === next.slide;
      const flag = active ? (changed ? 'Revised' : 'On screen') : queued ? 'Up next' : '';
      const name = item.type === 'Song' ? sections[i] : 'Slide ' + (i + 1);
      tile.setAttribute('aria-label', `Show slide ${i + 1} · ${name} ${flag} · ${text}`);
      tile.className = active && !changed ? 'current' : queued ? 'queued' : '';
      tile.innerHTML = `<span class="tile-title">${name}<b>${flag}</b></span>`;
      tile.prepend(frame(text, item.theme));
      tile.onclick = () => { show(selected, i); grid.children[i].focus({ preventScroll: true }); };
      grid.append(tile);
    });
    $('[role=status]').replaceChildren(frame(cleared ? 'Cleared' : live.text, cleared ? 'blank' : live.theme));
    $('.source').textContent = `${current.title} · ${live.slide + 1} of ${current.slides.length}` +
      (changed ? ' · Earlier version' : '');
    $('.following p').textContent = next ? items[next.item].slides[next.slide] : 'End of service';
    $('.clear').textContent = cleared ? 'Restore' : 'Clear';
    $('.next').disabled = !next;
    $('.next').onclick = () => { if (next) show(next.item, next.slide); };
  }
  $('.locate').onclick = () => { selected = live.item; draw(); grid.children[live.slide].focus(); };
  $('.clear').onclick = () => { cleared = !cleared; draw(); };

  const dialog = $('dialog');
  const field = $('textarea');
  const theme = $('.theme');
  const picker = $('.index');
  for (const [value, name] of Object.entries(themes)) theme.add(new Option(name, value));
  $('.edit').onclick = () => {
    const item = items[selected];
    const draft = [...item.slides];
    $('dialog h1').textContent = item.title;
    picker.replaceChildren(...draft.map((_, i) => new Option(String(i + 1), String(i))));
    theme.value = item.theme;
    const preview = () => {
      const sample = frame(field.value, theme.value);
      $('.draft').replaceChildren(sample);
      // Check all pages because the new type treatment applies to the whole item.
      const overflow = draft.findIndex(text => {
        sample.firstChild.textContent = text;
        return sample.firstChild.offsetHeight > sample.clientHeight * 0.78;
      });
      sample.firstChild.textContent = field.value;
      $('.warning').textContent = overflow < 0 ? '' : `Shorten slide ${overflow + 1} to fit the screen.`;
      $('button[type=submit]').disabled = overflow >= 0;
    };
    const load = () => { field.value = draft[picker.selectedIndex]; field.setCustomValidity(''); preview(); };
    field.oninput = () => {
      draft[picker.selectedIndex] = field.value;
      field.setCustomValidity(field.value.trim() ? '' : 'Enter slide text.');
      preview();
    };
    picker.onchange = load;
    theme.onchange = preview;
    $('form').onsubmit = event => {
      event.preventDefault();
      const empty = draft.findIndex(text => !text.trim());
      if (empty >= 0) {
        picker.selectedIndex = empty;
        load();
        field.setCustomValidity('Enter slide text.');
        field.reportValidity();
        return;
      }
      item.slides = draft;
      item.theme = theme.value;
      dialog.close();
      draw();
    };
    dialog.showModal();
    load();
  };
  $('.actions button').onclick = () => dialog.close();
  draw();
  return root;
}
