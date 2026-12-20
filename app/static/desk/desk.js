"use strict";
const $ = id => document.getElementById(id);
const state = { teams: [], settings: null, document: null, ticket: null, ticketOffset: 0, analysisOffset: 0, knowledgeOffset: 0, busy: false, detailDirty: false, createRequest: null, requests: new Map() };
const labels = { new: "Nowe", in_progress: "W obsłudze", resolved: "Rozwiązane", low: "Niski", medium: "Średni", high: "Wysoki", access: "Dostęp i uprawnienia", network: "Sieć", hardware: "Sprzęt", software: "Oprogramowanie", security: "Bezpieczeństwo", other: "Inne", pending: "Do oceny", accepted: "Przyjęta", rejected: "Odrzucona", auto_applied: "Automatyczny triage", stale: "Nieaktualna", unavailable: "Brak wyniku", running: "W toku", failed: "Błąd", completed: "Gotowa" };
const format = (value, digits = 1) => value == null ? "—" : Number(value).toLocaleString("pl-PL", { maximumFractionDigits: digits });
const usd = value => value == null ? "Brak wyceny" : `${format(value, 6)} USD`;
const date = value => value ? new Date(value).toLocaleString("pl-PL", { dateStyle: "short", timeStyle: "short" }) : "Brak danych historycznych";
function el(tag, attrs = {}, ...children) {
  const item = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key.startsWith("on")) item.addEventListener(key.slice(2), value);
    else if (key === "class") item.className = value;
    else if (key in item) item[key] = value;
    else item.setAttribute(key, value);
  }
  for (const child of children.flat()) if (child != null) item.append(child instanceof Node ? child : document.createTextNode(String(child)));
  return item;
}
const badge = (text, color = "neutral") => el("span", { class: `pill ${color}` }, labels[text] || text);
const miniMetrics = (...values) => el("div", { class: "mini-metrics" }, values.map(value => el("span", {}, value)));
const action = (text, callback, color = "secondary") => el("button", { type: "button", class: color, onclick: () => operate(callback) }, text);
function notice(text, error = false) {
  $("notice").hidden = false; $("notice").className = error ? "notice error" : "notice"; $("notice").textContent = text;
  const dialog = document.querySelector("dialog[open]");
  if (dialog) {
    let message = dialog.querySelector(".dialog-notice");
    if (!message) { message = el("div", { role: "status" }); dialog.querySelector(".dialog-header").after(message); }
    message.className = `dialog-notice notice${error ? " error" : ""}`; message.textContent = text;
  }
}
async function api(url, method = "GET", body, headers = {}) {
  const response = await fetch(url, { method, headers: { ...(body == null ? {} : { "Content-Type": "application/json" }), ...headers }, body: body == null ? undefined : JSON.stringify(body) });
  const data = response.status === 204 ? null : await response.json();
  if (!response.ok) throw new Error(typeof data?.detail === "string" ? data.detail : "Niepoprawne dane. Sprawdź formularz i odśwież widok.");
  return data;
}
async function operate(callback) {
  if (state.busy) return;
  state.busy = true;
  document.querySelectorAll("button").forEach(button => { button.disabled = true; });
  try { await callback(); } catch (error) { notice(error instanceof TypeError ? "Brak połączenia. Nie ponowiono zapytania. Odśwież dane przed kolejną decyzją." : error.message, true); }
  finally { state.busy = false; document.querySelectorAll("button").forEach(button => { button.disabled = button.dataset.locked === "true"; }); }
}
function table(container, headers, rows, empty) {
  $(container).replaceChildren(rows.length ? el("div", { class: "table-scroll" }, el("table", {}, el("thead", {}, el("tr", {}, headers.map(text => el("th", { scope: "col" }, text)))), el("tbody", {}, rows.map(row => el("tr", {}, row.map(cell => el("td", {}, cell))))))) : el("div", { class: "empty" }, empty));
}
function teamName(id) { return state.teams.find(team => team.id === id)?.name || "Nieprzypisane"; }
function selectField(name, title, values, value) {
  const select = el("select", { name }, values.map(([key, text]) => el("option", { value: key }, text)));
  select.value = value == null ? "" : String(value);
  return el("label", {}, title, select);
}
function multiField(name, title, values, selected) {
  return el("label", {}, title, el("select", { name, multiple: true, size: 4 }, values.map(([key, text]) => el("option", { value: key, selected: selected.map(String).includes(String(key)) }, text))), el("small", { class: "hint" }, "Wybierz wiele: Ctrl/Cmd + kliknięcie."));
}
const categoryOptions = ["access", "network", "hardware", "software", "security", "other"].map(key => [key, labels[key]]);
const teamOptions = () => [["", "Nieprzypisane"], ...state.teams.filter(team => team.active).map(team => [String(team.id), team.name])];

async function showView(name) {
  document.querySelectorAll(".view").forEach(view => { view.hidden = view.id !== `view-${name}`; });
  document.querySelectorAll(".nav").forEach(button => button.classList.toggle("active", button.dataset.view === name));
  $("breadcrumb").textContent = { overview: "Centrum operacyjne", tickets: "Zgłoszenia", analyses: "Analizy AI", knowledge: "Baza wiedzy", settings: "Ustawienia", sla: "Terminy SLA", analytics: "Analityka biznesowa", evaluation: "Ewaluacja AI i RAG" }[name];
  await (({ overview: loadOverview, tickets: loadTickets, analyses: loadAnalyses, knowledge: loadKnowledge, settings: loadSettings }[name]) || window.itsmViews[name])();
}
document.querySelectorAll("[data-view]").forEach(button => button.addEventListener("click", () => operate(() => showView(button.dataset.view))));
document.querySelectorAll("[data-close]").forEach(button => button.addEventListener("click", () => $(button.dataset.close).close()));
document.querySelectorAll("dialog").forEach(dialog => dialog.addEventListener("close", () => dialog.querySelector(".dialog-notice")?.remove()));
$("ticket-dialog").addEventListener("input", () => { state.detailDirty = true; });
$("ticket-dialog").addEventListener("change", () => { state.detailDirty = true; });

async function loadOverview() {
  const data = await api("/desk/api/overview");
  const cards = [
    ["Otwarte zgłoszenia", format((data.status_counts.new || 0) + (data.status_counts.in_progress || 0), 0), `${data.escalated} wymaga eskalacji · ${data.total_tickets} łącznie`],
    ["Automatyzacja triage", data.automation_percent == null ? "—" : `${format(data.automation_percent)}%`, `${data.auto_triaged_tickets} / ${data.analyzed_tickets} zgłoszeń analizowanych przez OpenAI`],
    ["Średni czas pracy", data.average_handling_minutes == null ? "—" : `${format(data.average_handling_minutes)} min`, `${data.tracked_resolved_tickets} rozwiązanych zgłoszeń z ewidencją czasu`],
    ["Szacowane oszczędności netto", data.estimated_net_savings_usd == null ? "—" : usd(data.estimated_net_savings_usd), "Scenariusz kosztowy · po kosztach / rezerwach AI"],
    ["Koszt AI z użycia tokenów", usd(data.ai_cost_usd), `${data.uncertain_cost_requests} żądań z nieznanym kosztem / rezerwacją`],
    ["Czas do rozwiązania", data.average_resolution_minutes == null ? "—" : `${format(data.average_resolution_minutes)} min`, "Czas kalendarzowy · bez brakujących dat"],
    ["Zaoszczędzony czas (szacunek)", data.estimated_saved_minutes == null ? "—" : `${format(data.estimated_saved_minutes)} min`, "Czas bazowy minus zarejestrowana praca"],
    ["Aktywne artykuły", format(data.knowledge_documents, 0), "Lokalny RAG · wyszukiwanie pełnotekstowe"],
  ];
  $("kpi-cards").replaceChildren(...cards.map(([title, value, note]) => el("article", { class: "metric" }, el("div", { class: "metric-label" }, title), el("div", { class: "metric-value" }, value), el("div", { class: "metric-note" }, note))));
  $("status-chart").replaceChildren(...["new", "in_progress", "resolved"].map(key => el("div", { class: "chart-row" }, labels[key], el("progress", { max: Math.max(data.total_tickets, 1), value: data.status_counts[key] || 0, "aria-label": labels[key] }), format(data.status_counts[key] || 0, 0))));
  $("budget-label").textContent = `${usd(data.daily_committed_usd)} / ${usd(data.daily_budget_usd)}`;
  $("budget-progress").value = data.daily_budget_usd > 0 ? Math.min(100, data.daily_committed_usd / data.daily_budget_usd * 100) : 0;
  $("operating-state").replaceChildren(el("div", { class: "state-row" }, "Płatne analizy", badge(data.live_enabled ? "Włączone" : "Wyłączone", data.live_enabled ? "blue" : "neutral")), el("div", { class: "state-row" }, "Automatyczny triage", badge(data.auto_route ? "Włączony" : "Decyzja konsultanta")), el("div", { class: "state-row" }, "Samodzielne zamknięcia przez AI", badge("0 · zawsze konsultant", "good")));
  $("kpi-notes").textContent = data.notes;
  $("operating-state").append(el("div", { class: "state-row" }, "n8n: nowe zgłoszenia", badge(data.automation_enabled ? (data.automation_mock ? "Automatycznie · MOCK" : "Automatycznie · OpenAI") : "Wyłączone", data.automation_enabled ? "blue" : "neutral")), el("div", { class: "state-row" }, "Zadania oczekujące / w toku", badge(String(data.automation_pending || 0))));
}
$("overview-refresh").onclick = () => operate(loadOverview);

async function loadTeams() { state.teams = await api("/desk/api/teams"); }
async function loadTickets() {
  const query = new URLSearchParams({ limit: 30, offset: state.ticketOffset });
  if ($("ticket-query").value) query.set("q", $("ticket-query").value);
  if ($("ticket-status").value) query.set("status", $("ticket-status").value);
  if ($("ticket-priority").value) query.set("priority", $("ticket-priority").value);
  if ($("only-escalated").checked) query.set("escalated", "true");
  const data = await api(`/desk/api/tickets?${query}`);
  table("ticket-table", ["Zgłoszenie / kategorie", "Status", "Priorytet", "Odpowiedzialność", "Analiza / n8n", "SLA", ""], data.items.map(ticket => [
    el("div", {}, action(`#${ticket.id} · ${ticket.title}`, () => openTicket(ticket.id), "text-button"), el("small", {}, date(ticket.created_at)), el("small", {}, (ticket.categories || [ticket.category]).map(key=>labels[key]).join(" · "))),
    badge(ticket.status, ticket.status === "resolved" ? "good" : "neutral"), badge(ticket.priority, ticket.priority === "high" ? "bad" : ticket.priority === "medium" ? "warn" : "neutral"),
    el("div", {}, teamName(ticket.team_id), (ticket.supporting_team_ids || []).length ? el("small", {}, "Wsparcie: " + ticket.supporting_team_ids.map(teamName).join(", ")) : null, ticket.escalated ? el("small", {}, badge("Eskalacja", "bad")) : null),
    el("div", {}, ticket.analysis ? badge(ticket.analysis.review === "pending" ? ticket.analysis.status === "completed" ? "pending" : ticket.analysis.status : ticket.analysis.review, "blue") : badge("Brak analizy"), ticket.analysis?.mock ? el("small", {}, "MOCK · bez kosztu") : null, ticket.automation ? el("small", {}, "n8n: " + (labels[ticket.automation.status] || ticket.automation.status)) : null),
    ticket.sla ? el("div", {}, badge(ticket.sla.response_breached || ticket.sla.resolution_breached ? "Po terminie" : "W terminie", ticket.sla.response_breached || ticket.sla.resolution_breached ? "bad" : "neutral"), el("small", {}, "Rozwiązanie: " + date(ticket.sla.resolution_due))) : "—",
    action("Otwórz →", () => openTicket(ticket.id), "text-button"),
  ]), "Brak zgłoszeń. Dodaj pierwsze zgłoszenie lub zmień filtry.");
  $("ticket-count").textContent = `${Math.min(state.ticketOffset + 1, data.total)}–${Math.min(state.ticketOffset + 30, data.total)} z ${data.total}`;
  $("tickets-prev").hidden = state.ticketOffset === 0; $("tickets-next").hidden = state.ticketOffset + 30 >= data.total;
}
$("filter-tickets").onclick = () => operate(async () => { state.ticketOffset = 0; await loadTickets(); });
$("tickets-prev").onclick = () => operate(async () => { state.ticketOffset = Math.max(0, state.ticketOffset - 30); await loadTickets(); });
$("tickets-next").onclick = () => operate(async () => { state.ticketOffset += 30; await loadTickets(); });
$("new-ticket").onclick = () => { state.createRequest = null; $("create-form").reset(); $("create-dialog").showModal(); };
$("create-form").onsubmit = event => { event.preventDefault(); operate(async () => { const form = event.target.elements; const body = { title: form.title.value, description: form.description.value }; const serialized = JSON.stringify(body); if (!state.createRequest || state.createRequest.body !== serialized) state.createRequest = { body: serialized, id: crypto.randomUUID() }; const ticket = await api("/tickets", "POST", body, { "Idempotency-Key": state.createRequest.id }); state.createRequest = null; $("create-dialog").close(); state.ticketOffset = 0; await loadTickets(); await openTicket(ticket.id); }); };

async function openTicket(id, background = false) {
  await loadTeams();
  const data = await api(`/desk/api/tickets/${id}`);
  if (background && (state.detailDirty || !$('ticket-dialog').open || state.ticket?.id !== id)) return;
  state.ticket = data.ticket;
  const ticket = data.ticket;
  state.detailDirty = false;
  $("detail-id").textContent = `ZGŁOSZENIE #${id} · WERSJA ${ticket.revision}`;
  $("detail-title").textContent = ticket.title;
  const panel = $("detail-content");
  const mode = selectField("mode", "Tryb analizy", [["mock", "Mock · bez opłat"], ["openai", "OpenAI · płatne wywołanie"]], "mock");
  const generate = action("Analizuj zgłoszenie", async () => {
    const mock = mode.querySelector("select").value === "mock";
    const key = `${ticket.id}:${ticket.revision}:${mock}`;
    const requestId = state.requests.get(key) || crypto.randomUUID(); state.requests.set(key, requestId);
    const result = await api(`/desk/api/tickets/${id}/analyses`, "POST", { request_id: requestId, expected_revision: ticket.revision, mock });
    if (result.status !== "running") state.requests.delete(key);
    await openTicket(id);
    notice(result.status === "failed" ? result.error : result.status === "running" ? "Analiza nadal trwa. Odśwież szczegóły. Żądanie nie zostało powtórzone." : "Analiza zapisana. Sprawdź źródła i rekomendację.", result.status === "failed");
  }, "primary");
  const jobs = data.automation || [];
  const queued = jobs.some(job => !["done", "escalated", "cancelled"].includes(job.status));
  if (queued) { generate.dataset.locked = "true"; generate.disabled = true; generate.textContent = "Analiza w kolejce n8n"; }
  panel.replaceChildren(el("div", { class: "analysis-meta" }, badge(ticket.status), badge(ticket.priority, ticket.priority === "high" ? "bad" : "neutral"), ...(ticket.categories || [ticket.category]).map(category => badge(labels[category], "blue")), ticket.escalated ? badge("Eskalacja", "bad") : null), el("p", { class: "ticket-description" }, ticket.description), miniMetrics( `Utworzono: ${date(ticket.created_at)}`, `Czas pracy: ${format(ticket.handling_minutes)} min`, `Główny: ${teamName(ticket.primary_team_id)}`, `Wspierające: ${(ticket.supporting_team_ids || []).map(teamName).join(", ") || "—"}`), el("div", { class: "mode-box" }, mode, el("p", { class: "hint" }, queued ? "n8n automatycznie analizuje nowe zgłoszenie. Nie klikaj Analizuj. Widok odświeża się co 5 sekund, dopóki nie edytujesz formularza." : "Analiza ręczna wymaga kliknięcia. Po włączeniu automatyzacji nowe zgłoszenia obsługuje n8n. OpenAI otrzymuje opis i maks. 3 fragmenty wiedzy. Mock jest bezpłatny."), el("div", { class: "actions" }, generate, action("↻ Odśwież", () => openTicket(id)))));
  if (data.sla) panel.append(el("section", {class:"detail-section"},el("h3",{},"Terminy SLA"),miniMetrics(`Reakcja do: ${date(data.sla.response_due)}`,`Rozwiązanie do: ${date(data.sla.resolution_due)}`,`Pierwsza odpowiedź: ${date(data.sla.first_response_at)}`),badge(data.sla.response_breached || data.sla.resolution_breached ? "Przekroczenie SLA" : "Terminy monitorowane",data.sla.response_breached || data.sla.resolution_breached ? "bad" : "neutral")));
  if (jobs.length) panel.append(el("section", { class: "detail-section" }, el("h3", {}, "Workflow n8n"), jobs.map(job => el("div", { class: "audit-entry" }, badge(job.status), ` ${job.mock ? "MOCK" : "OPENAI"} · próby odbioru: ${job.attempts}`, job.error ? el("p", {}, job.error) : null))));
  const analyses = el("section", { class: "detail-section" }, el("h3", {}, "Analizy i decyzje"));
  if (!data.analyses.length) analyses.append(el("p", { class: "hint" }, "Brak analiz. Zgłoszenie możesz obsłużyć ręcznie poniżej."));
  for (const analysis of data.analyses) analyses.append(analysisCard(analysis, ticket));
  panel.append(analyses, manualForm(ticket));
  panel.append(el("section", { class: "detail-section" }, el("h3", {}, "Historia operacyjna"), data.audit.map(entry => el("div", { class: "audit-entry" }, el("strong", {}, entry.action), el("small", {}, ` · ${entry.actor} · ${date(entry.created_at)}`), el("p", {}, JSON.stringify(entry.details))))));
  if (!$("ticket-dialog").open) $("ticket-dialog").showModal();
}
function analysisCard(analysis, ticket) {
  const result = analysis.result;
  const card = el("article", { class: "analysis-card" }, el("div", { class: "analysis-meta" }, badge(analysis.mock ? "MOCK" : "OPENAI", analysis.mock ? "neutral" : "blue"), badge(analysis.status, analysis.status === "failed" ? "bad" : "good"), badge(analysis.review), el("small", { class: "muted" }, date(analysis.created_at))));
  if (analysis.error) card.append(el("p", { class: "hint" }, analysis.error));
  if (analysis.status === "running") card.append(el("p", { class: "hint" }, "W toku lub przerwane przez restart. Nie ponawiaj z nowym identyfikatorem, zanim nie zweryfikujesz rozliczenia. Rezerwacja nadal chroni budżet."));
  if (result) {
    card.append(el("h3", {}, result.summary), el("div", { class: "analysis-meta" }, ...(result.categories || [result.category]).map(category => badge(labels[category], "blue")), badge(result.priority), badge(`Główny: ${teamName(result.primary_team_id ?? result.team_id)}`), ...(result.supporting_team_ids || []).map(id => badge(`Wsparcie: ${teamName(id)}`)), badge(`Pewność: ${format(result.confidence * 100)}%`), result.requires_human ? badge("Wymaga konsultanta", "warn") : null), el("p", {}, result.reason), el("h3", {}, "Propozycja odpowiedzi · szkic"), el("div", { class: "answer" }, result.proposed_response || "Brak propozycji."));
    card.append(el("h3", { class: "detail-section" }, "Źródła przekazane do modelu"));
    if (!analysis.sources.length) card.append(el("p", { class: "hint" }, "Brak pasujących źródeł. Zweryfikuj diagnozę i uzupełnij bazę wiedzy."));
    for (const source of analysis.sources) card.append(el("div", { class: "source" }, el("strong", {}, `[${source.chunk_id}] ${source.title} · v${source.version}${result.citations.includes(source.chunk_id) ? " · cytowane" : ""}`), el("p", {}, source.excerpt)));
    if (analysis.review === "pending") {
      const note = el("textarea", { rows: 2, maxLength: 2000, placeholder: "Uzasadnienie decyzji konsultanta", required: true });
      const review = decision => async () => { if (!note.reportValidity()) return; await api(`/desk/api/analyses/${analysis.id}/review`, "POST", { decision, expected_revision: ticket.revision, note: note.value }); await openTicket(ticket.id); notice("Decyzja zapisana w historii."); };
      card.append(el("label", { class: "review-note" }, "Komentarz do decyzji", note), el("div", { class: "actions" }, action(analysis.mock ? "Zastosuj symulowany triage" : "Zatwierdź i zastosuj triage", review("accept"), "primary"), action("Odrzuć rekomendację", review("reject"), "danger")), el("p", { class: "hint" }, "Zatwierdzenie zmienia kategorię, priorytet i zespół. Nie zamyka zgłoszenia ani nie wysyła szkicu. Eskalację można zakończyć ręcznie."));
    }
  }
  const metrics = analysis.metrics || {};
  card.append(miniMetrics( `Model: ${metrics.model || "—"}`, `Czas AI: ${metrics.elapsed_ms == null ? "—" : format(metrics.elapsed_ms / 1000, 2) + " s"}`, `Tokeny: ${metrics.input_tokens ?? "—"} wej. / ${metrics.output_tokens ?? "—"} wyj.`, `Koszt: ${usd(analysis.cost_usd)}`, `Rezerwacja: ${usd(analysis.reserved_usd)}`));
  return card;
}
function manualForm(ticket) {
  const form = el("form", { class: "detail-section" }, el("h3", {}, "Ręczna obsługa i eskalacja"));
  form.append(el("div", { class: "form-grid" }, selectField("category", "Kategoria", categoryOptions, ticket.category), selectField("team_id", "Zespół", teamOptions(), ticket.team_id), selectField("status", "Status", ["new", "in_progress", "resolved"].map(key => [key, labels[key]]), ticket.status), selectField("priority", "Priorytet", ["low", "medium", "high"].map(key => [key, labels[key]]), ticket.priority)), el("label", { class: "check" }, el("input", { type: "checkbox", name: "escalated", checked: ticket.escalated }), "Eskalacja do konsultanta / specjalisty"), el("label", {}, "Powód eskalacji", el("input", { name: "escalation_reason", value: ticket.escalation_reason, maxLength: 2000 })), el("label", {}, "Dodaj czas pracy (minuty)", el("input", { name: "add_handling_minutes", type: "number", min: 0, max: 480, step: 0.1, value: 0, required: true })), el("label", {}, "Notatka konsultanta", el("textarea", { name: "note", required: true, rows: 2, maxLength: 2000 })), el("button", { class: "primary" }, "Zapisz obsługę zgłoszenia"));
  form.querySelector(".form-grid").append(multiField("categories", "Pozostałe kategorie", categoryOptions, (ticket.categories || []).filter(category => category !== ticket.category)), multiField("supporting_team_ids", "Zespoły wspierające", teamOptions().filter(([key]) => key), ticket.supporting_team_ids || []));
  form.elements.team_id.parentElement.firstChild.textContent = "Główny zespół odpowiedzialny";
  form.elements.category.parentElement.firstChild.textContent = "Kategoria główna";
  form.querySelector('button').before(el('label',{class:'check'},el('input',{type:'checkbox',name:'record_response'}),' Rejestruję pierwszą odpowiedź konsultanta (SLA)'));
  form.onsubmit = event => { event.preventDefault(); operate(async () => { const f = form.elements; const primary = f.team_id.value ? Number(f.team_id.value) : null; const support = Array.from(f.supporting_team_ids.selectedOptions, option => Number(option.value)); if (support.includes(primary)) throw new Error("Główny zespół nie może być jednocześnie wspierającym."); await api(`/desk/api/tickets/${ticket.id}/work`, "PATCH", { expected_revision: ticket.revision, category: f.category.value, categories: [f.category.value, ...Array.from(f.categories.selectedOptions, option => option.value).filter(value => value !== f.category.value)], primary_team_id: primary, supporting_team_ids: support, status: f.status.value, priority: f.priority.value, escalated: f.escalated.checked, escalation_reason: f.escalation_reason.value, add_handling_minutes: Number(f.add_handling_minutes.value), note: f.note.value, record_response: f.record_response.checked }); await openTicket(ticket.id); notice("Zapisano ręczną obsługę i czas pracy."); }); };
  return form;
}

async function loadAnalyses() {
  const data = await api(`/desk/api/analyses?offset=${state.analysisOffset}&limit=30`);
  table("analysis-table", ["Zgłoszenie / czas", "Tryb", "Wynik", "Decyzja", "Model / tokeny", "Koszt / rezerwacja"], data.items.map(row => [el("div", {}, row.ticket_id ? action(`#${row.ticket_id}`, () => openTicket(row.ticket_id), "text-button") : "Zgłoszenie usunięte", el("small", {}, date(row.created_at))), badge(row.mock ? "MOCK" : "OPENAI", row.mock ? "neutral" : "blue"), badge(row.status, row.status === "failed" ? "bad" : "neutral"), badge(row.review), el("div", {}, row.metrics.model || "—", el("small", {}, `${row.metrics.total_tokens ?? "—"} tokenów`)), el("div", {}, usd(row.cost_usd), el("small", {}, `Rezerwa: ${usd(row.reserved_usd)}`))]), "Brak analiz. Uruchom analizę z poziomu zgłoszenia.");
  $("analysis-count").textContent = `${Math.min(state.analysisOffset + 1, data.total)}–${Math.min(state.analysisOffset + 30, data.total)} z ${data.total}`;
  $("analyses-prev").hidden = state.analysisOffset === 0; $("analyses-next").hidden = state.analysisOffset + 30 >= data.total;
}
$("analyses-refresh").onclick = () => operate(loadAnalyses);
$("analyses-prev").onclick = () => operate(async () => { state.analysisOffset = Math.max(0, state.analysisOffset - 30); await loadAnalyses(); });
$("analyses-next").onclick = () => operate(async () => { state.analysisOffset += 30; await loadAnalyses(); });

async function loadKnowledge() {
  const data = await api(`/desk/api/knowledge?${new URLSearchParams({ q: $("knowledge-query").value, limit: 30, offset: state.knowledgeOffset })}`);
  table("knowledge-table", ["Artykuł", "Stan", "Wersja", "Aktualizacja", ""], data.items.map(row => [action(row.title, () => editDocument(row.id), "text-button"), badge(row.active ? "Aktywny" : "Archiwalny", row.active ? "good" : "neutral"), `v${row.version}`, date(row.updated_at), action("Edytuj →", () => editDocument(row.id), "text-button")]), "Baza wiedzy jest pusta. Dodaj zatwierdzony artykuł, aby AI mogło oprzeć odpowiedź na źródłach.");
  $("knowledge-count").textContent = `${Math.min(state.knowledgeOffset + 1, data.total)}–${Math.min(state.knowledgeOffset + 30, data.total)} z ${data.total}`;
  $("knowledge-prev").hidden = state.knowledgeOffset === 0; $("knowledge-next").hidden = state.knowledgeOffset + 30 >= data.total;
}
$("knowledge-filter").onclick = () => operate(async () => { state.knowledgeOffset = 0; await loadKnowledge(); });
$("knowledge-prev").onclick = () => operate(async () => { state.knowledgeOffset = Math.max(0, state.knowledgeOffset - 30); await loadKnowledge(); });
$("knowledge-next").onclick = () => operate(async () => { state.knowledgeOffset += 30; await loadKnowledge(); });
async function editDocument(id) {
  const form = $("document-form"); form.reset(); state.document = id ? await api(`/desk/api/knowledge/${id}`) : null;
  if (state.document) { form.elements.title.value = state.document.title; form.elements.content.value = state.document.content; form.elements.active.checked = state.document.active; if (form.elements.employee_visible) form.elements.employee_visible.checked = state.document.employee_visible; }
  $("delete-document").hidden = !id; $("document-dialog").showModal();
}
$("new-document").onclick = () => operate(() => editDocument(null));
$("document-form").onsubmit = event => { event.preventDefault(); operate(async () => { const f = event.target.elements; const body = { title: f.title.value, content: f.content.value, active: f.active.checked, employee_visible: f.employee_visible.checked }; if (state.document) body.version = state.document.version; await api(state.document ? `/desk/api/knowledge/${state.document.id}` : "/desk/api/knowledge", state.document ? "PUT" : "POST", body); $("document-dialog").close(); await loadKnowledge(); notice("Zapisano artykuł i zaktualizowano indeks RAG."); }); };
$("delete-document").onclick = () => { if (!confirm("Usunąć artykuł? Zapisane analizy zachowają historyczne fragmenty źródeł.")) return; operate(async () => { await api(`/desk/api/knowledge/${state.document.id}`, "DELETE"); $("document-dialog").close(); await loadKnowledge(); }); };
$("search-form").onsubmit = event => { event.preventDefault(); operate(async () => { const sources = await api(`/desk/api/search?${new URLSearchParams({ q: event.target.elements.query.value })}`); $("search-results").replaceChildren(...(sources.length ? sources.map(source => el("div", { class: "source" }, el("strong", {}, `${source.title} · v${source.version}`), el("p", {}, source.excerpt))) : [el("p", { class: "hint" }, "Brak dopasowań. Użyj słów występujących w artykułach.")])); }); };

async function loadSettings() {
  state.settings = await api("/desk/api/settings"); await loadTeams();
  const f = $("settings-form").elements;
  for (const [name, value] of Object.entries(state.settings)) if (name !== "revision" && f[name]) { if (typeof value === "boolean") f[name].checked = value; else f[name].value = value; }
  $("settings-revision").textContent = `Wersja ${state.settings.revision}`;
  $("team-list").replaceChildren(...state.teams.map(team => {
    const form = el("form", { class: "team-editor" }, el("div", { class: "form-grid" }, el("label", {}, "Nazwa", el("input", { name: "name", required: true, maxLength: 100, value: team.name })), el("label", {}, "Zakres odpowiedzialności", el("input", { name: "description", maxLength: 2000, value: team.description }))), el("label", { class: "check" }, el("input", { name: "active", type: "checkbox", checked: team.active }), "Aktywny"), el("button", { class: "secondary" }, "Zapisz zespół"));
    form.onsubmit = event => { event.preventDefault(); operate(async () => { await api(`/desk/api/teams/${team.id}`, "PUT", { name: form.elements.name.value, description: form.elements.description.value, active: form.elements.active.checked }); await loadSettings(); notice("Zapisano zespół."); }); }; return form;
  }));
}
$("settings-form").onsubmit = event => { event.preventDefault(); operate(async () => { const f = event.target.elements; const body = { revision: state.settings.revision }; for (const [key, old] of Object.entries(state.settings)) if (key !== "revision") body[key] = !f[key] ? old : typeof old === "boolean" ? f[key].checked : typeof old === "number" ? Number(f[key].value) : f[key].value; state.settings = await api("/desk/api/settings", "PUT", body); await loadSettings(); notice("Zapisano ustawienia. Wcześniejsze analizy wymagają ponownego sprawdzenia aktualności."); }); };
$("team-form").onsubmit = event => { event.preventDefault(); operate(async () => { await api("/desk/api/teams", "POST", { name: event.target.elements.name.value, description: event.target.elements.description.value, active: true }); event.target.reset(); await loadSettings(); notice("Dodano zespół."); }); };
operate(async () => { await loadTeams(); await loadOverview(); });
setInterval(() => {
  if (state.busy || document.hidden) return;
  if ($("ticket-dialog").open) {
    if (!state.detailDirty && state.ticket) operate(() => openTicket(state.ticket.id, true));
  } else if (!document.querySelector("dialog[open]")) {
    if (!$("view-tickets").hidden) operate(loadTickets);
    else if (!$("view-overview").hidden) operate(loadOverview);
  }
}, 5000);
