/**
 * Mixer channels (obs/pages/mixer.html), served by tools/mixer.py the way a browser gets it, with
 * a stand-in OBS (tools/fake_obs.py) behind it and a made-up level feed in place of the mixer.
 * It never touches a real OBS, a real audio device, ffmpeg or a model.
 *
 * What it proves:
 * - The page shows one card for each channel the mixer sends, numbered from 1, each with a meter
 *   whose bar and held-peak tick sit where the level puts them, a name, a "who or where" line
 *   and a camera picker that lists the items of the OBS camera scene.
 * - A name, a line, a camera pick, what a camera shows and a follow setting typed on the page
 *   are saved in the streamer's file and are there after a reload.
 * - Following is off when the page opens. Switched on, the camera of the input that is playing
 *   is shown in OBS and the page says which one and marks its cards. Switched off, every camera
 *   is hidden.
 * - Each camera card has a "When it sends only black, show" picker listing the other cameras. The
 *   pick is saved under standIns in the streamer's file and is there after a reload. A camera the
 *   program says sends only black is marked "No picture".
 * - A camera whose OBS name has two spaces in a row, or a space at its end, can be picked,
 *   described and followed like any other: the name is saved and sent as OBS has it.
 * - With the page open on two devices, following switched on from one can be switched off from
 *   the other, and an edit on one sends only the field that was edited, so it does not put back
 *   a camera pick the other has changed since.
 * - When the answer to a click on the following button comes back before the next level reading,
 *   the button shows the answer, and the next click asks for the other.
 * - Without ffmpeg, with no mixer named, with the mixer unplugged and with OBS closed, the page
 *   says so in plain words, shows no channel that is not there, and still works.
 * - Without the pairing token the page shows "Pair this device" and nothing else, and the token
 *   leaves the address bar once the page has it.
 * - At 375 and 1440 wide nothing runs off the side, and the colours and type are the kit's own.
 * - The page loads only from tools/mixer.py, and nothing it is sent holds the OBS password.
 * - Every program a test starts has stopped when the test ends.
 *
 * Screenshots land in test-results/proof/ (gitignored) as a side effect, phone (375) and desktop
 * (1440): mixer-channels, mixer-following, mixer-no-mixer and mixer-stand-in.
 */
import { expect, test, type Page } from "@playwright/test";
import { spawn, type ChildProcess } from "node:child_process";
import { mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const ROOT = resolve(__dirname, "../..");
const PROOF = "test-results/proof";
const PASSWORD = "fake-OBS-pass-e2e_4Mx7";
const SCENE = "Worship cams";
const CAMERAS = ["Wide", "Keys", "Desk"];
const NAVY = "rgb(12, 31, 68)";
const GOLD = "rgb(223, 183, 98)";
const SIZES = [{ name: "375", width: 375, height: 812 }, { name: "1440", width: 1440, height: 900 }];
const QUICK = { thresholdDb: -40, settleSeconds: 0.1, recentSeconds: 30, holdSeconds: 0.3, rest: "" };
const BAND = [
  { usb: 1, name: "Vocal", where: "centre, standing", camera: "Wide" },
  { usb: 2, name: "Keys L", where: "left, at the keys", camera: "Keys" },
  { usb: 3, name: "Keys R", where: "left, at the keys", camera: "Keys" },
  { usb: 4, name: "Guitar", where: "right, seated", camera: "Desk" },
];

type Kit = {
  origin: string; address: string; token: string; folder: string; children: ChildProcess[];
  levels: (heard: number[] | { state: string }) => void; file: () => any; api: () => Promise<any>;
};
const running: Kit[] = [];

/** Waits for a line of the program's output that matches. */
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
 * A stand-in OBS with the camera scene, and tools/mixer.py pointed at it with a made-up level
 * feed, each on a free port with its own temporary files. Both are started with
 * --exit-with-stdin: they stop by themselves if this process goes away without stopping them.
 */
async function startKit(options: { settings?: object; obs?: boolean; heard?: number[] | { state: string }; cameras?: string[] } = {}): Promise<Kit> {
  const folder = mkdtempSync(join(tmpdir(), "kit-mixer-"));
  const children: ChildProcess[] = [];
  const kit: Kit = {
    origin: "", address: "", token: "", folder, children,
    levels: (heard) => {
      writeFileSync(join(folder, "feed.tmp"), JSON.stringify(Array.isArray(heard) ? { levels: heard } : heard));
      renameSync(join(folder, "feed.tmp"), join(folder, "feed.json"));
    },
    file: () => JSON.parse(readFileSync(join(folder, "mixer.json"), "utf8")),
    api: async () => (await fetch(kit.origin + "/api/mixer", { headers: { "X-Kit-Token": kit.token } })).json(),
  };
  running.push(kit);
  let obsPort = 9;  // nothing listens there: OBS is closed
  if (options.obs !== false) {
    const obs = spawn("python3", ["tools/fake_obs.py", "--password", PASSWORD, "--cameras", `${SCENE}=${(options.cameras ?? CAMERAS).join(",")}`, "--exit-with-stdin"], { cwd: ROOT });
    children.push(obs);
    obsPort = Number((await said(obs, /listening on 127\.0\.0\.1:(\d+)/))[1]);
  }
  expect(obsPort, "never the real OBS port").not.toBe(4455);
  writeFileSync(join(folder, "connection.js"), `window.KIT_CONNECTION = ${JSON.stringify({ port: obsPort, password: PASSWORD })};\n`);
  if (options.settings) writeFileSync(join(folder, "mixer.json"), JSON.stringify(options.settings));
  kit.levels(options.heard ?? [-120, -120, -120, -120, -120, -120, -120, -120]);
  const tool = spawn("python3", ["tools/mixer.py", "--port", "0", "--connection-file", join(folder, "connection.js"), "--token-file", join(folder, "remote.json"),
    "--file", join(folder, "mixer.json"), "--feed-file", join(folder, "feed.json"), "--exit-with-stdin"], { cwd: ROOT });
  children.push(tool);
  const match = await said(tool, /(http:\/\/127\.0\.0\.1:\d+)\/obs\/pages\/mixer\.html#(\S+)/);
  kit.origin = match[1];
  kit.address = match[0];
  kit.token = match[2];
  return kit;
}

/** Stops a program and waits until it has gone. */
function stopped(child: ChildProcess): Promise<void> {
  return new Promise((done) => {
    if (child.exitCode !== null || child.signalCode !== null) return done();
    const hard = setTimeout(() => child.kill("SIGKILL"), 5_000);
    child.once("exit", () => {
      clearTimeout(hard);
      done();
    });
    child.kill();
  });
}

test.afterEach(async () => {
  while (running.length) {
    const kit = running.pop()!;
    await Promise.all(kit.children.map(stopped));
    for (const child of kit.children) expect(child.exitCode !== null || child.signalCode !== null, "every program the test started has stopped").toBe(true);
    rmSync(kit.folder, { recursive: true, force: true });
  }
});

const card = (page: Page, usb: number) => page.locator(`#channels .card[data-usb="${usb}"]`);
const fits = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);

/** Every card's inputs sit inside the card, and every card inside the page. */
async function nothingSpills(page: Page) {
  const spills = await page.evaluate(() => {
    const out: string[] = [];
    const width = document.documentElement.clientWidth;
    document.querySelectorAll(".card, .panel").forEach((box) => {
      const outer = box.getBoundingClientRect();
      if (outer.left < 0 || outer.right > width + 0.5) out.push("off the page: " + box.className);
      box.querySelectorAll("input, select, textarea, button, .meter").forEach((part) => {
        const inner = part.getBoundingClientRect();
        if (inner.left < outer.left - 0.5 || inner.right > outer.right + 0.5) out.push("outside its card: " + (part.id || part.className || part.tagName));
      });
    });
    return out;
  });
  expect(spills).toEqual([]);
}

for (const size of SIZES) {
  test(`at ${size.name} wide: every channel the mixer sends, with a live meter, a name, a line and a camera`, async ({ page }) => {
    const kit = await startKit({ settings: { follow: QUICK, channels: BAND, cameras: { Wide: "the whole room", Keys: "close on the keys" } } });
    const asked: string[] = [];
    const bodies: string[] = [];
    page.on("request", (request) => asked.push(request.url()));
    page.on("response", async (response) => {
      if (!response.url().endsWith("/api/mixer/levels")) bodies.push(await response.text().catch(() => ""));
    });
    await page.setViewportSize(size);
    kit.levels([-20, -36, -120, -6, -120, -120, -2, -120]);
    await page.goto(kit.address);

    // One card for each of the eight channels the feed sends, numbered as the mixer numbers them.
    await expect(page.locator("#channels .card")).toHaveCount(8);
    await expect(page.locator("#channels .card .top .name")).toHaveText(["USB 1", "USB 2", "USB 3", "USB 4", "USB 5", "USB 6", "USB 7", "USB 8"]);
    await expect(page.locator("#status")).toHaveText("Hearing 8 channels from the mixer.");
    await expect(page.locator("#dot")).toHaveClass(/on/);
    expect(new URL(page.url()).hash, "the token leaves the address bar").toBe("");

    // The meter: the bar's width is the level between -72 and 0 dB, and the readout is the held peak.
    await expect(card(page, 2).locator(".db")).toHaveText("-36 dB");
    await expect(card(page, 3).locator(".db")).toHaveText("silent");
    const widths = await page.evaluate(() => Array.from(document.querySelectorAll<HTMLElement>("#channels .meter")).map((meter) => {
      const fill = meter.querySelector("i")!.getBoundingClientRect().width, tick = meter.querySelector("b")!.getBoundingClientRect().left - meter.getBoundingClientRect().left;
      return [Math.round(fill / meter.getBoundingClientRect().width * 100), Math.round(tick / meter.getBoundingClientRect().width * 100)];
    }));
    expect(widths.map((w) => w[0]), "bar widths, as a share of the meter").toEqual([72, 50, 0, 92, 0, 0, 97, 0]);
    expect(Math.abs(widths[1][1] - 50), "the peak tick sits at the held peak").toBeLessThanOrEqual(2);
    await expect(card(page, 7).locator(".meter")).toHaveClass(/hot/);   // a peak over -3 dB
    await expect(card(page, 2).locator(".meter")).not.toHaveClass(/hot/);
    await expect(card(page, 1)).toHaveClass(/playing/);                  // -20 is above the -40 playing level
    await expect(card(page, 3)).not.toHaveClass(/playing/);
    // The level moves when the sound does.
    kit.levels([-72, -36, -120, -6, -120, -120, -2, -120]);
    await expect.poll(async () => card(page, 1).locator(".meter i").evaluate((bar) => (bar as HTMLElement).style.width)).toBe("0%");
    await expect(card(page, 1).locator(".db"), "the peak is held after the level drops").toHaveText("-20 dB");

    // The saved names, lines and camera picks are there, and the picker lists OBS's cameras.
    await expect(card(page, 2).locator("input.name")).toHaveValue("Keys L");
    await expect(card(page, 2).locator("input.who")).toHaveValue("left, at the keys");
    await expect(card(page, 2).locator("select")).toHaveValue("Keys");
    await expect(card(page, 5).locator("select option")).toHaveText(["No camera", ...CAMERAS]);
    await expect(page.locator("#cameras .card .name")).toHaveText(CAMERAS);
    await expect(page.locator('#cameras .card[data-camera="Keys"] input')).toHaveValue("close on the keys");
    await expect(page.locator("#rest option")).toHaveText(["No camera", ...CAMERAS]);

    // Typed on the page, saved in the streamer's file.
    await card(page, 5).locator("input.name").fill("Bass");
    await card(page, 5).locator("input.who").fill("back, by the amp");
    await card(page, 5).locator("select").selectOption("Wide");
    await page.locator('#cameras .card[data-camera="Desk"] input').fill("down at the desk");
    await page.locator("#holdSeconds").fill("6.5");
    await page.locator("#rest").selectOption("Wide");
    await page.locator("#holdSeconds").blur();
    await expect.poll(() => kit.file().follow.rest).toBe("Wide");
    await expect.poll(() => kit.file().channels.find((c: any) => c.usb === 5)).toEqual({ usb: 5, name: "Bass", where: "back, by the amp", camera: "Wide" });
    expect(kit.file().cameras.Desk).toBe("down at the desk");
    expect(kit.file().follow.holdSeconds).toBe(6.5);
    await page.reload();
    await expect(card(page, 5).locator("input.name")).toHaveValue("Bass");
    await expect(card(page, 2).locator(".db"), "a reading that came before the cards were built is drawn on them").toHaveText("-36 dB", { timeout: 400 });
    await expect(card(page, 5).locator("select")).toHaveValue("Wide");
    await expect(page.locator("#holdSeconds")).toHaveValue("6.5");
    await expect(page.locator("#rest")).toHaveValue("Wide");

    // Following is off, and no model is set, so its fields are off and the page says why.
    await expect(page.locator("#switch")).toHaveText("Following is off");
    await expect(page.locator("#switch")).toHaveAttribute("aria-pressed", "false");
    await expect(page.locator("#now")).toHaveText("Following is off. OBS is left as it is.");
    await expect(page.locator("#use")).toBeDisabled();
    await expect(page.locator("#model-note")).toHaveText("No local model is set in the mixer file, so cameras are picked at random.");
    expect((await kit.api()).cameras.map((c: any) => c.on), "no camera was switched on").toEqual([false, false, false]);

    // The kit's colours and type, and nothing off the side.
    expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).toBe(NAVY);
    expect(await card(page, 2).locator(".meter i").evaluate((bar) => getComputedStyle(bar).backgroundColor)).toBe(GOLD);
    expect(await page.evaluate(() => document.fonts.check('16px "Hanken Grotesk"'))).toBe(true);
    expect(await fits(page), "nothing is wider than the page").toBe(true);
    await nothingSpills(page);
    const columns = await page.evaluate(() => new Set(Array.from(document.querySelectorAll("#channels .card")).map((c) => Math.round(c.getBoundingClientRect().left))).size);
    expect(columns, "channel cards in a row").toBe(size.width === 375 ? 2 : 6);
    await page.screenshot({ path: `${PROOF}/mixer-channels-${size.name}.png`, fullPage: true });

    // A value the tool refuses is said, and the field goes back to what is saved.
    await page.locator("#thresholdDb").fill("12");
    await page.locator("#thresholdDb").blur();
    await expect(page.locator("#note")).toHaveText("The playing level must be from -90 to 0 dB.");
    await expect(page.locator("#thresholdDb")).toHaveValue("-40");
    expect(await fits(page), "the refusal does not push anything off the side").toBe(true);

    // Everything came from the tool, and none of it holds the OBS password.
    expect(asked.filter((url) => !url.startsWith(kit.origin + "/"))).toEqual([]);
    expect(bodies.length).toBeGreaterThan(3);
    expect(bodies.some((body) => body.includes(PASSWORD))).toBe(false);
  });

  test(`at ${size.name} wide: following shows the camera of whoever is playing, and switching it off hides them all`, async ({ page }) => {
    // A short recent window, so an input that stops is soon out of the pick and the cut below is not undone.
    const kit = await startKit({ settings: { follow: { ...QUICK, recentSeconds: 0.2 }, channels: BAND } });
    await page.setViewportSize(size);
    kit.levels([-120, -18, -24, -120, -120, -120, -120, -120]);   // the keys are playing
    await page.goto(kit.address);
    await expect(page.locator("#channels .card")).toHaveCount(8);
    await expect(page.locator("#switch")).toHaveAttribute("aria-pressed", "false");
    expect((await kit.api()).cameras.map((c: any) => c.on), "off when the page opens: OBS is as it was").toEqual([false, false, false]);

    await page.locator("#switch").click();
    await expect(page.locator("#switch")).toHaveText("Following is on");
    await expect(page.locator("#switch")).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator("#now")).toContainText("On screen: Keys.");
    await expect.poll(async () => (await kit.api()).cameras.filter((c: any) => c.on).map((c: any) => c.name), { message: "OBS shows the Keys camera and no other" }).toEqual(["Keys"]);
    await expect(page.locator('#cameras .card[data-camera="Keys"]')).toHaveClass(/shown/);
    await expect(page.locator('#cameras .card[data-camera="Keys"] .tag')).toHaveText("On screen");
    await expect(page.locator('#cameras .card[data-camera="Wide"]')).not.toHaveClass(/shown/);
    await expect(card(page, 2)).toHaveClass(/shown/);
    await expect(card(page, 3)).toHaveClass(/shown/);
    await expect(card(page, 1)).not.toHaveClass(/shown/);
    expect(await card(page, 2).evaluate((c) => getComputedStyle(c).borderTopColor)).toBe(GOLD);
    expect(await fits(page)).toBe(true);
    await nothingSpills(page);
    await page.screenshot({ path: `${PROOF}/mixer-following-${size.name}.png`, fullPage: true });

    // The guitar comes in and the keys stop: the cut goes to the guitar's camera.
    kit.levels([-120, -120, -120, -12, -120, -120, -120, -120]);
    await expect(page.locator("#now")).toContainText("On screen: Desk.", { timeout: 10_000 });
    await expect(card(page, 4)).toHaveClass(/shown/);

    await page.locator("#switch").click();
    await expect(page.locator("#switch")).toHaveText("Following is off");
    await expect(page.locator("#now")).toHaveText("Following is off. OBS is left as it is.");
    await expect(page.locator("#channels .card.shown, #cameras .card.shown")).toHaveCount(0);
    expect((await kit.api()).cameras.filter((c: any) => c.on).map((c: any) => c.name), "switched off, the camera on screen stays up and no other").toEqual(["Desk"]);
  });

  test(`at ${size.name} wide: without ffmpeg or the mixer the page says so, and shows no channel`, async ({ page }) => {
    const kit = await startKit({ settings: { mixer: { device: "Test mixer" }, follow: QUICK }, heard: { state: "no-ffmpeg" } });
    await page.setViewportSize(size);
    await page.goto(kit.address);
    const words = "ffmpeg is not installed on the computer, so the mixer cannot be heard. Install ffmpeg. It is looked for again every few seconds.";
    await expect(page.locator("#status")).toHaveText(words);
    await expect(page.locator("#channels-empty")).toHaveText(words);
    await expect(page.locator("#channels .card")).toHaveCount(0);
    await expect(page.locator("#dot")).not.toHaveClass(/on/);
    await expect(page.locator("#cameras .card")).toHaveCount(3);          // OBS is there, so the cameras still are
    expect(await fits(page)).toBe(true);
    await nothingSpills(page);
    await page.screenshot({ path: `${PROOF}/mixer-no-mixer-${size.name}.png`, fullPage: true });

    // The other ways the mixer can be missing, each in its own words, with the page still open.
    kit.levels({ state: "no-mixer" });
    await expect(page.locator("#status")).toHaveText('The mixer "Test mixer" was not found, or another program is using it. Plug it in. It is tried again every few seconds.');
    kit.levels({ state: "no-device" });
    await expect(page.locator("#status")).not.toContainText("not found");
    await page.screenshot({ path: PROOF + "/unassigned-" + size.name + ".png", fullPage: true });
    await expect(page.locator("#status")).toContainText("Mac settings → Mixer input");
    kit.levels({ state: "unsupported" });
    await expect(page.locator("#status")).toHaveText("Hearing the mixer works on macOS only so far, so no channel is shown.");
    await expect(page.locator("#channels .card")).toHaveCount(0);
    // Following can still be switched, and nothing breaks.
    await page.locator("#switch").click();
    await expect(page.locator("#switch")).toHaveText("Following is on");
    await page.locator("#switch").click();
    await expect(page.locator("#switch")).toHaveText("Following is off");
    // The mixer is plugged in: its channels appear without a reload.
    kit.levels([-30, -120, -120, -120]);
    await expect(page.locator("#channels .card")).toHaveCount(4);
    await expect(page.locator("#status")).toHaveText('Hearing 4 channels from the mixer "Test mixer".');
    // And unplugged again: the cards stay, read silent, and the page says it is gone.
    kit.levels({ state: "no-mixer" });
    await expect(page.locator("#status")).toContainText("was not found");
    await expect(page.locator("#channels .card")).toHaveCount(4);
    await expect(card(page, 1).locator(".db")).toHaveText("silent");
  });
}

for (const size of SIZES) {
  test(`at ${size.name} wide: a camera's stand-in for when it sends only black is picked, saved, and a black camera is marked`, async ({ page }) => {
    const kit = await startKit({ settings: { follow: QUICK }, heard: [-120, -120, -120, -120] });
    await page.setViewportSize(size);
    // tools/spine.py says which cameras send only black. Here the answer is changed on its way to the page.
    await page.route("**/api/mixer", async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      const answer = await route.fetch();
      const body = await answer.json();
      body.cameras = body.cameras.map((c: any) => (c.name === "Keys" ? { ...c, dark: true } : c));
      await route.fulfill({ response: answer, json: body });
    });
    await page.goto(kit.address);
    const keys = page.locator("#cameras .card").nth(1);
    const picker = keys.locator("select");
    await expect(picker).toBeVisible();
    const choices = await picker.evaluate((select) => Array.from((select as HTMLSelectElement).options).map((o) => o.value));
    expect(choices, "it lists every other camera, and not the camera itself").toEqual(["", "Wide", "Desk"]);
    await expect(keys.locator(".tag"), "a camera sending only black says so").toHaveText("No picture");
    await page.screenshot({ path: `${PROOF}/mixer-stand-in-${size.name}.png`, fullPage: true });
    await page.unroute("**/api/mixer");
    await picker.selectOption({ value: "Desk" });
    await expect.poll(() => kit.file().standIns, { message: "the pick is saved in the streamer's file" }).toEqual({ Keys: "Desk" });
    await page.reload();
    await expect(page.locator("#cameras .card").nth(1).locator("select")).toHaveValue("Desk");
    expect(await fits(page), "nothing is wider than the page").toBe(true);
    await nothingSpills(page);
  });
}

test("a camera whose OBS name has odd spaces is picked, described and followed under that very name", async ({ page }) => {
  const odd = ["Wide", "Keys  cam", "Desk "];   // two spaces in a row, and a space at the end
  const kit = await startKit({ cameras: odd, settings: { follow: { ...QUICK, recentSeconds: 0.2 } }, heard: [-120, -120, -120, -120] });
  await page.setViewportSize(SIZES[1]);
  await page.goto(kit.address);
  await expect(page.locator("#channels .card")).toHaveCount(4);
  const picker = (usb: number) => card(page, usb).locator("select");
  const choices = (usb: number) => picker(usb).evaluate((select) => Array.from((select as HTMLSelectElement).options).map((o) => [o.value, o.textContent]));
  expect((await choices(1)).map((o) => o[0])).toEqual(["", ...odd]);

  await picker(1).selectOption({ value: odd[1] });
  await picker(2).selectOption({ value: odd[2] });
  await expect.poll(() => kit.file().channels?.map((c: any) => c.camera), { message: "each pick is saved as OBS names the camera" }).toEqual([odd[1], odd[2]]);
  await page.locator("#cameras .card").nth(1).locator("input").fill("the keyboard player");
  await page.locator("#cameras .card").nth(1).locator("input").blur();
  await expect.poll(() => kit.file().cameras).toEqual({ [odd[1]]: "the keyboard player" });
  await expect(page.locator("#note")).toHaveText("");
  await page.reload();
  await expect(page.locator("#channels .card")).toHaveCount(4);
  await expect(picker(1)).toHaveValue(odd[1]);
  await expect(picker(2)).toHaveValue(odd[2]);
  expect(await choices(1), "the pick is one of OBS's cameras, not one marked as gone").toEqual([["", "No camera"], ...odd.map((name) => [name, name])]);
  await expect(page.locator("#cameras .card").nth(1).locator("input")).toHaveValue("the keyboard player");

  const onInObs = async () => (await kit.api()).cameras.filter((c: any) => c.on).map((c: any) => c.name);
  kit.levels([-12, -120, -120, -120]);
  await page.locator("#switch").click();
  await expect(page.locator("#switch")).toHaveText("Following is on");
  await expect.poll(onInObs, { message: "OBS shows the camera with two spaces in its name" }).toEqual([odd[1]]);
  await expect(page.locator("#cameras .card").nth(1)).toHaveClass(/shown/);
  await expect(card(page, 1)).toHaveClass(/shown/);
  kit.levels([-120, -12, -120, -120]);
  await expect.poll(onInObs, { message: "and then the one with a space at its end", timeout: 10_000 }).toEqual([odd[2]]);
  await expect(card(page, 2)).toHaveClass(/shown/);
});

test("with the page open on two devices, following switched on from one is switched off from the other", async ({ page, context }) => {
  const kit = await startKit({ settings: { follow: QUICK, channels: BAND }, heard: [-120, -18, -120, -120] });
  const other = await context.newPage();
  for (const device of [page, other]) {
    await device.setViewportSize(SIZES[0]);
    await device.goto(kit.address);
    await expect(device.locator("#channels .card")).toHaveCount(4);
    await expect(device.locator("#switch")).toHaveAttribute("aria-pressed", "false");
  }
  await page.locator("#switch").click();
  // The second device is told by the level stream, and its button says so.
  await expect(other.locator("#switch")).toHaveText("Following is on");
  await expect(other.locator("#switch")).toHaveAttribute("aria-pressed", "true");
  await expect(other.locator("#now")).toContainText("On screen: Keys.");

  const sent: any[] = [];
  other.on("request", (request) => { if (request.method() === "POST") sent.push(request.postDataJSON()); });
  await other.locator("#switch").click();
  await expect.poll(() => sent, { message: "the second device asks for off, which is the other of what its button shows" }).toEqual([{ follow: { on: false } }]);
  for (const device of [other, page]) {
    await expect(device.locator("#switch")).toHaveText("Following is off");
    await expect(device.locator("#switch")).toHaveAttribute("aria-pressed", "false");
  }
  expect((await kit.api()).follow.on).toBe(false);
  expect((await kit.api()).cameras.filter((c: any) => c.on).map((c: any) => c.name), "and the camera on screen stays up").toEqual(["Keys"]);

  // And on again from the first device, whose button was switched off by the stream.
  await page.locator("#switch").click();
  await expect(other.locator("#switch")).toHaveText("Following is on");
  expect((await kit.api()).follow.on).toBe(true);
});

test("a click answered before the next level reading is shown, and the next click asks for the other", async ({ page }) => {
  const kit = await startKit({ settings: { follow: QUICK, channels: BAND }, heard: [-120, -18, -120, -120] });
  // One real reading taken while following is off. The page is given it and then no other, as
  // when the answer to a click comes back before the next reading does.
  await expect.poll(async () => (await kit.api()).capture.state).toBe("listening");
  const stream = await fetch(kit.origin + "/api/mixer/levels", { headers: { "X-Kit-Token": kit.token } });
  const reader = stream.body!.getReader();
  let first = "";
  while (!first.includes("\n\n")) first += new TextDecoder().decode((await reader.read()).value);
  await reader.cancel();
  first = first.slice(0, first.indexOf("\n\n") + 2);
  expect(JSON.parse(first.slice(6)).on, "the reading says following is off").toBe(false);
  const held: any[] = [];
  let asked = 0;
  await page.route("**/api/mixer/levels", async (route) => {
    asked += 1;
    if (asked === 1) return route.fulfill({ status: 200, contentType: "text/event-stream", body: first });
    held.push(route);   // every later reading is kept back until the test ends
  });
  const sent: any[] = [];
  page.on("request", (request) => { if (request.method() === "POST") sent.push(request.postDataJSON()); });

  await page.setViewportSize(SIZES[0]);
  await page.goto(kit.address);
  await expect(page.locator("#channels .card")).toHaveCount(4);
  await expect(card(page, 2).locator(".db"), "the one reading is drawn").toHaveText("-18 dB");
  await expect(page.locator("#switch")).toHaveAttribute("aria-pressed", "false");

  await page.locator("#switch").click();
  await expect(page.locator("#switch"), "the answer to the click is what the button shows").toHaveText("Following is on", { timeout: 1500 });
  await expect(page.locator("#switch")).toHaveAttribute("aria-pressed", "true");
  await expect(card(page, 2).locator(".db"), "and the meters still show the reading").toHaveText("-18 dB");
  expect((await kit.api()).follow.on).toBe(true);

  await page.locator("#switch").click();
  await expect.poll(() => sent, { message: "the second click asks for off, and does not send on again" }).toEqual([{ follow: { on: true } }, { follow: { on: false } }]);
  await expect(page.locator("#switch")).toHaveText("Following is off");
  expect((await kit.api()).follow.on).toBe(false);
  await page.unrouteAll({ behavior: "ignoreErrors" });
  for (const route of held) await route.abort().catch(() => {});
});

test("an edit on one device sends only the field that was edited, and keeps a camera picked on another", async ({ page, context }) => {
  const kit = await startKit({ settings: { follow: QUICK, channels: BAND }, heard: [-120, -120, -120, -120] });
  const other = await context.newPage();
  for (const device of [page, other]) {
    await device.setViewportSize(SIZES[0]);
    await device.goto(kit.address);
    await expect(card(device, 2).locator("select")).toHaveValue("Keys");
  }
  const saved = () => kit.file().channels.find((c: any) => c.usb === 2);
  const sent: any[] = [];
  other.on("request", (request) => { if (request.method() === "POST") sent.push(request.postDataJSON()); });

  // The first device picks another camera. The second still shows the old pick: nothing tells it.
  await card(page, 2).locator("select").selectOption("Desk");
  await expect.poll(saved).toEqual({ usb: 2, name: "Keys L", where: "left, at the keys", camera: "Desk" });
  await expect(card(other, 2).locator("select")).toHaveValue("Keys");

  // The second device edits the who or where line, and then the name.
  await card(other, 2).locator("input.who").fill("stage left");
  await card(other, 2).locator("input.who").blur();
  await expect.poll(saved, { message: "the camera picked on the first device is kept" }).toEqual({ usb: 2, name: "Keys L", where: "stage left", camera: "Desk" });
  await expect(card(other, 2).locator("select"), "and the answer brings the second device up to date").toHaveValue("Desk");
  await card(other, 2).locator("input.name").fill("Piano L");
  await card(other, 2).locator("input.name").blur();
  await expect.poll(saved).toEqual({ usb: 2, name: "Piano L", where: "stage left", camera: "Desk" });
  await card(other, 3).locator("select").selectOption("Wide");
  await expect.poll(() => kit.file().channels.find((c: any) => c.usb === 3)).toEqual({ usb: 3, name: "Keys R", where: "left, at the keys", camera: "Wide" });
  expect(sent, "each save holds the channel and the one field that was edited").toEqual([
    { channel: { usb: 2, where: "stage left" } }, { channel: { usb: 2, name: "Piano L" } }, { channel: { usb: 3, camera: "Wide" } },
  ]);
});

test("with OBS closed the page says so, shows the channels, and has no camera to pick", async ({ page }) => {
  const kit = await startKit({ obs: false, settings: { channels: BAND }, heard: [-20, -120, -120, -120] });
  await page.setViewportSize(SIZES[0]);
  await page.goto(kit.address);
  await expect(page.locator("#channels .card")).toHaveCount(4);
  await expect(page.locator("#obs")).toHaveText("OBS is not answering. Open OBS on the computer. Until then no camera can be shown or hidden.");
  await expect(page.locator("#cameras .card")).toHaveCount(0);
  // A camera that was saved is kept in its picker, marked, so it is not lost while OBS is closed.
  await expect(card(page, 2).locator("select option")).toHaveText(["No camera", "Keys (not in OBS now)"]);
  await expect(card(page, 2).locator("select")).toHaveValue("Keys");
  await card(page, 2).locator("input.who").fill("stage left");
  await card(page, 2).locator("input.who").blur();
  await expect.poll(() => kit.file().channels.find((c: any) => c.usb === 2)).toEqual({ usb: 2, name: "Keys L", where: "stage left", camera: "Keys" });
  await page.locator("#switch").click();
  await expect(page.locator("#switch")).toHaveText("Following is on");
  await expect(page.locator("#now")).toContainText("On screen: no camera.");
  expect(await fits(page)).toBe(true);
});

test("without the pairing token the page shows how to pair and nothing else", async ({ page }) => {
  const kit = await startKit({ settings: { channels: BAND } });
  await page.goto(kit.origin + "/obs/pages/mixer.html");
  await expect(page.locator("#pair")).toBeVisible();
  await expect(page.locator("#pair")).toContainText("python3 tools/mixer.py");
  await expect(page.locator("#main")).toBeHidden();
  await expect(page.locator("#status")).toHaveText("This device is not paired with the mixer page.");
  // A wrong token is the same as none.
  await page.goto(kit.origin + "/obs/pages/mixer.html#not-the-token-000000000000");
  await page.reload();
  await expect(page.locator("#pair")).toBeVisible();
  await expect(page.locator("#main")).toBeHidden();
  // The pairing address opened in the same tab pairs it.
  await page.goto(kit.address);
  await expect(page.locator("#channels .card")).toHaveCount(8);
  await expect(page.locator("#pair")).toBeHidden();
});
