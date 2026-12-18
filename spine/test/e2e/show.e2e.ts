/**
 * The show file (tools/show.py) end to end: tools/remote.py serving it, tools/build_obs.py building
 * from it, the kit's OBS pages and Kit controls opened from files the way OBS opens them, and the
 * phone page. A stand-in OBS (tools/fake_obs.py) is behind all of it. It never touches a real OBS,
 * the kit's own obs/pages/media folder, or port 8770: the pages are copied to a temporary folder
 * whose media folder holds this test's own connection, token, server and show files.
 *
 * What it proves:
 * - A scene page takes its words from the server's live feed. They win over the page's address, a
 *   word the show does not give still comes from the address, and a change to the show reaches the
 *   page without a reload.
 * - With a word removed from the show, or with no server at all, the page shows what its address says.
 * - A page on another website gets neither the words nor the keys, asked for directly or from a
 *   sandboxed frame, which has the same "null" origin as a page opened from a file.
 * - With the kit folder served by a static web server, another website that includes media/server.js
 *   as a script gets no port and no pass from it: not its page, not a sandboxed frame on it, and not a
 *   worker that makes up its own `location`. A page opened from a file still gets both.
 * - A page that is refused because every listening place is taken, or whose server is restarted on
 *   another port, listens again by itself and shows the show's words, with no reload.
 * - A page takes the words kept under its file's name, or under the name ?feed= gives it. The Safe
 *   Scene page never listens. A page served over http, as in the other browser checks, does not either.
 * - A personal scene added to the show file appears as a key on the phone page and as a button in
 *   Kit controls, after build_obs has added the scene to OBS, and both put it on air. With no server
 *   the dock has its built-in buttons. No tracked file changes.
 * - A phone page that is open when a show edit gives a key's id to another scene does not put that
 *   scene on air: the press is refused, the page says the keys changed and shows the new ones. An
 *   open phone page also takes a changed key list by itself, with no reload.
 * - Kit controls that is connected when build_obs adds a scene enables that scene's button, with no reload.
 * - The Safe Scene page does not listen even when its address names a feed.
 * - Kit controls opened before the server gets the show's scene buttons once the server starts, with
 *   no reload, keeps them while the server is away, and takes the new list after a restart. It has
 *   one request for the keys open at a time.
 *
 * Screenshots land in test-results/proof/ (gitignored) as a side effect: 375 and 1440 wide.
 */
import { expect, test, type Page } from "@playwright/test";
import { execFileSync, spawn, spawnSync, type ChildProcess } from "node:child_process";
import { createServer, get, type ClientRequest } from "node:http";
import type { AddressInfo } from "node:net";
import { cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const ROOT = resolve(__dirname, "../..");
const PROOF = "test-results/proof";
const PASSWORD = "fake-OBS-pass-show_4Tq8";
const PHONE = { width: 375, height: 812 };
const DESKTOP = { width: 1440, height: 900 };
const BUILT_IN = ["Starting Soon", "Host", "Watch / Discuss", "Gameplay", "Screen Share", "Break", "Closing", "Safe Scene"];

type Kit = {
  folder: string; media: string; origin: string; address: string; token: string; obsPort: number;
  pass: () => string; restartRemote: () => Promise<void>;
  page: (name: string) => string; put: (show: unknown) => Promise<number>; live: () => Promise<string>;
  build: () => { status: number | null; output: string }; stopRemote: () => Promise<void>; stop: () => void;
};
const running: Kit[] = [];

function said(child: ChildProcess, pattern: RegExp): Promise<RegExpMatchArray> {
  return new Promise((done, fail) => {
    let output = "";
    const timer = setTimeout(() => fail(new Error("no start line in: " + output)), 20_000);
    const read = (chunk: Buffer) => {
      output += chunk.toString();
      const match = output.match(pattern);
      if (match) {
        clearTimeout(timer);
        done(match);
      }
    };
    child.stdout!.on("data", read);
    child.stderr!.on("data", read);
    child.on("exit", () => fail(new Error("stopped early: " + output)));
  });
}

/**
 * A copy of the kit's pages in a temporary folder, laid out as in the kit, with a stand-in OBS and a
 * remote whose files are in that copy's obs/pages/media. The show file is written before the remote starts.
 */
async function startKit(show: unknown): Promise<Kit> {
  const folder = mkdtempSync(join(tmpdir(), "kit-show-"));
  const media = join(folder, "obs/pages/media");
  cpSync(join(ROOT, "obs/pages"), join(folder, "obs/pages"), { recursive: true, filter: (from) => !from.startsWith(join(ROOT, "obs/pages/media")) });
  cpSync(join(ROOT, "kit.config.js"), join(folder, "kit.config.js"));
  mkdirSync(media, { recursive: true });
  mkdirSync(join(folder, "obs-studio/basic/scenes"), { recursive: true });
  writeFileSync(join(folder, "obs-studio/basic/scenes/Streamer_Kit.json"), JSON.stringify({ name: "Streamer Kit", sources: [] }));
  writeFileSync(join(media, "show.json"), JSON.stringify(show));

  const obs = spawn("python3", ["tools/fake_obs.py", "--password", PASSWORD], { cwd: ROOT });
  const obsPort = Number((await said(obs, /listening on 127\.0\.0\.1:(\d+)/))[1]);
  expect(obsPort, "never the real OBS port").not.toBe(4455);
  writeFileSync(join(media, "connection.js"), `window.KIT_CONNECTION = ${JSON.stringify({ port: obsPort, password: PASSWORD })};\n`);
  let remote: ChildProcess;
  const told = () => JSON.parse(readFileSync(join(media, "server.js"), "utf-8").split("window.KIT_SERVER = ")[1].trim().replace(/;$/, "")) as { port: number; pass: string };
  const startRemote = async () => {
    remote = spawn("python3", ["tools/remote.py", "--port", "0", "--connection-file", join(media, "connection.js"), "--token-file", join(media, "remote.json")], { cwd: ROOT });
    const match = await said(remote, /(http:\/\/127\.0\.0\.1:(\d+))\/obs\/pages\/stage\.html#(\S+)/);
    expect(Number(match[2]), "never the owner's remote port").not.toBe(8770);
    expect(told().port).toBe(Number(match[2]));
    expect(told().pass.length).toBeGreaterThanOrEqual(20);
    return match;
  };
  const stopRemote = async () => {
    if (remote.exitCode !== null || remote.signalCode !== null) return; // already stopped, by itself or by kill()
    const stopped = new Promise((done) => remote.once("exit", done));
    remote.kill();
    await stopped;
  };
  // The app's address as the remote prints it, naming the Keys tab: the kit's keys, as a phone has them.
  const keysTab = (printed: RegExpMatchArray) => `${printed[1]}/obs/pages/stage.html?tab=keys#${printed[3]}`;
  const match = await startRemote();
  const headers = () => ({ "X-Kit-Token": kit.token, "Content-Type": "application/json" });
  const kit: Kit = {
    folder, media, origin: match[1], address: keysTab(match), token: match[3], obsPort,
    pass: () => told().pass,
    restartRemote: async () => {
      await stopRemote();
      const next = await startRemote();
      Object.assign(kit, { origin: next[1], address: keysTab(next), token: next[3] });
    },
    page: (name) => pathToFileURL(join(folder, "obs/pages")).href + "/" + name,
    put: async (next) => (await fetch(kit.origin + "/api/show", { method: "PUT", headers: headers(), body: JSON.stringify(next) })).status,
    live: async () => (await (await fetch(kit.origin + "/api/state", { headers: headers() })).json()).live,
    build: () => {
      const result = spawnSync("python3", ["tools/build_obs.py", "--show-file", join(media, "show.json"), "--connection-file", join(media, "connection.js"),
        "--obs-config", join(folder, "obs-studio"), "--apply", "--yes"], { cwd: ROOT, encoding: "utf-8" });
      return { status: result.status, output: result.stdout + result.stderr };
    },
    stopRemote,
    stop: () => {
      obs.kill();
      remote.kill();
      rmSync(folder, { recursive: true, force: true });
    },
  };
  running.push(kit);
  return kit;
}

test.afterEach(() => {
  while (running.length) running.pop()!.stop();
});

const part = (words: Record<string, Record<string, string>>) => ({ itemId: "soon", title: "Starting soon", kind: "holding", durationSeconds: 300, scene: "Starting Soon", words });
const showWith = (words: Record<string, Record<string, string>>, more: object = {}) => ({ schemaVersion: 1, profile: { title: "Sunday stream", host: "Sam" }, plan: [part(words)], ...more });

/** Uncaught errors, and every address the page asked for. */
function watch(page: Page) {
  const seen = { errors: [] as string[], asked: [] as string[] };
  page.on("pageerror", (error) => seen.errors.push(error.message));
  page.on("request", (request) => seen.asked.push(request.url()));
  return seen;
}

test.describe("the words on an OBS page", () => {
  test.use({ viewport: { width: 1440, height: 810 } });

  test("come from the server's live feed, and from the page address when there is no server", async ({ page }) => {
    const words = {
      "starting-soon": { title: "From the show file", note: "Sent by the kit's server." },
      guest: { name: "Guest from the show" },
      safe: { title: "The Safe Scene must never show this" },
    };
    const kit = await startKit(showWith(words));
    const seen = watch(page);
    const address = kit.page("starting-soon.html?title=From+the+address&eyebrow=Tonight&minutes=5");

    // The feed's words win over the address. A word the show does not give still comes from the address.
    await page.goto(address);
    await expect(page.locator(".display")).toHaveText("From the show file");
    await expect(page.locator(".lede")).toHaveText("Sent by the kit's server.");
    await expect(page.locator(".eyebrow")).toHaveText("Tonight");
    await expect(page.locator("[data-countdown]")).toHaveText(/^[45]:\d\d$/);
    expect(seen.asked.filter((url) => url.includes("/api/events"))).toEqual([kit.origin + "/api/events?pass=" + kit.pass()]);
    await page.evaluate(() => document.fonts.ready);
    await page.waitForTimeout(800); // the entrance has finished
    await page.screenshot({ path: `${PROOF}/show-words-from-feed-1440.png` });

    // A change to the show reaches the page that is already open.
    await page.evaluate(() => { (window as unknown as { samePage: boolean }).samePage = true; });
    expect(await kit.put(showWith({ ...words, "starting-soon": { title: "Changed while live", note: "" } }))).toBe(200);
    await expect(page.locator(".display")).toHaveText("Changed while live");
    await expect(page.locator(".lede"), "an empty word hides its line, as an empty address option does").toBeHidden();
    // With the word taken out of the show, the address decides again.
    expect(await kit.put(showWith({ guest: words.guest, safe: words.safe }))).toBe(200);
    await expect(page.locator(".display")).toHaveText("From the address");
    await expect(page.locator(".lede")).toHaveText("Grab a seat. We start with a clip and a question.");
    expect(await page.evaluate(() => (window as unknown as { samePage?: boolean }).samePage), "the page was not loaded again").toBe(true);

    // Two sources that show one page file: ?feed= names the words each takes.
    await page.goto(kit.page("lower-third.html?feed=guest&name=Guest+from+the+address"));
    await expect(page.locator(".lt__name")).toHaveText("Guest from the show");
    await page.goto(kit.page("lower-third.html?name=Host+from+the+address"));
    await page.waitForResponse((response) => response.url().includes("/api/events"));
    await expect(page.locator(".lt__name")).toHaveText("Host from the address");
    // ?feed=off does not listen, and the Safe Scene page never does.
    for (const quiet of ["starting-soon.html?feed=off&title=Not+listening", "safe.html?title=Stand+by"]) {
      seen.asked.length = 0;
      await page.goto(kit.page(quiet));
      await expect(page.locator(".display")).toHaveText(quiet.includes("safe") ? "Stand by" : "Not listening");
      await page.waitForTimeout(500);
      expect(seen.asked.filter((url) => /^http/.test(url)), quiet).toEqual([]);
    }
    expect(seen.errors).toEqual([]);

    // With no server the page works from its address, exactly as before.
    await kit.stopRemote();
    await page.goto(address);
    await expect(page.locator(".display")).toHaveText("From the address");
    await expect(page.locator(".eyebrow")).toHaveText("Tonight");
    await expect(page.locator("[data-countdown]")).toHaveText(/^[45]:\d\d$/);
    await page.waitForTimeout(500);
    await expect(page.locator(".display")).toHaveText("From the address");
    expect(seen.errors).toEqual([]);
    await page.evaluate(() => document.fonts.ready);
    await page.waitForTimeout(800); // the entrance has finished
    await page.screenshot({ path: `${PROOF}/show-words-from-address-1440.png` });
    expect(seen.asked.filter((url) => url.includes(":8770")), "the test never calls the default port").toEqual([]);
  });

  test("are not given to a page on another website, sandboxed frame or not", async ({ page }) => {
    const words = { "starting-soon": { title: "Words not yet on air" } };
    const kit = await startKit(showWith(words, { keys: [{ key: "8", title: "Private", does: "scene", target: "My Private Scene" }] }));
    // A stand-in website on another origin. Its page asks for both calls itself, and again from a
    // sandboxed frame, whose origin is "null" as a page opened from a file's is.
    const asks = `
      var at = ${JSON.stringify(kit.origin)};
      function ask(path) { return fetch(at + path).then(function (r) { return r.text().then(function (text) { return r.status + " " + text; }); }, function (e) { return "refused: " + e.message; }); }
      function listen(path) { return new Promise(function (done) {
        var feed = new EventSource(at + path);
        feed.onmessage = function (m) { feed.close(); done(m.data); };
        feed.onerror = function () { feed.close(); done("refused"); };
      }); }
      var all = Promise.all([ask("/api/local/keys"), ask("/api/local/keys?pass="), listen("/api/events"), listen("/api/events?pass=x")]);`;
    const framed = `<script>${asks} all.then(function (got) { parent.postMessage(got, "*"); });</` + `script>`;
    const site = createServer((request, response) => {
      response.setHeader("Content-Type", "text/html");
      response.end(`<!doctype html><title>Another site</title><iframe sandbox="allow-scripts" srcdoc='${framed.replace(/'/g, "&#39;")}'></iframe>
        <script>${asks}
        var fromFrame = new Promise(function (done) { window.onmessage = function (m) { done(m.data); }; });
        window.results = Promise.all([all, fromFrame]);</` + `script>`);
    });
    await new Promise<void>((done) => site.listen(0, "127.0.0.1", done));
    try {
      await page.goto(`http://localhost:${(site.address() as AddressInfo).port}/`);
      const [direct, frame] = await page.evaluate(() => (window as unknown as { results: Promise<string[][]> }).results);
      expect(frame.length, "the frame's script ran").toBe(4);
      for (const answer of [...direct, ...frame]) {
        expect(answer).toMatch(/^refused/);
        expect(answer).not.toMatch(/Words not yet on air|My Private Scene/);
      }
    } finally {
      site.close();
    }
    // The same server does answer the kit's own page, opened from its file.
    await page.goto(kit.page("starting-soon.html?title=From+the+address"));
    await expect(page.locator(".display")).toHaveText("Words not yet on air");
  });

  test("are not opened to another website by server.js when the kit folder is served over http", async ({ page }) => {
    const kit = await startKit(showWith({ "starting-soon": { title: "Words not yet on air" } }, { keys: [{ key: "8", title: "Private", does: "scene", target: "My Private Scene" }] }));
    // The kit folder, served the way the README previews the landing page: a plain static server.
    const files = spawn("python3", ["-u", "-m", "http.server", "0", "--bind", "127.0.0.1", "--directory", kit.folder]);
    let site: ReturnType<typeof createServer> | undefined;
    try {
      const filesPort = Number((await said(files, /port (\d+)/))[1]);
      expect([4455, 8770]).not.toContain(filesPort);
      const script = `http://127.0.0.1:${filesPort}/obs/pages/media/server.js`;
      expect(await (await fetch(script)).text(), "the static server does hand the file out").toContain(kit.pass());
      // A stand-in website on another origin. It includes the file as a script, as any site can, and
      // with what it gets asks for the keys. It does the same from a sandboxed frame, whose calls the
      // server cannot tell from a file page's by their origin, and from a worker, where a page can
      // put its own object in place of `location`.
      const steal = `
        var src = ${JSON.stringify(script)}, at = ${JSON.stringify(kit.origin)};
        function steal() { return new Promise(function (done) {
          var tag = document.createElement("script");
          tag.src = src;
          tag.onerror = function () { done({ loaded: false }); };
          tag.onload = function () {
            var got = window.KIT_SERVER;
            if (!got) return done({ loaded: true, server: typeof got, keys: null });
            fetch(at + "/api/local/keys?pass=" + encodeURIComponent(got.pass)).then(function (r) { return r.text(); }, function () { return "refused"; })
              .then(function (keys) { done({ loaded: true, server: typeof got, keys: keys }); });
          };
          document.head.appendChild(tag);
        }); }`;
      const forged = `self.window = self; self.document = { all: undefined };
        try { Object.defineProperty(self, "location", { value: { protocol: "file:" } }); } catch (e) {}
        var loaded = true; try { importScripts(${JSON.stringify(script)}); } catch (e) { loaded = false; }
        postMessage({ loaded: loaded, server: typeof self.KIT_SERVER });`;
      const framed = `<script>${steal} steal().then(function (got) { parent.postMessage(got, "*"); });</` + `script>`;
      site = createServer((request, response) => {
        response.setHeader("Content-Type", "text/html");
        response.end(`<!doctype html><title>Another site</title><iframe sandbox="allow-scripts" srcdoc='${framed.replace(/'/g, "&#39;")}'></iframe>
          <script>${steal}
          var fromFrame = new Promise(function (done) { window.onmessage = function (m) { done(m.data); }; });
          var fromWorker = new Promise(function (done) {
            var worker = new Worker(URL.createObjectURL(new Blob([${JSON.stringify(forged)}])));
            worker.onmessage = function (m) { done(m.data); };
          });
          window.results = Promise.all([steal(), fromFrame, fromWorker]);</` + `script>`);
      });
      await new Promise<void>((done) => site!.listen(0, "127.0.0.1", done));
      await page.goto(`http://localhost:${(site.address() as AddressInfo).port}/`);
      type Got = { loaded: boolean; server?: string; keys?: string | null };
      const [direct, frame, worker] = await page.evaluate(() => (window as unknown as { results: Promise<Got[]> }).results);
      expect(direct, "the site's own page").toEqual({ loaded: true, server: "undefined", keys: null });
      expect(frame, "a sandboxed frame on the site").toEqual({ loaded: true, server: "undefined", keys: null });
      expect(worker, "a worker with a made-up location").toEqual({ loaded: true, server: "undefined" });
    } finally {
      files.kill();
      site?.close();
    }
    // A page opened from a file, as OBS opens the kit's pages, still gets the port and the pass.
    writeFileSync(join(kit.folder, "obs/pages/reads-server.html"), `<!doctype html><title>From a file</title><script src="media/server.js"></` + `script>`);
    await page.goto(kit.page("reads-server.html"));
    expect(await page.evaluate(() => (window as unknown as { KIT_SERVER?: unknown }).KIT_SERVER)).toEqual({ port: Number(new URL(kit.origin).port), pass: kit.pass() });
    await page.goto(kit.page("starting-soon.html?title=From+the+address"));
    await expect(page.locator(".display")).toHaveText("Words not yet on air");
  });

  test("reach a page that was refused at first, and one whose server was restarted", async ({ page }) => {
    test.setTimeout(120_000);
    const kit = await startKit(showWith({ "starting-soon": { title: "From the show file" } }));
    const seen = watch(page);
    // Every listening place is taken, so the page is refused (503).
    const held: ClientRequest[] = [];
    const port = Number(new URL(kit.origin).port);
    for (let n = 0; n < 64; n++) {
      await new Promise<void>((done, fail) => {
        const listener = get({ host: "127.0.0.1", port, path: "/api/events?pass=" + kit.pass(), agent: false }, (answer) => {
          expect(answer.statusCode).toBe(200);
          answer.resume();
          done();
        });
        listener.on("error", (error) => (listener.destroyed ? undefined : fail(error)));
        held.push(listener);
      });
    }
    expect((await fetch(kit.origin + "/api/events?pass=" + kit.pass())).status, "one more listener is refused").toBe(503);
    // The browser reports a refusal it may not read as a failed request.
    const refused = page.waitForEvent("requestfailed", (request) => request.url().includes("/api/events"));
    await page.goto(kit.page("starting-soon.html?title=From+the+address"));
    await refused;
    await expect(page.locator(".display")).toHaveText("From the address");
    await page.evaluate(() => { (window as unknown as { samePage: boolean }).samePage = true; });
    // Once there is room the page listens again by itself. The server notices a closed listener
    // when a line it sends every ten seconds fails, so room can take half a minute to appear.
    held.forEach((listener) => listener.destroy());
    await expect(page.locator(".display")).toHaveText("From the show file", { timeout: 45_000 });

    // The server is restarted: a new port and a new pass, both in server.js. The page finds it again.
    const before = { origin: kit.origin, pass: kit.pass() };
    await kit.restartRemote();
    expect(kit.origin).not.toBe(before.origin);
    expect(kit.pass()).not.toBe(before.pass);
    expect(await kit.put(showWith({ "starting-soon": { title: "After the restart" } }))).toBe(200);
    await expect(page.locator(".display")).toHaveText("After the restart", { timeout: 20_000 });
    expect(await page.evaluate(() => (window as unknown as { samePage?: boolean }).samePage), "the page was not loaded again").toBe(true);
    expect(seen.errors).toEqual([]);
    expect(seen.asked.filter((url) => url.includes(":8770")), "the test never calls the default port").toEqual([]);
  });

  test("never reach the Safe Scene page, though its address names a feed", async ({ page }) => {
    const kit = await startKit(showWith({ "prayer-wall": { title: "Live words" }, safe: { title: "Nor these" } }));
    const seen = watch(page);
    // As build_obs would write the address for a scene that shows safe.html with a feed of its own.
    await page.goto(kit.page("safe.html?feed=prayer-wall&title=Stand+by"));
    await expect(page.locator(".display")).toHaveText("Stand by");
    await page.waitForTimeout(1500);
    expect(seen.asked.filter((url) => /^http/.test(url)), "the fallback card calls nothing").toEqual([]);
    await expect(page.locator(".display")).toHaveText("Stand by");
    expect(seen.errors).toEqual([]);
    // The same address on another page does listen, so the check above is a real one.
    await page.goto(kit.page("break.html?feed=prayer-wall&title=Back+soon"));
    await expect(page.locator(".display")).toHaveText("Live words");
  });

  test("a page served over http does not look for the server", async ({ page }) => {
    const seen = watch(page);
    await page.goto("../obs/pages/starting-soon.html?title=Over+http");
    await expect(page.locator(".display")).toHaveText("Over http");
    await page.waitForTimeout(500);
    expect(seen.asked.filter((url) => /api\/|server\.js|:8770/.test(url))).toEqual([]);
    await page.goto("../obs/pages/controls.html");
    await expect(page.locator("#scenes [data-scene]")).toHaveText(BUILT_IN);
    await page.waitForTimeout(500);
    expect(seen.asked.filter((url) => /api\/|server\.js|:8770/.test(url))).toEqual([]);
  });
});

test("a personal scene in the show file is a key on the phone and a button in Kit controls", async ({ page, context }) => {
  const tracked = () => execFileSync("git", ["status", "--porcelain"], { cwd: ROOT, encoding: "utf-8" });
  const before = tracked();
  const kit = await startKit(showWith({}, {
    keys: [{ key: "8", title: "Prayer\nwall", does: "scene", target: "Prayer Wall" }],
    scenes: [{ name: "Prayer Wall", page: "break.html", feed: "prayer-wall" }],
  }));
  const deck: { does: string }[] = JSON.parse(readFileSync(join(ROOT, "stream-deck/keys.json"), "utf-8")).keys;

  // The phone has the key before OBS has the scene, greyed out.
  await page.setViewportSize(PHONE);
  await page.goto(kit.address);
  const key = page.locator('#page-scenes .key[data-target="Prayer Wall"]');
  await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.");
  await expect(key.locator(".label")).toHaveText("Prayer\nwall");
  await expect(key).toBeDisabled();
  await expect(page.locator("#page-scenes .key[data-does=scene]")).toHaveCount(deck.filter((k) => k.does === "scene").length + 2);  // Screen Share and Prayer Wall
  await expect(page.locator("#page-scenes .key[data-does=scene]").last()).toHaveAttribute("data-target", "Prayer Wall");

  // build_obs adds the scene to OBS. Then the key works.
  const built = kit.build();
  expect(built.status, built.output).toBe(0);
  expect(built.output).toContain('added scene "Prayer Wall"');
  expect(built.output).toContain("Backed up the scene collection");
  await expect(key).toBeEnabled();
  await key.click();
  await expect(key).toHaveClass(/\blive\b/);
  await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Prayer Wall.");
  const box = (await key.boundingBox())!;
  expect(box.width >= 100 && box.height >= 80, JSON.stringify(box)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(PHONE.width);
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: `${PROOF}/show-phone-375.png`, fullPage: true });
  await page.setViewportSize(DESKTOP);
  await expect(key).toBeVisible();
  await page.screenshot({ path: `${PROOF}/show-phone-1440.png`, fullPage: true });

  // Kit controls, opened from a file as OBS opens it, has the same scene after its own.
  const dock = await context.newPage();
  await dock.setViewportSize(DESKTOP);
  await dock.goto(kit.page("controls.html"));
  await expect(dock.locator("#status")).toHaveText("Connected to OBS.");
  await expect(dock.locator("#scenes [data-scene]")).toHaveText([...BUILT_IN, "Prayer Wall"]);
  const button = dock.locator('#scenes [data-scene="Prayer Wall"]');
  await expect(button).toBeEnabled();
  await expect(button).toHaveClass(/\blive\b/);
  await dock.locator('#scenes [data-scene="Host"]').click();
  await expect.poll(kit.live).toBe("Host");
  await button.click();
  await expect.poll(kit.live).toBe("Prayer Wall");
  await dock.evaluate(() => document.fonts.ready);
  await dock.screenshot({ path: `${PROOF}/show-dock-1440.png` });
  await dock.setViewportSize(PHONE);
  await expect(button).toBeVisible();
  expect(await dock.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(PHONE.width);
  await dock.screenshot({ path: `${PROOF}/show-dock-375.png` });

  // With the server not running, the dock has its built-in buttons.
  await kit.stopRemote();
  await dock.reload();
  await expect(dock.locator("#status")).toHaveText("Connected to OBS.");
  await expect(dock.locator("#scenes [data-scene]")).toHaveText(BUILT_IN);

  expect(tracked(), "no file Git tracks or would track was changed").toBe(before);
});

test("Kit controls opened before the server gets the show's keys when it starts, with no reload", async ({ page }) => {
  test.setTimeout(90_000);
  const prayer = { key: "8", title: "Prayer\nwall", does: "scene", target: "Prayer Wall" };
  const kit = await startKit(showWith({}, { keys: [prayer] }));
  // OBS was opened first: no server is running, and it has never written server.js.
  await kit.stopRemote();
  rmSync(join(kit.media, "server.js"));
  const seen = watch(page);
  let open = 0, most = 0, asked = 0;
  const forKeys = (url: string) => url.includes("/api/local/keys");
  page.on("request", (request) => { if (forKeys(request.url())) { asked++; most = Math.max(most, ++open); } });
  page.on("requestfinished", (request) => { if (forKeys(request.url())) open--; });
  page.on("requestfailed", (request) => { if (forKeys(request.url())) open--; });
  await page.setViewportSize(DESKTOP);
  await page.goto(kit.page("controls.html"));
  await expect(page.locator("#status")).toHaveText("Connected to OBS.");
  await expect(page.locator("#scenes [data-scene]")).toHaveText(BUILT_IN);
  await page.evaluate(() => { (window as unknown as { samePage: boolean }).samePage = true; });

  // The server starts. The dock finds it and adds the show's scene, greyed out until OBS has it.
  await kit.restartRemote();
  expect(existsSync(join(kit.media, "server.js"))).toBe(true);
  await expect(page.locator("#scenes [data-scene]")).toHaveText([...BUILT_IN, "Prayer Wall"], { timeout: 20_000 });
  await expect(page.locator('#scenes [data-scene="Prayer Wall"]')).toBeDisabled();
  await expect(page.locator('#scenes [data-scene="Host"]')).toBeEnabled();
  await page.locator('#scenes [data-scene="Host"]').click();
  await expect.poll(kit.live).toBe("Host");
  await page.screenshot({ path: `${PROOF}/show-dock-keys-after-server-start-1440.png` });

  // The server goes away. The dock keeps the buttons it has and keeps asking.
  await kit.stopRemote();
  const before = asked;
  await expect.poll(() => asked, { timeout: 20_000 }).toBeGreaterThan(before + 1);
  await expect(page.locator("#scenes [data-scene]")).toHaveText([...BUILT_IN, "Prayer Wall"]);
  // It comes back on another port with another pass and a changed show. The dock takes the new list.
  writeFileSync(join(kit.media, "show.json"), JSON.stringify(showWith({}, { keys: [prayer, { key: "9", title: "Q and A", does: "scene", target: "Q and A" }] })));
  await kit.restartRemote();
  await expect(page.locator("#scenes [data-scene]")).toHaveText([...BUILT_IN, "Prayer Wall", "Q and A"], { timeout: 20_000 });

  expect(await page.evaluate(() => (window as unknown as { samePage?: boolean }).samePage), "the dock was not loaded again").toBe(true);
  expect(most, "one request for the keys is open at a time").toBe(1);
  expect(seen.errors).toEqual([]);
  expect(seen.asked.filter((url) => /:8770|:4455/.test(url)), "the test never calls the default ports").toEqual([]);
});

test("a phone that is open when a show edit moves a key does not put the wrong scene on air", async ({ page }) => {
  const mine = (target: string, title = "Mine") => ({ key: "8", title, does: "scene", target });
  const kit = await startKit(showWith({}, { keys: [mine("Break")] }));
  const seen = watch(page);
  await page.setViewportSize(PHONE);
  // While held, the page's looks at the run, which the keys are drawn from, do not tell it that the
  // keys changed: the second between a show edit and the page's next look, made as long as the test needs.
  let held = true;
  await page.route("**/api/rundown", async (route) => {
    const answer = await route.fetch();
    const headers = { ...answer.headers() };
    if (held) delete headers["x-kit-keys"];
    await route.fulfill({ response: answer, headers });
  });
  await page.goto(kit.address);
  const key = page.locator('#page-scenes .key[data-key="8"]');
  await expect(key).toBeEnabled();
  await expect(key).toHaveAttribute("data-target", "Break");
  await page.evaluate(() => { (window as unknown as { samePage: boolean }).samePage = true; });

  // The show now gives key 8 to Closing. The phone still shows it as Break, and it is pressed.
  expect(await kit.put(showWith({}, { keys: [mine("Closing")] }))).toBe(200);
  const answered = page.waitForResponse((response) => response.url().includes("/api/press"));
  await key.click();
  expect((await answered).status()).toBe(409);
  expect(await kit.live(), "Closing was not put on air by a button that said Break").toBe("Starting Soon");
  await expect(page.locator("#keys-note")).toContainText("keys have changed");
  await expect(key).toHaveAttribute("data-target", "Closing");
  await expect(key).toBeEnabled();
  await page.screenshot({ path: `${PROOF}/show-phone-keys-changed-375.png`, fullPage: true });
  // Pressed again, now that it shows what it does, it does it.
  await key.click();
  await expect.poll(kit.live).toBe("Closing");

  // With nothing held back, an open page takes a changed key list by itself.
  held = false;
  expect(await kit.put(showWith({}, { keys: [mine("Break", "Moved again"), { key: "9", title: "Extra", does: "scene", target: "Host" }] }))).toBe(200);
  await expect(key.locator(".label")).toHaveText("Moved again");
  await expect(key).toHaveAttribute("data-target", "Break");
  await expect(page.locator('#page-scenes .key[data-key="9"]')).toBeEnabled();
  await page.locator('#page-scenes .key[data-key="9"]').click();
  await expect.poll(kit.live).toBe("Host");
  await expect(page.locator('#page-scenes .key[data-key="2"]'), "the kit's own Host key shows it on air").toHaveClass(/\blive\b/);
  expect(await page.evaluate(() => (window as unknown as { samePage?: boolean }).samePage), "the page was not loaded again").toBe(true);
  expect(seen.errors).toEqual([]);
});

test("Kit controls enables a scene's button when build_obs adds the scene while the dock is connected", async ({ page }) => {
  const kit = await startKit(showWith({}, {
    keys: [{ key: "8", title: "Prayer\nwall", does: "scene", target: "Prayer Wall" }],
    scenes: [{ name: "Prayer Wall", page: "break.html", feed: "prayer-wall" }],
  }));
  const seen = watch(page);
  await page.setViewportSize(DESKTOP);
  await page.goto(kit.page("controls.html"));
  await expect(page.locator("#status")).toHaveText("Connected to OBS.");
  const button = page.locator('#scenes [data-scene="Prayer Wall"]');
  await expect(button, "OBS does not have the scene yet").toBeDisabled();
  await page.evaluate(() => { (window as unknown as { samePage: boolean }).samePage = true; });

  const built = kit.build();
  expect(built.status, built.output).toBe(0);
  expect(built.output).toContain('added scene "Prayer Wall"');
  await expect(button).toBeEnabled({ timeout: 10_000 });
  await button.click();
  await expect.poll(kit.live).toBe("Prayer Wall");
  expect(await page.evaluate(() => (window as unknown as { samePage?: boolean }).samePage), "the dock was not loaded again").toBe(true);
  expect(seen.errors).toEqual([]);
});

test("the show file's audio inputs are mute keys on the phone's Sound page, and the pages are the Stream Deck's", async ({ page }) => {
  const kit = await startKit(showWith({}, { inputs: ["Speech mic", "Not Plugged In"], keys: [{ key: "v", title: "Verse", does: "overlay", target: "LT: Verse" }] }));
  const seen = watch(page);
  const muted = async (name: string) => (await (await fetch(kit.origin + "/api/state", { headers: { "X-Kit-Token": kit.token } })).json()).inputs[name];
  await page.setViewportSize(PHONE);
  await page.goto(kit.address);
  await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.");

  // The pages are the ones stream-deck/pages.json lists, in its order, with the bar that jumps to each.
  const pages: { id: string; title: string }[] = JSON.parse(readFileSync(join(ROOT, "stream-deck/pages.json"), "utf-8")).pages;
  await expect(page.locator("#jump button")).toHaveText(pages.map((p) => p.title));
  expect(await page.locator("#pages .grid").evaluateAll((grids) => grids.map((g) => g.id))).toEqual(pages.map((p) => "page-" + p.id));

  // Every key the remote serves has a button, the show file's own overlay included: it comes after the kit's overlays on Show.
  const served: { key: string }[] = (await (await fetch(kit.origin + "/api/keys", { headers: { "X-Kit-Token": kit.token } })).json()).keys;
  expect(new Set(await page.locator(".key").evaluateAll((keys) => keys.map((k) => (k as HTMLElement).dataset.key)))).toEqual(new Set(served.map((k) => k.key)));
  expect(await page.locator("#page-show .key[data-does=overlay]").evaluateAll((keys) => keys.map((k) => (k as HTMLElement).dataset.key))).toEqual(["h", "g", "p", "a", "r", "v"]);

  // Sound has a key for each input the show file names. The first is also on Show, as on the deck.
  const speech = page.locator('#page-sound .key[data-target="Speech mic"]');
  const absent = page.locator('#page-sound .key[data-target="Not Plugged In"]');
  await expect(page.locator("#page-sound .key[data-does=input] .label")).toHaveText(["Speech mic", "Not Plugged In"]);
  await expect(page.locator('#page-show .key[data-target="Speech mic"]')).toHaveCount(1);
  await expect(speech).toBeEnabled();
  await expect(absent, "OBS has no input of that name").toBeDisabled();
  await expect(speech).toHaveAttribute("aria-pressed", "false");

  await page.locator("#jump button", { hasText: "Sound" }).click();
  await expect(speech).toBeInViewport();
  await expect(page.locator("#page-sound-title"), "focus moves to the page, so the next Tab reaches its first key").toBeFocused();
  await page.keyboard.press("Tab");
  await expect(speech).toBeFocused();
  await speech.click();
  await expect(speech.locator(".tag")).toHaveText("Muted");
  await expect(speech).toHaveClass(/\bmuted\b/);
  await expect(page.locator('#page-show .key[data-target="Speech mic"]'), "the same key on Show follows").toHaveClass(/\bmuted\b/);
  expect(await muted("Speech mic")).toBe(true);
  expect(await muted("Not Plugged In")).toBe(null);
  await page.screenshot({ path: `${PROOF}/pages-phone-sound-muted-375.png` });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: `${PROOF}/pages-phone-375.png`, fullPage: true });

  await speech.click();
  await expect(speech.locator(".tag")).toHaveText("");
  expect(await muted("Speech mic")).toBe(false);

  // No page has a key that starts or stops a stream or a recording.
  expect(await page.locator(".key").evaluateAll((keys) => [...new Set(keys.map((k) => (k as HTMLElement).dataset.does))].sort())).toEqual(["input", "mic", "overlay", "scene", "take"]);
  await expect(page.locator("#pages")).not.toContainText(/stream|record|go live/i);

  await page.setViewportSize(DESKTOP);
  await expect(page.locator("#jump")).toBeVisible();
  await page.screenshot({ path: `${PROOF}/pages-desktop-1440.png`, fullPage: true });
  expect(seen.errors).toEqual([]);
});

test("on a small phone a press that fails says so where it can be seen, from any page of keys", async ({ page }) => {
  const kit = await startKit(showWith({}, { inputs: ["Speech mic"] }));
  await page.setViewportSize({ width: 375, height: 667 });
  await page.goto(kit.address);
  await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.");
  await page.route("**/api/press", (route) => route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ error: "OBS did not take that." }) }));
  const note = page.locator("#keys-note");

  // From the top of the page: the keys run past the bottom of the screen, and the words must not be under them.
  expect(await page.evaluate(() => document.documentElement.scrollHeight > innerHeight), "the pages are taller than the screen").toBe(true);
  await page.locator('#page-show .key[data-does="scene"]').first().click();
  await expect(note).toHaveText("OBS did not take that.");
  await expect(note).toBeInViewport({ ratio: 1 });

  // And from the last page, scrolled to.
  await page.locator("#jump button", { hasText: "Sound" }).click();
  await page.locator('#page-sound .key[data-target="Speech mic"]').click();
  await expect(note).toHaveText("OBS did not take that.");
  await expect(note).toBeInViewport({ ratio: 1 });
  await expect(page.locator("#jump"), "the bar that jumps to a page is still there").toBeInViewport({ ratio: 1 });
  // The words do not cover the page's title the bar jumped to.
  const [noteBox, titleBox] = [await note.boundingBox(), await page.locator("#page-sound-title").boundingBox()];
  expect(noteBox!.y + noteBox!.height).toBeLessThanOrEqual(titleBox!.y);
});

test("an audio input with a long name and no spaces stays inside its key on a phone", async ({ page }) => {
  const long = "Mixer_USB_Return_".repeat(6).slice(0, 100);
  expect(long).toHaveLength(100);
  const kit = await startKit(showWith({}, { inputs: [long, "Speech mic"] }));
  await page.setViewportSize(PHONE);
  await page.goto(kit.address);
  await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.");
  await page.evaluate(() => document.fonts.ready);
  for (const where of ["#page-show", "#page-sound"]) {
    const key = page.locator(`${where} .key[data-target="${long}"]`);
    await expect(key.locator(".label")).toHaveText(long);
    const [box, label] = [(await key.boundingBox())!, (await key.locator(".label").boundingBox())!];
    expect(label.x, `${where}: the name starts inside its key`).toBeGreaterThanOrEqual(box.x);
    expect(label.x + label.width, `${where}: and ends inside it`).toBeLessThanOrEqual(box.x + box.width);
    expect(label.y + label.height, `${where}: and the key grows to hold it`).toBeLessThanOrEqual(box.y + box.height);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "the page does not scroll sideways").toBe(true);
  await page.screenshot({ path: "test-results/proof/pages-phone-long-input-375.png", fullPage: true });
});
