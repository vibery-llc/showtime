// Suggested takes (obs/pages/takes.js). Run: node --test test/takes.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const Takes = createRequire(import.meta.url)("../obs/pages/takes.js");

const parts = [
  { itemId: "welcome", title: "Welcome", state: "done" },
  { itemId: "worship", title: "Worship set", state: "current" },
  { itemId: "prayer", title: "Prayer", state: "waiting" },
  { itemId: "sermon", title: "Sermon", state: "waiting" },
  { itemId: "closing", title: "Closing", state: "waiting" },
];
const context = {
  current: { itemId: "worship", title: "Worship set", leftSeconds: 120 },
  next: { itemId: "prayer", title: "Prayer" },
  parts,
  scenes: ["Host", "Worship", "Closing", "LT: Host"],
  live: "Worship",
  cameras: [{ name: "Wide", shows: "the whole room" }, { name: "Keys", shows: "close on the keys" }, { name: "Desk", shows: "the desk and the guitar" }],
  showing: "Wide",
};

test("a cue for the next part suggests moving the run sheet on", () => {
  const [top] = Takes.suggest("Let's pray. Father, thank you.", context);
  assert.equal(top.action, "rundown.next");
  assert.equal(top.target, "prayer");
  assert.match(top.heard, /Let's pray/);
});

test("a cue for a later part suggests jumping to it", () => {
  const [top] = Takes.suggest("Go ahead and open your bibles to John chapter 3.", context);
  assert.equal(top.action, "rundown.jump");
  assert.equal(top.target, "sermon");
});

test("a cue for the part the run is on suggests nothing for the run sheet", () => {
  assert.deepEqual(Takes.suggest("Would you stand, let's sing", context).filter((s) => s.action.startsWith("rundown")), []);
});

test("a camera's subject, said aloud, suggests that camera, never the one already up", () => {
  assert.deepEqual(Takes.suggest("Listen to those keys", context).map((s) => s.target), ["Keys"]);
  assert.deepEqual(Takes.suggest("the guitar takes us into the bridge", context).map((s) => s.target), ["Desk"]);
  assert.deepEqual(Takes.suggest("everybody lift your voices", context), []);
});

test("with no run sheet a cue suggests a matching scene", () => {
  const [top] = Takes.suggest("Go in peace, have a great week", { scenes: ["Host", "Closing"], live: "Host" });
  assert.equal(top.action, "scene");
  assert.equal(top.target, "Closing");
});

test("a part that runs long suggests the next one", () => {
  const [top] = Takes.timing({ ...context, current: { ...context.current, leftSeconds: -90 } });
  assert.equal(top.target, "prayer");
  assert.match(top.why, /1.5 min over/);
  assert.deepEqual(Takes.timing(context), []);
});

test("spoken commands follow the word showtime", () => {
  assert.deepEqual(Takes.command("Showtime, next", context), { do: "rundown.next" });
  assert.deepEqual(Takes.command("showtime camera keys", context), { do: "camera", target: "Keys", call: "Keys" });
  assert.deepEqual(Takes.command("show time take", context), { do: "take" });
  assert.deepEqual(Takes.command("showtime cut to keys", context), { do: "camera", target: "Keys", call: "Keys" });
  assert.deepEqual(Takes.command("showtime take that", context), { do: "accept" });
  assert.deepEqual(Takes.command("showtime cut", context), { do: "take" });
  assert.equal(Takes.command("showtime make it pop", context).do, "unknown");
  assert.equal(Takes.command("it's showtime", context), null);
  assert.equal(Takes.command("it's showtime, worship team come on up", context), null);
  assert.equal(Takes.command("there is no show time next sunday", context), null);
  assert.equal(Takes.command("next song please", context), null);
});

test("the sample service gives a suggestion at most of its lines", () => {
  const hits = Takes.SAMPLE.filter((line) => Takes.suggest(line, { ...context, current: null, next: { itemId: "welcome", title: "Welcome" }, parts: parts.map((p) => ({ ...p, state: "waiting" })) }).length);
  assert.ok(hits.length >= 8, `only ${hits.length} lines suggested anything`);
});

const calls = [
  { kind: "scene", name: "Watch / Discuss", call: "Watch Discuss", say: [] },
  { kind: "scene", name: "LT: Host", call: "Host", say: [] },
  { kind: "scene", name: "Starting Soon", call: "Holding", say: ["starting soon", "countdown"] },
  { kind: "camera", name: "Cam 2 - Pulpit (PTZ)", call: "Pulpit", say: ["pastor cam", "preacher"] },
  { kind: "camera", name: "Cam 1", call: "Camera One", say: ["wide"] },
  { kind: "camera", name: "Desk View", call: "Desk", say: [] },
];
const named = { ...context, calls, cameras: calls.filter((c) => c.kind === "camera").map((c) => ({ name: c.name, shows: "" })) };

test("OBS names that cannot be said are reached by their call names, as a recognizer hears them", () => {
  assert.equal(Takes.command("showtime camera pull pit", named).target, "Cam 2 - Pulpit (PTZ)");
  assert.equal(Takes.command("Showtime, pastor cam", named).target, "Cam 2 - Pulpit (PTZ)");
  assert.equal(Takes.command("showtime camera 1", named).target, "Cam 1");
  assert.equal(Takes.command("showtime camera won", named).target, "Cam 1");
  assert.equal(Takes.command("showtime go to watch and discuss", named).target, "Watch / Discuss");
  assert.equal(Takes.command("showtime holding", named).target, "Starting Soon");
  assert.equal(Takes.command("showtime count down", named).target, "Starting Soon");
  assert.equal(Takes.command("showtime camera banana", named).do, "unknown");
});

test("a camera's call name said with a camera word suggests it", () => {
  const found = Takes.suggest("let's get the preacher shot up", named).filter((s) => s.action === "camera");
  assert.equal(found[0].target, "Cam 2 - Pulpit (PTZ)");
});

test("a spoken scene name outranks similarly named camera sources without a wake word", () => {
  const ctx = { ...context, scenes: ["Desk View - Mac"], cameras: [{name: "Mac - Desk View"}, {name:"iPhone Desk View"}],
    calls: [{ kind:"scene", name:"Desk View - Mac", call:"Desk View", say:[] }] };
  for (const line of ["Go to Desk View.", "Scene, desk view", "Desk View"]) {
    const suggestions = Takes.suggest(line, ctx);
    assert.deepEqual(suggestions.map(s => [s.action,s.target]), [["scene", "Desk View - Mac"]]);
    assert.equal(Takes.command(line, ctx), null);
  }
});

test("a bare scene name still offers the next rundown item on the same scene", () => {
  const next = { itemId: "news", title: "Announcements" };
  const suggestions = Takes.suggest("Announcements", { next, scenes: ["Announcements"], live: "Announcements" });
  assert.equal(suggestions[0]?.action, "rundown.next");
});
