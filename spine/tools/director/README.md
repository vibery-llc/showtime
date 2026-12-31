# Coworking director rehearsal

Run from this directory with Node 22. The public path needs no credentials or packages.

```sh
node run.mjs scope.example.json < sample.jsonl
node --test shadow.test.mjs
```

This is a local **shadow** process. It reads supplied observations and writes recommendations.
It cannot see a screen, invoke OBS, connect to a model, save a video, or enforce privacy.
Never connect its output directly to a switcher. A real implementation needs an independently
verified capture boundary that pins approved pixels, invalidates them when content changes
and prevents uninspected frames from reaching Program. The current OBS window source keeps
a live feed. These two systems are intentionally disconnected.

## Rehearse a policy

Keep your own scope JSON **outside the repository and any served directory**.
Each entry has a unique short public-safe ID, a canonical absolute checkout path,
a GitHub owner/repository and a list of allowed categories. Use an empty list for
a recognized project that should require review. Edit the file and restart the replay
to persist different rules. No approval is inferred from the project name alone.

Input is one JSON object per line from a trusted local producer. Use positive integer
surface IDs and strictly increasing revisions per surface. Send a fresh observation on
each focus, navigation, pane or content change. The producer must provide complete
visible text and trustworthy metadata together. Use fictional or redacted examples.

- A terminal supplies `kind` equal to `terminal`, canonical `cwd`, and optionally
  `remote` in HTTPS or git@github.com form. Paths are compared lexically.
  Resolve symlinks and nested repositories at the producer.
- A browser supplies `kind` equal to `browser` and `url`. Only canonical GitHub
  pull request URLs qualify as `review`.
- Supply `text` and optionally `risk` equal to `sensitive`, `unknown` or `clear`.
  Missing inspection and uncertainty prevent a show recommendation. Simple rules
  recognize some credential, mail and account indicators. They miss images, many
  secrets, chat, private code and personal details. They can also overblock.

`show` references a simulated safe revision. `hold` retains an unrelated prior snapshot
when possible. `conceal` clears the picture. The first unresolved exception produces
a private prompt recommendation. Repeats for the same surface, reason and recognized
scope stay quiet for that process. Unknown projects share a generic exception on the
same surface. No prompt or model response can override a sensitive classification.
Output omits raw URLs, paths, text and credentials. Use a new process for each rehearsal.

## Optional Vibery integration

With a trusted local package workspace containing React, esbuild, tsx and matching
`@vibery-llc/core-ai` and `@vibery-llc/core-ui` (tested with 0.2.4 source), set
`WORKSPACE` to its absolute root and `RESOLVER` to the trusted project-context
shadow module. That optional module is executable code, separate from the packages.
Never accept a module path from an observation.

```sh
"$WORKSPACE/node_modules/.bin/tsx" run.mjs scope.example.json "$RESOLVER" < sample.jsonl
"$WORKSPACE/node_modules/.bin/tsx" rehearsal/build.mjs "$WORKSPACE" "$RESOLVER" "$HOME/director-rehearsal.html"
```

The adapter calls `resolveActiveProjectDeterministic` with structured signals, an
empty message and an explicit catalog. No Jev request or telemetry emitter is invoked.
The local policy also has to agree. A failed import stops startup. An unresolved or
conflicting choice holds. The rehearsal builds both example scopes with that resolver
and uses the Core AI approval protocol and Core UI decision buttons to compare the two.
Open the resulting local HTML and choose **Include in replay** or **Keep private**.
It contains two precomputed sample replays. Reset clears the simulated choice.
No live gateway is contacted. Keep generated bundles and recordings private.
