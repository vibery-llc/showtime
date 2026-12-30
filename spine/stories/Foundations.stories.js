import '../obs/pages/status.css';
import './design.css';

export default { title: 'Foundations/Operator guide' };

export const Tokens = {
  render() {
    const guide = document.createElement('section');
    guide.className = 'showtime-status lab';
    guide.innerHTML = `
      <header><strong>SHOWTIME / Operator guide</strong><span>Foundations</span></header>
      <p class="type-sample">What’s on screen? What’s next?</p>
      <p>Give the operator one clear next action. Label every state in words, even when color helps.</p>
      <div class="palette"></div>
      <h2>Type and spacing</h2>
      <p>System font · 32 or 40 px for cues · 16 px for actions · 14 px for context</p>
      <div class="ruler"></div>`;
    const palette = guide.querySelector('.palette');
    for (const [name, label] of Object.entries({
      ground: 'Canvas', surface: 'Panel', hairline: 'Divider', 'control-border': 'Control edge',
      ink: 'Primary text', 'ink-muted': 'Context', ok: 'Information', warn: 'Check needed', fault: 'Fault',
    })) {
      const swatch = document.createElement('div');
      swatch.style.setProperty('--sample', `var(--${name})`);
      swatch.textContent = label;
      const token = document.createElement('code');
      token.textContent = '--' + name;
      swatch.append(token);
      palette.append(swatch);
    }
    for (const steps of [1, 2, 3, 4, 6, 8]) {
      const measure = document.createElement('code');
      measure.style.borderLeftWidth = `calc(${steps} * var(--step))`;
      measure.textContent = steps * 4 + ' px';
      guide.querySelector('.ruler').append(measure);
    }
    return guide;
  },
};
