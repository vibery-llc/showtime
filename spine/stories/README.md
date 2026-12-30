# SHOWTIME operator components

Start with a volunteer who needs to know what the audience sees and what will happen after the next press. Give the next action priority. Keep setup out of the way and pair every color signal with text.

Run these commands from `spine/` with Node 22.12+ and Python 3.

| Command | Purpose |
| --- | --- |
| `npm ci` | Install development dependencies from the lockfile |
| `npm run storybook` | Serve the catalog on [localhost](http://127.0.0.1:6006/) with live updates |
| `npm run build-storybook` | Build a static catalog in the ignored `storybook-static/` directory |
| `npx playwright install chromium` | Install the browser once |
| `npm run test-storybook` | Rebuild and check the static catalog on loopback port 6016 |

## What is shared

- **Foundations → Operator guide** shows the Status color tokens and a proposed type and spacing scale. The CSS custom properties in [status.css](../obs/pages/status.css) are shared with the running station. Changes there affect volunteers.
- **Status → Equipment** renders sample rows with the station stylesheet. Switch OBS off in Controls and check that the separate Presenter state remains legible.
- **Presenter → Cues** is an isolated prototype. Try an empty service, a long title and large text. Focus Next and press Space. Clear blanks the simulated output and keeps your place. Changing Controls or reloading resets the example. The live Presenter is unchanged.

## Add a component

1. Create a `*.stories.js` file here. Use [Cues](Cues.stories.js) as a template. Export a title, editable args, a render function returning a fresh DOM element, and named states. Add `tags: ['autodocs']` and describe the operator task.
2. Keep markup independent of the station server. Use fictional local examples, set variable text through `textContent`, and keep state inside each render. Never import pairing data, device configuration or live command handlers.
3. Use the `showtime-status` class for the existing tokens. Keep proposed components and styles here until adopted. For shared files, import the same source as the station and check the spine asset allowlist in `tools/spine.py`.
4. Check narrow and wide layouts, keyboard focus, unavailable data and long labels. Add a failing interaction check in [design.e2e.ts](design.e2e.ts) before changing behavior. Run the catalog tests and the affected station tests. For Status use `npm run test:e2e -- status.e2e.ts`.

## Compare three Presenter layouts

Open [Presenter → Concepts](http://127.0.0.1:6006/iframe.html?id=presenter-concepts--focus&viewMode=story) with Storybook running. Use the in-preview switcher to preserve your place. Opening another story in the sidebar starts a new simulation.

- **Focus** puts the words first for a volunteer following a service in sequence.
- **Rundown** pairs the service order with a simulated audience screen. Select a row to jump.
- **Storyboard** shows all six slides. Select a thumbnail to display it immediately.

Try advancing to the chorus, clearing the screen, switching layouts and restoring the chorus. Next after Clear skips to the following cue. No station or device receives commands.
