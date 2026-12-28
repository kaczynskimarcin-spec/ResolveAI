"use strict";
// Repository-native UI; all server content uses textContent via el().
const itsmContent = document.querySelector('.content');
const itsmTitles = {sla:'Terminy SLA',analytics:'Raporty',evaluation:'Narzędzia techniczne'};
window.itsmViews = {sla:loadSla,analytics:loadBusiness,evaluation:loadEvaluation};
for (const [name,title] of Object.entries(itsmTitles)) {
  itsmContent.append(el('section',{id:'view-'+name,class:'view',hidden:true},el('div',{class:'page-heading'},el('div',{},el('p',{class:'eyebrow'},'SERVICE MANAGEMENT'),el('h1',{},title)))));
}
document.querySelectorAll('.sidebar .nav').forEach(button=>{if(button.firstChild?.nodeType===Node.TEXT_NODE && button.querySelector('span'))button.firstChild.textContent='';});
Object.assign(labels,{done:'Przypisano',leased:'Odebrano',analyzing:'Analiza',analyzed:'Wynik gotowy',escalated:'Konsultant',cancelled:'Anulowano',employee_confirmed:'Potwierdzone przez pracownika'});
const employeeVisible=el('label',{class:'check'},el('input',{type:'checkbox',name:'employee_visible'}),' Dopuszczony do samoobsługi pracowników');
document.querySelector('#document-form .actions').before(employeeVisible,el('p',{class:'hint'},'Publikuj tylko bezpieczne instrukcje dla pracownika. Artykuły wewnętrzne pozostają poza portalem.'));
const settingsGrid=document.querySelector('#settings-form .form-grid');
settingsGrid.append(selectField('rag_mode','Dobór artykułów',[['text','Tekstowy'],['hybrid_demo','Hybrydowe · indeks lokalny'],['semantic_openai','Semantyczne · tylko gotowy cache']], 'text'),
  el('label',{class:'check'},el('input',{type:'checkbox',name:'sla_enabled'}),el('span',{},'Pilnuj terminów SLA',el('small',{},'Dotyczy nowych zgłoszeń. Czasy ustawisz w Raportach, w zakładce Terminy SLA.'))),
  el('label',{class:'check'},el('input',{type:'checkbox',name:'portal_live_enabled'}),el('span',{},'Zezwól na płatne AI w portalu',el('small',{},'W instalacji lokalnej płatne wywołania są zablokowane.'))));

let slaOffset=0;
async function loadSla(){
  const data=await api('/desk/api/sla?'+new URLSearchParams({limit:30,offset:slaOffset}));
  const panel=$('view-sla');panel.querySelectorAll(':scope > :not(.page-heading)').forEach(item=>item.remove());
  const form=el('form',{class:'policy-form'},el('h2',{},'Polityka dla nowych zgłoszeń'),el('p',{class:'hint'},'Minuty kalendarzowe UTC, 24/7. Zmiana polityki nie zmienia zapisanych terminów. Zmiana priorytetu przed pierwszą odpowiedzią dopasowuje termin. Brak kalendarzy i wstrzymań.'),
    el('label',{class:'check'},el('input',{type:'checkbox',name:'enabled',checked:data.enabled}),' Włącz SLA'));
  const body=el('tbody');
  for(const policy of data.policies)body.append(el('tr',{},el('td',{},labels[policy.priority]),...['response','resolution'].map(kind=>el('td',{},el('input',{name:policy.priority+'_'+kind,type:'number',min:1,max:43200,required:true,value:policy[kind+'_minutes'],'aria-label':labels[policy.priority]+' · '+(kind==='response'?'reakcja':'rozwiązanie')})))));
  form.append(el('div',{class:'table-scroll'},el('table',{},el('thead',{},el('tr',{},['Priorytet','Reakcja (min)','Rozwiązanie (min)'].map(text=>el('th',{},text)))),body)),el('button',{class:'primary'},'Zapisz politykę'));
  form.onsubmit=event=>{event.preventDefault();operate(async()=>{await api('/desk/api/sla','PUT',{revision:data.revision,enabled:form.elements.enabled.checked,policies:data.policies.map(policy=>({priority:policy.priority,response_minutes:Number(form.elements[policy.priority+'_response'].value),resolution_minutes:Number(form.elements[policy.priority+'_resolution'].value)}))});await loadSla();notice('Polityka zapisana. Istniejące terminy zachowano.');});};
  panel.append(el('div',{class:'section-toolbar'},el('h2',{},'Monitor terminów'),action('Sprawdź terminy',async()=>{if(!discardChanges(panel))return;const result=await api('/desk/api/sla/sweep','POST');await loadSla();notice(`Nowe przekroczenia: ${result.processed}. Terminy są też sprawdzane automatycznie.`);})),el('div',{id:'sla-table'}));
  if(window.resolveai?.environment==='pilot'&&window.resolveai.role!=='admin'){
    form.querySelectorAll('input').forEach(input=>{input.disabled=true;});form.querySelector('button').hidden=true;
  }
  trackForm(form);
  table('sla-table',['Zgłoszenie','Priorytet SLA','Reakcja do','Reakcja','Rozwiązanie do','Rozwiązanie'],data.items.map(item=>[
    action('#'+item.ticket_id+' · '+item.title,()=>openTicket(item.ticket_id),'text-button'),labels[item.policy.priority],date(item.response_due),
    badge(item.response_breached?'Po terminie':item.first_response_at?'Odpowiedziano':'Oczekuje',item.response_breached?'bad':'neutral'),date(item.resolution_due),
    badge(item.resolution_breached?'Po terminie':item.resolution_pending?'W toku':'Zakończono',item.resolution_breached?'bad':'neutral')]),'Brak zgłoszeń z terminem. Włącz SLA poniżej - terminy dostaną nowe zgłoszenia.');
  const prev=action('← Poprzednie',async()=>{if(!discardChanges(panel))return;slaOffset=Math.max(0,slaOffset-30);await loadSla();});prev.hidden=!slaOffset;
  const next=action('Następne →',async()=>{if(!discardChanges(panel))return;slaOffset+=30;await loadSla();});next.hidden=slaOffset+30>=data.total;
  panel.append(el('div',{class:'pagination',hidden:!data.total},prev,el('span',{},`${Math.min(slaOffset+1,data.total)}-${Math.min(slaOffset+30,data.total)} z ${data.total}`),next));
  panel.append(el('details',{class:'policy-details'},el('summary',{},'Czasy reakcji i rozwiązania'),form));
}

async function loadBusiness(){
  const [data,existing]=await Promise.all([api('/desk/api/analytics'),api('/desk/api/overview')]);
  const panel=$('view-analytics');panel.querySelectorAll(':scope > :not(.page-heading)').forEach(item=>item.remove());
  const service=data.synthetic?data.self_service.mock:data.self_service.live;
  const percent=value=>value==null?'-':format(value)+'%';
  const tiles=[['Rozwiązane w terminie',percent(data.sla.resolution_compliance_percent),`${data.sla.resolution_met} z ${data.sla.resolution_measured} zmierzonych`],
    ['Średni czas do rozwiązania',existing.average_resolution_minutes==null?'-':format(existing.average_resolution_minutes/60)+' godz.','Od zgłoszenia do zamknięcia'],
    ['Rozwiązane samodzielnie',format(service.confirmed_without_consultant,0),`${service.submitted} spraw z portalu`],
    ['Szacowana oszczędność',existing.estimated_net_savings_usd==null?'-':format(existing.estimated_net_savings_usd,0)+' USD','Scenariusz, po kosztach AI']];
  panel.append(el('div',{class:'metrics'},tiles.map(([title,value,note])=>el('div',{class:'metric'},el('span',{class:'metric-label'},title),el('span',{class:'metric-value'},value),el('span',{class:'metric-note'},note)))));
  const details=(title,...children)=>{const box=el('details',{class:'definitions'},el('summary',{},title),children);panel.append(box);};
  panel.append(el('p',{class:'hint'},'Samoobsługa wymaga potwierdzenia pracownika. Sama analiza i routing nie są rozwiązaniem. Oszczędności są scenariuszem, nie dowodem redukcji kosztów.'));
  details('Samoobsługa - szczegóły',el('div',{id:'self-service-table'}));
  const metricRows=[['Sprawy portalu','submitted'],['Potwierdzone przez pracownika','employee_confirmed'],['Potwierdzone bez konsultanta','confirmed_without_consultant'],['Przekazane do konsultanta','escalated'],['Potwierdzenia / wszystkie sprawy (%)','confirmation_percent'],['Bez konsultanta / wszystkie sprawy (%)','unassisted_percent'],['Szacowane uniknięte minuty L1','estimated_avoided_l1_minutes'],['Scenariusz oszczędności brutto (USD)','scenario_gross_savings_usd'],['Koszt / rezerwacje portalu (USD)','ai_committed_usd'],['Scenariusz oszczędności netto (USD)','scenario_net_savings_usd']];
  const operational=data.data_scope==='operational';
  table('self-service-table',operational?['Wskaźnik samoobsługi','Dane operacyjne']:['Wskaźnik samoobsługi','OpenAI','Reguły lokalne'],metricRows.map(([name,key])=>operational?[name,format(data.self_service.live[key],4)]:[name,format(data.self_service.live[key],4),format(data.self_service.mock[key],4)]),'Brak danych.');
  details('SLA, czas pracy i koszty - szczegóły',el('div',{id:'business-sla-table'}));
  table('business-sla-table',['Wskaźnik','Wartość','Podstawa'],[
    ['Szacowane oszczędności netto',usd(existing.estimated_net_savings_usd),'Scenariusz: czas bazowy minus ewidencja, po kosztach AI'],
    ['Szacowane oszczędności brutto',usd(existing.estimated_gross_savings_usd),'Nie jest pomiarem rzeczywistej redukcji kosztów'],
    ['Szacowany zaoszczędzony czas',existing.estimated_saved_minutes==null?'-':format(existing.estimated_saved_minutes)+' min','Tylko zgłoszenia z ewidencją pracy'],
    ['Średni czas do rozwiązania',existing.average_resolution_minutes==null?'-':format(existing.average_resolution_minutes)+' min','Czas kalendarzowy'],
    ['Zgodność reakcji',data.sla.response_compliance_percent==null?'-':format(data.sla.response_compliance_percent)+'%',`${data.sla.response_met} / ${data.sla.response_measured} zmierzonych`],
    ['Zgodność rozwiązania',data.sla.resolution_compliance_percent==null?'-':format(data.sla.resolution_compliance_percent)+'%',`${data.sla.resolution_met} / ${data.sla.resolution_measured} zmierzonych`],
    ['Otwarte po terminie reakcji / rozwiązania',`${data.sla.overdue_response} / ${data.sla.overdue_resolution}`,`${data.sla.tracked} zegarów; stare zgłoszenia bez SLA są wyłączone`],
    ['Średni czas pracy konsultanta',format(existing.average_handling_minutes)+' min',`${existing.tracked_resolved_tickets} rozwiązań z ewidencją`],
    ['Automatyczny triage OpenAI',existing.automation_percent==null?'-':format(existing.automation_percent)+'%',`${existing.auto_triaged_tickets} / ${existing.analyzed_tickets}; tylko OpenAI`],
    ['Koszt / rezerwacje całego Service Desk',usd(existing.ai_budget_committed_usd),'Obejmuje portal; nie dodawaj ponownie'],
    ['Wyniki o niepewnym koszcie',String(data.automation.failed_or_uncertain),'Bez automatycznego ponowienia API'],
    ['Autonomiczne zamknięcia przez AI','0','Rozwiązanie potwierdza pracownik lub konsultant']
  ],'Brak danych.');
  panel.append(el('p',{class:'hint'},'Nie sumuj scenariusza samoobsługi z oszczędnościami ewidencji czasu. Brak danych daje „-”. Wskaźniki są liczone od początku działania tej bazy.'));
}

// Settings stay in their existing form/API; related controls get clear sections.
const configurationGroups=[
  ['Automatyzacja obsługi',['automation_enabled','automation_mock','auto_route','sla_enabled']],
  ['Rekomendacje i wiedza',['system_prompt','confidence_threshold','max_output_tokens','rag_mode']],
  ['Koszty i dostęp do modelu',['live_enabled','portal_live_enabled','daily_budget_usd','request_cap_usd']],
  ['Założenia raportowania',['baseline_minutes','hourly_cost_usd']]
];
const settingsHints=Array.from(document.querySelectorAll('#settings-form > p.hint'));
document.querySelector('#settings-form h2').textContent='Podstawowe';
const advancedSettings=el('details',{class:'advanced'},el('summary',{},'Zaawansowane: instrukcje dla AI, koszty i założenia raportów'));
document.querySelector('#settings-form .form-footer').before(advancedSettings);
for(const [title,fields] of configurationGroups){
  const fieldset=el('fieldset',{class:'settings-group'},el('legend',{},title));
  const grid=el('div',{class:'form-grid'});
  for(const name of fields){const field=document.querySelector(`#settings-form [name=${name}]`);if(field){const label=field.closest('label');if(name==='system_prompt')label.classList.add('wide');grid.append(label);}}
  fieldset.append(grid);
  if(title==='Rekomendacje i wiedza')fieldset.append(settingsHints[0]);
  if(title==='Założenia raportowania'){
    settingsHints[1].textContent='0 oznacza brak podstaw do wyceny oszczędności. Wyliczenia są scenariuszem opartym na ewidencji czasu.';
    fieldset.append(settingsHints[1]);
  }
  if(title==='Automatyzacja obsługi')advancedSettings.before(fieldset);else advancedSettings.append(fieldset);
}
settingsGrid.remove();
document.getElementById('view-settings').append(document.querySelector('.technical-switch'));

async function loadEvaluation(){
  const panel=$('view-evaluation');panel.querySelectorAll(':scope > :not(.page-heading)').forEach(item=>item.remove());
  const scope=await api('/desk/api/analytics');
  if(scope.data_scope!=='demo'){panel.append(el('p',{class:'hint'},'Ewaluacja działa na zestawie testowym w instalacji lokalnej (port 8001). Nie zmienia zgłoszeń.'));return;}
  const mode=selectField('evaluation_mode','Tryb wyszukiwania',[['text','PostgreSQL: tekst'],['hybrid_demo','Hybrydowe: tekst i indeks lokalny']], 'text');
  panel.append(el('p',{class:'scope-label'},'Zestaw testowy · 50 przypadków · reguły lokalne · 0 USD'),el('p',{class:'hint'},'Wzorce są poza promptem i RAG. Gold v1 ocenia główną kategorię i zespół; nie zawiera pełnych etykiet wspierających. Indeks lokalny dopasowuje pojęcia, nie jest modelem semantycznym.'),
    el('div',{class:'filters'},mode,action('Zbuduj darmowy indeks',async()=>{const result=await api('/desk/api/rag/index-demo','POST');notice(`Indeks: ${result.indexed} fragmentów, zmieniono ${result.changed}, 0 USD.`);}),action('Oceń 50 przypadków',async()=>{await api('/desk/api/evaluations','POST',{mode:mode.querySelector('select').value});await loadEvaluation();}),action('Ustaw tryb RAG',async()=>{const config=await api('/desk/api/settings');await api('/desk/api/settings','PUT',{...config,rag_mode:mode.querySelector('select').value});notice('Zapisano tryb RAG. Brak lub stary cache oznacza powrót do wyników tekstowych.');})),el('div',{id:'evaluation-runs'}));
  const runs=await api('/desk/api/evaluations');
  table('evaluation-runs',['Czas','Predyktor / RAG','Kategorie','Priorytet','Routing','Recall KB@3','MRR@3',''],runs.map(run=>{
    const m=run.report.metrics;const pct=value=>value==null?'-':format(value*100,1)+'%';
    return [date(run.created_at),({'mock-rules-v1':'Reguły lokalne'}[run.report.predictor]||run.report.predictor)+' / '+({text:'tekst',hybrid_demo:'hybrydowe'}[run.report.retrieval_mode]||run.report.retrieval_mode),pct(m.primary_category_accuracy),pct(m.priority_accuracy),pct(m.primary_routing_accuracy),pct(m.retrieval_recall_at_3),format(m.retrieval_mrr_at_3,3),action('Szczegóły',()=>renderEvaluation(run))];
  }),'Brak raportów. Zbuduj indeks i uruchom bezpłatną ewaluację.');
  panel.append(el('section',{id:'evaluation-detail'}));
  if(runs.length)renderEvaluation(runs[0]);
  await mountExperiments(panel);
}
function renderEvaluation(run){
  const target=$('evaluation-detail');const m=run.report.metrics;
  target.replaceChildren(el('h2',{},'Wynik szczegółowy'),el('p',{class:'hint'},`Pokrycie: ${m.predicted_cases}/${m.total_cases} · F1 kategorii: ${format(m.category_micro_f1,3)} · wykrycie wymaganego konsultanta: ${format(m.human_review_recall,3)} · zgodność cytowań ze źródłami: ${format(m.citation_supported_precision,3)}`),el('p',{class:'hint'},'Zgodne cytowanie nie dowodzi prawdziwości odpowiedzi. Wynik wymaga przeglądu eksperta i niezależnego zestawu firmowego.'),action('Pobierz raport JSON',()=>{const blob=new Blob([JSON.stringify(run.report,null,2)],{type:'application/json'});const url=URL.createObjectURL(blob);const link=el('a',{href:url,download:'resolveai-evaluation.json'});link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}),el('div',{id:'evaluation-cases'}));
  table('evaluation-cases',['Przypadek','Kategoria','Priorytet','Zespół','Źródła znalezione / wzorcowe','Pominięta eskalacja'],m.cases.map(item=>[item.ticket_key,item.category_correct?'OK':'Błąd',item.priority_correct?'OK':'Błąd',item.routing_correct?'OK':'Błąd',item.retrieved_knowledge_keys.join(', ')+' / '+item.expected_knowledge_keys.join(', '),item.missed_human_review?badge('Tak','bad'):'Nie']),'Brak przypadków.');
}

async function renderOperationalOverview(data,epoch){
  const metrics=await api('/desk/api/analytics');
  const article=$('budget-label').closest('article');
  // Keep the existing IDs for the next refresh; hide technical budget controls here.
  for(const item of Array.from(article.children))item.hidden=true;
  article.querySelector('.operational-work')?.remove();
  article.append(el('div',{class:'operational-work'},el('h2',{},'Do obsługi'),
    el('div',{class:'state-row'},'Eskalacje',badge(String(data.escalated),data.escalated?'warn':'neutral')),
    el('div',{class:'state-row'},'Przekroczony termin reakcji',badge(String(metrics.sla.overdue_response),metrics.sla.overdue_response?'bad':'neutral')),
    el('div',{class:'state-row'},'Przekroczony termin rozwiązania',badge(String(metrics.sla.overdue_resolution),metrics.sla.overdue_resolution?'bad':'neutral')),
    el('div',{class:'state-row'},'Oczekujące automatyzacje',badge(String(data.automation_pending))),
    el('p',{class:'hint'},!data.paid_approved?'Analiza AI jest wstrzymana. Obsługuj zgłoszenia ręcznie.':data.live_enabled?'Rekomendacje AI są dostępne w ramach zatwierdzonego budżetu.':'Rekomendacje AI są wyłączone w ustawieniach.'),
    el('div',{class:'actions'},action('Otwórz kolejkę',()=>openQueue()),action('Po terminie',()=>openQueue({overdue:true})),action('Sprawdź SLA',()=>showView('sla')))));
}

async function loadIdentityAdministration(){
  const users=await api('/auth/users');
  let panel=$('identity-administration');
  if(!panel){panel=el('article',{id:'identity-administration',class:'card'});$('view-settings').append(panel);}
  panel.replaceChildren(el('h2',{},'Użytkownicy i dostęp'),el('p',{class:'hint'},'Zmiana roli, wyłączenie konta lub reset hasła unieważnia sesje użytkownika. Konto firmowe wiążemy z issuer i sub dostawcy OIDC, nie z samym adresem e-mail.'));
  const roleOptions=[['employee','Pracownik'],['consultant','Konsultant IT'],['admin','Administrator']];
  for(const user of users){
    const form=el('form',{class:'user-editor'},el('div',{},el('strong',{},user.name),el('small',{},user.login+' · '+(user.authentication==='sso'?'SSO':'Konto lokalne'))),
      selectField('role','Rola',roleOptions,user.role),el('label',{class:'check'},el('input',{name:'active',type:'checkbox',checked:user.active}),' Aktywny'),el('button',{class:'secondary'},'Zapisz dostęp'));
    if(user.authentication==='local')form.append(el('label',{},'Nowe hasło tymczasowe (opcjonalnie)',el('input',{name:'password',type:'password',minLength:14,maxLength:128,autocomplete:'new-password'})));
    trackForm(form);
    form.onsubmit=event=>{event.preventDefault();operate(async()=>{
      if(!discardChanges($('view-settings'),[form]))return;
      await api('/auth/users/'+user.id,'PATCH',{revision:user.revision,role:form.elements.role.value,active:form.elements.active.checked,password:form.elements.password?.value||null});
      await loadSettings();notice('Zapisano uprawnienia. Poprzednie sesje użytkownika unieważniono.');
    });};panel.append(form);
  }
  const form=el('form',{class:'form-grid'},el('h3',{},'Dodaj użytkownika'),
    el('label',{},'Login',el('input',{name:'login',required:true,maxLength:254,autocomplete:'off'})),
    el('label',{},'Imię i nazwisko',el('input',{name:'name',required:true,maxLength:150})),selectField('role','Rola',roleOptions,'employee'),
    selectField('method','Logowanie',[['local','Konto lokalne'],['sso','Firmowe SSO']],'local'),
    el('label',{},'Hasło tymczasowe (konto lokalne)',el('input',{name:'password',type:'password',required:true,minLength:14,maxLength:128,autocomplete:'new-password'})),
    el('label',{hidden:true},'Identyfikator sub z firmowego OIDC',el('input',{name:'oidc_subject',maxLength:255})),el('button',{class:'primary'},'Dodaj konto'));
  form.elements.method.onchange=()=>{const local=form.elements.method.value==='local';form.elements.password.required=local;form.elements.password.closest('label').hidden=!local;form.elements.oidc_subject.required=!local;form.elements.oidc_subject.closest('label').hidden=local;};
  trackForm(form);
  form.onsubmit=event=>{event.preventDefault();operate(async()=>{
    if(!discardChanges($('view-settings'),[form]))return;
    const f=form.elements;await api('/auth/users','POST',{login:f.login.value,name:f.name.value,role:f.role.value,password:f.method.value==='local'?f.password.value:null,oidc_subject:f.method.value==='sso'?f.oidc_subject.value:null});
    await loadSettings();notice('Konto utworzono. Hasło tymczasowe przekaż bezpiecznym kanałem, poza zgłoszeniami.');
  });};panel.append(form);
  const audit=el('details',{},el('summary',{},'Dziennik zdarzeń'));
  const log=el('div',{id:'security-audit-table'});let offset=0;
  const load=async()=>{
    const data=await api('/auth/audit?'+new URLSearchParams({limit:50,offset}));
    const names={'auth.login':'Logowanie','auth.logout':'Wylogowanie','auth.login_failed':'Nieudana próba logowania','auth.password_changed':'Zmiana hasła','auth.user_created':'Utworzenie konta','auth.user_updated':'Zmiana uprawnień','settings.updated':'Zmiana ustawień','team.created':'Dodanie zespołu','team.updated':'Zmiana zespołu','knowledge.created':'Dodanie artykułu','knowledge.updated':'Zmiana artykułu','knowledge.deleted':'Usunięcie artykułu'};
    table(log.id,['Data','Zdarzenie','Wykonawca','Zgłoszenie'],data.items.map(row=>[date(row.created_at),names[row.action]||row.action.replaceAll('.',' · ').replaceAll('_',' '),row.actor_name||row.actor,row.ticket_id?action('#'+row.ticket_id,()=>openTicket(row.ticket_id),'text-button'):'-']),'Brak zdarzeń.');
    prev.hidden=offset===0;next.hidden=offset+50>=data.total;count.textContent=`${Math.min(offset+1,data.total)}-${Math.min(offset+50,data.total)} z ${data.total}`;
  };
  const prev=action('← Poprzednie',async()=>{offset=Math.max(0,offset-50);await load();});
  const next=action('Następne →',async()=>{offset+=50;await load();});
  const count=el('span');
  audit.append(action('Odśwież dziennik',load),log,el('div',{class:'pagination'},prev,count,next));
  audit.ontoggle=()=>{if(audit.open&&!log.childNodes.length)operate(load);};panel.append(audit);
}
