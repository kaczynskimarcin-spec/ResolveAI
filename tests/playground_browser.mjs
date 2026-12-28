// Real Chromium DOM checks using Node's built-in CDP/WebSocket support. No API billing.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import net from "node:net";
import os from "node:os";
import path from "node:path";

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(check, label) {
  const deadline = Date.now() + 20000;
  while (Date.now() < deadline) {
    try { if (await check()) return; } catch {}
    await sleep(50);
  }
  throw new Error(`Timeout: ${label}`);
}
const root = path.resolve(import.meta.dirname, "..");
const python = path.join(root, process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python");
const browser = process.env.PLAYGROUND_BROWSER || [
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "/usr/bin/chromium", "/usr/bin/google-chrome",
].find(existsSync);
assert.ok(browser, "Set PLAYGROUND_BROWSER to an installed Chromium browser; no browser is downloaded.");
const reserve = net.createServer();
await new Promise(resolve => reserve.listen(0, "127.0.0.1", resolve));
const port = reserve.address().port;
await new Promise(resolve => reserve.close(resolve));
const origin = `http://127.0.0.1:${port}`;
const profile = await mkdtemp(path.join(os.tmpdir(), "resolveai-browser-"));
let server, chrome, socket, cdp;
try {
  server = spawn(python, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(port), "--log-level", "warning", "--no-access-log"], { cwd: root, env:{...process.env,RESOLVEAI_ENV:'test',AUTH_COOKIE_SECURE:'false'}, windowsHide: true, stdio: "ignore" });
  await until(async () => (await fetch(`${origin}/playground`)).ok, "backend startup");
  chrome = spawn(browser, ["--headless=new", "--disable-gpu", "--disable-background-networking", "--no-first-run", "--no-default-browser-check", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--window-size=1440,1100", "about:blank"], { windowsHide: true, stdio: "ignore" });
  let debugPort;
  await until(async () => { debugPort = Number((await readFile(path.join(profile, "DevToolsActivePort"), "utf8")).split("\n")[0]); return debugPort; }, "browser startup");
  const pages = await (await fetch(`http://127.0.0.1:${debugPort}/json/list`)).json();
  socket = new WebSocket(pages.find(page => page.type === "page").webSocketDebuggerUrl);
  await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });
  let nextId = 0;
  const pending = new Map();
  const requests = [];
  let controlledError = false, handlerError;
  cdp = (method, params = {}) => new Promise((resolve, reject) => {
    const id = ++nextId;
    pending.set(id, { resolve, reject });
    socket.send(JSON.stringify({ id, method, params }));
  });
  socket.onmessage = async event => {
    const message = JSON.parse(event.data);
    if (message.id) {
      const callback = pending.get(message.id);
      pending.delete(message.id);
      if (message.error) callback.reject(new Error(message.error.message));
      else callback.resolve(message.result);
    } else if (message.method === "Fetch.requestPaused") {
      try {
        const { requestId, request } = message.params;
        const payload = JSON.parse(request.postData);
        requests.push(payload);
        await sleep(200); // Make the in-flight double-click check deterministic.
        if (payload.mock) await cdp("Fetch.continueRequest", { requestId });
        else {
          const body = controlledError ? { detail: "Controlled API error" } : {
            text: "<script>window.__playgroundXss = true</script>\nControlled OpenAI response",
            model: "gpt-6-luna", elapsed_ms: 1234, input_tokens: 100, output_tokens: 10,
            total_tokens: 110, cached_input_tokens: 20, status: "completed", incomplete_reason: null,
            mock: false, usage_source: "api", estimated_cost_usd: 0.0000132,
            cost_note: "Controlled cost estimate", pricing_date: "2026-12-17",
          };
          // Paid mode is fulfilled here, before the request can reach the backend.
          await cdp("Fetch.fulfillRequest", { requestId, responseCode: controlledError ? 503 : 200,
            responseHeaders: [{ name: "Content-Type", value: "application/json" }],
            body: Buffer.from(JSON.stringify(body)).toString("base64") });
        }
      } catch (error) { handlerError = error; }
    }
  };
  const evaluate = async expression => {
    const result = await cdp("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.text);
    return result.result.value;
  };
  await cdp("Page.enable");
  await cdp("Runtime.enable");
  await cdp("Fetch.enable", { patterns: [{ urlPattern: "*/playground/generate*", requestStage: "Request" }] });
  await cdp("Page.navigate", { url: `${origin}/playground` });
  await until(() => evaluate("document.readyState === 'complete' && !!document.getElementById('send-button')"), "page ready");
  await sleep(200);
  assert.equal(requests.length, 0, "Loading the page must not send a generation request");
  await evaluate("document.getElementById('send-button').click()");
  await sleep(100);
  assert.equal(requests.length, 0, "An invalid empty form must not send a request");
  await evaluate(`document.getElementById('ticket').value = '<img src=x onerror="window.__playgroundXss=true">'; document.getElementById('instructions').value = 'Test instructions'; document.getElementById('max-output-tokens').value = '64'; document.querySelector('[value="openai"]').click()`);
  await sleep(100);
  assert.equal(requests.length, 0, "Editing inputs and switching modes must not send requests");
  await evaluate("document.querySelector('[value=mock]').click(); document.getElementById('send-button').click(); document.getElementById('send-button').click()");
  await until(() => evaluate("document.getElementById('status').textContent.includes('Gotowe')"), "mock response");
  assert.equal(requests.length, 1, "A double click must result in one request");
  assert.equal(requests[0].mock, true);
  assert.equal(await evaluate("document.getElementById('answer').querySelectorAll('img,script').length"), 0);
  assert.equal(await evaluate("window.__playgroundXss === undefined"), true);
  assert.match(await evaluate("document.getElementById('cost').textContent"), /0,000000 USD/);
  assert.match(await evaluate("document.getElementById('cost-note').textContent"), /symulowane/);
  const screenshot = await cdp("Page.captureScreenshot", { format: "png", captureBeyondViewport: true });
  const screenshotPath = path.join(os.tmpdir(), "resolveai-playground-desktop.png");
  await writeFile(screenshotPath, Buffer.from(screenshot.data, "base64"));
  await evaluate("document.querySelector('[value=openai]').click(); document.getElementById('send-button').click()");
  await until(() => evaluate("document.getElementById('status').textContent.includes('odpowiedź OpenAI')"), "controlled paid response");
  assert.equal(requests.length, 2);
  assert.deepEqual(requests[1], { instructions: "Test instructions", ticket: '<img src=x onerror="window.__playgroundXss=true">', max_output_tokens: 64, mock: false });
  assert.equal(await evaluate("document.getElementById('model').textContent"), "gpt-6-luna");
  assert.equal(await evaluate("document.getElementById('total-tokens').textContent"), "110");
  assert.equal(await evaluate("document.getElementById('answer').querySelectorAll('script').length"), 0);
  assert.equal(await evaluate("window.__playgroundXss === undefined"), true);
  controlledError = true;
  await evaluate("document.getElementById('send-button').click()");
  await until(() => evaluate("!document.getElementById('error').hidden"), "controlled error");
  assert.equal(await evaluate("document.getElementById('error').textContent"), "Controlled API error");
  assert.equal(await evaluate("document.getElementById('send-button').disabled"), false);
  await sleep(300);
  assert.equal(requests.length, 3, "Errors must not trigger automatic retries");
  await cdp("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: false });
  assert.equal(await evaluate("document.documentElement.scrollWidth <= window.innerWidth"), true, "Mobile layout must not overflow horizontally");
  if (handlerError) throw handlerError;
  console.log("PASS: real browser checks — click-only requests, validation, mock, one request per click, paid-mode stub, errors, XSS-safe output and mobile layout. No paid API request sent.");
  console.log(`Desktop screenshot: ${screenshotPath}`);
} finally {
  if (socket?.readyState === WebSocket.OPEN && cdp) {
    await Promise.race([cdp("Browser.close").catch(() => {}), sleep(1500)]);
  }
  socket?.close();
  chrome?.kill();
  server?.kill();
  await sleep(500);
  assert.equal(path.dirname(path.resolve(profile)), path.resolve(os.tmpdir()), "Cleanup target must stay inside the temporary directory");
  await rm(profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
}
