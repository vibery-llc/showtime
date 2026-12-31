/**
 * The presenter (obs/pages/presenter.html and presenter-output.html), served by tools/spine.py with a
 * stand-in OBS. It never touches a real OBS, MIDI port or audio device.
 *
 * What it proves:
 * - A SongSelect file is imported into the library and added to the service, with its sections as
 *   coloured slides and the CCLI line on the first slide.
 * - A click on a slide puts it on the audience screen; Space moves on, across items; C jumps to the
 *   chorus; F2 clears the slide; F1 clears everything.
 * - Silent audience and confidence monitors stay in sync as the operator enlarges them and advances live slides.
 * - The stage display shows what is on screen, what is next, and the stage message.
 * - The lyrics screen draws the words on a band over a clear background, for OBS.
 * - A lighting cue set on the chorus is shown on its tile and listed as tried when the chorus is taken.
 * - A countdown counts down on the audience, stage and fill screens; announcements move on by themselves and
 *   loop; a lower third shows on the audience and fill screens, and as a white matte on the key screen.
 * - Planning Center's next plan becomes the service, through a stand-in for Planning Center's API.
 * - A ProPresenter bundle (.probundle) is added to the service with its pictures, its slide text and its
 *   MIDI cue, and a picture the bundle lacks is reported.
 * - A song's slide is edited in place and the change shows each time the section is sung; a slide is
 *   split and joined; the order is changed by dragging section chips and by adding a section; the order
 *   is saved as a named arrangement that a new service can choose; a saved look changes the song's font
 *   on the audience screen.
 *
 * Screenshots land in test-results/proof/: presenter-1440, presenter-375, presenter-audience,
 * presenter-stage and presenter-lyrics.
 */
import { expect, test, type Page } from "@playwright/test";
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { wav } from "./wav";

const ROOT = resolve(__dirname, "../..");
const PROOF = "test-results/proof";
const PASSWORD = "fake-OBS-pass-presenter-e2e";
const children: ChildProcess[] = [];
let folder = "";

const SONG = `Great Is Thy Faithfulness

Verse 1
Great is Thy faithfulness O God my Father
There is no shadow of turning with Thee
Thou changest not Thy compassions they fail not
As Thou hast been Thou forever wilt be

Chorus
Great is Thy faithfulness
Great is Thy faithfulness
Morning by morning new mercies I see
All I have needed Thy hand hath provided

Verse 2
Summer and winter and springtime and harvest
Sun moon and stars in their courses above

CCLI Song # 18723
Thomas Chisholm | William Runyan
© 1923. Renewed 1951 Hope Publishing Company
CCLI License # 11111
`;

function said(child: ChildProcess, pattern: RegExp): Promise<RegExpMatchArray> {
  return new Promise((done, fail) => {
    let output = "";
    const timer = setTimeout(() => fail(new Error("no start line in: " + output)), 20_000);
    const read = (chunk: Buffer) => { output += chunk.toString(); const m = output.match(pattern); if (m) { clearTimeout(timer); done(m); } };
    child.stdout!.on("data", read);
    child.stderr!.on("data", read);
  });
}

async function start(extra: string[] = []) {
  folder = mkdtempSync(join(tmpdir(), "kit-presenter-"));
  mkdirSync(join(folder, "media"));
  const obs = spawn("python3", ["tools/fake_obs.py", "--password", PASSWORD, "--exit-with-stdin"], { cwd: ROOT });
  children.push(obs);
  const port = Number((await said(obs, /listening on 127\.0\.0\.1:(\d+)/))[1]);
  writeFileSync(join(folder, "connection.js"), `window.KIT_CONNECTION = ${JSON.stringify({ port, password: PASSWORD })};\n`);
  writeFileSync(join(folder, "mixer.json"), JSON.stringify({ mixer: { device: "" }, channels: [] }));
  writeFileSync(join(folder, "song.txt"), SONG);
  const spine = spawn("python3", ["tools/spine.py", "--port", "0", "--connection-file", join(folder, "connection.js"), "--token-file", join(folder, "media/remote.json"),
    "--mixer-file", join(folder, "mixer.json"), "--journal-file", join(folder, "journal.jsonl"), "--no-midi", "--exit-with-stdin", ...extra], { cwd: ROOT });
  children.push(spine);
  const m = await said(spine, /(http:\/\/127\.0\.0\.1:\d+)\/obs\/pages\/stage\.html#(\S+)/);
  return { base: m[1], token: m[2] };
}

test.afterEach(async () => {
  for (const child of children.splice(0)) child.kill();
  if (folder) rmSync(folder, { recursive: true, force: true });
});

async function screen(page: Page, base: string, key: string, which: string) {
  const out = await page.context().newPage();
  await out.setViewportSize({ width: 1280, height: 720 });
  await out.goto(`${base}/obs/pages/presenter-output.html?screen=${which}#${key}`);
  return out;
}

test("the presenter imports a song, runs it on the screens, and clears them", async ({ page }) => {
  const { base, token } = await start();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${base}/obs/pages/presenter.html#${token}`);
  await expect(page.locator("#library")).toContainText("No songs yet");

  await page.locator("#importsongs").setInputFiles(join(folder, "song.txt"));
  await expect(page.locator("#library")).toContainText("Great Is Thy Faithfulness");
  await page.getByRole("button", { name: "Add Great Is Thy Faithfulness to the service" }).click();
  await expect(page.locator("#grid .tile")).toHaveCount(5);
  await expect(page.locator("#grid .tile").nth(2)).toContainText("Chorus");

  // A text item after the song, so next crosses items.
  await page.locator("#addItems summary").click();
  await page.locator("#addtext").click();
  await page.locator("#texttitle").fill("Welcome");
  await page.locator("#textbody").fill("Welcome to Grace Church\n\nNext steps card in the lobby");
  await page.locator("#textform button.primary").click();
  await expect(page.locator("#service li")).toHaveCount(2);
  await page.locator("#service li").first().click();

  // A lighting cue on the chorus.
  await page.locator("#grid .tile").nth(2).locator(".cue").click();
  await page.locator("#cuenote").fill("64");
  await page.locator("#cueform button.primary").click();
  await expect(page.locator("#grid .tile").nth(2).locator(".cue")).toHaveText("♪ 1:64");

  const state = await (await page.request.get(`${base}/api/presenter`, { headers: { "X-Kit-Token": token } })).json();
  const key = state.outputKey as string;
  // the operator's preview is a silent copy of the audience screen, so a video's sound plays once
  await expect(page.locator("#liveframe")).toHaveAttribute("src", /screen=audience&muted=1#/);

  // an order the operator is still typing survives a redraw caused by someone else's change
  await page.locator("#itemhead summary").click();
  await page.locator("#orderinput").click();
  await page.keyboard.type("V1 C");
  await page.request.post(`${base}/api/presenter`, { headers: { "X-Kit-Token": token }, data: { command: "message", text: "hello" } });
  await expect(page.locator("#message")).toHaveValue("hello");
  await expect(page.locator("#orderinput")).toHaveValue("V1 C");
  await expect(page.locator("#orderinput")).toBeFocused();
  await page.locator("#orderinput").fill("");
  await page.request.post(`${base}/api/presenter`, { headers: { "X-Kit-Token": token }, data: { command: "message", text: "" } });
  await page.locator("#orderinput").blur();
  const audience = await screen(page, base, key, "audience");
  const stage = await screen(page, base, key, "stage");
  const lyrics = await screen(page, base, key, "lyrics");

  await page.locator("#grid .tile").first().click();
  await expect(page.locator("#grid .tile.onair")).toHaveCount(1);
  await expect(audience.locator("#words")).toHaveText(/^Great is Thy faithfulness O God my Father/);
  await expect(audience.locator("#footer")).toContainText("CCLI Song #18723");
  await expect(stage.locator("#then")).toContainText("Thou changest not");

  // Browsing another item must leave the on-screen cue alone.
  await page.locator("#service li").last().click();
  await expect(page.locator("#grid")).toContainText("Welcome to Grace Church");
  await expect(page.frameLocator("#liveframe").locator("#words")).toHaveCSS("opacity", "1");
  await page.screenshot({ path: PROOF + "/presenter-browsing.png" });
  await expect(page.locator("#livelabel")).toContainText("1 of 5");
  await expect(page.locator("#nextlabel")).toContainText("2 of 5");
  const liveState = async () => (await (await page.request.get(`${base}/api/presenter`, { headers: { "X-Kit-Token": token } })).json()).live;
  const before = await liveState();
  await page.getByRole("button", { name: "Find in grid" }).click();
  await expect(page.locator("#grid .tile.onair")).toHaveCount(1);
  expect(await liveState()).toEqual(before);
  await page.locator("#service li").last().click();
  await page.getByRole("button", { name: "Find in grid" }).press("Space");
  await expect(page.locator("#grid .tile.onair")).toHaveCount(1);
  expect(await liveState()).toEqual(before);

  await page.keyboard.press("c");   // jump to the chorus
  await expect(audience.locator("#words")).toHaveText(/^Great is Thy faithfulness\nGreat is Thy faithfulness/);
  await expect(audience.locator("#footer")).toHaveClass(/off/);
  await expect(page.locator("#midistate")).toContainText("MIDI is not available");
  await expect(lyrics.locator("#words span")).toContainText("Great is Thy faithfulness");

  await page.locator("#production > summary").click();
  await page.locator("#message").fill("Two more minutes");
  await page.locator("#messageform button").first().click();
  await expect(stage.locator("#message")).toHaveText("Two more minutes");
  await expect(stage.locator("#nowlabel")).toHaveText("Chorus");

  await page.screenshot({ path: `${PROOF}/presenter-1440.png` });
  await audience.screenshot({ path: `${PROOF}/presenter-audience.png` });
  await stage.screenshot({ path: `${PROOF}/presenter-stage.png` });
  await lyrics.screenshot({ path: `${PROOF}/presenter-lyrics.png`, omitBackground: true });

  for (let i = 0; i < 3; i++) await page.keyboard.press("Space");   // the last song slide, then into the text item
  await expect(audience.locator("#words")).toHaveText("Welcome to Grace Church");
  await expect(page.locator("#itemtitle")).toHaveText("Welcome");

  await page.keyboard.press("F2");
  await expect(audience.locator("#words")).toHaveClass(/off/);
  await expect(stage.locator("#nowlabel")).toHaveText("Screen clear");
  await page.keyboard.press("ArrowRight");
  await expect(audience.locator("#words")).toHaveText("Next steps card in the lobby");
  await page.keyboard.press("F1");
  await expect(audience.locator("#words")).toHaveClass(/off/);

  await page.setViewportSize({ width: 375, height: 812 });
  await page.screenshot({ path: `${PROOF}/presenter-375.png`, fullPage: true });

  // Starting an empty service asks on the page itself (SHOWTIME.app's web view cancels window.confirm)
  let native = 0;
  page.on("dialog", (d) => { native++; d.dismiss(); });
  const items = async () => (await (await page.request.get(`${base}/api/presenter`, { headers: { "X-Kit-Token": token } })).json()).service.items.length;
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.locator("#editService").click();
  await expect(page.locator("#newservice")).toBeHidden({timeout:600});
  await page.locator("#serviceTools summary").click();
  await page.locator("#newservice").click();
  await expect(page.locator("#askdialog")).toBeVisible();
  await expect(page.locator("#asktext")).toHaveText(/Start an empty service/);
  await page.locator("#askdialog button[value=cancel]").click();
  expect(await items()).toBe(2);
  await page.locator("#newservice").click();
  await page.locator("#askyes").click();
  await expect.poll(items).toBe(0);
  expect(native).toBe(0);
});

test("song edits carry to every repeat, arrangements are kept, and a look changes the screen", async ({ page }) => {
  const { base, token } = await start();
  const api = (data: object) => page.request.post(`${base}/api/presenter`, { headers: { "X-Kit-Token": token }, data });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${base}/obs/pages/presenter.html#${token}`);
  await page.locator("#importsongs").setInputFiles(join(folder, "song.txt"));
  await page.getByRole("button", { name: "Add Great Is Thy Faithfulness to the service" }).click();
  await page.locator("#itemhead summary").click();
  await page.locator("#orderinput").fill("V1 C V2 C");
  await page.locator("#orderinput").press("Enter");
  await expect(page.locator("#grid .tile")).toHaveCount(7);
  await expect(page.locator("#chips .chip")).toHaveText(["Verse 1×", "Chorus×", "Verse 2×", "Chorus×"]);

  // Reflow: the song editor shows the slides beside the words, and follows them as they are typed
  await page.getByRole("button", { name: "Edit song" }).click();
  await expect(page.locator("#songpreview .mini")).toHaveCount(5);
  await page.locator("#songtext").press("End");
  await page.locator("#songtext").evaluate((box: HTMLTextAreaElement) => { box.setRangeText("\n\n[Tag]\nMorning by morning", box.value.length, box.value.length, "end"); box.dispatchEvent(new Event("input")); });
  await expect(page.locator("#songpreview .mini")).toHaveCount(6);
  await expect(page.locator("#songpreview .mini").last()).toContainText("Tag");
  await page.screenshot({ path: `${PROOF}/presenter-reflow-1440.png` });
  await page.locator("#songform button[value=cancel]").click();

  // edit the first chorus slide: both choruses show the change
  await page.locator("#grid .tile").nth(2).locator(".pen").click();
  await expect(page.locator("#slidehint")).toContainText("all 2 times");
  await page.locator("#slidetext").fill("GREAT is Thy faithfulness\nGreat is Thy faithfulness");
  await page.locator("#slideform button.primary").click();
  await expect(page.locator("#grid .tile").nth(2)).toContainText("GREAT is Thy faithfulness");
  await expect(page.locator("#grid .tile").nth(5)).toContainText("GREAT is Thy faithfulness");

  // split the first verse slide at its second line, then join it back
  await page.locator("#grid .tile").first().locator(".pen").click();
  await page.locator("#slidetext").evaluate((box: HTMLTextAreaElement) => { const at = box.value.indexOf("\n") + 1; box.setSelectionRange(at, at); });
  await page.locator("#slidesplit").click();
  await expect(page.locator("#grid .tile")).toHaveCount(8);
  await expect(page.locator("#grid .tile").first().locator(".pic")).toHaveText("Great is Thy faithfulness O God my Father");
  // join undoes the split, even at two lines a slide
  await page.locator("#grid .tile").first().locator(".pen").click();
  await page.locator("#slidetext").fill("typed but not saved");
  await page.locator("#slidemerge").click();
  await expect(page.locator("#slideerror")).toContainText("Save the words you changed first");
  await page.locator("#slideform button[value=cancel]").click();
  await page.locator("#grid .tile").first().locator(".pen").click();
  await page.locator("#slidemerge").click();
  await expect(page.locator("#grid .tile")).toHaveCount(7);
  await expect(page.locator("#grid .tile").first().locator(".pic")).toHaveText(/^Great is Thy faithfulness O God my Father\nThere is no shadow/);
  await page.locator("#songlines").selectOption("-1");
  await expect(page.locator("#grid .tile")).toHaveCount(4);
  await page.locator("#songlines").selectOption("0");
  await expect(page.locator("#grid .tile")).toHaveCount(7);

  // drag the second verse to the front, then add the chorus at the end
  await page.locator("#chips .chip").nth(2).dragTo(page.locator("#chips .chip").first());
  await expect(page.locator("#chips .chip")).toHaveText(["Verse 2×", "Verse 1×", "Chorus×", "Chorus×"]);
  await page.locator("#chips").getByRole("button", { name: "Take Chorus out of the order at place 4" }).click();
  await expect(page.locator("#chips .chip")).toHaveCount(3);
  await page.locator(".adds .add", { hasText: "+ Chorus" }).click();
  await expect(page.locator("#chips .chip")).toHaveText(["Verse 2×", "Verse 1×", "Chorus×", "Chorus×"]);

  // keep it as an arrangement; a new service can choose it
  await page.getByRole("button", { name: "Save as…" }).click();
  await page.locator("#arrangename").fill("Christmas Eve");
  await page.locator("#arrangeform button.primary").click();
  await expect(page.locator("#arrangementpick")).toHaveValue("Christmas Eve");
  // editing never puts a slide on the screens
  await expect(page.locator("#grid .tile.onair")).toHaveCount(0);
  await page.screenshot({ path: `${PROOF}/presenter-arrange-1440.png` });
  await api({ command: "service.new", title: "" });
  await page.getByRole("button", { name: "Add Great Is Thy Faithfulness to the service" }).click();
  await expect(page.locator("#chips .chip")).toHaveCount(3);
  await page.locator("#itemhead summary").click();
  await page.locator("#arrangementpick").selectOption("Christmas Eve");
  await expect(page.locator("#chips .chip")).toHaveText(["Verse 2×", "Verse 1×", "Chorus×", "Chorus×"]);
  await expect(page.locator("#grid .tile").nth(3)).toContainText("GREAT is Thy faithfulness");

  // a look saved in settings, worn by the song, changes the audience screen's font
  await page.locator("#settings").click();
  await page.locator("#s-font").fill("Georgia");
  await page.locator("#s-uppercase").check();
  await page.locator("#s-background").fill("#203060");
  await page.locator("#s-lookname").fill("Christmas");
  await page.locator("#s-lookadd").click();
  await expect(page.locator("#looklist")).toContainText("Christmas");
  await page.locator("#s-font").fill("system-ui");
  await page.locator("#s-uppercase").uncheck();
  await page.locator("#s-background").fill("#000000");
  await page.locator("#settingsform button.primary").click();
  await page.locator("#songlook").selectOption("Christmas");
  const key = (await (await page.request.get(`${base}/api/presenter`, { headers: { "X-Kit-Token": token } })).json()).outputKey as string;
  const audience = await screen(page, base, key, "audience");
  await page.locator("#grid .tile").first().click();
  await expect(audience.locator("#words")).toHaveText(/^SUMMER AND WINTER/);
  await expect(audience.locator("#words")).toHaveCSS("font-family", /Georgia/);
  await expect(audience.locator("body")).toHaveCSS("background-color", "rgb(32, 48, 96)");
  await expect(page.locator("#grid .tile").first().locator(".pic")).toHaveCSS("font-family", /Georgia/);
  await page.locator("#songlook").selectOption("");
  await expect(audience.locator("#words")).toHaveText(/^Summer and winter/);
  await page.setViewportSize({ width: 375, height: 812 });
  await page.screenshot({ path: `${PROOF}/presenter-arrange-375.png`, fullPage: true });
});

test("a ProPresenter bundle is added to the service with its pictures and cues", async ({ page }) => {
  const { base, token } = await start();
  // the same bundle the Python checks build: absolute media paths, a broken zip64 end record, one missing picture
  const bundle = execFileSync("python3", ["-c", "import sys, test_presenter as t; sys.stdout.buffer.write(t.deck_bundle())"], { cwd: join(ROOT, "tools") });
  writeFileSync(join(folder, "Planted.probundle"), bundle);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${base}/obs/pages/presenter.html#${token}`);
  await page.locator("#adddeck").setInputFiles(join(folder, "Planted.probundle"));
  await expect(page.locator("#service li")).toHaveCount(1);
  await expect(page.locator("#service li").first()).toContainText("Planted");
  await expect(page.locator("#grid .tile")).toHaveCount(4);
  await expect(page.locator("#grid .tile").nth(2)).toContainText("Like a tree");
  await expect(page.locator("#grid .tile").nth(2).locator(".cue")).toHaveText("♪ 1:70");
  await expect(page.locator("#status")).toContainText("1 picture or video was not in the file");
  await page.screenshot({ path: `${PROOF}/presenter-deck-1440.png` });
});

test("a countdown, an announcement loop and lower thirds reach the screens, and the fill and key screens match", async ({ page }) => {
  const { base, token } = await start();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${base}/obs/pages/presenter.html#${token}`);

  // announcements that move on by themselves every second, round and round
  await page.locator("#addItems summary").click();
  await page.locator("#addtext").click();
  await page.locator("#texttitle").fill("Announcements");
  await page.locator("#textbody").fill("Coffee in the lobby\n\nKids check-in\n\nGroups start Jan 4");
  await page.locator("#textform button.primary").click();
  await page.locator("#itemhead summary").click();
  await page.locator("#advanceinput").fill("1");
  await page.locator("#advanceinput").press("Tab");
  await page.locator("#loopinput").check();
  await expect(page.locator("#advanceinput")).toHaveValue("1");

  // a countdown five minutes out, read from the spine's own clock
  const then = new Date(Date.now() + 5 * 60_000 + 30_000);
  const to = `${then.getHours()}:${String(then.getMinutes()).padStart(2, "0")}`;
  await page.locator("#addItems summary").click();
  await page.locator("#addcountdown").click();
  await page.locator("#countto").fill(to);
  await page.locator("#countwords").fill("We start in");
  await page.locator("#countform button.primary").click();
  await expect(page.locator("#grid .tile")).toHaveCount(1);
  await expect(page.locator("#grid .tile .pic")).toContainText("⏱ to " + to);

  // a lower third
  await page.locator("#addItems summary").click();
  await page.locator("#addtext").click();
  await page.locator("#texttitle").fill("Baptisms");
  await page.locator("#textbody").fill("Ana Ruiz\nBaptized today");
  await page.locator("#textstyle").selectOption("lower");
  await page.locator("#textform button.primary").click();
  await expect(page.locator("#grid .tile .pic.lowertile")).toHaveText("Ana Ruiz\nBaptized today");

  const state = await (await page.request.get(`${base}/api/presenter`, { headers: { "X-Kit-Token": token } })).json();
  const key = state.outputKey as string;
  const [loop, count, lower] = state.service.items.map((i: { id: string }) => i.id);
  const audience = await screen(page, base, key, "audience");
  const stage = await screen(page, base, key, "stage");
  const fill = await screen(page, base, key, "fill");
  const matte = await screen(page, base, key, "key");

  const take = (itemId: string) => page.request.post(`${base}/api/presenter`, { headers: { "X-Kit-Token": token }, data: { command: "take", itemId, slide: 0 } });
  await take(loop);
  await expect(audience.locator("#words")).toHaveText("Coffee in the lobby");
  await expect(audience.locator("#words")).toHaveText("Kids check-in", { timeout: 4000 });
  await expect(audience.locator("#words")).toHaveText("Coffee in the lobby", { timeout: 6000 });

  await take(count);
  await expect(audience.locator("#words .count")).toHaveText(/^[45]:\d\d$/);
  await expect(audience.locator("#words")).toContainText("We start in");
  await expect(stage.locator("#timer")).toHaveText(/^[45]:\d\d to go$/);
  await expect(fill.locator("#words .count")).toHaveText(/^[45]:\d\d$/);
  await audience.screenshot({ path: `${PROOF}/presenter-countdown.png` });

  await take(lower);
  await expect(audience.locator("#lower")).not.toHaveClass(/off/);
  await expect(audience.locator("#lower b")).toHaveText("Ana Ruiz");
  await expect(audience.locator("#lower i")).toHaveText("Baptized today");
  await expect(audience.locator("#words")).toHaveClass(/off/);
  await expect(fill.locator("#lower b")).toHaveText("Ana Ruiz");
  await expect(matte.locator("#lower")).not.toHaveClass(/off/);
  // the matte is white where the fill shows something and black elsewhere
  expect(await matte.locator("#lower").evaluate((el) => getComputedStyle(el).backgroundColor)).toBe("rgb(255, 255, 255)");
  expect(await matte.evaluate(() => getComputedStyle(document.body).backgroundColor)).toBe("rgb(0, 0, 0)");
  expect(await fill.evaluate(() => getComputedStyle(document.body).backgroundColor)).toBe("rgb(0, 0, 0)");
  // a page in the background does not run its fades, so bring each to the front and let the .25 s fade finish
  for (const [shot, name] of [[audience, "presenter-lower-third"], [fill, "presenter-fill"], [matte, "presenter-key"]] as const) {
    await shot.bringToFront();
    await shot.waitForTimeout(400);
    await shot.screenshot({ path: `${PROOF}/${name}.png` });
  }
  await page.bringToFront();
  await page.screenshot({ path: `${PROOF}/presenter-sunday-1440.png` });
});

test("a slide with many lines fits its tile", async ({ page }) => {
  const { base, token } = await start();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${base}/obs/pages/presenter.html#${token}`);
  const lines = Array.from({ length: 14 }, (_, n) => `Line ${n + 1} of a long imported slide`).join("\n");
  await page.locator("#addItems summary").click();
  await page.locator("#addtext").click();
  await page.locator("#texttitle").fill("Long slide");
  await page.locator("#textbody").fill(lines);
  await page.locator("#textform button.primary").click();
  const pic = page.locator("#grid .tile .pic").first();
  await expect(pic).toContainText("Line 14");
  // every line shows: the words are drawn smaller instead of running off the top and bottom
  await expect.poll(() => pic.evaluate((el) => el.scrollHeight <= el.clientHeight + 1)).toBe(true);
  expect(await pic.evaluate((el) => parseFloat(getComputedStyle(el).fontSize))).toBeLessThan(12);
  await page.locator("#grid").screenshot({ path: `${PROOF}/presenter-long-slide-1440.png` });
});

test("the next Planning Center plan becomes the service", async ({ page }) => {
  // a stand-in for Planning Center: the next plan, a song with lyrics and a sermon slot
  const asked: string[] = [];
  const pco = createServer((req, res) => {
    asked.push(`${req.url} ${req.headers.authorization}`);
    res.setHeader("Content-Type", "application/json");
    if (req.url!.startsWith("/services/v2/service_types/77/plans?")) {
      return res.end(JSON.stringify({ data: [{ id: "88001", attributes: { title: "Advent 3", dates: "December 13, 2026" } }] }));
    }
    if (req.url!.startsWith("/services/v2/service_types/77/plans/88001/items?")) {
      return res.end(JSON.stringify({
        data: [
          { id: "1", attributes: { item_type: "header", title: "Worship" } },
          { id: "2", attributes: { item_type: "song", key_name: "D", title: "O Come All Ye Faithful" }, relationships: { song: { data: { id: "502" } }, arrangement: { data: { id: "602" } } } },
          { id: "3", attributes: { item_type: "item", title: "Message: Joy" } },
        ],
        included: [
          { type: "Song", id: "502", attributes: { title: "O Come All Ye Faithful", author: "John Wade", ccli_number: 31054 } },
          { type: "Arrangement", id: "602", attributes: { chord_chart_key: "C", chord_chart: "VERSE 1\n[C]O come all ye [G/B]faithful\n\nCHORUS\n[C]Wrong words", lyrics: "VERSE 1\nO come all ye faithful\n\nCHORUS\nO come let us adore Him\n", sequence: ["Verse 1", "Chorus", "Chorus"] } },
        ],
      }));
    }
    res.statusCode = 404; res.end("{}");
  });
  await new Promise<void>((done) => pco.listen(0, "127.0.0.1", () => done()));
  const port = (pco.address() as { port: number }).port;
  const presenterDir = mkdtempSync(join(tmpdir(), "kit-pco-"));
  try {
    writeFileSync(join(presenterDir, "pco.env"), "PCO_APP_ID=app\nPCO_SECRET=shh\nPCO_SERVICE_TYPE_ID=77\n");
    const { base, token } = await start(["--pco-base", `http://127.0.0.1:${port}/services/v2`, "--presenter-dir", presenterDir]);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(`${base}/obs/pages/presenter.html#${token}`);
    await page.locator("#editService").click();
    await page.locator("#serviceTools summary").click();
    await page.getByRole("button", { name: "Planning Center" }).click();
    await page.locator("#askyes").click();
    await expect(page.locator("#status")).toHaveText("From Planning Center: 1 song (1 new to the library); 1 other item to fill.");
    await expect(page.locator("#service li")).toHaveCount(2);
    await expect(page.locator("#service li").nth(0)).toContainText("O Come All Ye Faithful");
    await expect(page.locator("#service li").nth(1)).toContainText("Message: Joy");
    await expect(page.locator("#library")).toContainText("O Come All Ye Faithful");
    await page.locator("#service li").nth(0).click();
    await expect(page.locator("#orderinput")).toHaveValue("Verse 1, Chorus, Chorus");
    await expect(page.locator("#grid .tile")).toHaveCount(3);
    expect(asked.every((a) => a.endsWith("Basic " + Buffer.from("app:shh").toString("base64")))).toBe(true);
    const state = await (await page.request.get(`${base}/api/presenter`, { headers: { "X-Kit-Token": token } })).text();
    expect(state).not.toContain("shh");
    const slides = JSON.parse(state).service.items[0].slides;
    expect(slides[0]).toMatchObject({ key: "D", sourceKey: "C", chart: "[C]O come all ye [G/B]faithful", text: "O come all ye faithful" });
    expect(slides[1].chart).toBeUndefined();
    expect(slides[1].text).toBe("O come let us adore Him");
    await page.screenshot({ path: `${PROOF}/presenter-planning-center-1440.png` });
    await page.locator("#grid .tile").first().locator(".pen").click();
    await expect(page.locator("#slidetext")).toHaveValue(slides[0].text, {timeout:1000});
    await page.click("#slideform button.primary");
    await expect(page.locator("#slidedialog")).not.toBeVisible();
    const saved = await (await page.request.get(base + "/api/presenter", { headers: { "X-Kit-Token": token } })).json();
    expect(saved.service.items[0].slides[0]).toMatchObject({sourceKey:"C",key:"D",chart:slides[0].chart});
  } finally {
    pco.close();
    rmSync(presenterDir, { recursive: true, force: true });
  }
});

test("the operator rehearses three looks without touching output or sending MIDI", async ({ page }) => {
  const { base, token } = await start();
  await page.goto(`${base}/obs/pages/presenter.html#${token}`);
  await page.locator("#importsongs").setInputFiles(join(folder, "song.txt"));
  await page.getByRole("button", { name: "Add Great Is Thy Faithfulness to the service" }).click();
  await page.locator("#grid .tile").first().click();
  await expect(page.locator(".tile.onair")).toHaveCount(1);
  const state = async () => (await (await page.request.get(`${base}/api/presenter`, {
    headers: { "X-Kit-Token": token }
  })).json());
  const initial = await state();
  const launch = page.getByRole("link", { name: "Rehearse looks" });
  await expect(launch, "An operator with an active slide needs a separate rehearsal view").toBeVisible();
  const opened = page.context().waitForEvent("page");
  await launch.click();
  const lab = await opened;
  await expect(lab.locator("#mainWords")).toContainText("Great is Thy faithfulness");
  await expect(lab.locator("#stageNext")).toContainText("Thou changest not");
  await expect(lab.locator("#onlineWords")).toContainText("Great is Thy faithfulness");
  await lab.locator("#cues button").nth(2).click();
  await expect(lab.locator("#history li")).toHaveCount(0);
  await lab.getByRole("button", { name: "Run cue" }).click();
  await expect(lab.locator("#history li")).toHaveCount(1);
  await lab.getByRole("button", { name: "Run cue" }).click();
  await expect(lab.locator("#history li")).toHaveCount(1);
  await lab.getByRole("button", { name: "Bypass effects" }).click();
  await expect(lab.locator("#effects")).toBeHidden();
  const end = await state();
  expect(end.live).toEqual(initial.live);
  expect(end.midi.sent).toEqual(initial.midi.sent);
});

test("a volunteer rehearses a stage note, sees pending destinations and can inhibit lights", async ({ page }) => {
  const { base } = await start();
  await page.goto(base + "/obs/pages/looks.html");
  await page.locator("#run").click();
  await page.locator("#cues button").nth(3).click();
  await page.locator("#notes").fill("Private stage instruction");
  await expect(page.locator("#stageNext")).toHaveText("Private stage instruction");
  await expect(page.locator("#main")).not.toContainText("Private stage instruction");
  await expect(page.locator("#online")).not.toContainText("Private stage instruction");
  const summary = page.locator("#transport");
  await expect(summary).toContainText("Main", { timeout: 1000 });
  await expect(summary).toContainText("Speaker");
  await page.locator("#inhibit").click();
  await expect(summary).toContainText("Inhibited");
  await page.locator("#run").click();
  await expect(page.locator("#history li").first()).toContainText("Inhibited");
  await page.locator("#notes").fill("Another private note");
  await expect(summary).toContainText("Confidence");
  await expect(summary).not.toContainText("Main");
  await page.locator("#recall").click();
  await expect(page.locator("#stageNext")).toHaveText("Private stage instruction");
});

test("mobile rehearsal can return from routing to Main and back without running a cue", async ({ page }) => {
  const { base } = await start();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(base + "/obs/pages/looks.html");
  await page.locator("#theme").scrollIntoViewIfNeeded();
  await page.locator("#theme").selectOption("Twilight");
  // Main can float above the controls. The full monitor row is still offscreen.
  await expect(page.locator("#mainCaption")).not.toBeInViewport();
  const back = page.getByRole("link", { name: "Previews" });
  await expect(back).toBeInViewport({ timeout: 1000 });
  await back.click();
  await expect(page.locator("#mainCaption")).toBeInViewport();
  await expect(page.locator("#main")).toBeInViewport();
  await page.getByRole("link", { name: "Look controls" }).click();
  await expect(page.locator("#theme")).toBeInViewport();
  await expect(page.locator("#theme")).toHaveValue("Twilight");
  await expect(page.locator("#history li")).toHaveCount(0);
});

test("rehearsal keeps blank song cues in sequence and ignores disabled layer edits", async ({ page }) => {
  const { base } = await start();
  await page.goto(base + "/obs/pages/looks.html");
  await page.locator("#serviceFile").setInputFiles({
    name: "sample.json", mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify({ items: [{ type: "song", title: "First light", slides: [
      { label: "Intro", text: "" }, { label: "Verse", text: "First light" }
    ] }] }))
  });
  await expect.soft(page.locator("#cues button")).toHaveCount(2, { timeout: 1000 });
  await page.locator("#mix summary").click();
  await page.locator("#glowEnabled").uncheck();
  await page.locator("#run").click();
  await page.locator("#glowOpacity").press("ArrowRight");
  await expect(page.locator("#pending")).toHaveText("Screens unchanged", { timeout: 1000 });
});

test("a rehearsal recording drives particle rendering while text and other screens stay still", async ({ page }) => {
  const { base } = await start();
  await page.goto(base + "/obs/pages/looks.html");
  // The suite requests reduced motion. Positions stay fixed, but light still responds.
  const pixels = () => page.locator("#dust").evaluate((canvas: HTMLCanvasElement) => {
    const ctx = canvas.getContext("2d")!;
    const rgba = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
    let energy = 0;
    for (let i = 3; i < rgba.length; i += 4) energy += rgba[i];
    return energy;
  });
  const rate = 24000, frames = rate * 4;
  const wav = Buffer.alloc(44 + frames * 2);
  wav.write("RIFF"); wav.writeUInt32LE(wav.length - 8, 4); wav.write("WAVEfmt ", 8);
  wav.writeUInt32LE(16, 16); wav.writeUInt16LE(1, 20); wav.writeUInt16LE(1, 22);
  wav.writeUInt32LE(rate, 24); wav.writeUInt32LE(rate * 2, 28);
  wav.writeUInt16LE(2, 32); wav.writeUInt16LE(16, 34); wav.write("data", 36);
  wav.writeUInt32LE(frames * 2, 40);
  for (let n = 0; n < frames; n++) wav.writeInt16LE(Math.round(12000 * Math.sin(n * 2 * Math.PI * 5500 / rate)), 44 + n * 2);
  const text = page.locator("#mainWords, #onlineWords, #stageNow, #stageNext");
  const before = await text.allTextContents();
  const idle = await pixels();
  expect(idle).toBeGreaterThan(0);
  await page.locator("#track").setInputFiles({ name: "air.wav", mimeType: "audio/wav", buffer: wav });
  await page.locator("#play").click();
  await expect(page.locator("#level")).toContainText("Silent analysis");
  await expect.poll(pixels, { timeout: 2200 }).toBeGreaterThan(idle * 1.15);
  expect(await text.allTextContents()).toEqual(before);
  await expect(page.locator("#history li")).toHaveCount(0);
});

test("rehearsal starts with a clean stack and exposes only the controls requested", async ({ page }) => {
  const { base } = await start();
  await page.goto(base + "/obs/pages/looks.html");
  const sliders = page.getByRole("slider");
  await expect(sliders).toHaveCount(0, { timeout: 1000 });
  await page.getByText("Layer mix", { exact: true }).click();
  await expect(sliders).toHaveCount(4);
  await page.getByText("Layer mix", { exact: true }).click();
  await expect(sliders).toHaveCount(0);
  await page.getByText("Audio mapping", { exact: true }).click();
  await expect(sliders).toHaveCount(3);
});

test("mobile operators can see Main while auditioning the layer response", async ({ page }) => {
  const { base } = await start();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(base + "/obs/pages/looks.html");
  await page.getByRole("link", { name: "Layers", exact: true }).click();
  await page.locator("#pulse").click();
  await expect(page.locator("#main")).toBeInViewport({ ratio: 0.95, timeout: 1000 });
  await page.locator("#mapping summary").click();
  await page.locator("#depth").scrollIntoViewIfNeeded();
  await expect(page.locator("#main")).toBeInViewport({ ratio: 0.95, timeout: 1000 });
  await page.getByRole("link", { name: "Previews" }).click();
  await expect(page.locator("#monitors #main")).toBeInViewport();
});

// Actual decoded video, including changing frames, without a camera or external codec tools.
async function backdrop(page: Page, name: string, colors: string[]) {
  const bytes = await page.evaluate(async colors => {
    const c = document.createElement("canvas");
    c.width = 160; c.height = 90;
    const ctx = c.getContext("2d")!;
    const stream = c.captureStream(20);
    const recorder = new MediaRecorder(stream, { mimeType: "video/webm" });
    const data: Blob[] = [];
    recorder.ondataavailable = e => data.push(e.data);
    const done = new Promise<void>(resolve => recorder.onstop = () => resolve());
    recorder.start();
    for (let i=0; i<12; i++) {
      ctx.fillStyle = colors[i % colors.length];
      ctx.fillRect(0,0,c.width,c.height);
      await new Promise(resolve => setTimeout(resolve, 70));
    }
    recorder.stop();
    await done;
    stream.getTracks().forEach(t => t.stop());
    return Array.from(new Uint8Array(await new Blob(data).arrayBuffer()));
  }, colors);
  await page.locator("#videoFile").setInputFiles({ name, mimeType: "video/webm", buffer: Buffer.from(bytes) });
  await expect.poll(() => page.locator("#film").evaluate((v: HTMLVideoElement) => v.videoWidth)).toBe(160);
}

test("the backdrop drives contrast and color without changing stage or lyrics", async ({ page }) => {
  const { base } = await start();
  await page.goto(base + "/obs/pages/looks.html");
  const words = page.locator("#mainWords, #onlineWords, #stageNow, #stageNext");
  const original = await words.allTextContents();
  const opacity = () => page.locator("#shade").evaluate(e => Number(getComputedStyle(e).opacity));
  const glow = () => page.locator("#glow").evaluate(e => getComputedStyle(e).backgroundImage);
  await backdrop(page, "night.webm", ["#04163d"]);
  const dark = await opacity();
  const cool = await glow();
  await backdrop(page, "gold.webm", ["#ffdb78"]);
  await expect.poll(opacity, {timeout:2000}).toBeGreaterThan(dark + .2);
  expect(await glow()).not.toBe(cool);
  expect(await words.allTextContents()).toEqual(original);
  await page.locator("#bypass").click();
  await expect(page.locator("#film")).toBeVisible();
  await expect(page.locator("#effects")).toBeHidden();
  await page.locator("#removeVideo").click();
  await expect(page.locator("#film")).toBeHidden();
});

test("busy backdrops reduce particle intensity while manual overrides survive swaps", async ({ page }) => {
  const { base } = await start();
  await page.goto(base + "/obs/pages/looks.html");
  await backdrop(page, "still.webm", ["#334466"]);
  const alpha = () => page.locator("#dust").evaluate(e => Number(getComputedStyle(e).opacity));
  const quiet = await alpha();
  await backdrop(page, "motion.webm", ["#101828", "#203040", "#ddbb75", "#fed888", "#8d7134"]);
  await expect.poll(alpha, {timeout:4000}).toBeLessThan(quiet - .15);
  await page.locator("#mix summary").click();
  await page.locator("#dustOpacity").fill("31");
  await backdrop(page, "still.webm", ["#334466"]);
  await expect.poll(alpha).toBeCloseTo(.31, 2);
  await expect(page.locator("#film")).toHaveJSProperty("muted", true);
});

test("a broken replacement keeps the last playing backdrop", async ({ page }) => {
  const { base } = await start();
  await page.goto(base + "/obs/pages/looks.html");
  await backdrop(page, "good.webm", ["#113366"]);
  const previous = await page.locator("#film").getAttribute("src");
  await page.locator("#videoFile").setInputFiles({name:"bad.webm", mimeType:"video/webm", buffer:Buffer.from("invalid")});
  await expect(page.locator("#notice")).toContainText("could not play");
  await expect(page.locator("#film")).toHaveAttribute("src", previous!, {timeout:1000});
  await expect(page.locator("#film")).toHaveJSProperty("paused", false);
});

test("style thumbnails follow the backdrop and revert when it is removed", async ({ page }) => {
  const { base } = await start();
  await page.goto(base + "/obs/pages/looks.html");
  const previews = () => page.locator("#styles canvas").evaluateAll(canvases =>
    canvases.map(canvas => (canvas as HTMLCanvasElement).toDataURL()));
  const original = await previews();
  await backdrop(page, "night.webm", ["#04163d"]);
  await expect.poll(previews, { timeout: 1000 }).not.toEqual(original);
  const night = await previews();
  expect(new Set(night).size).toBe(3);
  await backdrop(page, "gold.webm", ["#ffdb78"]);
  await expect.poll(previews).not.toEqual(night);
  await page.locator("#removeVideo").click();
  await expect.poll(previews).toEqual(original);
});

test("Presenter monitors show both actual outputs, enlarge together and follow live changes", async ({ page }) => {
  const { base, token } = await start();
  const failures: string[] = [];
  page.on("pageerror", e => failures.push(e.message));
  await page.setViewportSize({ width: 1100, height: 700 });
  await page.goto(base + "/obs/pages/presenter.html#" + token);
  await page.locator("#importsongs").setInputFiles({ name: "horizon.cho", mimeType: "text/plain",
    buffer: Buffer.from("{title: Horizon}\n{key: G}\n{c: Verse 1}\n[G]Daylight breaks\n[D/F#]Across the sky\n\n[Em7]A new horizon") });
  await page.getByRole("button", { name: "Add Horizon to the service" }).click();
  await page.locator("#grid .tile").first().click();
  const audience = page.frameLocator("#liveframe").locator("#words");
  const stage = page.frameLocator("#stageframe");
  await expect(audience).toHaveText("Daylight breaks Across the sky");
  await expect(audience).toHaveCSS("opacity", "1");
  await expect(page.getByRole("heading", { name: "Confidence" })).toBeInViewport();
  for (const id of ["liveframe", "stageframe", "next2", "clearall"])
    await expect(page.locator("#" + id)).toBeInViewport({ ratio: 0.99 });
  await expect(page.locator("#stageframe")).toHaveAttribute("src", /screen=stage&muted=1#/);
  await expect(stage.locator("#nowlabel")).toContainText("Key G");
  await expect(stage.locator("#now b")).toHaveText(["G", "D/F#"]);
  await expect(stage.locator("#then b")).toHaveText(["Em7"]);
  await page.screenshot({ path: PROOF + "/monitor-laptop.png" });
  await page.getByRole("button", { name: "Enlarge monitors" }).click();
  for (const id of ["liveframe", "stageframe"])
    expect((await page.locator("#" + id).boundingBox())!.width).toBeGreaterThan(480);
  await page.screenshot({ path: PROOF + "/monitor-wide.png" });
  await page.locator("#next2").click();
  await expect(stage.locator("#now b")).toHaveText(["Em7"]);
  await expect(audience).toHaveText("A new horizon");
  await page.screenshot({ path: PROOF + "/monitor-next.png" });
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Enlarge monitors" })).toBeVisible();
  await page.locator("#clearall").click();
  await expect(stage.locator("#nowlabel")).toHaveText("Screen clear");
  await expect(audience).toHaveCSS("opacity", "0");
  await page.setViewportSize({ width: 375, height: 812 });
  await page.getByRole("button", { name: "Enlarge monitors" }).click();
  expect(await page.evaluate(() => [innerWidth, innerHeight, document.documentElement.scrollWidth])).toEqual([375,812,375]);
  await expect(page.locator("#stageframe")).toBeInViewport({ ratio: 0.99 });
  await page.getByRole("button", { name: "Restore monitors" }).click();
  expect(failures).toEqual([]);
});

test("Enlarging and restoring the monitors preserves elapsed countdown time", async ({ page }) => {
  const { base, token } = await start();
  await page.clock.install();
  await page.goto(base + "/obs/pages/presenter.html#" + token);
  const then = new Date(Date.now() + 5 * 60_000);
  await page.locator("#addItems summary").click();
  await page.locator("#addcountdown").click();
  await page.locator("#countto").fill(then.getHours() + ":" + String(then.getMinutes()).padStart(2, "0"));
  await page.locator("#countform button.primary").click();
  await page.locator("#grid .tile").first().click();
  const timer = page.frameLocator("#stageframe").locator("#timer");
  const words = page.frameLocator("#liveframe").locator(".count");
  await expect(timer).toContainText("to go");
  const seconds = async (source = timer) => {
    const [m, s] = (await source.innerText()).split(" ")[0].split(":").map(Number);
    return m * 60 + s;
  };
  const startTime = await seconds();
  await page.clock.fastForward(30_000);
  expect(await seconds()).toBeLessThanOrEqual(startTime - 29);
  for (const name of ["Enlarge monitors", "Restore monitors"]) {
    await page.getByRole("button", { name }).click();
    await page.clock.fastForward(1_000);
    expect(await seconds()).toBeLessThanOrEqual(startTime - 29);
    expect(await seconds(words)).toBeLessThanOrEqual(startTime - 29);
  }
  await page.screenshot({ path: PROOF + "/clock-start.png" });
  // A renderer loaded late must inherit the elapsed time from the parent.
  await page.locator("#stageframe").evaluate((frame: HTMLIFrameElement) => frame.contentWindow!.location.reload());
  await page.frameLocator("#stageframe").locator("#timer").waitFor();
  await expect(timer).toContainText("to go");
  await page.screenshot({ path: PROOF + "/clock-reload.png" });
  expect(await seconds()).toBeLessThanOrEqual(startTime - 29);
});

test("confidence preserves ChordPro positions, transposes slash bass and keeps public lyrics clean", async ({ page }) => {
  const { base, token } = await start();
  await page.goto(base + "/obs/pages/presenter.html#" + token);
  await page.locator("#importsongs").setInputFiles({ name: "light.cho", mimeType: "text/plain",
    buffer: Buffer.from("{title: Light}\n{key: G}\n{c: Verse 1}\n[G]Over the [D/F#]hills\nMorning breaks\n\n[Em7]Another day") });
  await page.getByRole("button", { name: "Add Light to the service" }).click();
  await page.locator("#grid .tile").first().click();
  const state = await (await page.request.get(base + "/api/presenter", { headers: { "X-Kit-Token": token } })).json();
  const stage = await screen(page, base, state.outputKey, "stage");
  await expect(stage.locator("#now")).toContainText("Over");
  await expect(stage.locator("#now")).toContainText("D/F#");
  await page.locator("#itemhead summary").click();
  await page.getByLabel("Key for this service").selectOption("A");
  await expect(stage.locator("#nowlabel")).toContainText("Key A");
  await expect(stage.locator("#now b")).toHaveText(["A", "E/G#"]);
  await expect(stage.locator("#then b")).toHaveText(["F#m7"]);
  await stage.screenshot({ path: PROOF + "/confidence-chords.png" });
  for (const name of ["audience", "lyrics"]) {
    const out = await screen(page, base, state.outputKey, name);
    await expect(out.locator("#words")).toHaveText("Over the hills Morning breaks");
  }
});

test("OpenLyrics and SongPro files import from the song library with their sections, order and clean words", async ({ page }) => {
  const { base, token } = await start();
  await page.goto(base + "/obs/pages/presenter.html#" + token);
  await expect(page.locator("#importsongs")).toHaveAttribute("accept", /\.xml/);
  await page.locator("#importsongs").setInputFiles([
    { name: "morning.xml", mimeType: "application/xml", buffer: Buffer.from(
      '<?xml version="1.0" encoding="UTF-8"?><song xmlns="http://openlyrics.info/namespace/2009/song" version="0.9">'
      + "<properties><titles><title>Morning Light</title></titles><verseOrder>v1 c v1</verseOrder></properties><lyrics>"
      + '<verse name="v1"><lines><chord root="G"/>Morning comes<br/>Every shadow flees</lines></verse>'
      + '<verse name="c"><lines>Sing it out<br/>Sing it loud</lines></verse></lyrics></song>') },
    { name: "harbor.sng", mimeType: "text/plain", buffer: Buffer.from(
      "@title=Harbor Song\n@key=D\n\n# Verse 1\n[D]Out on the [A]water\nWe [G]sail tonight\n> a note\n\n# Chorus\nHarbor lights\n") },
  ]);
  await expect(page.locator("#status")).toContainText("2 of 2 songs imported");
  await page.getByRole("button", { name: "Add Morning Light to the service" }).click();
  const tiles = page.locator("#grid .tile");
  await expect(tiles).toHaveCount(3);
  await expect(tiles.nth(0)).toContainText("Morning comes");
  await expect(tiles.nth(1)).toContainText("Sing it out");
  await expect(tiles.nth(2)).toContainText("Morning comes");
  await page.getByRole("button", { name: "Add Harbor Song to the service" }).click();
  await expect(tiles.first()).toContainText("Out on the water");
  await expect(page.locator("#grid")).not.toContainText("a note");
  await expect(page.locator("#grid")).not.toContainText("[D]");
  await page.screenshot({ path: PROOF + "/song-formats-1440.png" });
});

// Words sung in square brackets used to be dropped, and the blank line they left split the slide.
for (const width of [1440, 375]) {
  test(`at ${width} wide: words in square brackets survive import, the editor and a save`, async ({ page }) => {
    const { base, token } = await start();
    await page.setViewportSize({ width, height: 900 });
    await page.goto(base + "/obs/pages/presenter.html#" + token);
    await page.locator("#importsongs").setInputFiles({ name: "rock.xml", mimeType: "application/xml", buffer: Buffer.from(
      '<?xml version="1.0" encoding="UTF-8"?><song xmlns="http://openlyrics.info/namespace/2009/song" version="0.9">'
      + "<properties><titles><title>Rock of Ages</title></titles></properties><lyrics>"
      + '<verse name="v1"><lines><chord root="G"/>Rock of Ages<br/>[Selah]</lines></verse></lyrics></song>') });
    await expect(page.locator("#library")).toContainText("Rock of Ages");
    await page.getByRole("button", { name: "Add Rock of Ages to the service" }).click();
    const tiles = page.locator("#grid .tile");
    await expect(tiles).toHaveCount(1);
    await expect(tiles.first()).toContainText("Rock of Ages\n[Selah]", { useInnerText: true });
    await page.screenshot({ path: `${PROOF}/song-brackets-${width}.png` });
    await page.getByRole("button", { name: "Edit song" }).click();
    await expect(page.locator("#songtext")).toHaveValue(/\[G\]Rock of Ages\n\\\[Selah\]/);
    await expect(page.locator("#songpreview .mini")).toHaveCount(1);
    await page.screenshot({ path: `${PROOF}/song-brackets-editor-${width}.png` });
    await page.locator("#savesong").click();
    await expect(page.locator("#songdialog")).toBeHidden();
    await expect(tiles).toHaveCount(1);
    await expect(tiles.first()).toContainText("Rock of Ages\n[Selah]", { useInnerText: true });
  });
}

test("a Bible passage shows two translations side by side, and a passage heard in the service is offered to add", async ({ page }) => {
  const { base, token } = await start();
  await page.goto(base + "/obs/pages/presenter.html#" + token);
  const zefania = (name: string, abbr: string, v16: string, v17: string) => Buffer.from(
    `<?xml version="1.0"?><XMLBIBLE biblename="${name}"><INFORMATION><identifier>${abbr}</identifier></INFORMATION>`
    + `<BIBLEBOOK bnumber="43"><CHAPTER cnumber="3"><VERS vnumber="16">${v16}</VERS><VERS vnumber="17">${v17}</VERS></CHAPTER></BIBLEBOOK>`
    + `<BIBLEBOOK bnumber="19"><CHAPTER cnumber="23"><VERS vnumber="1">The Lord is my shepherd.</VERS></CHAPTER></BIBLEBOOK></XMLBIBLE>`);
  await page.locator("#addItems summary").click();
  await page.locator("#addbible").click();
  await expect(page.locator("#biblehint")).toContainText("no Bible on this computer");
  await page.locator("#bibleimport").setInputFiles({ name: "first.xml", mimeType: "application/xml", buffer: zefania("First Test Bible", "FTB", "For God so loved the world.", "Not to judge, but to save.") });
  await expect(page.locator("#biblefirst option")).toHaveCount(1);
  await page.locator("#bibleimport").setInputFiles({ name: "second.xml", mimeType: "application/xml", buffer: zefania("Second Test Bible", "STB", "God loved the world this much.", "He came to save it.") });
  await expect(page.locator("#biblesecond")).toHaveValue(/[0-9a-f]{12}/);
  await page.locator("#bibleimport").setInputFiles({ name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("not a Bible") });
  await expect(page.locator("#bibleerror")).toContainText("Zefania");
  await page.locator("#bibleref").fill("jn 3:16-17");
  await page.locator("#bibleref").press("Enter");
  await expect(page.locator("#bibledialog")).not.toBeVisible();
  await expect(page.locator("#itemtitle")).toHaveText("John 3:16-17");
  const tiles = page.locator("#grid .tile");
  await expect(tiles).toHaveCount(2);
  await expect(tiles.first().locator(".pic b")).toHaveText(["FTB", "STB"]);
  await tiles.first().click();
  const state = await (await page.request.get(base + "/api/presenter", { headers: { "X-Kit-Token": token } })).json();
  const audience = await screen(page, base, state.outputKey, "audience");
  await expect(audience.locator("#words")).toHaveClass(/parallel/);
  await expect(audience.locator("#words > div")).toHaveCount(2);
  await expect(audience.locator("#words > div").nth(1)).toContainText("God loved the world this much.");
  await expect(audience.locator("#footer")).toHaveText("John 3:16-17 · FTB / STB");
  const [left, right] = await audience.locator("#words > div").evaluateAll(els => els.map(e => e.getBoundingClientRect().toJSON()));
  expect(right.left).toBeGreaterThan(left.right);
  await audience.waitForTimeout(400);
  await audience.screenshot({ path: PROOF + "/bible-side-by-side.png" });
  const lyrics = await screen(page, base, state.outputKey, "lyrics");
  await expect(lyrics.locator("#words")).toHaveText("16 For God so loved the world.");
  // While the words fade out they stay in their columns.
  await page.request.post(base + "/api/presenter", { headers: { "X-Kit-Token": token }, data: { command: "clear" } });
  await expect(audience.locator("#words")).toHaveClass(/off/);
  const fading = await audience.locator("#words > div").evaluateAll(els => els.map(e => e.getBoundingClientRect().toJSON()));
  expect(fading[1].left).toBeGreaterThan(fading[0].right);

  // The longest verses fit the stage screen on its first draw, with the clock line that comes with a live item.
  const long = { name: "Long", abbreviation: "LNG", books: { Esther: { 8: { 9: "Then were the scribes called at that time. ".repeat(13) } } } };
  const post = (data: object) => page.request.post(base + "/api/presenter", { headers: { "X-Kit-Token": token }, data });
  const imported = await (await page.request.post(base + "/api/presenter/import?kind=bible&name=long.json", { headers: { "X-Kit-Token": token }, data: Buffer.from(JSON.stringify(long)) })).json();
  const esther = (await (await post({ command: "service.add", type: "bible", ref: "Esther 8:9", bibles: [imported.made] })).json()).made;
  await post({ command: "take", itemId: esther, slide: 0 });
  const stage = await screen(page, base, state.outputKey, "stage");
  await expect(stage.locator("#now")).toContainText("Then were the scribes");
  expect(await stage.locator("#now").evaluate(e => e.scrollHeight - e.clientHeight)).toBeLessThanOrEqual(1);
  await stage.close();
  await post({ command: "take", itemId: state.service.items[0].id, slide: 0 });
  await post({ command: "service.remove", id: esther });
  await post({ command: "bible.remove", id: imported.made });

  const heard = await page.request.post(base + "/api/presenter/heard", { headers: { "X-Kit-Token": token }, data: { text: "and now turn with me to Psalm twenty three" } });
  expect((await heard.json()).passages).toEqual(["Psalm 23"]);
  await expect(page.locator("#heard")).toBeVisible();
  await expect(page.locator("#heard")).toContainText("Heard in the service");
  await page.screenshot({ path: PROOF + "/bible-heard-1440.png" });
  await audience.close(); await lyrics.close();
  await expect(audience.isClosed()).toBeTruthy();
  await page.getByRole("button", { name: "Add Psalm 23" }).click();
  await expect(page.locator("#itemtitle")).toHaveText("Psalm 23");
  await expect(page.locator("#heard")).toBeHidden();
  await expect(page.locator("#service li")).toHaveCount(2);
  const after = await (await page.request.get(base + "/api/presenter", { headers: { "X-Kit-Token": token } })).json();
  expect(after.live.itemId).toBe(state.service.items[0].id);

  for (const width of [1440, 375]) {
    await page.setViewportSize({ width, height: 900 });
    if (await page.locator("#bibledialog").isVisible()) await page.locator("#bibleform button[value=cancel]").click();
    await page.locator("#itemtitle").scrollIntoViewIfNeeded();
    await page.screenshot({ path: `${PROOF}/bible-item-${width}.png` });
    await page.locator("#addItems summary").click();
    await page.locator("#addbible").click();
    await page.screenshot({ path: `${PROOF}/bible-dialog-${width}.png` });
    for (const field of ["#biblefirst", "#biblesecond", "#bibleper"]) {
      const inside = await page.locator(field).evaluate(e => e.getBoundingClientRect().right <= document.querySelector("#bibledialog")!.getBoundingClientRect().right);
      expect(inside, `${field} fits the dialog at ${width}`).toBe(true);
    }
  }
  // A Bible the service uses stays; one it does not use can be removed.
  await page.locator("#bibleremove").click();
  await page.getByRole("button", { name: "Remove", exact: true }).click();
  await expect(page.locator("#bibleerror")).toContainText("in the service");
  await page.locator("#bibleimport").setInputFiles({ name: "third.xml", mimeType: "application/xml", buffer: zefania("Third Test Bible", "TTB", "Third.", "Third again.") });
  await expect(page.locator("#biblefirst option")).toHaveCount(3);
  await expect(page.locator("#bibleerror")).toBeEmpty();
  await page.locator("#biblefirst").selectOption({ label: "Third Test Bible (TTB)" });
  await page.locator("#bibleremove").click();
  await page.getByRole("button", { name: "Remove", exact: true }).click();
  await expect(page.locator("#biblefirst option")).toHaveCount(2);
});

test("confidence rehearsal follows song keys across cues and clears them for notes", async ({ page }) => {
  const { base } = await start();
  await page.goto(base + "/obs/pages/looks.html");
  await expect(page.locator("#stageNow")).toContainText("Over");
  await expect(page.locator("#stage")).toContainText("Key G");
  await page.getByText("Song key & chords", { exact: true }).click();
  await page.getByLabel("Rehearsal key").selectOption("A");
  await expect(page.locator("#stageNow b").first()).toHaveText("A");
  await expect(page.locator("#mainWords")).toHaveText("Over the hills and valleys Morning breaks again");
  await page.locator("#cues button").nth(1).click();
  await expect(page.locator("#stage")).toContainText("Key A");
  await page.locator("#cues button").nth(3).click();
  await expect(page.locator("#stage")).not.toContainText("Key A");
});

test("a key-only rehearsal accepts chord annotations without changing the lyric", async ({ page }) => {
  const { base } = await start();
  await page.goto(base + "/obs/pages/looks.html");
  await page.locator("#serviceFile").setInputFiles({
    name: "sample.json", mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify({ items: [{ type: "song", key: "Bb", title: "Light",
      slides: [{ label: "Verse", text: "First light" }, { label: "Verse", text: "First light" }] }] }))
  });
  await expect(page.locator("#stage")).toContainText("Key Bb");
  await page.locator("#music summary").click();
  await expect(page.locator("#music")).toContainText("First light", { timeout: 1000 });
  const chart = page.getByLabel("Chords above lyrics");
  await chart.fill("[Bb]First [F/A]light");
  await expect(page.locator("#stageNow b")).toHaveText(["Bb", "F/A"]);
  await expect(page.locator("#stageNext b")).toHaveCount(0);
  await chart.fill("[Bb]Different words");
  await expect(page.locator("#musicHint")).toContainText("Keep the lyrics");
  await expect(page.locator("#stageNow b")).toHaveText(["Bb", "F/A"]);
  await expect(page.locator("#onlineWords")).toHaveText("First light");
});

test("Clear and Main Off hide the looping backdrop until Main is restored", async ({ page }) => {
  const {base} = await start();
  await page.goto(base + "/obs/pages/looks.html");
  await backdrop(page, "clear.webm", ["#cc0022"]);
  const film = page.locator("#film");
  await expect(film).toBeVisible();
  await page.selectOption("#theme", "Off");
  await expect.soft(film).toBeHidden({timeout:500});
  await page.selectOption("#theme", "Aurora");
  await expect(film).toBeVisible();
  await page.locator("#cues button").last().click();
  await expect(film).toBeHidden({timeout:500});
  await page.locator("#cues button").first().click();
  await expect(film).toBeVisible();
});

test("delayed service snapshot respects a subsequent local selection", async ({ page }) => {
  const {base, token} = await start();
  await page.addInitScript(t => localStorage.setItem("kit-remote:token", t), token);
  const incoming = page.waitForRequest("**/api/presenter");
  let send!: () => void;
  const hold = new Promise<void>(resolve => { send = resolve; });
  await page.route("**/api/presenter", async route => {
    await hold;
    await route.fulfill({json:{service:{items:[{type:"song",title:"Late",slides:[{text:"Old service"}]}]}}});
  });
  await page.goto(base + "/obs/pages/looks.html#service");
  await incoming;
  await page.click("#example");
  await page.click("#run");
  const response = page.waitForResponse("**/api/presenter");
  send();
  await (await response).finished();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await expect(page.locator("#mainWords")).toContainText("Over the hills", {timeout:500});
  await expect(page.locator("#history li")).toHaveCount(1);
});

test("service list prioritizes the running order and isolates edits from output", async ({page}) => {
  const {base, token} = await start();
  await page.setViewportSize({width: 1280, height: 760});
  const api = base + "/api/presenter", headers = {"X-Kit-Token":token};
  const state = async () => (await page.request.get(api, {headers})).json();
  const titles = ["Opening slides", "Joy to the World", "Angels", "His Name Shall Be (Isaiah 9)",
    "Welcome", "Offering", "Connect Video", "Announcements", "Bumper", "Message", "Center", "Closing", "Post-service"];
  for (const title of titles) {
    const result = await page.request.post(api, {headers, data:{command:"service.add",type:"text",title,text:title}});
    expect(result.ok()).toBeTruthy();
  }
  await page.goto(base + "/obs/pages/presenter.html#" + token);
  const rows = page.locator("#service li");
  await expect(rows).toHaveCount(13);
  await rows.nth(10).click();
  await page.locator("#grid .tile").first().click();
  await expect(rows.nth(10)).toHaveClass(/onair/);
  const before = (await state()).live;
  await page.locator("#left").screenshot({path:PROOF+"/service-order.png"});
  await expect(page.getByRole("button",{name:/Move up:|Move down:|Remove from the service:/})).toHaveCount(0,{timeout:700});
  await expect(page.locator("#addtext")).toBeHidden();
  await expect(page.locator("#library")).toBeHidden();
  await expect(rows.last()).toBeInViewport({ratio:0.99});
  await expect(rows.nth(3).locator(".name")).toHaveText(titles[3]);
  await rows.nth(3).locator("button").first().press("Space");
  await expect(page.locator("#itemtitle")).toContainText(titles[3]);
  await page.locator("#editService").click();
  await expect(page.locator("#newservice")).toBeHidden({timeout:600});
  await page.locator("#serviceTools summary").click();
  await expect(page.locator("#newservice")).toBeDisabled();
  await expect(page.locator("#planbutton")).toBeDisabled();
  await page.locator("#serviceTools summary").click();
  await page.getByRole("button",{name:"Move up: "+titles[3]}).click();
  await expect(rows.nth(2)).toContainText(titles[3]);
  await page.getByRole("button",{name:"Remove from the service: "+titles[3]}).click();
  await expect(page.locator("#asktext")).toContainText(titles[3]);
  await page.locator("#askdialog button[value=cancel]").click();
  await expect(rows).toHaveCount(13);
  await rows.nth(10).locator("button").first().click();
  await expect(page.getByRole("button",{name:"Remove from the service: Center"})).toBeDisabled();
  await page.locator("#serviceTools summary").click();
  await expect(rows.nth(10)).toBeInViewport({ratio:0.99,timeout:750});
  await page.locator("#editService").click();
  await page.locator("#songLibrary summary").click();
  await expect(page.locator("#search")).toBeVisible();
  expect((await state()).live).toEqual(before);

  await page.locator("#editService").click();
  await rows.first().locator(".browse").click();
  await page.getByRole("button",{name:"Remove from the service: Opening slides"}).click();
  await page.locator("#askyes").click();
  await expect(rows).toHaveCount(12);
  await expect.soft(page.locator("#editService")).toBeFocused({timeout:700});
  await page.keyboard.press("ArrowRight");
  await page.waitForTimeout(250);
  expect.soft((await state()).live.itemId).toEqual(before.itemId);
  await page.locator("#addItems summary").click();
  await page.keyboard.press("F2");
  await expect.soft.poll(async () => (await state()).live.showing,{timeout:1200}).toBe(false);
});

// Native conversion smoke. Generate the two sample decks with test/sermon_decks.py on macOS.
test("a revised PowerPoint replaces the sermon in place after confirmation", async ({ page }) => {
  const decks = process.env.SHOWTIME_TEST_DECKS;
  test.skip(!decks, "Requires the real PowerPoint converter and sample files");
  test.setTimeout(300_000);
  const { base, token } = await start();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${base}/obs/pages/presenter.html#${token}`);
  await expect(page.locator("#library")).toContainText("No songs yet");
  const state = async () => (await page.request.get(`${base}/api/presenter`, { headers: { "X-Kit-Token": token } })).json();
  await page.locator("#addItems summary").click();
  const addPicker = page.waitForEvent("filechooser");
  await page.locator("#addpptxbutton").press("Space");
  await (await addPicker).setFiles(join(decks!, "Light for the Road.pptx"));
  await expect(page.locator("#grid img")).toHaveCount(2, { timeout: 125_000 });
  const initial = (await state()).service.items[0];
  await expect(page.locator("#itemtitle")).toHaveText("Light for the Road");
  await page.locator("#grid img").evaluateAll(images => Promise.all(images.map(i => (i as HTMLImageElement).decode())));
  await page.screenshot({ path: `${PROOF}/sermon.png` });
  const update = page.getByRole("button", { name: "Update PowerPoint" });
  await expect(update).toBeVisible();
  async function replace() {
    const picker = page.waitForEvent("filechooser", { timeout: 3000 }).catch(() => null);
    await update.press("Space");
    const chooser = await picker;
    expect((await state()).live.showing).toBe(false);
    expect(chooser).not.toBeNull();
    await chooser!.setFiles(join(decks!, "Revision.pptx"));
    await expect(page.locator("#asktext")).toContainText("Revision.pptx");
  }
  await replace();
  await page.locator("#askdialog button[value=cancel]").click();
  expect((await state()).service.items).toEqual([initial]);
  const other = await page.context().newPage();
  await other.goto(`${base}/obs/pages/presenter.html#${token}`);
  await other.locator("#grid .tile .cue").first().click();
  await replace();
  await page.locator("#askyes").press("Space");
  await expect(page.locator("#grid img")).toHaveCount(3, { timeout: 125_000 });
  const revised = await state();
  expect(revised.service.items).toHaveLength(1);
  expect(revised.service.items[0]).toMatchObject({ id: initial.id, title: initial.title });
  expect(revised.service.items[0].slides[2].notes).toContain("Walk together");
  expect(revised.live.showing).toBe(false);
  await other.locator("#cueform button.primary").click();
  await expect(other.locator("#cueerror")).toContainText("changed");
  expect((await state()).service.items).toEqual(revised.service.items);
  await other.close();
  await page.locator("#grid img").evaluateAll(images => Promise.all(images.map(i => (i as HTMLImageElement).decode())));
  await page.screenshot({ path: `${PROOF}/sermon-updated.png` });
  await page.locator("#grid .tile").first().click();
  await expect(update).toBeDisabled();
  await expect(page.frameLocator("#liveframe").locator("#front")).toHaveCSS("opacity", "1");
  await page.setViewportSize({ width: 375, height: 812 });
  await expect(page.locator("#itemtitle")).toHaveText(initial.title);
  await page.screenshot({ path: `${PROOF}/sermon-mobile.png`, fullPage: true });
});

test("text drafts preview, reorder and save themed slides without taking them live", async ({ page }) => {
  const { base, token } = await start();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${base}/obs/pages/presenter.html#${token}`);
  await expect(page.locator("#library")).toContainText("No songs yet");
  await page.locator("#addItems summary").click();
  await page.locator("#addtext").click();
  const editor = page.locator("#textdialog");
  const body = editor.locator("#textbody");
  const action = (name: string) => editor.getByRole("button", { name, exact: true });
  await editor.locator("#texttitle").fill("A wider table");
  await body.fill("First");
  await body.press("End");
  await body.press("Enter");
  await body.press("Enter");
  await body.pressSequentially("Second");
  await expect(body).toHaveValue("Second", { timeout: 700 });
  await action("Delete slide").click();
  await body.fill("Make room for a stranger\n\nListen before you speak");
  await expect(editor).toContainText("Slide 1 of 2", { timeout: 1500 });
  await editor.getByLabel("Theme").selectOption("Twilight");
  await expect(editor.locator("#textpreview")).toHaveCSS("background-color", "rgb(24, 38, 65)");
  await action("Duplicate").click();
  await body.fill("Who will you invite?");
  await action("Move later").click();
  await expect(editor).toContainText("Slide 3 of 3");
  await action("Insert slide").click();
  await body.fill("Extra");
  await action("Delete slide").click();
  await expect(body).toHaveValue("Who will you invite?");
  await action("Previous slide").click();
  await expect(body).toHaveValue("Listen before you speak");
  await page.screenshot({ path: PROOF + "/text-editor.png" });
  await action("Save").click();
  await expect(editor).toBeHidden();
  await expect(page.locator("#grid .tile .pic")).toHaveText(["Make room for a stranger", "Listen before you speak", "Who will you invite?"]);
  const state = async () => (await page.request.get(`${base}/api/presenter`, { headers: { "X-Kit-Token": token } })).json();
  expect((await state()).live.showing).toBe(false);
  await page.getByRole("button", { name: "Edit text" }).click();
  await expect(editor.getByLabel("Theme")).toHaveValue("Twilight");
  await page.setViewportSize({ width: 375, height: 812 });
  expect(await editor.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  await body.fill("Discard this draft");
  await action("Cancel").click();
  await expect(page.locator("#grid .tile .pic").first()).toHaveText("Make room for a stranger");
  await page.getByRole("button", { name: "Edit text" }).click();
  await body.fill("Welcome a stranger");
  await action("Save").click();
  await expect(editor).toBeHidden();
  await expect(page.locator("#grid .tile .pic").first()).toHaveText("Welcome a stranger");
  await page.locator("#grid .tile").first().click();
  await expect.poll(async () => (await state()).live.showing).toBe(true);
  const out = await screen(page, base, (await state()).outputKey, "audience");
  await expect(out.locator("#words")).toHaveText("Welcome a stranger");
  await expect(out.locator("body")).toHaveCSS("background-color", "rgb(24, 38, 65)");
  await page.locator("#clearslide").click();
  await expect(out.locator("#words")).toHaveClass(/off/);
  await expect(out.locator("body")).toHaveCSS("background-color", "rgb(24, 38, 65)", {timeout:900});
  await page.getByRole("button", {name:"Edit text"}).click();
  await editor.getByLabel("Theme").selectOption("Paper");
  await action("Save").click();
  await expect(editor).toBeHidden();
  expect((await state()).live.showing).toBe(false);
  await expect(out.locator("body")).toHaveCSS("background-color", "rgb(24, 38, 65)");
  await page.locator("#grid .tile").first().click();
  await expect(out.locator("body")).toHaveCSS("background-color", "rgb(246, 240, 227)");
});

test("rundown workspace keeps setup behind controls and separates browsing from output", async ({page}) => {
  const {base, token} = await start();
  const headers = {"X-Kit-Token": token};
  const api = base + "/api/presenter";
  const live = async () => (await (await page.request.get(api, {headers})).json()).live;
  for (const [title, text] of [
    ["Welcome", "Sunday morning"], ["Morning light", "Light spills over the hills\nA new day begins\n\nWe carry the morning\nWherever we go"],
    ["Announcements", "This week"], ["A wider table", "A wider table\n\n01\nMake room for a stranger\n\n02\nListen before you speak\n\nWho will you invite this week?"], ["Closing", "Until next week"]
  ]) {
    expect((await page.request.post(api, {headers, data:{command:"service.add",type:"text",title,text,look:title==="A wider table" ? "Terracotta" : "Twilight"}})).ok()).toBeTruthy();
  }
  await page.setViewportSize({width:1440,height:900});
  await page.goto(base + "/obs/pages/presenter.html#" + token);
  const rows = page.locator("#service .browse");
  await rows.nth(1).click();
  await page.locator("#grid .tile").first().click();
  await expect(page.frameLocator("#liveframe").locator("#words")).toHaveCSS("opacity","1");
  const before = await live();
  await rows.nth(3).click();
  await expect(page.locator("#grid .tile")).toHaveCount(4);
  await page.screenshot({path:PROOF+"/workspace-live.png"});
  await page.setViewportSize({width:390,height:844});
  await page.screenshot({path:PROOF+"/workspace-phone.png"});
  await page.setViewportSize({width:1440,height:900});
  await expect(page.locator("#message")).toBeHidden({timeout:900});
  await expect(page.locator("#advanceinput")).toBeHidden();
  await expect(page.getByRole("region",{name:"Storyboard"})).toContainText("Make room");
  await page.getByText("Production tools",{exact:true}).press("Space");
  await expect(page.locator("#message")).toBeVisible();
  await page.getByText("Slide options",{exact:true}).press("Space");
  await expect(page.locator("#advanceinput")).toBeVisible();
  expect(await live()).toEqual(before);
  await page.setViewportSize({width:390,height:844});
  await page.locator("#grid .tile").last().scrollIntoViewIfNeeded();
  await expect(page.locator("#next")).toBeInViewport();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});

test("a text draft survives a rejected edit and is read-only while saving", async ({ page }) => {
  const { base, token } = await start();
  const send = async (data: object) => (await page.request.post(`${base}/api/presenter`, { headers: { "X-Kit-Token": token }, data })).json();
  const initial = await send({ command: "service.add", type: "text", title: "Notices", text: "Sunday" });
  const item = initial.service.items[0];
  await page.goto(`${base}/obs/pages/presenter.html#${token}`);
  await page.locator("#service li").first().click();
  await page.getByRole("button", { name: "Edit text" }).click();
  const body = page.locator("#textbody");
  await body.fill("Monday");
  await send({ command: "service.update", id: item.id, textVersion: item.textVersion, text: "Tuesday" });
  let resume!: () => void;
  const pending = new Promise<void>(resolve => { resume = resolve; });
  await page.route("**/api/presenter", async route => {
    if (route.request().method() === "POST") await pending;
    await route.continue();
  });
  await page.locator("#textsave").click();
  try {
    await expect(body).toBeDisabled({ timeout: 1000 });
    await page.keyboard.press("Escape");
    await expect(body).toBeVisible();
  } finally {
    resume();
  }
  await expect(page.locator("#texterror")).toContainText("Reopen");
  await expect(body).toBeEnabled();
  await expect(body).toHaveValue("Monday");
  await page.locator("#textcancel").click();
  await expect(page.locator("#grid .tile .pic").first()).toHaveText("Tuesday");
});

test("a stage message leaves keyboard focus on slide options, with active editing locked", async ({page}) => {
  const {base, token} = await start();
  const send = (data: object) => page.request.post(base + "/api/presenter", {headers:{"X-Kit-Token":token},data});
  await send({command:"service.add",type:"text",text:"First\n\nSecond"});
  await page.goto(base + "/obs/pages/presenter.html#" + token);
  await page.locator("#grid .tile").first().click();
  await expect(page.locator("#grid .tile").first()).toHaveClass(/onair/);
  await expect.soft(page.getByRole("button",{name:"Edit text"})).toBeDisabled({timeout:600});
  await page.locator("#itemhead summary").focus();
  await send({command:"message",text:"Hello"});
  await expect(page.locator("#message")).toHaveValue("Hello");
  await page.keyboard.press("Space");
  await expect(page.locator("#advanceinput")).toBeVisible({timeout:800});
  await expect(page.locator("#grid .tile").first()).toHaveClass(/onair/);
});

test("Space advances after pointer transport use and preview warns about background media", async ({page}) => {
  const {base, token} = await start();
  await page.request.post(base + "/api/presenter", {
    headers:{"X-Kit-Token":token}, data:{command:"service.add",type:"text",text:"First\n\nSecond\n\nThird"}
  });
  await page.goto(base + "/obs/pages/presenter.html#" + token);
  const tiles = page.locator("#grid .tile");
  await tiles.last().click();
  await expect(tiles.last()).toHaveClass(/onair/);
  await page.locator("#back2").click();
  await expect(tiles.nth(1)).toHaveClass(/onair/);
  await page.keyboard.press("Space");
  await expect.soft(tiles.last()).toHaveClass(/onair/,{timeout:800});
  await tiles.first().click();
  await expect(tiles.first()).toHaveClass(/onair/);
  await page.locator("#clearslide").click();
  await expect(page.locator("#livelabel")).toHaveText("Slide cleared");
  await page.keyboard.press("Space");
  await expect.soft(tiles.nth(1)).toHaveClass(/onair/,{timeout:800});
  await page.locator("#clearslide").click();
  await page.locator("#backgroundfile").setInputFiles({
    name:"wall.png",mimeType:"image/png",buffer:await page.screenshot()
  });
  await expect(page.locator("#backgrounds")).not.toHaveValue("");
  await page.getByRole("button",{name:"Edit text"}).click();
  await expect(page.getByText(/Background media replaces/)).toBeVisible({timeout:900});
});

test("Presenter links section names while keeping repeated jumps distinct", async ({ page }) => {
  const { base, token } = await start();
  const headers = { "X-Kit-Token": token };
  const post = async (data: object) => {
    const result = await page.request.post(base + "/api/presenter", { headers, data });
    expect(result.ok(), await result.text()).toBe(true);
    return result.json();
  };
  const song = await post({ command: "song.save", song: {
    title: "Skyline", order: "V1 C V2 C",
    sections: [{ label: "Verse 1", text: "Welcome" }, { label: "Chorus", text: "First cue\n\nSecond cue" },
      { label: "Verse 2", text: "Continue" }],
  } });
  await post({ command: "service.add", type: "song", songId: song.made });
  await page.goto(base + "/obs/pages/presenter.html#" + token);
  await expect(page.locator("#grid .tile")).toHaveCount(6);
  const parts = page.locator("#songSections .partTake");
  await expect(parts).toHaveCount(4, { timeout: 1500 });
  await page.locator("#songSections .partRename").nth(1).click();
  await expect(page.locator("#renameSection")).toContainText("2");
  await page.locator("#newSectionLabel").fill("Bridge");
  await page.locator("#renameForm button.primary").click();
  await expect(parts.nth(1)).toContainText("Bridge");
  await expect(parts.nth(3)).toContainText("Bridge");
  await parts.nth(3).click();
  await expect(parts.nth(3)).toHaveAttribute("aria-current", "true");
  await expect(page.locator("#grid .tile").nth(4)).toHaveClass(/onair/);
  await page.locator("#clearslide").click();
  await expect(page.locator("#songSections .partRename").first()).toBeEnabled();
  await expect(page.locator("#itemhead summary")).toContainText("Edit section order", { timeout: 1500 });
  await page.locator("#itemhead summary").click();
  await page.locator("#grid .tile").nth(1).locator(".pen").click();
  await page.locator("#slidemerge").click();
  await expect(page.locator("#grid .tile")).toHaveCount(4);
  await expect(parts).toHaveCount(4);
  await page.locator("#chips .chip").nth(1).locator("button").click();
  await expect(parts).toHaveCount(3);
  const snapshot = await (await page.request.get(base + "/api/presenter", {headers})).json();
  expect(snapshot.service.items[0].recordingRepeats).toEqual([0,0,1]);
  await expect(parts.nth(1)).toContainText("Verse 2");
  await expect(parts.nth(2)).toContainText("Bridge");
  await expect(page.locator("#grid .onair")).toHaveCount(0);
  await parts.nth(2).click();
  await expect(parts.nth(2)).toHaveAttribute("aria-current", "true");
  await expect(page.locator("#grid .tile").nth(2)).toHaveClass(/onair/);
  await expect(page.locator("#songSections .partRename").first()).toBeDisabled();
});

test("linked Tracks keeps the second chorus after a cut and sends chords only to confidence", async ({ page }) => {
  const { base, token } = await start();
  const headers = { "X-Kit-Token": token };
  const post = async (data: object) => {
    const result = await page.request.post(base + "/api/presenter", { headers, data });
    expect(result.ok(), await result.text()).toBe(true);
    return result.json();
  };
  const song = await post({ command: "song.save", song: {
    title: "Screen check", key: "G", order: "C C V1",
    sections: [{ label: "Chorus", text: "[G]Camera [D/F#]two" }, { label: "Verse 1", text: "Stand by" }],
  } });
  const state = await post({ command: "service.add", type: "song", songId: song.made });
  await page.goto(base + "/obs/pages/presenter.html#" + token);
  const tracks = await page.context().newPage();
  await tracks.goto(base + "/obs/pages/tracks.html#" + token);
  await expect(tracks.locator("#setlist")).toContainText("Screen check");
  // The two identical choruses last 2s and 8s. The final verse lasts 1s.
  const markers = [{ at: 0, label: "Chorus" }, { at: 2, label: "Chorus" }, { at: 10, label: "Verse 1" }];
  await tracks.locator("#files").setInputFiles([wav("Silence.wav", 11), {
    name: "song.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify({ key: "G", markers })),
  }]);
  const lock = tracks.locator("#lock");
  await lock.click();
  await expect(lock).toHaveAttribute("aria-pressed", "true");
  await page.locator("#itemhead summary").click();
  await expect(page.locator("#chips .chip")).toHaveCount(3);
  await page.locator("#chips .chip").first().locator("button").click();
  await expect(tracks.locator("#jump option")).toHaveCount(2);
  const duration = tracks.locator("#duration");
  await expect(duration).toHaveText("0:09");
  await lock.click();
  await expect(duration).toHaveText("0:11");
  await lock.click();
  await expect(duration).toHaveText("0:09");

  const stage = await screen(page, base, state.outputKey, "stage");
  const audience = await screen(page, base, state.outputKey, "audience");
  const lyrics = await screen(page, base, state.outputKey, "lyrics");
  // Duration alone cannot tell whether playback used the cut or surviving recording.
  const scheduled = await tracks.evaluateHandle(() => {
    const ranges: number[][] = [];
    const start = AudioBufferSourceNode.prototype.start;
    AudioBufferSourceNode.prototype.start = function (...args) {
      ranges.push([args[1] ?? 0, args[2] ?? 0]);
      start.apply(this, args);
    };
    return ranges;
  });
  await tracks.locator("#play").click();
  await expect(page.locator("#grid .tile").first()).toHaveClass(/onair/);
  expect(await scheduled.jsonValue()).toEqual([[2, 8], [10, 1]]);
  await expect(stage.locator("#nowlabel")).toContainText("Key G");
  await expect(stage.locator("#now b")).toHaveText(["G", "D/F#"]);
  await expect(stage.locator("#then")).toContainText("Stand by");
  for (const out of [audience, lyrics]) await expect(out.locator("#words")).toHaveText("Camera two");
});
