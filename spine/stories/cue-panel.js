import '../obs/pages/status.css';
import './design.css';

export function cuePanel({ first, second, active, size }) {
  const cues = [first, second].filter(text => text?.trim());
  const panel = document.createElement('section');
  panel.className = 'showtime-status lab cue-panel';
  if (size === 'large') panel.classList.add('large');
  panel.innerHTML = `
    <header><strong>Presenter</strong><span>Simulation · No output connected</span></header>
    <div class="cue-pair">
      <div><h2>On screen</h2><p role="status"></p></div>
      <div><h2>Up next</h2><p class="upcoming"></p></div>
    </div>
    <footer><button type="button">Clear</button><span></span><button type="button">Next</button></footer>`;
  const [clear, next] = panel.querySelectorAll('button');
  let cursor = active && cues.length ? 1 : 0;

  function draw(current) {
    panel.querySelector('[role=status]').textContent = current || 'Cleared';
    panel.querySelector('.upcoming').textContent = cues[cursor] ??
      (cues.length ? 'End of service' : 'Add a cue in Controls');
    panel.querySelector('footer span').textContent = cues.length ? `${cursor} of ${cues.length}` : 'No cues';
    clear.disabled = !current;
    next.disabled = cursor >= cues.length;
  }

  next.onclick = () => draw(cues[cursor++]);
  clear.onclick = () => draw(null);
  draw(cues[cursor - 1]);
  return panel;
}
