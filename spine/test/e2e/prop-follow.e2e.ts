/**
 * The presenter following ProPresenter (tools/prop_follow.py), served by tools/spine.py with
 * --follow-propresenter pointed at a stand-in for ProPresenter's network API on a local port.
 * It never touches a real OBS, MIDI port or ProPresenter.
 *
 * What it proves:
 * - With an empty service, the booth's live deck is read once as stills (one picture per cue, as
 *   ProPresenter draws them), added to the service, and its live cue is on screen in the operator's grid.
 * - When the booth grows that deck from 11 to 16 cues mid-run (what happened on Dec 13 at 08:07), the
 *   same item is refilled with 16 slides and cue 14 is on screen without anyone touching the presenter.
 *   Before this change the follower cleared the screens and ignored every cue until someone re-ran prep.
 *
 * Screenshots land in test-results/proof/: prop-follow-11-1440, prop-follow-16-1440, prop-follow-16-375.
 */
import { expect, test } from "@playwright/test";
import { spawn, type ChildProcess } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createServer, type Server } from "node:http";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { deflateSync } from "node:zlib";

const ROOT = resolve(__dirname, "../..");
const PROOF = "test-results/proof";
const PASSWORD = "fake-OBS-pass-prop-follow-e2e";
const UUID = "270FFD03-094F-48F8-8E21-A04089BE6017";
const children: ChildProcess[] = [];
let folder = "";
let prop: Server | undefined;

// A solid 160x90 PNG, a different colour for each cue, so each slide's picture is told apart.
function crc32(data: Buffer) {
  let c = ~0;
  for (const byte of data) { c ^= byte; for (let k = 0; k < 8; k++) c = (c >>> 1) ^ (0xedb88320 & -(c & 1)); }
  return ~c >>> 0;
}
function chunk(type: string, data: Buffer) {
  const head = Buffer.alloc(4); head.writeUInt32BE(data.length);
  const body = Buffer.concat([Buffer.from(type), data]);
  const tail = Buffer.alloc(4); tail.writeUInt32BE(crc32(body));
  return Buffer.concat([head, body, tail]);
}
function png(cue: number) {
  const w = 160, h = 90, row = Buffer.alloc(1 + w * 3);
  const [r, g, b] = [(cue * 53) % 200 + 40, (cue * 97) % 200 + 40, (cue * 31) % 200 + 40];
  for (let x = 0; x < w; x++) row.set([r, g, b], 1 + x * 3);
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr.set([8, 2, 0, 0, 0], 8);
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", ihdr),
    chunk("IDAT", deflateSync(Buffer.concat(Array(h).fill(row)))), chunk("IEND", Buffer.alloc(0))]);
}

// The booth: one deck, its cue count and the live cue, changed by the test.
const booth = { count: 11, cue: 3 };

async function startProp() {
  prop = createServer((ask, answer) => {
    const send = (body: Buffer | string, type = "application/json") => { answer.writeHead(200, { "Content-Type": type }); answer.end(body); };
    if (ask.url === "/v1/presentation/slide_index")
      return send(JSON.stringify({ presentation_index: { index: booth.cue, total_cues: booth.count,
        presentation_id: { uuid: UUID, name: "Pre-Post Service Slides", index: 1 } } }));
    if (ask.url === `/v1/presentation/${UUID}`)
      return send(JSON.stringify({ presentation: { id: { uuid: UUID, name: "Pre-Post Service Slides", index: 1 }, total_cues: booth.count,
        groups: Array.from({ length: booth.count }, (_, n) => ({ name: "", slides: [{ enabled: true, text: n === 0 ? "Welcome" : "", label: "" }] })) } }));
    const thumb = ask.url?.match(new RegExp(`^/v1/presentation/${UUID}/thumbnail/(\\d+)\\?quality=\\d+$`));
    if (thumb) return send(png(Number(thumb[1])), "image/png");
    answer.writeHead(404); answer.end();
  });
  await new Promise<void>((done) => prop!.listen(0, "127.0.0.1", done));
  return (prop.address() as { port: number }).port;
}

function said(child: ChildProcess, pattern: RegExp): Promise<RegExpMatchArray> {
  return new Promise((done, fail) => {
    let output = "";
    const timer = setTimeout(() => fail(new Error("no start line in: " + output)), 20_000);
    const read = (chunk: Buffer) => { output += chunk.toString(); const m = output.match(pattern); if (m) { clearTimeout(timer); done(m); } };
    child.stdout!.on("data", read);
    child.stderr!.on("data", read);
  });
}

test.afterEach(async () => {
  for (const child of children.splice(0)) child.kill();
  prop?.close();
  if (folder) rmSync(folder, { recursive: true, force: true });
});

test("the presenter follows a booth deck that grows during the service", async ({ page }) => {
  const propPort = await startProp();
  folder = mkdtempSync(join(tmpdir(), "kit-prop-follow-"));
  mkdirSync(join(folder, "media"));
  const obs = spawn("python3", ["tools/fake_obs.py", "--password", PASSWORD, "--exit-with-stdin"], { cwd: ROOT });
  children.push(obs);
  const obsPort = Number((await said(obs, /listening on 127\.0\.0\.1:(\d+)/))[1]);
  writeFileSync(join(folder, "connection.js"), `window.KIT_CONNECTION = ${JSON.stringify({ port: obsPort, password: PASSWORD })};\n`);
  writeFileSync(join(folder, "mixer.json"), JSON.stringify({ mixer: { device: "" }, channels: [] }));
  const spine = spawn("python3", ["tools/spine.py", "--port", "0", "--connection-file", join(folder, "connection.js"),
    "--token-file", join(folder, "media/remote.json"), "--mixer-file", join(folder, "mixer.json"),
    "--journal-file", join(folder, "journal.jsonl"), "--no-midi", "--exit-with-stdin",
    "--follow-propresenter", `127.0.0.1:${propPort}`], { cwd: ROOT });
  children.push(spine);
  const m = await said(spine, /(http:\/\/127\.0\.0\.1:\d+)\/obs\/pages\/stage\.html#(\S+)/);

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${m[1]}/obs/pages/presenter.html#${m[2]}`);
  await expect(page.locator("#service li")).toHaveCount(1);
  await expect(page.locator("#service li").first()).toContainText("Pre-Post Service Slides · stills");
  await expect(page.locator("#service li").first()).toContainText("On screen");
  await expect(page.locator("#grid .tile")).toHaveCount(11);
  await expect(page.locator("#grid .tile").nth(3)).toHaveClass(/onair/);
  await expect(page.locator("#grid .tile img").first()).toBeVisible();
  await page.screenshot({ path: `${PROOF}/prop-follow-11-1440.png` });

  booth.count = 16;
  booth.cue = 13;
  await expect(page.locator("#grid .tile")).toHaveCount(16, { timeout: 15_000 });
  await expect(page.locator("#grid .tile").nth(13)).toHaveClass(/onair/);
  await expect(page.locator("#service li")).toHaveCount(1);
  await page.screenshot({ path: `${PROOF}/prop-follow-16-1440.png` });

  await page.setViewportSize({ width: 375, height: 812 });
  await expect(page.locator("#grid .tile").nth(13)).toHaveClass(/onair/);
  await page.screenshot({ path: `${PROOF}/prop-follow-16-375.png`, fullPage: true });
});
