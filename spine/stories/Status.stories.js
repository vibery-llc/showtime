import { renderRows } from '../obs/pages/status-rows.js';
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
    const readings = document.createElement('div');
    readings.className = 'rows';
    station.append(readings);
    const rows = [{ name: 'OBS', state: connected ? 'Connected' : 'Not answering' }];
    if (connected) rows.push({ name: 'On Program', state: program || 'Nothing' });
    rows.push({ name: 'Presenter screens', state: showingWords ? 'Showing words' : 'Clear' });
    renderRows(readings, rows);
    return station;
  },
};

export const Connected = {};
export const Disconnected = { args: { connected: false, showingWords: true } };
