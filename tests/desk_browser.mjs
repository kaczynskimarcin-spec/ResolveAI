// End-to-end portfolio workflow in installed Chrome/Edge. Isolated PostgreSQL, no API billing.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(check, label) { const end = Date.now() + 90000; while (Date.now() < end) { try { if (await check()) return; } catch {} await sleep(100); } throw new Error(`Timeout: ${label}`); }
const root = path.resolve(import.meta.dirname, "..");
const python = path.join(root, process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python");
const browser = process.env.PLAYGROUND_BROWSER || ["C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "/usr/bin/chromium", "/usr/bin/google-chrome"].find(existsSync);
assert.ok(browser, "Set PLAYGROUND_BROWSER to an installed Chromium browser; no browser is downloaded.");
const profile = await mkdtemp(path.join(os.tmpdir(), "resolveai-desk-browser-"));
let server, chrome, socket, cdp, origin, output = "", errors = "";
try {
  server = spawn(python, ["-u", "tests/desk_browser_server.py"], { cwd: root, windowsHide: true, stdio: ["pipe", "pipe", "pipe"] });
  server.stdout.on("data", chunk => { output += chunk; }); server.stderr.on("data", chunk => { errors += chunk; });
  await until(() => { for (const line of output.split("\n")) { try { origin = JSON.parse(line).url; if (origin) return true; } catch {} } if (server.exitCode !== null) throw new Error("Browser fixture stopped"); return false; }, "isolated server startup");
  chrome = spawn(browser, ["--headless=new", "--disable-gpu", "--disable-background-networking", "--no-first-run", "--no-default-browser-check", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--window-size=1440,1100", "about:blank"], { windowsHide: true, stdio: "ignore" });
  let debugPort;
  await until(async () => { debugPort = Number((await readFile(path.join(profile, "DevToolsActivePort"), "utf8")).split("\n")[0]); return debugPort; }, "Chrome startup");
  const pages = await (await fetch(`http://127.0.0.1:${debugPort}/json/list`)).json();
  socket = new WebSocket(pages.find(page => page.type === "page").webSocketDebuggerUrl);
  await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });
  let nextId = 0; const pending = new Map(), exceptions = [], generationRequests = [];
  cdp = (method, params = {}) => new Promise((resolve, reject) => { const id = ++nextId; pending.set(id, { resolve, reject }); socket.send(JSON.stringify({ id, method, params })); });
  socket.onmessage = event => {
    const message = JSON.parse(event.data);
    if (message.id) { const callback = pending.get(message.id); pending.delete(message.id); if (message.error) callback.reject(new Error(message.error.message)); else callback.resolve(message.result); }
    if (message.method === "Runtime.exceptionThrown") exceptions.push(message.params.exceptionDetails.text);
    if (message.method === "Network.requestWillBeSent" && message.params.request.method === "POST" && /\/analyses$/.test(message.params.request.url)) generationRequests.push(JSON.parse(message.params.request.postData));
  };
  const evaluate = async expression => { const result = await cdp("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true }); if (result.exceptionDetails) throw new Error(result.exceptionDetails.text); return result.result.value; };
  const click = expression => evaluate(`${expression}.click()`);
  const ready = () => until(() => evaluate("!state.busy"), "UI operation finished");
  await cdp("Page.enable"); await cdp("Runtime.enable"); await cdp("Network.enable");
  await cdp("Page.navigate", { url: `${origin}/desk` });
  await until(() => evaluate("document.querySelectorAll('.metric').length === 4"), "dashboard data"); await ready();
  assert.equal(generationRequests.length, 0, "Page load must not generate AI analysis");
  assert.match(await evaluate("document.getElementById('kpi-cards').textContent"), /Średni czas pracy—/);
  const screenshot = await cdp("Page.captureScreenshot", { format: "png", captureBeyondViewport: true });
  await writeFile(path.join(os.tmpdir(), "resolveai-desk-overview.png"), Buffer.from(screenshot.data, "base64"));
  await click("document.querySelector('[data-view=settings]')"); await ready();
  await evaluate("var f = document.getElementById('team-form'); f.elements.name.value = 'Zespół sieci'; f.elements.description.value = 'VPN i sieć'; f.requestSubmit()"); await ready();
  assert.match(await evaluate("document.getElementById('team-list').textContent"), /Zapisz zespół/);
  await evaluate("var f = document.getElementById('team-form'); f.elements.name.value = 'Digital Workplace'; f.requestSubmit()"); await ready();
  assert.equal(await evaluate("document.querySelector('#settings-form [name=automation_mock]').checked"), true);
  assert.equal(await evaluate("document.querySelector('#settings-form [name=automation_enabled]').checked"), false);
  await evaluate("var f = document.getElementById('settings-form'); f.elements.baseline_minutes.value = '20'; f.elements.hourly_cost_usd.value = '30'; f.requestSubmit()"); await ready();
  await click("document.querySelector('[data-view=knowledge]')"); await ready();
  await click("document.getElementById('new-document')"); await ready();
  await evaluate("var f = document.getElementById('document-form'); f.elements.title.value = 'VPN — procedura testowa'; f.elements.content.value = 'VPN błąd połączenia: zbierz komunikat i skontaktuj się z zespołem sieci.'; f.requestSubmit()"); await ready();
  assert.match(await evaluate("document.getElementById('knowledge-table').textContent"), /VPN — procedura testowa/);
  await evaluate("var f = document.getElementById('search-form'); f.elements.query.value = 'VPN'; f.requestSubmit()"); await ready();
  assert.match(await evaluate("document.getElementById('search-results').textContent"), /procedura testowa/);
  await click("document.querySelector('[data-view=tickets]')"); await ready();
  await click("document.getElementById('new-ticket')");
  await evaluate(`var f = document.getElementById('create-form'); f.elements.title.value = 'VPN test'; f.elements.description.value = '<img src=x onerror="window.__xss=true"> VPN błąd połączenia'; f.requestSubmit()`); await ready();
  assert.equal(await evaluate("document.getElementById('ticket-dialog').open"), true);
  assert.equal(await evaluate("document.querySelector('.ticket-description img') === null && window.__xss === undefined"), true);
  assert.equal(generationRequests.length, 0, "Creating a ticket must not trigger AI automatically");
  await evaluate("document.querySelector('#detail-content select[name=mode]').value = 'mock'");
  assert.equal(generationRequests.length, 0, "Mode changes must not trigger AI");
  await evaluate("const b = document.querySelector('#detail-content .mode-box button.primary'); b.click(); b.click()"); await ready();
  assert.equal(generationRequests.length, 1, "Double click must cause one analysis request"); assert.equal(generationRequests[0].mock, true);
  assert.match(await evaluate("document.getElementById('detail-content').textContent"), /cytowane/);
  await evaluate("document.querySelector('.review-note textarea').value = 'Zweryfikowano symulację'; Array.from(document.querySelectorAll('.analysis-card button')).find(b => b.textContent.includes('Zastosuj symulowany')).click()"); await ready();
  assert.match(await evaluate("document.getElementById('detail-content').textContent"), /Przyjęta/);
  await evaluate("Array.from(document.querySelectorAll('.detail-tabs button')).find(b=>b.textContent==='Obsługa').click()");
  await evaluate("var f = document.querySelector('#detail-content form[data-work-form]'); f.elements.note.value = 'Niezapisana korekta'; f.elements.note.dispatchEvent(new Event('input', {bubbles:true}))");
  await sleep(5500);
  assert.equal(await evaluate("document.querySelector('#detail-content form[data-work-form]').elements.note.value"), 'Niezapisana korekta', 'Background refresh must preserve pending edits');
  await evaluate("var f = document.querySelector('#detail-content form[data-work-form]'); f.elements.category.value = 'network'; Array.from(f.elements.categories.options).find(o => o.value === 'hardware').selected = true; f.elements.team_id.selectedIndex = 1; f.elements.supporting_team_ids.options[1].selected = true");
  await evaluate("var f = document.querySelector('#detail-content form[data-work-form]'); f.elements.status.value = 'resolved'; f.elements.add_handling_minutes.value = '5'; f.elements.note.value = 'Testowe rozwiązanie ręczne'; f.requestSubmit()"); await ready();
  assert.match(await evaluate("document.getElementById('detail-content').textContent"), /Obsługa zgłoszenia/);
  assert.deepEqual(await evaluate("Array.from(document.querySelector('#detail-content form[data-work-form]').elements.categories.selectedOptions, o => o.value)"), ['hardware']);
  assert.match(await evaluate("document.querySelector('#detail-content .mini-metrics').textContent"), /Wspierające: Digital Workplace/);
  const detailShot = await cdp("Page.captureScreenshot", { format: "png", captureBeyondViewport: true });
  await writeFile(path.join(os.tmpdir(), "resolveai-desk-ticket.png"), Buffer.from(detailShot.data, "base64"));
  await click("document.querySelector('[data-close=ticket-dialog]')"); await click("document.querySelector('[data-view=overview]')"); await ready();
  const data = await (await fetch(`${origin}/desk/api/overview`)).json();
  assert.equal(data.ai_cost_usd, 0); assert.equal(data.analyzed_tickets, 0); assert.equal(data.automation_percent, null); assert.equal(data.estimated_gross_savings_usd, 7.5); assert.equal(data.average_handling_minutes, 5);
  await cdp("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: false });
  assert.equal(await evaluate("document.documentElement.scrollWidth <= window.innerWidth"), true, "No mobile page overflow");
  assert.deepEqual(exceptions, [], "No uncaught browser errors");
  console.log("PASS: real Chrome — empty KPIs, teams, knowledge CRUD/search, ticket creation, click-only free AI, double-click guard, RAG citations, human approval, manual resolution/time, KPI formulas, safe text and mobile layout. No paid request sent.");
  console.log("Screenshots: temporary resolveai-desk-overview.png and resolveai-desk-ticket.png");
} catch (error) { if (errors) console.error(errors.slice(-3000)); throw error; }
finally {
  if (socket?.readyState === WebSocket.OPEN && cdp) await Promise.race([cdp("Browser.close").catch(() => {}), sleep(1500)]);
  socket?.close(); chrome?.kill();
  if (server && server.exitCode === null) { server.stdin.end("stop\n"); await until(() => server.exitCode !== null, "database fixture cleanup"); }
  assert.equal(path.dirname(path.resolve(profile)), path.resolve(os.tmpdir()));
  await rm(profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
}
