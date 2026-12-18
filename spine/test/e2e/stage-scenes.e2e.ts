/**
 * The Host, Watch / Discuss and Gameplay scenes in the Stage look, driven from the show file's plan.
 *
 * Each scene is put together the way the scene collection puts it together: the scene's own page
 * with its Stage page on top, both at the addresses obs/scene-collection/collection.template.json
 * gives them, opened from files as OBS opens them. tools/remote.py serves the show file and a
 * stand-in OBS (tools/fake_obs.py) is behind it. It never touches a real OBS, the kit's own
 * obs/pages/media folder, or port 8770: the pages are copied to a temporary folder whose media
 * folder holds this test's own connection, token, server and show files.
 *
 * What it proves:
 * - With look "stage" in kit.config.js, each of the three scenes shows its Stage pieces, and the
 *   scene's own page hides what they replace (the Gameplay camera frame, the Watch / Discuss
 *   question) and moves its title tag below the tally.
 * - The pieces take what they show from the plan: the host's name and handle, the part on air and
 *   the next one, a clock counting down from the part's length, and the part's question.
 * - The tally lamp is red while the page's scene is on Program, and the shutter runs once when the
 *   scene comes on Program.
 * - A change of scene in OBS moves the plan on: the next scene's page shows the next part.
 * - With no server the same scenes show the words in their addresses.
 * - Watch / Discuss keeps its question on the page until the Stage page's prompt plate is on screen,
 *   in place and showing its question.
 * - A plan or a show removed while a Stage page listens takes it back to its address.
 * - A scene's page hides those parts only while the Stage page reports that it is drawing. With the
 *   vendored three.js or a Stage script missing, each of the three pages keeps its flat parts and
 *   no page throws; and when the Stage page stops, the flat parts come back.
 * - With the flat look (the default) the same collection shows the flat pages as before, and the
 *   Stage pages load no three.js and ask the server for nothing.
 *
 * Headless Chromium needs WebGL; see stage-overlay.e2e.ts. Screenshots land in test-results/proof/
 * (gitignored) as a side effect, 1920 wide and 390 wide.
 */
import { expect, test, type Frame, type Page } from "@playwright/test";
import { spawn, type ChildProcess } from "node:child_process";
import { cpSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const ROOT = resolve(__dirname, "../..");
const PROOF = "test-results/proof";
const PASSWORD = "fake-OBS-pass-stage_7Kd2";
const GPU = process.platform === "darwin" && process.env.STAGE_GL !== "swiftshader"
  ? ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist"]
  : ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"];

test.use({ launchOptions: { args: GPU }, viewport: { width: 1920, height: 1080 } });

const SHOW = {
  schemaVersion: 1,
  profile: { title: "Sunday stream", host: "Sam", handle: "samstreams" },
  plan: [
    { itemId: "welcome", title: "Welcome", kind: "talk", durationSeconds: 300, scene: "Host", short: "Hello" },
    {
      itemId: "watch", title: "Watch and discuss", kind: "clip", durationSeconds: 600, scene: "Watch / Discuss", short: "Watch",
      words: { "watch-discuss": { title: "The well" }, "discussion-prompt": { question: "Who do you see yourself as?" } },
    },
    { itemId: "play", title: "Play together", kind: "game", durationSeconds: 900, scene: "Gameplay", short: "Play" },
    { itemId: "wrap", title: "Closing", kind: "talk", durationSeconds: 120, scene: "Closing", short: "Close" },
  ],
};
const KEY = { "Host": "2", "Watch / Discuss": "3", "Gameplay": "4" } as const;
type Scene = keyof typeof KEY;

type Kit = { folder: string; media: string; origin: string; token: string; press: (key: string) => Promise<number>; scene: (name: Scene) => string; stop: () => void };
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
 * A copy of the kit's pages in a temporary folder with its own kit.config.js, and one page per
 * scene that stacks the scene's page and its Stage page as the scene collection does. With
 * `server`, a stand-in OBS and a remote serve the show file from that copy's media folder.
 */
async function startKit(look: "stage" | "hope", server: boolean): Promise<Kit> {
  const folder = mkdtempSync(join(tmpdir(), "kit-stage-"));
  const media = join(folder, "obs/pages/media");
  cpSync(join(ROOT, "obs/pages"), join(folder, "obs/pages"), { recursive: true, filter: (from) => !from.startsWith(join(ROOT, "obs/pages/media")) });
  mkdirSync(media, { recursive: true });
  writeFileSync(join(folder, "kit.config.js"), `window.KIT_CONFIG = {"look": "${look}"};\n`);
  writeFileSync(join(media, "show.json"), JSON.stringify(SHOW));

  const collection = JSON.parse(readFileSync(join(ROOT, "obs/scene-collection/collection.template.json"), "utf-8"));
  const address = (name: string) => {
    const source = collection.sources.find((s: { name: string }) => s.name === name);
    return (source.settings.url as string).replace("${KIT_URL}", pathToFileURL(folder).href).replace(/&/g, "&amp;");
  };
  const file = (name: Scene) => join(folder, `scene-${KEY[name]}.html`);
  for (const name of Object.keys(KEY) as Scene[]) {
    const items = collection.sources.find((s: { name: string }) => s.name === name).settings.items.map((i: { name: string }) => i.name);
    // The Stage page sits just above the scene's page and below the LT: overlays; the overlays
    // are not stacked here.
    expect(items[items.indexOf(`${name} page`) + 1], `${name}: the Stage page sits just above the scene's page`).toBe(`Stage: ${name}`);
    writeFileSync(file(name), `<!doctype html><meta charset="utf-8"><title>${name}</title>
<style>html { background: #8a8f98; } body { margin: 0; } iframe { position: absolute; left: 0; top: 0; width: 1920px; height: 1080px; border: 0; }</style>
<iframe name="flat" src="${address(name + " page")}"></iframe>
<iframe name="stage" src="${address("Stage: " + name)}"></iframe>\n`);
  }

  const children: ChildProcess[] = [];
  let origin = "", token = "";
  if (server) {
    const obs = spawn("python3", ["tools/fake_obs.py", "--password", PASSWORD], { cwd: ROOT });
    children.push(obs);
    const obsPort = Number((await said(obs, /listening on 127\.0\.0\.1:(\d+)/))[1]);
    expect(obsPort, "never the real OBS port").not.toBe(4455);
    writeFileSync(join(media, "connection.js"), `window.KIT_CONNECTION = ${JSON.stringify({ port: obsPort, password: PASSWORD })};\n`);
    const remote = spawn("python3", ["tools/remote.py", "--port", "0", "--connection-file", join(media, "connection.js"), "--token-file", join(media, "remote.json")], { cwd: ROOT });
    children.push(remote);
    const match = await said(remote, /(http:\/\/127\.0\.0\.1:(\d+))\/obs\/pages\/stage\.html#(\S+)/);
    expect(Number(match[2]), "never the owner's remote port").not.toBe(8770);
    origin = match[1];
    token = match[3];
  }
  const kit: Kit = {
    folder, media, origin, token,
    press: async (key) => (await fetch(origin + "/api/press", { method: "POST", headers: { "X-Kit-Token": token, "Content-Type": "application/json" }, body: JSON.stringify({ key, does: "scene", target: (Object.keys(KEY) as Scene[]).find((name) => KEY[name] === key) }) })).status,
    scene: (name) => pathToFileURL(file(name)).href,
    stop: () => {
      children.forEach((child) => child.kill());
      rmSync(folder, { recursive: true, force: true });
    },
  };
  running.push(kit);
  return kit;
}

test.afterEach(() => {
  while (running.length) running.pop()!.stop();
});

/** Errors on the page, every address it asked for, and the shutter's events in the Stage frame. */
async function watch(page: Page) {
  const seen = { errors: [] as string[], asked: [] as string[] };
  page.on("pageerror", (error) => seen.errors.push(error.message));
  page.on("request", (request) => seen.asked.push(request.url()));
  await page.addInitScript(() => {
    (window as any).heard = [];
    window.addEventListener("stageshutter", (event) => (window as any).heard.push((event as CustomEvent).detail));
  });
  return seen;
}

async function frames(page: Page): Promise<{ flat: Frame; stage: Frame }> {
  await page.waitForFunction(() => window.frames.length === 2);
  return { flat: page.frame({ name: "flat" })!, stage: page.frame({ name: "stage" })! };
}

const shown = (stage: Frame) => stage.evaluate(() => (window as any).StageOverlay.shown());
const ready = (stage: Frame) => stage.waitForFunction(() => (window as any).StageOverlay && (window as any).StageOverlay.ready === true);
const settled = async (stage: Frame) => {
  await stage.waitForFunction(() => !(window as any).StageOverlay.moving, null, { timeout: 15000 });
  await stage.waitForTimeout(150);
};
const seconds = (clock: string) => Number(clock.slice(0, 2)) * 60 + Number(clock.slice(3));
/** Alpha of the Stage picture at points of the frame. */
const alpha = (stage: Frame, points: number[][]) => stage.evaluate((points) => {
  const g = ((window as any).StageOverlay.snapshot(1920) as HTMLCanvasElement).getContext("2d")!;
  return points.map(([x, y]) => g.getImageData(x, y, 1, 1).data[3]);
}, points);

/**
 * How many opaque pixels of the Stage picture lie over the words of the flat page's elements that
 * match selector, and how many boxes of words there are. Each line of words is a box of its own.
 */
async function covered(flat: Frame, stage: Frame, selector: string) {
  const boxes = await flat.evaluate((selector) => {
    const out: number[][] = [];
    document.querySelectorAll(selector).forEach((element) => {
      const walk = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
      for (let node = walk.nextNode(); node; node = walk.nextNode()) {
        if (!node.textContent!.trim()) continue;
        const range = document.createRange();
        range.selectNodeContents(node);
        for (const b of Array.from(range.getClientRects())) if (b.width >= 1 && b.height >= 1) out.push([b.left, b.top, b.width, b.height]);
      }
    });
    return out;
  }, selector);
  const opaque = await stage.evaluate((boxes) => {
    const g = ((window as any).StageOverlay.snapshot(1920) as HTMLCanvasElement).getContext("2d")!;
    let n = 0;
    for (const [x, y, w, h] of boxes) {
      const d = g.getImageData(Math.floor(x), Math.floor(y), Math.ceil(w), Math.ceil(h)).data;
      for (let i = 3; i < d.length; i += 4) if (d[i] > 200) n++;
    }
    return n;
  }, boxes);
  return { boxes: boxes.length, opaque };
}

/** The scene at 1920 wide, and again scaled to 390 wide, the way a phone shows the stream. */
async function proof(page: Page, name: string) {
  await page.screenshot({ path: `${PROOF}/stage-scene-${name}-1920.png` });
  await page.evaluate(() => { document.body.style.zoom = String(390 / 1920); });
  await page.screenshot({ path: `${PROOF}/stage-scene-${name}-390.png`, clip: { x: 0, y: 0, width: 390, height: 220 } });
  await page.evaluate(() => { document.body.style.zoom = ""; });
}

test.describe("the three scenes in the Stage look", () => {
  test("Host shows the plan's part, name and clock, lights its lamp on Program, and runs the shutter when it comes on", async ({ page }) => {
    const kit = await startKit("stage", true);
    const seen = await watch(page);
    expect(await kit.press(KEY["Host"])).toBe(200);
    await page.goto(kit.scene("Host"));
    const { flat, stage } = await frames(page);
    await ready(stage);

    // The words come from the show file, not from the address (which says "Host name").
    await stage.waitForFunction(() => (window as any).StageOverlay.shown().name === "Sam");
    // The scene has just come on Program, so the shutter closes over it and opens again, once.
    await stage.waitForFunction(() => (window as any).heard.join() === "closed,open", null, { timeout: 10000 });
    await settled(stage);
    const host = await shown(stage);
    expect(host).toMatchObject({
      pieces: { sign: true, strip: true, tally: true, prompt: true, bezel: false, shutter: true },
      name: "Sam", handle: "SAMSTREAMS", sign: true, now: "HELLO", next: "WATCH", live: true, prompt: false, shutter: "open",
    });
    expect(seconds(host.left), "the clock counts down from the part's five minutes").toBeGreaterThan(280);
    expect(seconds(host.left)).toBeLessThanOrEqual(300);
    // The sign, the strip and the tally are drawn; the plate is away, because this part has no question.
    expect(await alpha(stage, [[330, 885], [1560, 170], [250, 150], [1490, 880], [960, 540]])).toEqual([255, 255, 255, 0, 0]);
    // The scene's own page keeps its title tag, moved down out of the tally's way.
    await flat.waitForFunction(() => document.documentElement.dataset.stage === "on");
    await expect(flat.locator(".tag")).toBeVisible();
    await proof(page, "host");

    // The clock runs by itself.
    await stage.waitForFunction((was) => (window as any).StageOverlay.shown().left !== was, host.left, { timeout: 5000 });
    expect(seconds((await shown(stage)).left)).toBeLessThan(seconds(host.left));

    // Program moves to another scene: this page's lamp goes dark. It is not on air any more.
    expect(await kit.press(KEY["Watch / Discuss"])).toBe(200);
    await stage.waitForFunction(() => (window as any).StageOverlay.shown().live === false, null, { timeout: 5000 });
    expect(await stage.evaluate(() => (window as any).heard), "the shutter ran once, for this scene only").toEqual(["closed", "open"]);

    const asked = seen.asked.filter((url) => !url.startsWith("file://"));
    expect(asked.length).toBeGreaterThan(0);
    expect(asked.filter((url) => !url.startsWith(kit.origin + "/api/events?")), "the pages ask only the kit's own server, for the feed").toEqual([]);
    expect(seen.errors).toEqual([]);
  });

  test("Watch / Discuss and Gameplay follow the plan as OBS changes scene", async ({ page }) => {
    const kit = await startKit("stage", true);
    const seen = await watch(page);
    // Host first, so the plan is at its first part, then on to Watch / Discuss.
    expect(await kit.press(KEY["Host"])).toBe(200);
    await page.goto(kit.scene("Host"));
    await (await frames(page)).stage.waitForFunction(() => (window as any).StageOverlay.shown().now === "HELLO");

    expect(await kit.press(KEY["Watch / Discuss"])).toBe(200);
    await page.goto(kit.scene("Watch / Discuss"));
    let { flat, stage } = await frames(page);
    await ready(stage);
    await stage.waitForFunction(() => (window as any).StageOverlay.shown().question === "Who do you see yourself as?");
    await stage.waitForFunction(() => (window as any).heard.join() === "closed,open", null, { timeout: 10000 });
    await settled(stage);
    const watching = await shown(stage);
    expect(watching).toMatchObject({
      pieces: { sign: false, strip: false, tally: true, prompt: true, bezel: true, shutter: true },
      live: true, prompt: true, question: "Who do you see yourself as?", bezel: { x: 1376, y: 96, w: 448, h: 448 },
    });
    expect(seconds(watching.left), "the clock counts down from the part's ten minutes").toBeGreaterThan(580);
    expect(seconds(watching.left)).toBeLessThanOrEqual(600);
    // The tally and the plate are in the band under the clip; the clip and the camera stay clear.
    expect(await alpha(stage, [[250, 970], [1490, 975], [1600, 92], [700, 450], [1600, 320], [250, 150]])).toEqual([255, 255, 255, 0, 0, 0]);
    // The page keeps its frame and the clip's title from the plan, and gives the question to the plate.
    await expect(flat.locator(".wd-title")).toHaveText("The well");
    await expect(flat.locator(".wd-talk")).toBeHidden();
    await proof(page, "watch-discuss");

    expect(await kit.press(KEY["Gameplay"])).toBe(200);
    await page.goto(kit.scene("Gameplay"));
    ({ flat, stage } = await frames(page));
    await ready(stage);
    await stage.waitForFunction(() => (window as any).StageOverlay.shown().now === "PLAY");
    await stage.waitForFunction(() => (window as any).heard.join() === "closed,open", null, { timeout: 10000 });
    await settled(stage);
    const playing = await shown(stage);
    expect(playing).toMatchObject({
      pieces: { sign: true, strip: true, tally: true, prompt: true, bezel: true, shutter: true },
      name: "Sam", now: "PLAY", next: "CLOSE", live: true, prompt: false, bezel: { x: 1376, y: 748, w: 448, h: 252 },
    });
    expect(seconds(playing.left)).toBeGreaterThan(880);
    // The bezel is around the camera window, which shows through; the page's own frame and tag are gone.
    expect(await alpha(stage, [[1600, 744], [1372, 874], [330, 885], [1560, 170], [250, 150]])).toEqual([255, 255, 255, 255, 255]);
    expect((await alpha(stage, [[1600, 874]]))[0]).toBeLessThan(30);
    await expect(flat.locator(".tag")).toBeVisible();
    await expect(flat.locator(".window")).toBeHidden();
    await proof(page, "gameplay");
    expect(seen.errors).toEqual([]);
  });

  test("with no server the scenes show the words in their addresses", async ({ page }) => {
    const kit = await startKit("stage", false);
    const seen = await watch(page);
    await page.goto(kit.scene("Host"));
    const { flat, stage } = await frames(page);
    await ready(stage);
    await settled(stage);
    expect(await shown(stage)).toMatchObject({ name: "Host name", now: "", next: "", left: "00:00", live: false, prompt: false, shutter: "open" });
    // The strip has nothing to say, so it is not drawn; the sign and the tally's lamp are.
    expect(await alpha(stage, [[330, 885], [1560, 170], [250, 150], [1490, 880]])).toEqual([255, 0, 255, 0]);
    await flat.waitForFunction(() => document.documentElement.dataset.stage === "on");
    await expect(flat.locator(".tag")).toBeVisible();
    expect(await stage.evaluate(() => (window as any).heard)).toEqual([]);
    expect(seen.asked.filter((url) => !url.startsWith("file://"))).toEqual([]);
    expect(seen.errors).toEqual([]);
  });
});

test.describe("Watch / Discuss with no question from the plan", () => {
  test("keeps the page's question until the Stage page's prompt plate is on screen, and takes it back when the plate goes", async ({ page }) => {
    const kit = await startKit("stage", false);
    const seen = await watch(page);
    await page.goto(kit.scene("Watch / Discuss"));
    const { flat, stage } = await frames(page);
    await ready(stage);
    await settled(stage);
    // The Stage source's address has prompt=0 and no server sends a question, so the plate is away
    // and the question stays on the page, as in the flat look.
    expect((await shown(stage)).prompt).toBe(false);
    await page.waitForTimeout(2500);
    await expect(flat.locator(".wd-talk")).toBeVisible();
    await expect(flat.locator(".wd-question")).toHaveText("What stood out to you about this scene?");
    expect(await flat.evaluate(() => document.documentElement.dataset.stage), "the Stage page is drawing").toBe("on");
    // The plate comes in: the page gives the question to it, but only once the plate is there.
    // Sampled while it slides in, the page's question is never gone while the plate is still off.
    const plateIn = async () => (await alpha(stage, [[1490, 975]]))[0] === 255;
    const gap = async (cue: object) => {
      await stage.evaluate((cue) => (window as any).StageOverlay.apply(cue), cue);
      const seen: string[] = [];
      for (let i = 0; i < 40; i++) {
        const hidden = await flat.locator(".wd-talk").isHidden();
        if (hidden && !(await plateIn())) seen.push(`sample ${i}: the page's question is hidden and the plate is not in`);
      }
      return seen;
    };
    expect(await gap({ prompt: true, question: "Who do you see yourself as?" })).toEqual([]);
    await expect(flat.locator(".wd-talk")).toBeHidden({ timeout: 5000 });
    // A new question: the plate slides out and back in with it; the page's question stays away.
    expect(await gap({ question: "What would you have asked him?" })).toEqual([]);
    await settled(stage);
    await expect(flat.locator(".wd-talk")).toBeHidden();
    // And takes it back when the plate goes away.
    await stage.evaluate(() => (window as any).StageOverlay.apply({ prompt: false }));
    await expect(flat.locator(".wd-talk")).toBeVisible({ timeout: 5000 });
    expect(seen.errors).toEqual([]);
  });
});

test.describe("nothing on the page is covered by a Stage piece", () => {
  test("Watch / Discuss: the tally and clock never cover the page's question", async ({ page }) => {
    const kit = await startKit("stage", false);
    const seen = await watch(page);
    await page.goto(kit.scene("Watch / Discuss"));
    const { flat, stage } = await frames(page);
    await ready(stage);
    await settled(stage);
    await page.waitForTimeout(1500);
    await expect(flat.locator(".wd-talk")).toBeVisible();
    // The tally is drawn in this scene, and none of it lies over the question or its eyebrow.
    expect((await shown(stage)).pieces.tally).toBe(true);
    expect(await covered(flat, stage, ".wd-talk")).toEqual({ boxes: expect.any(Number), opaque: 0 });
    expect((await covered(flat, stage, ".wd-talk")).boxes).toBeGreaterThan(1);
    // With a part's time on the clock the tally is at its widest, and still clear of the question.
    await stage.evaluate(() => (window as any).StageOverlay.apply({ left: 600, run: true }));
    await settled(stage);
    expect(await alpha(stage, [[600, 945]]), "the clock is drawn").toEqual([255]);
    expect(await covered(flat, stage, ".wd-talk")).toEqual({ boxes: expect.any(Number), opaque: 0 });
    await page.screenshot({ path: `${PROOF}/stage-scene-watch-discuss-question-clear-1920.png` });
    expect(seen.errors).toEqual([]);
  });

  test("Host and Gameplay keep the show's title readable, below the tally", async ({ page }) => {
    const kit = await startKit("stage", false);
    const seen = await watch(page);
    for (const [name, title] of [["Host", "Your show title"], ["Gameplay", "Playing together"]] as const) {
      await page.goto(kit.scene(name));
      const { flat, stage } = await frames(page);
      await ready(stage);
      await settled(stage);
      await flat.waitForFunction(() => document.documentElement.dataset.stage === "on");
      await page.waitForTimeout(1000);
      await expect(flat.locator(".tag"), name).toBeVisible();
      await expect(flat.locator(".tag"), name).toHaveText(title);
      expect(await covered(flat, stage, ".tag"), `${name}: the title tag is clear of every Stage piece`).toEqual({ boxes: 1, opaque: 0 });
      await page.screenshot({ path: `${PROOF}/stage-scene-${name.toLowerCase()}-title-1920.png` });
    }
    expect(seen.errors).toEqual([]);
  });
});

test.describe("the show changed under a Stage page", () => {
  test("a plan removed from the show, and then the show removed, take the Stage page back to its address", async ({ page }) => {
    const kit = await startKit("stage", true);
    const seen = await watch(page);
    expect(await kit.press(KEY["Watch / Discuss"])).toBe(200);
    await page.goto(kit.scene("Watch / Discuss"));
    const { stage } = await frames(page);
    await ready(stage);
    await stage.waitForFunction(() => (window as any).StageOverlay.shown().question === "Who do you see yourself as?");
    expect(await shown(stage)).toMatchObject({ prompt: true });
    // The plan goes: the plate goes away, the clock stops at zero and names nothing.
    writeFileSync(join(kit.media, "show.json"), JSON.stringify({ schemaVersion: 1, profile: SHOW.profile }));
    await stage.waitForFunction(() => (window as any).StageOverlay.shown().prompt === false, null, { timeout: 8000 });
    await settled(stage);
    expect(await shown(stage)).toMatchObject({ prompt: false, left: "00:00" });
    const stopped = (await shown(stage)).left;
    await stage.waitForTimeout(1300);
    expect((await shown(stage)).left, "the clock is not counting").toBe(stopped);
    // On Host, where the address names the host, removing the show puts the address's name back.
    expect(await kit.press(KEY["Host"])).toBe(200);
    await page.goto(kit.scene("Host"));
    const host = (await frames(page)).stage;
    await ready(host);
    writeFileSync(join(kit.media, "show.json"), JSON.stringify(SHOW));
    await host.waitForFunction(() => (window as any).StageOverlay.shown().name === "Sam" && (window as any).StageOverlay.shown().now === "HELLO", null, { timeout: 8000 });
    rmSync(join(kit.media, "show.json"));
    await host.waitForFunction(() => (window as any).StageOverlay.shown().name === "Host name", null, { timeout: 8000 });
    await settled(host);
    expect(await shown(host)).toMatchObject({ name: "Host name", handle: "", now: "", next: "", left: "00:00" });
    expect(seen.errors).toEqual([]);
  });
});

test.describe("the Stage look when the Stage page cannot draw", () => {
  const FLAT = { "Host": [".tag"], "Watch / Discuss": [".wd-talk"], "Gameplay": [".tag", ".window"] } as const;

  test("each scene keeps its flat parts with three.js or a Stage script missing, and gets them back when the Stage page stops", async ({ page }) => {
    test.setTimeout(120_000);
    const kit = await startKit("stage", false);
    const seen = await watch(page);
    // A working Stage page first, so the pages have seen it draw before.
    await page.goto(kit.scene("Gameplay"));
    let { flat, stage } = await frames(page);
    await ready(stage);
    await expect(flat.locator(".window")).toBeHidden();

    // When the Stage page stops, the scene's page shows its camera frame again.
    await stage.goto("about:blank");
    await expect(flat.locator(".window")).toBeVisible({ timeout: 8000 });
    expect(await flat.evaluate(() => document.documentElement.dataset.stage)).toBe("off");

    const pages = join(kit.folder, "obs/pages");
    for (const missing of ["vendor/three.iife.min.js", "stage/materials.js"]) {
      renameSync(join(pages, missing), join(pages, missing + ".gone"));
      for (const name of Object.keys(FLAT) as Scene[]) {
        await page.goto(kit.scene(name));
        ({ flat, stage } = await frames(page));
        await stage.waitForFunction(() => (window as any).StageOverlay);
        for (const part of FLAT[name]) await expect(flat.locator(part), `${name} without ${missing}: ${part}`).toBeVisible();
        // And they stay: the page does not take the Stage page's word from before.
        await page.waitForTimeout(5000);
        for (const part of FLAT[name]) await expect(flat.locator(part), `${name} without ${missing}: ${part}, 5 s on`).toBeVisible();
        expect(await stage.evaluate(() => (window as any).StageOverlay.ready), `${name} without ${missing}: the Stage page did not start`).toBe(false);
        await page.screenshot({ path: `${PROOF}/stage-scene-${name.replace(/\W+/g, "-").toLowerCase()}-without-${missing.split("/")[0]}-1920.png` });
      }
      renameSync(join(pages, missing + ".gone"), join(pages, missing));
    }
    expect(seen.errors).toEqual([]);
  });
});

test.describe("the same scenes in the flat look", () => {
  test("show the flat pages as before, and the Stage pages load no three.js and ask for nothing", async ({ page }) => {
    const kit = await startKit("hope", true);
    const seen = await watch(page);
    expect(await kit.press(KEY["Gameplay"])).toBe(200);
    for (const name of Object.keys(KEY) as Scene[]) {
      await page.goto(kit.scene(name));
      const { flat, stage } = await frames(page);
      await stage.waitForFunction(() => (window as any).StageOverlay);
      await flat.waitForFunction(() => document.documentElement.dataset.stage === "off");
      await page.waitForTimeout(500);
      expect(await stage.evaluate(() => {
        const s = (window as any).StageOverlay;
        return { on: s.on, ready: s.ready, frames: s.frames, three: typeof (window as any).THREE, feed: typeof (window as any).EventSource };
      }), name).toEqual({ on: false, ready: false, frames: 0, three: "undefined", feed: "function" });
      if (name === "Watch / Discuss") {
        await expect(flat.locator(".wd-talk")).toBeVisible();
        await expect(flat.locator(".wd-question")).toHaveText("What stood out to you about this scene?");
      } else {
        await expect(flat.locator(".tag")).toBeVisible();
      }
      if (name === "Gameplay") await expect(flat.locator(".window")).toBeVisible();
    }
    await page.screenshot({ path: `${PROOF}/stage-scene-gameplay-flat-1920.png` });
    expect(seen.asked.filter((url) => /three|stage\/(?!boot)/.test(url)), "no three.js and no Stage script but boot.js").toEqual([]);
    expect(seen.asked.filter((url) => url.includes("stage=1")), "the Stage pages do not listen to the server").toEqual([]);
    expect(seen.errors).toEqual([]);
  });
});
