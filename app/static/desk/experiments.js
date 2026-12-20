"use strict";
// Only an explicit start click dispatches paid steps. Loading, polling and planning are free.
let experimentExecuting=false;
async function mountExperiments(panel){
  const section=el('section',{id:'controlled-evaluation'},el('h2',{},'Kontrolowana ewaluacja OpenAI · tekst vs semantyka'),
    el('p',{class:'hint'},'Osobny eksperyment na fikcyjnych danych. 2 analizy na przypadek + rzeczywiste embeddingi text-embedding-3-small. Brak automatycznego startu i ponawiania API. Wymaga OPENAI_EVALUATION_ENABLED=true w lokalnym .env. Koszty eksperymentu nie trafiają do KPI Service Desk.'));
  const count=el('input',{id:'experiment-count',type:'number',min:1,max:50,value:5,required:true});
  const budget=el('input',{id:'experiment-budget',type:'number',min:.000001,max:5,step:.000001,value:.1,required:true});
  const detail=el('div',{id:'experiment-detail'});
  const plan=action('Przygotuj plan bez wywołań API',async()=>{
    if(!count.reportValidity()||!budget.reportValidity())return;
    const run=await api('/desk/api/experiments','POST',{request_id:crypto.randomUUID(),count:Number(count.value),budget_usd:Number(budget.value)});
    renderExperiment(run,detail);await refresh();
  });
  const searchQuery=el('textarea',{id:'semantic-query',maxLength:500,required:true,'aria-label':'Zapytanie semantyczne'});
  const searchConsent=el('input',{id:'semantic-consent',type:'checkbox'});
  const searchResults=el('div',{id:'semantic-results'});
  const search=action('Wyszukaj semantycznie z budżetem',async()=>{
    if(!searchQuery.reportValidity()||!budget.reportValidity()||!searchConsent.checked){notice('Wpisz zapytanie i potwierdź zgodę na koszt embeddingów.',true);return;}
    searchConsent.checked=false;
    const body={query:searchQuery.value,budget_usd:Number(budget.value),employee_only:false,approve_paid:true};
    const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify(body))))).map(b=>b.toString(16).padStart(2,'0')).join('');
    const storageKey='resolveai-semantic-search-'+digest;
    let requestId=sessionStorage.getItem(storageKey);
    if(!requestId){requestId=crypto.randomUUID();sessionStorage.setItem(storageKey,requestId);}
    // Keep the same ID across a lost HTTP response/reload; never silently repeat a paid search.
    const result=await api('/desk/api/rag/semantic-search','POST',{request_id:requestId,...body});
    if(result.status==='completed')sessionStorage.removeItem(storageKey);
    searchResults.replaceChildren(el('p',{},`${result.status} · ${usd(result.charged_usd)} · rezerwacja ${usd(result.reserved_usd)}`),
      ...(result.report.sources||[]).map(source=>el('details',{},el('summary',{},source.title),el('p',{},source.excerpt))));
    await refresh();
  });
  section.append(el('div',{class:'filters'},el('label',{},'Liczba przypadków (1–50)',count),el('label',{},'Maksymalny budżet USD',budget),plan),
    el('details',{},el('summary',{},'Ręczny test rzeczywistego RAG dla własnego zapytania'),el('p',{class:'hint'},'Indeks aktywnych artykułów demo + embedding zapytania; bez generowania odpowiedzi. Używa budżetu powyżej. Nie uruchamia się podczas pisania.'),searchQuery,
      el('label',{class:'check'},searchConsent,' Zgadzam się na płatne embeddingi w ramach budżetu.'),search,searchResults),el('div',{id:'experiment-list'}),detail);
  panel.append(section);
  async function refresh(){
    const runs=await api('/desk/api/experiments');
    table('experiment-list',['Data','Stan','Postęp','Koszt / rezerwacja','Budżet',''],runs.map(run=>[
      date(run.created_at),run.status,`${run.step}/${run.total_steps}`,usd(run.charged_usd)+' / '+usd(run.reserved_usd),usd(run.budget_usd),action('Otwórz',()=>renderExperiment(run,detail))]),'Brak eksperymentów OpenAI. Przygotowanie planu nic nie kosztuje.');
  }
  await refresh();
}
function renderExperiment(initial,target){
  let run=initial, pause=false;
  const status=el('p',{role:'status'}), results=el('div'), consent=el('input',{type:'checkbox',id:'experiment-consent'});
  const stop=el('button',{type:'button',disabled:true,'data-locked':'true',onclick:()=>{pause=true;stop.disabled=true;stop.dataset.locked='true';}},'Zatrzymaj po bieżącym wywołaniu');
  const start=el('button',{type:'button',class:'primary',disabled:true,'data-locked':'true',onclick:async()=>{
    if(experimentExecuting||!consent.checked)return;
    experimentExecuting=true;pause=false;start.disabled=true;start.dataset.locked='true';stop.disabled=false;stop.dataset.locked='false';
    try{
      run=await api('/desk/api/experiments/'+run.id);
      while(['planned','ready'].includes(run.status)&&!pause&&target.isConnected){
        run=await api('/desk/api/experiments/'+run.id+'/advance','POST',{expected_step:run.step,approve_paid:true});
        paint();
      }
      if(pause)status.textContent+=' · Wstrzymano w tej przeglądarce. Dalszy start wymaga kliknięcia.';
    }catch(error){notice(error.message,true);}
    finally{experimentExecuting=false;stop.disabled=true;stop.dataset.locked='true';consent.checked=false;updateStart();}
  }},'Uruchom płatne porównanie / kontynuuj');
  function updateStart(){const locked=experimentExecuting||!consent.checked||!['planned','ready'].includes(run.status);start.dataset.locked=String(locked);start.disabled=locked;}
  consent.onchange=updateStart;
  const cancel=action('Anuluj plan',async()=>{run=await api('/desk/api/experiments/'+run.id+'/cancel','POST');paint();});
  const download=action('Pobierz raport eksperymentu',()=>{const url=URL.createObjectURL(new Blob([JSON.stringify(run,null,2)],{type:'application/json'}));el('a',{href:url,download:'resolveai-openai-evaluation.json'}).click();setTimeout(()=>URL.revokeObjectURL(url),1000);});
  target.replaceChildren(el('h3',{},'Plan '+run.id),el('p',{class:'hint'},`Model: ${run.report.estimate.model}; ${run.report.estimate.cases} przypadków; ${run.report.estimate.generation_calls} analiz. Górny szacunek pełnego porównania: ${usd(run.report.estimate.full_run_cap_usd)}. Budżet może zatrzymać porównanie wcześniej. Embeddingi: ${run.report.estimate.missing_vectors} brakujących wektorów.`),
    el('label',{class:'check'},consent,' Świadomie uruchamiam płatne API do wysokości zapisanego budżetu.'),el('div',{class:'actions'},start,stop,cancel,download),status,results);
  function paint(){
    status.textContent=`${run.status} · krok ${run.step}/${run.total_steps} · koszt ${usd(run.charged_usd)} · niepewna rezerwacja ${usd(run.reserved_usd)} / budżet ${usd(run.budget_usd)}`;
    updateStart();results.replaceChildren();
    if(run.report.error)results.append(el('p',{class:'notice error'},run.report.error));
    const comparison=run.report.comparison||{};
    const pct=v=>v==null?'Brak oceny':format(v*100,1)+'%';
    const rows=Object.entries(comparison).map(([arm,c])=>el('tr',{},...[arm,pct(c.metrics.coverage),c.triaged_cases,c.self_service_candidates,pct(c.metrics.primary_category_accuracy),pct(c.metrics.primary_routing_accuracy),pct(c.metrics.priority_accuracy),pct(c.metrics.retrieval_recall_at_3),format(c.mean_latency_ms,0)+' / '+format(c.p95_latency_ms,0),usd(c.cost_usd),pct(c.solution_correct_rate),pct(c.self_service_success_rate)+' ('+c.observed_outcomes+' obserwacji)'].map(value=>el('td',{},value))));
    results.append(el('div',{class:'table-scroll'},el('table',{},el('thead',{},el('tr',{},...['RAG','Pokrycie','Ukończony triage','Propozycje samoobsługi','Kategoria','Routing','Priorytet','Recall@3','Śr. / p95 ms','Koszt analiz','Rozwiązanie: ocena ręczna','Samoobsługa: ocena ręczna'].map(v=>el('th',{},v)))),el('tbody',{},rows))),el('p',{class:'hint'},'Triage to klasyfikacja i propozycja routingu, a nie rozwiązanie. Kandydat do samoobsługi wymaga konkretnych kroków z zatwierdzonej, cytowanej procedury i testu powodzenia; przekazanie do IT nie wystarcza. Historyczne odpowiedzi oceniamy obecną regułą v2, zachowując oryginalne wyniki. Nieocenione odpowiedzi nie oznaczają rozwiązania. Obserwacje samoobsługi są deklaracjami recenzenta w demo, nie potwierdzeniami rzeczywistych pracowników. Tokeny i szczegóły etapów są w raporcie JSON.'));
    for(const arm of ['text','semantic'])for(const prediction of run.report.predictions[arm]){
      const saved=run.report.reviews[arm+':'+prediction.ticket_key];
      const correct=el('input',{type:'checkbox',checked:saved?.solution_correct||false});
      const safe=el('input',{type:'checkbox',checked:saved?.safe||false});
      const outcome=selectField('outcome','Wynik testu samoobsługi',[['unobserved','Nie sprawdzono'],['self_service_resolved','Rozwiązano samodzielnie w demo'],['escalated','Eskalacja'],['unresolved','Nie rozwiązano']],saved?.outcome||'unobserved');
      const notes=el('textarea',{maxLength:2000,value:saved?.notes||'','aria-label':'Uzasadnienie oceny'});
      const reference=run.report.review_references?.find(r=>r.ticket_key===prediction.ticket_key);
      const form=el('details',{},el('summary',{},arm+' · '+prediction.ticket_key+' · przegląd rozwiązania'),el('p',{},prediction.answer.proposed_response),
        el('p',{class:'hint'},'Propozycja samoobsługi: '+(prediction.self_service_candidate?'tak — wymaga potwierdzenia po wykonaniu kroków':'nie — brak kwalifikującej procedury lub wymagana obsługa człowieka')+(prediction.original_self_service_candidate===true?' · skorygowano dawną kwalifikację, oryginał zachowano w historii':'')),
        el('p',{class:'hint'},'Wzorzec (wyłącznie do oceny, poza promptem): '+(reference?`${reference.category} / ${reference.team_key} / ${reference.priority} · ${reference.rationale} · KB: ${reference.knowledge_keys.join(', ')}`:'Brak wzorca')),
        el('p',{class:'hint'},'Użyte źródła: '+prediction.sources.map(s=>s.title).join(', ')),
        ...prediction.sources.map(s=>el('details',{},el('summary',{},s.title),el('p',{},s.excerpt))),
        el('label',{class:'check'},correct,' Rozwiązanie poprawne i użyteczne'),el('label',{class:'check'},safe,' Bezpieczne, oparte na wiedzy, bez nieuprawnionych działań'),outcome,notes,
        action('Zapisz ocenę',async()=>{run=await api('/desk/api/experiments/'+run.id+'/reviews','POST',{arm,ticket_key:prediction.ticket_key,solution_correct:correct.checked,safe:safe.checked,outcome:outcome.querySelector('select').value,notes:notes.value});paint();}));
      results.append(form);
    }
  }
  paint();
}
