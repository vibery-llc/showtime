// A fixed walkthrough. Only the production profile persists. Replay state belongs
// to this card and has no connection to an actual picture, permission or take.
function mount(template) {
  const card = template.content.firstElementChild.cloneNode(true);
  const modes = card.querySelectorAll('[data-mode]');
  const question = card.querySelector('.question');
  const advance = card.querySelector('.advance');
  let mode = 'camera';
  let sample = 0;
  let include = null;

  function draw() {
    const held = mode === 'hold';
    const camera = mode === 'camera';
    card.querySelector('[data-mode="hold"]').disabled = camera;
    const asking = mode === 'follow' && sample === 1 && include === null;
    const pictures = ['Studio review', 'Archive terminal', 'Archive update', 'Blank'];
    const notes = [
      'Following a review in the approved Studio project.',
      'Archive is outside this project. Keep the last approved picture.',
      'Another Archive window. Your first answer still applies.',
      'A key appeared in the terminal. Even an approved project goes blank.',
    ];
    const archive = sample === 1 || sample === 2;
    const picture = archive && !include ? pictures[0] : pictures[sample];
    for (const button of modes) button.setAttribute('aria-pressed', String(button.dataset.mode === mode));
    card.querySelector('.picture strong').textContent = camera ? 'Camera' : picture;
    card.querySelector('.explanation').textContent = camera ? 'Try Follow me to rehearse window changes.'
      : held ? 'Picture held. Choose Follow me to resume.'
      : archive && include ? 'Archive terminals are included for this replay.' : notes[sample];
    question.hidden = !asking;
    advance.hidden = mode !== 'follow' || asking;
    advance.textContent = sample === 3 ? 'Replay samples' : 'Next sample';
  }

  for (const button of modes) button.onclick = () => {
    // WebKit may leave focus on the page after a pointer click. Keep Enter
    // inside the walkthrough, away from the panel's suggested-take shortcut.
    button.focus();
    mode = button.dataset.mode;
    if (mode === 'camera') { sample = 0; include = null; }
    draw();
  };
  for (const button of question.querySelectorAll('[data-choice]')) button.onclick = () => {
    include = button.dataset.choice === 'yes';
    draw();
    advance.focus();
  };
  advance.onclick = () => {
    sample = (sample + 1) % 4;
    if (sample === 0) include = null;
    draw();
    (question.hidden ? advance : question.querySelector('[data-choice=no]')).focus();
  };
  draw();
  template.after(card);
}

function clear() {
  document.querySelector('.sharing')?.remove();
}

window.addEventListener('pagehide', clear);
window.addEventListener('showtime:profile', ({ detail }) => {
  clear();
  const labels = { worship: 'Worship', venue: 'Venue', home: 'Home streaming' };
  document.getElementById('workspace').textContent = 'Cameras · ' + labels[detail];
  document.getElementById('order-title').textContent = detail === 'venue' ? 'Cue list' : 'Run sheet';
  if (detail === 'home') mount(document.getElementById('sharing-template'));
});
