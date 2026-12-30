import { presenter } from './concepts/presenter.js';

export default {
  title: 'Presenter/Concepts',
  parameters: { controls: { disable: true } },
};

export const Focus = { render: () => presenter('Focus') };
export const Rundown = { render: () => presenter('Rundown') };
export const Storyboard = { render: () => presenter('Storyboard') };
