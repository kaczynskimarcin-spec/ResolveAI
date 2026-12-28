"use strict";
const $ = id => document.getElementById(id);
const state = { teams: [], settings: null, document: null, ticket: null, ticketOffset: 0, analysisOffset: 0, knowledgeOffset: 0, busy: false, detailDirty: false, createRequest: null, requests: new Map() };
state.filters = {};
state.view = 'overview';
state.polling = false;
state.epoch = 0;
state.technical = false;
try { state.technical = sessionStorage.getItem('resolveai-technical') === 'true'; } catch {}
document.body.classList.toggle('technical-mode', state.technical);
const formBaselines = new WeakMap();
const signature = form => JSON.stringify(Array.from(new FormData(form).entries()));
function trackForm(form) { form.dataset.unsaved = 'true'; formBaselines.set(form, signature(form)); }
function isDirty(form) { return formBaselines.has(form) && signature(form) !== formBaselines.get(form); }
function discardChanges(scope=document,ignore=[]) {
  const dirty=Array.from(scope.querySelectorAll('form[data-unsaved]')).filter(form=>!ignore.includes(form)&&!(form.closest('dialog')&&!form.closest('dialog').open)&&!form.closest('.view[hidden]')&&isDirty(form));
  if(!dirty.length)return true;
  if(!confirm('Masz niezapisane zmiany. Opuścić formularz i je odrzucić?'))return false;
  dirty.forEach(form=>formBaselines.delete(form));return true;
}
window.addEventListener('beforeunload',event=>{if(Array.from(document.querySelectorAll('form[data-unsaved]')).some(isDirty)){event.preventDefault();event.returnValue='';}});
const labels = { new: "Nowe", in_progress: "W obsłudze", resolved: "Rozwiązane", low: "Niski", medium: "Średni", high: "Wysoki", access: "Dostęp i uprawnienia", network: "Sieć", hardware: "Sprzęt", software: "Oprogramowanie", security: "Bezpieczeństwo", other: "Inne", pending: "Do oceny", accepted: "Przyjęta", rejected: "Odrzucona", auto_applied: "Klasyfikacja automatyczna", stale: "Nieaktualna", unavailable: "Brak wyniku", running: "W toku", failed: "Błąd", completed: "Gotowa" };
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
  $("notice").hidden = false; $("notice").className = error ? "notice error" : "notice";
  $("notice").setAttribute('role',error?'alert':'status');
  $("notice").replaceChildren(el('span',{},text),el('button',{type:'button',class:'dismiss-notice','aria-label':'Zamknij komunikat',onclick:()=>{$('notice').hidden=true;}},'×'));
  const dialog = document.querySelector("dialog[open]");
  if (dialog) {
    let message = dialog.querySelector(".dialog-notice");
    if (!message) { message = el("div", { role: "status" }); dialog.querySelector(".dialog-header").after(message); }
    message.className = `dialog-notice notice${error ? " error" : ""}`; message.textContent = text;
  }
}
async function api(url, method = "GET", body, headers = {}) {
  if(state.busy) $('app-progress').textContent=method==='GET'?'Ładowanie danych…':'Zapisywanie zmian…';
  const response = await fetch(url, { method, headers: { ...(body == null ? {} : { "Content-Type": "application/json" }), ...headers }, body: body == null ? undefined : JSON.stringify(body) });
  let data=null;
  if(response.status!==204){try{data=await response.json();}catch{throw new Error('Serwer nie zwrócił poprawnej odpowiedzi. Zmiany w formularzu zachowano.');}}
  if (!response.ok) {
    const fields={system_prompt:'Instrukcje organizacji',max_output_tokens:'Limit tokenów',baseline_minutes:'Bazowy czas obsługi',daily_budget_usd:'Budżet dzienny',request_cap_usd:'Limit kosztu żądania',confidence_threshold:'Próg pewności',hourly_cost_usd:'Koszt godziny',title:'Tytuł',description:'Opis',note:'Notatka',name:'Nazwa',content:'Treść',escalation_reason:'Powód eskalacji',resolution_minutes:'Czas rozwiązania',response_minutes:'Czas reakcji'};
    let message=typeof data?.detail==='string'?data.detail:Array.isArray(data?.detail)?'Sprawdź pola: '+[...new Set(data.detail.map(item=>fields[item.loc?.at(-1)]||item.loc?.at(-1)||'formularz'))].join(', ')+'.':'Nie udało się wykonać operacji.';
    if(response.status===409)message+=' Zachowano edycję. Odśwież dane przed ponownym zapisem.';
    if(response.status===503)message='Usługa jest chwilowo niedostępna. Zachowano formularz. Spróbuj ponownie później.';
    throw new Error(message);
  }
  return data;
}
async function operate(callback, {background=false}={}) {
  if (state.busy || background&&state.polling) return;
  if(background)state.polling=true;else{state.busy=true;state.epoch++;}
  const buttons=background?[]:Array.from(document.querySelectorAll('button'),button=>[button,button.disabled]);
  const forms=background?[]:Array.from(document.querySelectorAll('form'),form=>[form,form.inert]);
  buttons.forEach(([button])=>{button.disabled=true;});
  forms.forEach(([form])=>{form.inert=true;});
  if(!background){$('app-progress').hidden=false;document.querySelector('.content').setAttribute('aria-busy','true');}
  try { await callback(); } catch (error) { notice(error instanceof TypeError ? "Brak połączenia. Nie ponowiono zapytania. Odśwież dane przed kolejną decyzją." : error.message, true); }
  finally {
    if(background){state.polling=false;return;}
    state.busy=false;
    buttons.forEach(([button,disabled])=>{if(button.isConnected)button.disabled=button.dataset.locked==='true'||disabled;});
    forms.forEach(([form,inert])=>{if(form.isConnected)form.inert=inert;});
    $('app-progress').hidden=true;document.querySelector('.content').setAttribute('aria-busy','false');
    $('updated-at').textContent='Aktualizacja '+new Date().toLocaleTimeString('pl-PL',{hour:'2-digit',minute:'2-digit'});
  }
}
function table(container, headers, rows, empty) {
  $(container).replaceChildren(rows.length ? el("div", { class: "table-scroll" }, el("table", {}, el("thead", {}, el("tr", {}, headers.map(text => el("th", { scope: "col" }, text)))), el("tbody", {}, rows.map(row => el("tr", {}, row.map(cell => el("td", {}, cell))))))) : el("div", { class: "empty" }, empty));
}
function teamName(id) { return state.teams.find(team => team.id === id)?.name || "Nieprzypisane"; }
function teamChoices(selected=[]) { return state.teams.filter(team=>team.active||selected.includes(team.id)).map(team=>[String(team.id),team.name+(team.active?'':' (nieaktywny)')]); }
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
  const loaders={overview:loadOverview,tickets:loadTickets,analyses:loadAnalyses,knowledge:loadKnowledge,settings:loadSettings,...window.itsmViews};
  if(!loaders[name])name='overview';if(window.resolveai?.environment==='pilot'&&window.resolveai.role!=='admin'&&['settings','evaluation'].includes(name))name='overview';
  if(name==='evaluation'&&!state.technical)name='settings';
  if(!discardChanges()){history.replaceState(null,'','#'+state.view);return;}
  const group=['tickets','analyses','sla'].includes(name)?'tickets':name==='evaluation'?'settings':name;
  document.querySelectorAll(".view").forEach(view => { view.hidden = view.id !== `view-${name}`; });
  document.querySelectorAll('.sidebar .nav').forEach(button=>{button.classList.toggle('active',button.dataset.view===group);button.setAttribute('aria-current',button.dataset.view===group?'page':'false');});
  if(matchMedia('(max-width:760px)').matches)document.querySelector('.sidebar .nav.active')?.scrollIntoView({block:'nearest',inline:'nearest'});
  $('ticket-tabs').hidden=group!=='tickets';$('settings-tabs').hidden=group!=='settings';
  document.querySelectorAll('.section-tabs button').forEach(button=>button.setAttribute('aria-pressed',String(button.dataset.view===name)));
  state.view=name;if(location.hash!=='#'+name){if(location.hash)history.pushState(null,'','#'+name);else history.replaceState(null,'','#'+name);}
  $('notice').hidden=true;
  $("breadcrumb").textContent = { overview: "Przegląd", tickets: "Zgłoszenia", analyses: "Analizy AI", knowledge: "Baza wiedzy", settings: "Ustawienia", sla: "Terminy SLA", analytics: "Raporty", evaluation: "Narzędzia techniczne" }[name];
  await loaders[name]();
  const heading=document.querySelector('#view-'+name+' h1');
  heading?.setAttribute('tabindex','-1');heading?.focus({preventScroll:true});
}
document.querySelectorAll("[data-view]").forEach(button => button.addEventListener("click", () => operate(() => showView(button.dataset.view))));
document.querySelector('.skip-link').addEventListener('click',event=>{event.preventDefault();$('workspace-main').focus();});
document.querySelectorAll('[data-close]').forEach(button=>button.addEventListener('click',()=>{const dialog=$(button.dataset.close);if(discardChanges(dialog)){dialog.querySelectorAll('form').forEach(form=>formBaselines.delete(form));dialog.close();}}));
document.querySelectorAll('dialog').forEach(dialog=>dialog.addEventListener('cancel',event=>{if(!discardChanges(dialog))event.preventDefault();else dialog.querySelectorAll('form').forEach(form=>formBaselines.delete(form));}));
document.querySelectorAll("dialog").forEach(dialog => dialog.addEventListener("close", () => dialog.querySelector(".dialog-notice")?.remove()));
$("ticket-dialog").addEventListener("input", () => { state.detailDirty = true; });
$("ticket-dialog").addEventListener("change", () => { state.detailDirty = true; });

async function loadOverview(background=false) {
  const epoch=state.epoch;
  const data = await api("/desk/api/overview");
  if(background&&(state.busy||state.view!=='overview'||epoch!==state.epoch))return;
  const cards = [
    ["Otwarte zgłoszenia", format((data.status_counts.new || 0) + (data.status_counts.in_progress || 0), 0), `${data.escalated} wymaga eskalacji · ${data.total_tickets} łącznie`],
    ["Eskalacje", format(data.escalated,0), 'Zgłoszenia wymagające konsultanta lub specjalisty'],
    ["Średni czas pracy", data.average_handling_minutes == null ? "—" : `${format(data.average_handling_minutes)} min`, `${data.tracked_resolved_tickets} rozwiązanych zgłoszeń z ewidencją czasu`],
    ["Aktywne artykuły", format(data.knowledge_documents, 0), "Zatwierdzone materiały do obsługi zgłoszeń"],
  ];
  $("kpi-cards").replaceChildren(...cards.map(([title, value, note]) => el("article", { class: "metric" }, el("div", { class: "metric-label" }, title), el("div", { class: "metric-value" }, value), el("div", { class: "metric-note" }, note))));
  $("status-chart").replaceChildren(...["new", "in_progress", "resolved"].map(key => el("div", { class: "chart-row" }, labels[key], el("progress", { max: Math.max(data.total_tickets, 1), value: data.status_counts[key] || 0, "aria-label": labels[key] }), format(data.status_counts[key] || 0, 0))));
  $("budget-label").textContent = data.live_enabled?`${usd(data.daily_committed_usd)} / ${usd(data.daily_budget_usd)}`:'Płatne analizy wyłączone';
  $("budget-progress").value = data.daily_budget_usd > 0 ? Math.min(100, data.daily_committed_usd / data.daily_budget_usd * 100) : 0;
  $("operating-state").replaceChildren(el("div", { class: "state-row" }, "Płatne analizy", badge(data.live_enabled ? "Włączone" : "Wyłączone", data.live_enabled ? "blue" : "neutral")), el("div", { class: "state-row" }, "Automatyczny triage", badge(data.auto_route ? "Włączony" : "Decyzja konsultanta")), el("div", { class: "state-row" }, "Potwierdzenie rozwiązania", badge("Pracownik lub konsultant")));
  $("kpi-notes").textContent = data.notes;if(data.environment==="pilot")await renderOperationalOverview(data,epoch);
  $("operating-state").append(el("div", { class: "state-row" }, "Analiza nowych zgłoszeń", badge(data.automation_enabled ? (data.automation_mock ? "Automatycznie · MOCK" : "Automatycznie · OpenAI") : "Wyłączone", data.automation_enabled ? "blue" : "neutral")), el("div", { class: "state-row" }, "Zadania oczekujące / w toku", badge(String(data.automation_pending || 0))));
}
$("overview-refresh").onclick = () => operate(loadOverview);

async function loadTeams() { const epoch=state.epoch;const teams=await api("/desk/api/teams");if(epoch===state.epoch)state.teams=teams; }
async function loadTickets(background=false) {
  const epoch=state.epoch;
  const query = new URLSearchParams({ limit: 30, offset: state.ticketOffset });
  for(const [key,value] of Object.entries(state.filters))if(value)query.set(key,value);
  const data = await api(`/desk/api/tickets?${query}`);
  if(background&&(state.busy||state.view!=='tickets'||epoch!==state.epoch))return;
  if(state.ticketOffset&&state.ticketOffset>=data.total){state.ticketOffset=Math.max(0,Math.floor((data.total-1)/30)*30);return loadTickets();}
  table("ticket-table", ["Zgłoszenie / kategorie", "Status", "Priorytet", "Odpowiedzialność", "Rekomendacja", "SLA", ""], data.items.map(ticket => [
    el("div", {}, action(`#${ticket.id} · ${ticket.title}`, () => openTicket(ticket.id), "text-button"), el("small", {}, date(ticket.created_at)), el("small", {}, (ticket.categories || [ticket.category]).map(key=>labels[key]).join(" · "))),
    badge(ticket.status, ticket.status === "resolved" ? "good" : "neutral"), badge(ticket.priority, ticket.priority === "high" ? "bad" : ticket.priority === "medium" ? "warn" : "neutral"),
    el("div", {}, teamName(ticket.team_id), (ticket.supporting_team_ids || []).length ? el("small", {}, "Wsparcie: " + ticket.supporting_team_ids.map(teamName).join(", ")) : null, ticket.escalated ? el("small", {}, badge("Eskalacja", "bad")) : null),
    el("div", {}, ticket.analysis ? badge(ticket.analysis.review === "pending" ? ticket.analysis.status === "completed" ? "pending" : ticket.analysis.status : ticket.analysis.review, "blue") : badge("Brak analizy"), ticket.analysis?.mock ? el("small", {}, "MOCK · bez kosztu") : null, ticket.automation ? el("small", {}, "Automatyzacja: " + (labels[ticket.automation.status] || ticket.automation.status)) : null),
    ticket.sla ? el("div", {}, badge(ticket.sla.response_breached || ticket.sla.resolution_breached ? "Po terminie" : "W terminie", ticket.sla.response_breached || ticket.sla.resolution_breached ? "bad" : "neutral"), el("small", {}, "Rozwiązanie: " + date(ticket.sla.resolution_due))) : "—",
    action("Otwórz →", () => openTicket(ticket.id), "text-button"),
  ]), "Brak zgłoszeń. Dodaj pierwsze zgłoszenie lub zmień filtry.");
  $("ticket-count").textContent = `${Math.min(state.ticketOffset + 1, data.total)}–${Math.min(state.ticketOffset + 30, data.total)} z ${data.total}`;
  $("tickets-prev").hidden = state.ticketOffset === 0; $("tickets-next").hidden = state.ticketOffset + 30 >= data.total;
}
$('ticket-filters').onsubmit=event=>{event.preventDefault();operate(async()=>{state.filters={q:$('ticket-query').value.trim(),status:$('ticket-status').value,priority:$('ticket-priority').value,escalated:$('only-escalated').checked?'true':''};state.ticketOffset=0;await loadTickets();});};
$('ticket-reset').onclick=()=>{$('ticket-filters').reset();$('ticket-filters').requestSubmit();};
$("tickets-prev").onclick = () => operate(async () => { state.ticketOffset = Math.max(0, state.ticketOffset - 30); await loadTickets(); });
$("tickets-next").onclick = () => operate(async () => { state.ticketOffset += 30; await loadTickets(); });
$("new-ticket").onclick = () => { $("create-form").reset();trackForm($('create-form')); $("create-dialog").showModal(); };
$("create-form").onsubmit = event => { event.preventDefault(); operate(async () => { const form = event.target.elements; const body = { title: form.title.value, description: form.description.value }; const serialized = JSON.stringify(body); if (!state.createRequest || state.createRequest.body !== serialized) state.createRequest = { body: serialized, id: crypto.randomUUID() }; const ticket = await api("/tickets", "POST", body, { "Idempotency-Key": state.createRequest.id }); formBaselines.delete(event.target); $("create-dialog").close(); state.ticketOffset = 0; await loadTickets(); await openTicket(ticket.id); state.createRequest = null; }); };

async function openTicket(id, background = false) {
  const epoch=state.epoch;
  await loadTeams();
  const data = await api(`/desk/api/tickets/${id}`);
  if (background && (state.busy||epoch!==state.epoch||state.detailDirty || !$('ticket-dialog').open || state.ticket?.id !== id)) return;
  if(state.ticket?.id!==id)state.detailTab='Obsługa';
  state.ticket = data.ticket;
  const ticket = data.ticket;
  state.detailDirty = false;
  $("detail-id").textContent = `ZGŁOSZENIE #${id} · WERSJA ${ticket.revision}`;
  $("detail-title").textContent = ticket.title;
  const panel = $("detail-content");
  const mode = selectField("mode", "Tryb analizy", window.resolveai?.environment==="pilot"?[["openai","Rekomendacja AI"]]:[["mock", "Mock · bez opłat"], ["openai", "OpenAI · płatne wywołanie"]], window.resolveai?.environment==="pilot"?"openai":"mock");
  const generate = action("Analizuj zgłoszenie", async () => {
    if(!discardChanges(panel))return;
    const mock = mode.querySelector("select").value === "mock";
    const key = `${ticket.id}:${ticket.revision}:${mock}`;
    const requestId = state.requests.get(key) || crypto.randomUUID(); state.requests.set(key, requestId);
    const result = await api(`/desk/api/tickets/${id}/analyses`, "POST", { request_id: requestId, expected_revision: ticket.revision, mock });
    if (result.status !== "running") state.requests.delete(key);
    state.detailTab='Rekomendacje';await openTicket(id);
    notice(result.status === "failed" ? result.error : result.status === "running" ? "Analiza nadal trwa. Odśwież szczegóły. Żądanie nie zostało powtórzone." : "Analiza zapisana. Sprawdź źródła i rekomendację.", result.status === "failed");
  }, "primary");
  const jobs = data.automation || [];
  const queued = jobs.some(job => !["done", "escalated", "cancelled"].includes(job.status));
  state.detailPolling=queued||data.analyses.some(analysis=>analysis.status==='running');
  if (queued) { generate.dataset.locked = "true"; generate.disabled = true; generate.textContent = "Analiza w kolejce"; }
  panel.replaceChildren(el("div", { class: "analysis-meta" }, badge(ticket.status), badge(ticket.priority, ticket.priority === "high" ? "bad" : "neutral"), ...(ticket.categories || [ticket.category]).map(category => badge(labels[category], "blue")), ticket.escalated ? badge("Eskalacja", "bad") : null), el("p", { class: "ticket-description" }, ticket.description), miniMetrics( `Utworzono: ${date(ticket.created_at)}`, `Czas pracy: ${format(ticket.handling_minutes)} min`, `Główny: ${teamName(ticket.primary_team_id)}`, `Wspierające: ${(ticket.supporting_team_ids || []).map(teamName).join(", ") || "—"}`), el("div", { class: "mode-box" }, mode, el("p", { class: "hint" }, queued ? "n8n automatycznie analizuje nowe zgłoszenie. Nie klikaj Analizuj. Widok odświeża się co 5 sekund, dopóki nie edytujesz formularza." : "Analiza ręczna wymaga kliknięcia. Po włączeniu automatyzacji nowe zgłoszenia obsługuje n8n. OpenAI otrzymuje opis i maks. 3 fragmenty wiedzy. Mock jest bezpłatny."), el("div", { class: "actions" }, generate, action("Odśwież", () => { if(discardChanges(panel)) return openTicket(id); }))));
  if (data.sla) panel.append(el("section", {class:"detail-section"},el("h3",{},"Terminy SLA"),miniMetrics(`Reakcja do: ${date(data.sla.response_due)}`,`Rozwiązanie do: ${date(data.sla.resolution_due)}`,`Pierwsza odpowiedź: ${date(data.sla.first_response_at)}`),badge(data.sla.response_breached || data.sla.resolution_breached ? "Przekroczenie SLA" : "Terminy monitorowane",data.sla.response_breached || data.sla.resolution_breached ? "bad" : "neutral")));
  if (jobs.length) panel.append(el("section", { class: "detail-section" }, el("h3", {}, "Workflow n8n"), jobs.map(job => el("div", { class: "audit-entry" }, badge(job.status), ` ${job.mock ? "MOCK" : "OPENAI"} · próby odbioru: ${job.attempts}`, job.error ? el("p", {}, job.error) : null))));
  const analyses = el("section", { class: "detail-section" }, el("h3", {}, "Analizy i decyzje"));
  if (!data.analyses.length) analyses.append(el("p", { class: "hint" }, "Brak analiz. Zgłoszenie możesz obsłużyć ręcznie poniżej."));
  for (const analysis of data.analyses) analyses.append(analysisCard(analysis, ticket));
  panel.append(analyses, manualForm(ticket));
  panel.append(el("section", { class: "detail-section" }, el("h3", {}, "Historia operacyjna"), data.audit.map(entry => el("div", { class: "audit-entry" }, el("strong", {}, entry.action), el("small", {}, ` · ${entry.actor_name||entry.actor} · ${date(entry.created_at)}`), el("p", {}, JSON.stringify(entry.details))))));
  if (!$("ticket-dialog").open) $("ticket-dialog").showModal();
  organizeTicketDetail(panel);
}
function organizeTicketDetail(panel){
  const sections=Array.from(panel.children);
  const analyses=sections.find(node=>node.querySelector('h3')?.textContent==='Analizy i decyzje');
  const manual=panel.querySelector('form[data-work-form]');
  const history=sections.find(node=>node.querySelector('h3')?.textContent==='Historia operacyjna');
  const tabs=el('nav',{class:'section-tabs detail-tabs','aria-label':'Szczegóły zgłoszenia'});
  for(const [name,target] of [['Obsługa',manual],['Rekomendacje',analyses],['Historia',history]]){
    if(!target)continue;
    const selected=name===(state.detailTab||'Obsługa');
    const button=el('button',{type:'button','aria-pressed':String(selected),onclick:()=>{
      state.detailTab=name;
      [manual,analyses,history].forEach(section=>{if(section)section.hidden=section!==target;});
      tabs.querySelectorAll('button').forEach(item=>item.setAttribute('aria-pressed',String(item===button)));
    }},name);
    tabs.append(button);target.hidden=!selected;
  }
  manual.before(tabs);manual.before(analyses);manual.before(history);
  // Keep the summary short; operational history is readable, payloads are technical-only.
  const actions={ 'ticket.manual_update':'Obsługa zgłoszenia','analysis.requested':'Rozpoczęto analizę','analysis.completed':'Zakończono analizę','analysis.reviewed':'Oceniono rekomendację','analysis.accepted':'Zatwierdzono rekomendację','analysis.rejected':'Odrzucono rekomendację','ticket.escalated':'Eskalacja do konsultanta','portal.confirmed':'Pracownik potwierdził rozwiązanie','automation.routed':'Zastosowano routing' };
  history?.querySelectorAll('.audit-entry').forEach(entry=>{const code=entry.querySelector('strong');const detail=entry.querySelector('p');if(code){const key=code.textContent;code.textContent=actions[key]||key.replaceAll('.',' · ').replaceAll('_',' ');code.dataset.event=key;}if(detail){let value;try{value=JSON.parse(detail.textContent);}catch{}detail.textContent=value?.note||value?.reason||'';if(value)entry.append(el('details',{class:'technical-only'},el('summary',{},'Dane techniczne'),el('pre',{},JSON.stringify(value,null,2))));}});
  panel.querySelector('.mode-box .hint').textContent=state.detailPolling?'Analiza jest wykonywana automatycznie. Wynik pojawi się po zakończeniu.':'Rekomendacja jest szkicem. Konsultant zatwierdza klasyfikację i decyduje o obsłudze.';
  for(const section of sections){if(section.querySelector('h3')?.textContent==='Workflow n8n')section.classList.add('technical-only');}
  panel.querySelectorAll('form').forEach(trackForm);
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
    for (const source of analysis.sources) card.append(el("details", { class: "source" }, el("summary", {}, `[${source.chunk_id}] ${source.title} · v${source.version}${result.citations.includes(source.chunk_id) ? " · cytowane" : ""}`), el("p", {}, source.excerpt)));
    if (analysis.review === "pending") {
      const note = el("textarea", { name:'review_note', rows: 2, maxLength: 2000, placeholder: "Uzasadnienie decyzji konsultanta", required: true });
      const review = decision => async () => { if (!note.value.trim()) { notice("Dodaj komentarz uzasadniający decyzję.",true); return; } if (!note.reportValidity() || !discardChanges($("detail-content"),[reviewForm])) return; await api(`/desk/api/analyses/${analysis.id}/review`, "POST", { decision, expected_revision: ticket.revision, note: note.value }); await openTicket(ticket.id); notice("Decyzja zapisana w historii."); };
      const reviewForm=el('form',{class:'review-form'},el("label", { class: "review-note" }, "Komentarz do decyzji", note),el('div',{class:'actions'},el('button',{class:'primary'},analysis.mock?'Zastosuj symulowany triage':'Zatwierdź klasyfikację i przydział'),action('Odrzuć rekomendację',review('reject'),'danger')));
      reviewForm.onsubmit=event=>{event.preventDefault();operate(review('accept'));};
      card.append(reviewForm,el("p", { class: "hint" }, "Zatwierdzenie zmienia klasyfikację i przydział. Nie zamyka zgłoszenia ani nie wysyła odpowiedzi."));
    }
  }
  const metrics = analysis.metrics || {};
  card.append(miniMetrics( `Model: ${metrics.model || "—"}`, `Czas AI: ${metrics.elapsed_ms == null ? "—" : format(metrics.elapsed_ms / 1000, 2) + " s"}`, `Tokeny: ${metrics.input_tokens ?? "—"} wej. / ${metrics.output_tokens ?? "—"} wyj.`, `Koszt: ${usd(analysis.cost_usd)}`, `Rezerwacja: ${usd(analysis.reserved_usd)}`));
  return card;
}
function manualForm(ticket) {
  const form = el("form", { class: "detail-section",'data-work-form':'' }, el("h3", {}, "Obsługa zgłoszenia"));
  form.append(el("div", { class: "form-grid" }, selectField("category", "Kategoria", categoryOptions, ticket.category), selectField("team_id", "Zespół", teamOptions(), ticket.team_id), selectField("status", "Status", ["new", "in_progress", "resolved"].map(key => [key, labels[key]]), ticket.status), selectField("priority", "Priorytet", ["low", "medium", "high"].map(key => [key, labels[key]]), ticket.priority)), el("label", { class: "check" }, el("input", { type: "checkbox", name: "escalated", checked: ticket.escalated }), "Eskalacja do konsultanta / specjalisty"), el("label", {}, "Powód eskalacji", el("input", { name: "escalation_reason", value: ticket.escalation_reason, maxLength: 2000 })), el("label", {}, "Dodaj czas pracy (minuty)", el("input", { name: "add_handling_minutes", type: "number", min: 0, max: 480, step: 0.1, value: 0, required: true })), el("label", {}, "Notatka konsultanta", el("textarea", { name: "note", required: true, rows: 2, maxLength: 2000 })), el("button", { class: "primary" }, "Zapisz obsługę zgłoszenia"));
  form.elements.team_id.replaceChildren(el('option',{value:''},'Nieprzypisane'),...teamChoices([ticket.team_id]).map(([value,text])=>el('option',{value,selected:Number(value)===ticket.team_id},text)));
  form.querySelector(".form-grid").append(multiField("categories", "Pozostałe kategorie", categoryOptions, (ticket.categories || []).filter(category => category !== ticket.category)), multiField("supporting_team_ids", "Zespoły wspierające", teamChoices(ticket.supporting_team_ids||[]), ticket.supporting_team_ids || []));
  form.elements.team_id.parentElement.firstChild.textContent = "Główny zespół odpowiedzialny";
  form.elements.category.parentElement.firstChild.textContent = "Kategoria główna";
  form.querySelector('button').before(el('label',{class:'check'},el('input',{type:'checkbox',name:'record_response'}),' Rejestruję pierwszą odpowiedź konsultanta (SLA)'));
  const reason=form.elements.escalation_reason;
  const updateEscalation=()=>{reason.required=form.elements.escalated.checked;reason.parentElement.hidden=!form.elements.escalated.checked;};
  form.elements.escalated.addEventListener('change',updateEscalation);updateEscalation();
  form.onsubmit = event => { event.preventDefault(); operate(async () => { if(!discardChanges($("detail-content"),[form]))return; const f = form.elements; const primary = f.team_id.value ? Number(f.team_id.value) : null; const support = Array.from(f.supporting_team_ids.selectedOptions, option => Number(option.value)); if (support.includes(primary)) throw new Error("Główny zespół nie może być jednocześnie wspierającym."); await api(`/desk/api/tickets/${ticket.id}/work`, "PATCH", { expected_revision: ticket.revision, category: f.category.value, categories: [f.category.value, ...Array.from(f.categories.selectedOptions, option => option.value).filter(value => value !== f.category.value)], primary_team_id: primary, supporting_team_ids: support, status: f.status.value, priority: f.priority.value, escalated: f.escalated.checked, escalation_reason: f.escalation_reason.value, add_handling_minutes: Number(f.add_handling_minutes.value), note: f.note.value, record_response: f.record_response.checked }); await openTicket(ticket.id); notice("Zapisano ręczną obsługę i czas pracy."); }); };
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
  if(state.knowledgeOffset&&state.knowledgeOffset>=data.total){state.knowledgeOffset=Math.max(0,Math.floor((data.total-1)/30)*30);return loadKnowledge();}
  table("knowledge-table", ["Artykuł", "Stan", "Dostęp", "Wersja", "Aktualizacja", ""], data.items.map(row => [action(row.title, () => editDocument(row.id), "text-button"), badge(row.active ? "Aktywny" : "Archiwalny", row.active ? "good" : "neutral"), row.employee_visible ? "Portal i konsultanci" : "Tylko konsultanci", `v${row.version}`, date(row.updated_at), action("Edytuj →", () => editDocument(row.id), "text-button")]), "Baza wiedzy jest pusta. Dodaj zatwierdzony artykuł, aby AI mogło oprzeć odpowiedź na źródłach.");
  $("knowledge-count").textContent = `${Math.min(state.knowledgeOffset + 1, data.total)}–${Math.min(state.knowledgeOffset + 30, data.total)} z ${data.total}`;
  $("knowledge-prev").hidden = state.knowledgeOffset === 0; $("knowledge-next").hidden = state.knowledgeOffset + 30 >= data.total;
}
$('knowledge-filters').onsubmit=event=>{event.preventDefault();operate(async()=>{state.knowledgeOffset=0;await loadKnowledge();});};
$('knowledge-reset').onclick=()=>{$('knowledge-filters').reset();$('knowledge-filters').requestSubmit();};
$("knowledge-prev").onclick = () => operate(async () => { state.knowledgeOffset = Math.max(0, state.knowledgeOffset - 30); await loadKnowledge(); });
$("knowledge-next").onclick = () => operate(async () => { state.knowledgeOffset += 30; await loadKnowledge(); });
async function editDocument(id) {
  const form = $("document-form"); form.reset(); state.document = id ? await api(`/desk/api/knowledge/${id}`) : null;
  if (state.document) { form.elements.title.value = state.document.title; form.elements.content.value = state.document.content; form.elements.active.checked = state.document.active; if (form.elements.employee_visible) form.elements.employee_visible.checked = state.document.employee_visible; }
  const readOnly=window.resolveai?.environment==="pilot"&&window.resolveai.role!=="admin";form.elements.title.readOnly=readOnly;form.elements.content.readOnly=readOnly;form.elements.active.disabled=readOnly;form.elements.employee_visible.disabled=readOnly;form.querySelector(".primary").hidden=readOnly;$("delete-document").hidden = !id||readOnly; $("document-dialog").showModal();
  trackForm(form);
}
$("new-document").onclick = () => operate(() => editDocument(null));
$("document-form").onsubmit = event => { event.preventDefault(); operate(async () => { const f = event.target.elements; const body = { title: f.title.value, content: f.content.value, active: f.active.checked, employee_visible: f.employee_visible.checked }; if (state.document) body.version = state.document.version; await api(state.document ? `/desk/api/knowledge/${state.document.id}` : "/desk/api/knowledge", state.document ? "PUT" : "POST", body); formBaselines.delete(event.target); $("document-dialog").close(); await loadKnowledge(); notice("Zapisano artykuł i zaktualizowano indeks RAG."); }); };
$("delete-document").onclick = () => { if (!confirm("Usunąć artykuł? Zapisane analizy zachowają historyczne fragmenty źródeł.")) return; operate(async () => { await api(`/desk/api/knowledge/${state.document.id}`, "DELETE"); formBaselines.delete($("document-form")); $("document-dialog").close(); await loadKnowledge(); notice("Usunięto artykuł."); }); };
$("search-form").onsubmit = event => { event.preventDefault(); operate(async () => { const sources = await api(`/desk/api/search?${new URLSearchParams({ q: event.target.elements.query.value })}`); $("search-results").replaceChildren(...(sources.length ? sources.map(source => el("div", { class: "source" }, el("strong", {}, `${source.title} · v${source.version}`), el("p", {}, source.excerpt))) : [el("p", { class: "hint" }, "Brak dopasowań. Użyj słów występujących w artykułach.")])); }); };

async function loadSettings() {
  state.settings = await api("/desk/api/settings"); await loadTeams();
  const f = $("settings-form").elements;
  for (const [name, value] of Object.entries(state.settings)) if (name !== "revision" && f[name]) { if (typeof value === "boolean") f[name].checked = value; else f[name].value = value; }
  if(window.resolveai?.environment==="pilot")await loadIdentityAdministration();$("settings-revision").textContent = `Wersja ${state.settings.revision}`;
  trackForm($('settings-form'));
  $("team-list").replaceChildren(...state.teams.map(team => {
    const form = el("form", { class: "team-editor" }, el("div", { class: "form-grid" }, el("label", {}, "Nazwa", el("input", { name: "name", required: true, maxLength: 100, value: team.name })), el("label", {}, "Zakres odpowiedzialności", el("input", { name: "description", maxLength: 2000, value: team.description }))), el("label", { class: "check" }, el("input", { name: "active", type: "checkbox", checked: team.active }), "Aktywny"), el("button", { class: "secondary" }, "Zapisz zespół"));
    form.onsubmit = event => { event.preventDefault(); operate(async () => { if(!discardChanges($("view-settings"),[form])) return; await api(`/desk/api/teams/${team.id}`, "PUT", { name: form.elements.name.value, description: form.elements.description.value, active: form.elements.active.checked }); await loadSettings(); notice("Zapisano zespół."); }); }; trackForm(form); return form;
  }));
}
$("settings-form").onsubmit = event => { event.preventDefault(); operate(async () => { if(!discardChanges($("view-settings"),[event.target]))return; const f = event.target.elements; const body = { revision: state.settings.revision }; for (const [key, old] of Object.entries(state.settings)) if (key !== "revision") body[key] = !f[key] ? old : typeof old === "boolean" ? f[key].checked : typeof old === "number" ? Number(f[key].value) : f[key].value; state.settings = await api("/desk/api/settings", "PUT", body); await loadSettings(); notice("Zapisano ustawienia. Wcześniejsze analizy wymagają ponownego sprawdzenia aktualności."); }); };
$("team-form").onsubmit = event => { event.preventDefault(); operate(async () => { if(!discardChanges($("view-settings"),[event.target]))return; await api("/desk/api/teams", "POST", { name: event.target.elements.name.value, description: event.target.elements.description.value, active: true }); event.target.reset(); await loadSettings(); notice("Dodano zespół."); }); };
$('technical-toggle').checked=state.technical;
$('technical-toggle').onchange=event=>{state.technical=event.target.checked;document.body.classList.toggle('technical-mode',state.technical);try{sessionStorage.setItem('resolveai-technical',String(state.technical));}catch{};};
window.addEventListener('hashchange',()=>operate(()=>showView(location.hash.slice(1)||'overview')));
operate(async () => { if(!await window.resolveaiReady)return;await loadTeams(); await showView(location.hash.slice(1)||'overview'); });
setInterval(() => {
  if (state.busy || document.hidden) return;
  if ($("ticket-dialog").open) {
    if (state.detailPolling&&!state.detailDirty && state.ticket&&!$('ticket-dialog').contains(document.activeElement)) operate(() => openTicket(state.ticket.id, true),{background:true});
  } else if (!document.querySelector("dialog[open]")) {
    if (!$("view-tickets").hidden) operate(()=>loadTickets(true),{background:true});
    else if (!$("view-overview").hidden) operate(()=>loadOverview(true),{background:true});
  }
}, 5000);
