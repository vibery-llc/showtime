import '../obs/pages/status.css';

export default {
  title: 'Status/Equipment',
  tags: ['autodocs'],
  args: { connected: true, program: 'Welcome', showingWords: false },
  argTypes: {
    connected: { control: 'boolean', description: 'Whether OBS is answering.' },
    program: { control: 'text', if: { arg: 'connected' }, description: 'Scene on Program in OBS.' },
    showingWords: { control: 'boolean', description: 'Presenter output is independent of OBS.' },
  },
  render({ connected, program, showingWords }) {
    const station = document.createElement('div');
    station.className = 'showtime-status';
    station.style.cssText = 'padding: 20px; background: var(--ground)';
    const rows = document.createElement('ul');
    rows.className = 'rows';
    rows.setAttribute('aria-label', 'Equipment');
    station.append(rows);

    function row(label, value) {
      const item = document.createElement('li');
      for (const text of [label, value]) {
        const cell = document.createElement('span');
        cell.textContent = text;
        item.append(cell);
      }
      rows.append(item);
    }

    row('OBS', connected ? 'Connected' : 'Not answering');
    if (connected) row('On Program', program || 'Nothing');
    row('Presenter screens', showingWords ? 'Showing words' : 'Clear');
    return station;
  },
};

export const Connected = {};
export const Disconnected = { args: { connected: false, showingWords: true } };
