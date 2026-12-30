# Landing page

`index.html` is SHOWTIME's public landing page and roadmap. It is one static file with no build step; host the `site/` folder anywhere.

## Roadmap

The roadmap is read from GitHub when the page loads:

- Each **milestone** in this repo is a card (title, description, due date, open or closed).
- Each **issue** with a milestone and the `roadmap` label is a line on that card. Issues labelled `bug` show as bug fixes.
- Close an issue and the page shows it done. Close a milestone when it ships.

While the repo is private, or GitHub's API rate limit is hit, the page falls back to `roadmap.json`. Refresh it with:

```bash
python3 site/roadmap_snapshot.py
```

The snapshot keeps milestone fields and issue titles, numbers, states and labels only, never issue bodies or comments. Keep church and volunteer names, prices and internal tooling out of milestone and roadmap issue titles: they are public.

## Browser checks

Install the existing browser dependencies with `cd spine && npm ci`. From that folder run
`npx playwright test -c ../site/playwright.config.ts` for the offline and pagination checks.
Set `SHOWTIME_LIVE_ROADMAP=1` to include the mobile check against the public GitHub API.
