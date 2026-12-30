import { cuePanel } from './cue-panel.js';

export default {
  title: 'Presenter/Cues',
  tags: ['autodocs'],
  parameters: {
    docs: { description: { component: 'Prototype for running a prepared service. Next advances one cue. Clear blanks the screen without rewinding the order. Changing a control resets the example. No station is connected.' } },
  },
  args: { first: 'Welcome', second: 'Community news', active: false, size: 'standard' },
  argTypes: {
    size: { control: 'inline-radio', options: ['standard', 'large'], description: 'Cue type size' },
    first: { control: 'text', description: 'Opening cue' },
    second: { control: 'text', description: 'Following cue' },
    active: { control: 'boolean', description: 'Start with the opening cue on screen' },
  },
  render: cuePanel,
};

export const Ready = {};
export const OnScreen = { args: { active: true } };
export const LongTitle = { args: { first: 'Welcome to our winter gathering and community dinner', active: true } };
export const EmptyService = { args: { first: '', second: '' } };
