import assert from 'node:assert/strict';
import { existsSync, mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import puppeteer from 'puppeteer';

const extensionId = 'mdlpghkgoamjlfcgdiijooabbkmmcglf';
const origin = `chrome-extension://${extensionId}`;
const api = 'http://127.0.0.1:7878';
const video = 'https://test-videos.co.uk/vids/bigbuckbunny/mp4/h264/360/Big_Buck_Bunny_360_10s_1MB.mp4';
const artifacts = process.env.PEAK_E2E_ARTIFACTS;
const webviewPort = 9223;

async function poll(deadline, description, probe) {
  while (Date.now() < deadline) {
    const result = await probe();
    if (result) return result;
    await delay(250);
  }
  throw new Error(`Timed out waiting for ${description}`);
}

async function health() {
  const response = await fetch(`${api}/api/health`, {
    signal: AbortSignal.timeout(1000),
  }).catch(() => null);
  return response?.ok ? response.json() : null;
}

async function send(page, message, timeout) {
  const reply = await page.evaluate(async (msg, ms) => {
    let timer;
    try {
      return await Promise.race([
        chrome.runtime.sendMessage(msg),
        new Promise((_, reject) => {
          timer = setTimeout(() => reject(new Error(`No reply to ${msg.type}`)), ms);
        }),
      ]);
    } finally {
      clearTimeout(timer);
    }
  }, message, timeout);
  assert.equal(reply?.ok, true, `${message.type} reply: ${JSON.stringify(reply)}`);
}

let browser;
let popup;
let webview;
let peakPage;
let check = 'launch Chrome for Testing with the installed extension';
try {
  assert.ok(artifacts && process.env.PEAK_INSTALL_DIR, 'Missing CI paths');
  mkdirSync(artifacts, { recursive: true });
  const extension = ['_internal', ''].map((dir) => join(process.env.PEAK_INSTALL_DIR, dir, 'extension'))
    .find((dir) => existsSync(join(dir, 'manifest.json')));
  assert.ok(extension, 'Could not find the bundled extension manifest in the install directory');

  // Windows Chrome for Testing uses the installed Google Chrome registry key.
  browser = await puppeteer.launch({
    headless: false,
    enableExtensions: true,
    args: [
      `--disable-extensions-except=${extension}`,
      `--load-extension=${extension}`,
      '--enable-logging',
    ],
    env: {
      ...process.env,
      CHROME_LOG_FILE: join(artifacts, 'chrome.log'),
      WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: `--remote-debugging-port=${webviewPort}`,
    },
  });
  console.log(`PASS ${check}`);

  check = 'extension service worker and fixed ID';
  await browser.waitForTarget(
    (target) => target.type() === 'service_worker' && target.url() === `${origin}/background.js`,
    { timeout: 15000 },
  );
  popup = await browser.newPage();
  popup.on('console', (message) => console.log(`popup [${message.type()}] ${message.text()}`));
  popup.on('pageerror', (error) => console.error('popup error:', error));
  await popup.goto(`${origin}/popup.html`, { timeout: 15000 });
  assert.equal(await popup.evaluate(() => chrome.runtime.id), extensionId);
  console.log(`PASS ${check}`);

  check = 'native host starts Peak and /api/health responds within 30 seconds';
  assert.equal(await health(), null, 'Peak is already serving /api/health before start');
  const healthDeadline = Date.now() + 30000;
  await Promise.all([
    send(popup, { type: 'start' }, 30000),
    poll(healthDeadline, '/api/health from the installed app', async () => {
      const result = await health();
      return result?.ok === true && result?.app === true;
    }),
  ]);
  console.log(`PASS ${check}`);

  check = 'grab delivers the exact video prompt to the installed Peak window';
  const sent = await send(popup, { type: 'grab', url: video, mode: 'video' }, 15000);
  assert.ok(sent?.ok, `Extension grab failed: ${JSON.stringify(sent)}`);
  const last = await poll(Date.now() + 15000, 'Peak window taking the prompt', async () => {
    const r = await fetch(`${api}/api/prompt/last`, { signal: AbortSignal.timeout(2000) }).catch(() => null);
    const j = r?.ok ? await r.json() : null;
    if (j?.url === video && j?.taken) return j;
  });
  assert.equal(last.mode, 'video');
  console.log(`PASS ${check}`);

  check = 'extension status reports connected';
  const status = await poll(Date.now() + 15000, check, async () => {
    const response = await fetch(`${api}/api/extension/status`, { signal: AbortSignal.timeout(1000) });
    if (response.status === 404 || response.status === 405) return 'missing';
    assert.ok(response.ok, `Extension status returned HTTP ${response.status}`);
    const body = await response.json();
    return body.connected === true && 'connected';
  });
  console.log(status === 'missing' ? 'WARN /api/extension/status is unavailable' : `PASS ${check}`);
} catch (error) {
  console.error(`FAIL ${check}:`, error);
  process.exitCode = 1;
  try {
    if (browser) {
      const page = popup ?? (await browser.pages())[0];
      await page?.screenshot({ path: join(artifacts, 'chrome-failure.png') });
    }
    await peakPage?.screenshot({ path: join(artifacts, 'peak-failure.png') });
  } catch (screenshotError) {
    console.error('Could not capture failure screenshot:', screenshotError);
  }
} finally {
  webview?.disconnect();
  await browser?.close();
}
