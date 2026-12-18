// Renders the landing page's scene previews (site/assets/scenes/*.jpg) from the kit's own OBS pages.
// Each scene is stacked the way obs/scene-collection/collection.template.json stacks it. The overlays in
// "Host + overlays" are switched on (all but the guest lower third, which sits where the host's does) so
// the preview shows them. Run it after a scene page changes:
//   npm ci && npx playwright install chromium && node tools/render_scenes.mjs
import { createServer } from "node:http";
import { readFile, mkdir } from "node:fs/promises";
import { extname, join, normalize, resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const OUT = join(ROOT, "site/assets/scenes");

// slug, the scene in the collection (or a page of its own), and what to change for the preview.
const SCENES = [
  { slug: "watch-discuss", scene: "Watch / Discuss" },
  { slug: "host", scene: "Host", overlays: true, skip: ["LT: Guest"] },
  { slug: "starting-soon", scene: "Starting Soon" },
  { slug: "break", scene: "Break" },
  { slug: "closing", scene: "Closing" },
];

const TYPES = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".json": "application/json", ".woff2": "font/woff2", ".webp": "image/webp", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg" };

function serve() {
  const server = createServer(async (req, res) => {
    const path = normalize(decodeURIComponent(new URL(req.url, "http://x").pathname));
    const file = join(ROOT, path);
    if (!file.startsWith(ROOT)) return res.writeHead(403).end();
    try {
      const body = await readFile(file);
      res.writeHead(200, { "content-type": TYPES[extname(file)] || "application/octet-stream" }).end(body);
    } catch {
      res.writeHead(404).end();
    }
  });
  return new Promise((done) => server.listen(0, "127.0.0.1", () => done(server)));
}

// One positioned box per visible source, scenes inside scenes flattened, in the collection's order.
function layers(collection, sceneName, options, box = { x: 0, y: 0, w: 1920, h: 1080 }, forceOn = false) {
  const sources = new Map(collection.sources.map((source) => [source.name, source]));
  const scene = sources.get(sceneName);
  const out = [];
  for (const item of scene.settings.items) {
    const source = sources.get(item.name);
    const overlay = item.name.startsWith("LT: ");
    if (!item.visible && !forceOn) continue;
    if (overlay && !options.overlays) continue;
    if ((options.skip || []).includes(item.name)) continue;
    const nestedScene = source.id === "scene";
    const natural = nestedScene ? { w: 1920, h: 1080 } : { w: source.settings.width || 1920, h: source.settings.height || 1080 };
    let w = natural.w * item.scale.x;
    let h = natural.h * item.scale.y;
    let x = item.pos.x;
    let y = item.pos.y;
    if (item.bounds_type === 2) {
      // Scale to fit inside the bounds, centred in them.
      const fit = Math.min(item.bounds.x / natural.w, item.bounds.y / natural.h);
      w = natural.w * fit;
      h = natural.h * fit;
      x += (item.bounds.x - w) / 2;
      y += (item.bounds.y - h) / 2;
    }
    const placed = { x: box.x + x * (box.w / 1920), y: box.y + y * (box.h / 1080), w: w * (box.w / 1920), h: h * (box.h / 1080) };
    if (nestedScene) {
      out.push(...layers(collection, item.name, options, placed, overlay));
      continue;
    }
    const url = String(source.settings.url || "");
    if (!url.startsWith("https://")) out.push({ ...placed, src: url.replace("${KIT_URL}", "") + ((options.query || {})[item.name] || "") });
  }
  return out;
}

function stack(items) {
  const boxes = items.map((item) => {
    const style = `position:absolute;left:${item.x}px;top:${item.y}px;width:${item.w}px;height:${item.h}px;border:0;overflow:hidden`;
    if (item.img) return `<img src="${item.img}" alt="" style="${style};object-fit:cover">`;
    // A page is laid out at 1920 x 1080 and scaled into its box, as OBS does.
    const scale = item.w / 1920;
    return `<div style="${style}"><iframe src="${item.src}" style="width:1920px;height:1080px;border:0;transform:scale(${scale});transform-origin:0 0;background:transparent" allowtransparency="true"></iframe></div>`;
  });
  return `<!doctype html><meta charset="utf-8"><style>html,body{margin:0;width:1920px;height:1080px;overflow:hidden;background:#000}</style>${boxes.join("")}`;
}

const collection = JSON.parse(await readFile(join(ROOT, "obs/scene-collection/collection.template.json"), "utf8"));
const server = await serve();
const base = `http://127.0.0.1:${server.address().port}`;
const browser = await chromium.launch();
// Half scale gives 960 x 540 images. Reduced motion skips the pages' entrance animations.
const context = await browser.newContext({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 0.5, reducedMotion: "reduce" });
await mkdir(OUT, { recursive: true });
try {
  for (const scene of SCENES) {
    const page = await context.newPage();
    if (scene.page) {
      await page.goto(base + scene.page);
    } else {
      await page.goto(base + "/site/index.html");
      await page.setContent(stack(layers(collection, scene.scene, scene)), { waitUntil: "load" });
    }
    // Every page in the stack is its own frame, so wait for each one's fonts and images.
    for (const frame of page.frames()) {
      await frame.evaluate(() => Promise.all([document.fonts.ready, ...Array.from(document.images).map((img) => img.decode().catch(() => {}))]));
    }
    // The overlays fade in on their own clock, even with reduced motion, so give them time to settle.
    await page.waitForTimeout(600);
    await page.screenshot({ path: join(OUT, `${scene.slug}.jpg`), type: "jpeg", quality: 82 });
    await page.close();
    console.log(`site/assets/scenes/${scene.slug}.jpg`);
  }
} finally {
  await browser.close();
  server.close();
}
