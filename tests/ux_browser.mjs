// Functional UX regression: installed browser, disposable PostgreSQL, mock AI only.
import assert from 'node:assert/strict';
import {browserScenario,until} from './browser_harness.mjs';

await browserScenario('desk',async({origin,evaluate,ready,navigate,cdp,requests,screenshot})=>{
  const call=async(path,method='GET',body)=>{
    const response=await fetch(origin+path,{method,headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined});
    assert.ok(response.ok,`${method} ${path}: ${response.status}`);
    return response.status===204?null:response.json();
  };
  const click=async expression=>{await evaluate(`${expression}.click()`);await ready();};
  const view=async name=>{await click(`document.querySelector('[data-view=${name}]')`);assert.equal(await evaluate('state.view'),name);};
  const submit=async expression=>{await evaluate(expression+'.requestSubmit()');await ready();};
  const tab=async name=>click(`Array.from(document.querySelectorAll('.detail-tabs button')).find(b=>b.textContent===${JSON.stringify(name)})`);

  // Seed only this disposable database; the controls under test still use real HTTP.
  const team=await call('/desk/api/teams','POST',{name:'Sieć',description:'VPN i łączność',active:true});
  const support=await call('/desk/api/teams','POST',{name:'Workplace',description:'Sprzęt',active:true});
  for(let i=0;i<32;i++)await call('/tickets','POST',{title:`Audyt ${String(i).padStart(2,'0')} VPN`,description:'VPN timeout. Zwykły Internet działa.'});
  for(let i=0;i<31;i++)await call('/desk/api/knowledge','POST',{title:`Procedura ${String(i).padStart(2,'0')} VPN`,content:'VPN: sprawdź stan połączenia w zatwierdzonym kliencie i zapisz komunikat.',active:true,employee_visible:false});
  await navigate('/desk');await until(()=>evaluate("document.querySelectorAll('.metric').length===4 && !state.busy"),'initial data');
  assert.equal(await evaluate("document.querySelectorAll('.sidebar .nav').length"),5);
  assert.equal(await evaluate("document.querySelector('.technical-links').getBoundingClientRect().width"),0);
  await click("document.querySelector('.skip-link')");
  assert.equal(await evaluate("document.activeElement.id"),'workspace-main');
  assert.equal(await evaluate('state.view'),'overview');

  // A slow background snapshot must neither disable controls nor overwrite a newer read.
  await evaluate(`window.realFetch=window.fetch;window.delayOverview=true;window.fetch=async(...args)=>{
    const response=await window.realFetch(...args);
    if(args[0]==='/desk/api/overview'&&window.delayOverview){window.delayOverview=false;await new Promise(resolve=>{window.releaseOverview=resolve;});}
    return response;
  };operate(()=>loadOverview(true),{background:true});void 0`);
  await until(()=>evaluate('typeof window.releaseOverview===\'function\''),'background snapshot waiting');
  assert.equal(await evaluate("document.getElementById('overview-refresh').disabled"),false,'Polling leaves controls enabled');
  await call('/tickets','POST',{title:'Nowszy odczyt',description:'Kontrola wyścigu odświeżeń'});
  await click("document.getElementById('overview-refresh')");
  const freshMetrics=await evaluate("document.getElementById('kpi-cards').textContent");
  await evaluate('window.releaseOverview()');await until(()=>evaluate('!state.polling'),'background finished');
  assert.equal(await evaluate("document.getElementById('kpi-cards').textContent"),freshMetrics,'Discard late background response');
  await evaluate('window.fetch=window.realFetch');

  await view('tickets');
  assert.match(await evaluate("document.getElementById('ticket-count').textContent"),/1-30 z 33/);
  await click("document.getElementById('tickets-next')");
  assert.match(await evaluate("document.getElementById('ticket-count').textContent"),/31-33 z 33/);
  await click("document.getElementById('tickets-prev')");
  await evaluate("document.getElementById('ticket-query').value='Audyt 07';document.getElementById('ticket-query').focus()");
  await cdp('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13,text:'\r',unmodifiedText:'\r'});
  await cdp('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
  await until(()=>evaluate("state.filters.q==='Audyt 07' && !state.busy"),'Enter submits filter');
  assert.equal(await evaluate("document.querySelectorAll('#ticket-table tbody tr').length"),1,'Enter applies the filter');
  await click("document.getElementById('ticket-reset')");
  assert.equal(await evaluate("document.querySelectorAll('#ticket-table tbody tr').length"),30);
  await evaluate("document.getElementById('ticket-status').value='resolved';document.getElementById('ticket-priority').value='high';document.getElementById('only-escalated').checked=true");
  await submit("document.getElementById('ticket-filters')");
  assert.match(await evaluate("document.getElementById('ticket-table').textContent"),/Brak zgłoszeń/);
  await click("document.getElementById('ticket-reset')");

  await click("document.getElementById('new-ticket')");
  assert.equal(await evaluate("document.getElementById('create-form').checkValidity()"),false,'Native validation prevents an empty POST');
  // Lost HTTP response after a successful insert: retry must reuse the request ID.
  await evaluate(`window.realFetch=window.fetch;window.createKeys=[];window.loseOnce=true;window.fetch=async(...args)=>{
    if(args[0]==='/tickets'&&args[1]?.method==='POST'){
      window.createKeys.push(args[1].headers['Idempotency-Key']);
      const response=await window.realFetch(...args);
      if(window.loseOnce){window.loseOnce=false;throw new TypeError('Lost response');}return response;
    }return window.realFetch(...args);
  };var f=document.getElementById('create-form');f.elements.title.value='Kontrola ponowienia VPN';f.elements.description.value='VPN timeout';f.requestSubmit();f.requestSubmit()`);await ready();
  assert.equal(await evaluate('window.createKeys.length'),1);
  assert.equal(await evaluate("document.getElementById('create-form').elements.title.value"),'Kontrola ponowienia VPN');
  assert.match(await evaluate("document.querySelector('#create-dialog .dialog-notice').textContent"),/Brak połączenia/);
  await submit("document.getElementById('create-form')");
  assert.equal(await evaluate('window.createKeys[0]===window.createKeys[1]'),true);
  assert.equal((await call('/desk/api/tickets')).total,34,'Retry does not duplicate tickets');
  await evaluate('window.fetch=window.realFetch');

  const ticketId=await evaluate('state.ticket.id');
  await click("document.querySelector('#detail-content .mode-box button.primary')");
  assert.equal(await evaluate("document.querySelector('.detail-tabs button[aria-pressed=true]').textContent"),'Rekomendacje');
  await evaluate("document.querySelector('.review-note textarea').value='Brak potwierdzenia diagnozy'");
  await click("Array.from(document.querySelectorAll('.analysis-card button')).find(b=>b.textContent==='Odrzuć rekomendację')");
  assert.match(await evaluate("document.getElementById('detail-content').textContent"),/Odrzucona/);
  await tab('Obsługa');
  await evaluate(`var f=document.querySelector('[data-work-form]');f.elements.team_id.value='${team.id}';f.querySelector('[name=supporting_team_ids][value="${team.id}"]').checked=true;f.elements.note.value='Korekta';f.requestSubmit()`);await ready();
  assert.match(await evaluate("document.querySelector('#ticket-dialog .dialog-notice').textContent"),/Główny zespół/);
  await evaluate(`var f=document.querySelector('[data-work-form]');f.querySelector('[name=supporting_team_ids][value="${team.id}"]').checked=false;f.querySelector('[name=supporting_team_ids][value="${support.id}"]').checked=true;f.elements.status.value='in_progress';f.elements.priority.value='high';f.elements.escalated.checked=true;f.elements.escalated.dispatchEvent(new Event('change',{bubbles:true}));f.elements.escalation_reason.value='Wymagana diagnostyka sieci';f.elements.record_response.checked=true;f.elements.add_handling_minutes.value='4';f.requestSubmit()`);await ready();
  const stored=(await call('/desk/api/tickets/'+ticketId)).ticket;
  assert.equal(stored.escalated,true);assert.equal(stored.handling_minutes,4);assert.deepEqual(stored.supporting_team_ids,[support.id]);
  await tab('Historia');
  assert.match(await evaluate("document.querySelector('[data-event=\"ticket.manual_update\"]').closest('.audit-entry').textContent"),/Korekta/);
  await tab('Obsługa');
  await evaluate("var f=document.querySelector('[data-work-form]');f.elements.note.value='Robocza notatka';window.confirmCount=0;window.confirm=()=>{window.confirmCount++;return false;}");
  await click("document.querySelector('[data-close=ticket-dialog]')");
  assert.equal(await evaluate("document.getElementById('ticket-dialog').open"),true,'Cancel close preserves edit');
  assert.equal(await evaluate("document.querySelector('[data-work-form]').elements.note.value"),'Robocza notatka');
  await evaluate('window.confirm=()=>true');await click("document.querySelector('[data-close=ticket-dialog]')");
  await view('analyses');await click("document.getElementById('analyses-refresh')");
  assert.match(await evaluate("document.getElementById('analysis-table').textContent"),/Odrzucona/);
  await view('sla');
  await evaluate("document.querySelector('.policy-details').open=true;var f=document.querySelector('.policy-form');f.elements.enabled.checked=true;f.elements.high_response.value=15;f.requestSubmit()");await ready();
  assert.equal((await call('/desk/api/sla')).policies.find(p=>p.priority==='high').response_minutes,15);
  await click("Array.from(document.querySelectorAll('#view-sla button')).find(b=>b.textContent==='Sprawdź terminy')");

  await view('knowledge');
  await click("document.getElementById('knowledge-next')");
  assert.match(await evaluate("document.getElementById('knowledge-count').textContent"),/31-31 z 31/);
  await click("document.getElementById('knowledge-prev')");
  await evaluate("document.getElementById('knowledge-query').value='Procedura 07'");await submit("document.getElementById('knowledge-filters')");
  assert.equal(await evaluate("document.querySelectorAll('#knowledge-table tbody tr').length"),1);
  await click("document.getElementById('knowledge-reset')");
  await click("document.getElementById('new-document')");
  await evaluate("var f=document.getElementById('document-form');f.elements.title.value='Instrukcja audytu';f.elements.content.value='VPN: zweryfikuj komunikat.';f.elements.employee_visible.checked=true;f.requestSubmit()");await ready();
  await click("Array.from(document.querySelectorAll('#knowledge-table .text-button')).find(b=>b.textContent==='Instrukcja audytu')");
  await evaluate("var f=document.getElementById('document-form');f.elements.active.checked=false;f.requestSubmit()");await ready();
  assert.match(await evaluate("document.getElementById('knowledge-table').textContent"),/Archiwalny/);
  await click("Array.from(document.querySelectorAll('#knowledge-table .text-button')).find(b=>b.textContent==='Instrukcja audytu')");
  await click("document.getElementById('delete-document')");
  assert.equal(await evaluate("document.getElementById('knowledge-table').textContent.includes('Instrukcja audytu')"),false);
  await click("document.getElementById('knowledge-next')");
  await click("document.querySelector('#knowledge-table .text-button')");
  await click("document.getElementById('delete-document')");
  assert.match(await evaluate("document.getElementById('knowledge-count').textContent"),/1-30 z 30/,'Deleting the only last-page row returns to the previous page');
  await evaluate("document.querySelector('#search-form input').value='xxxxnonexistent'");await submit("document.getElementById('search-form')");
  assert.match(await evaluate("document.getElementById('search-results').textContent"),/Brak dopasowań/);

  await view('settings');
  assert.equal(await evaluate("document.querySelectorAll('.settings-group').length"),4);
  await evaluate("var f=document.querySelector('#team-list form');f.elements.description.value='Sieć i zdalne połączenia';f.elements.active.checked=false;f.requestSubmit()");await ready();
  assert.equal((await call('/desk/api/teams')).find(t=>t.id===team.id).active,false);
  await evaluate("var f=document.querySelector('#team-list form');f.elements.active.checked=true;f.requestSubmit()");await ready();
  await evaluate("document.getElementById('settings-form').elements.rag_mode.value='semantic_openai'");await submit("document.getElementById('settings-form')");
  assert.equal(await evaluate("document.getElementById('settings-form').elements.rag_mode.value"),'semantic_openai','Existing semantic mode survives settings save');
  await evaluate("document.getElementById('settings-form').elements.rag_mode.value='text'");await submit("document.getElementById('settings-form')");
  // Optimistic concurrency must retain the user's prompt, not silently overwrite it.
  const config=await call('/desk/api/settings');await call('/desk/api/settings','PUT',{...config,baseline_minutes:25});
  await evaluate("document.getElementById('settings-form').elements.system_prompt.value='Robocze zasady audytu'");await submit("document.getElementById('settings-form')");
  assert.match(await evaluate("document.getElementById('notice').textContent"),/Zachowano edycję/);
  assert.equal(await evaluate("document.getElementById('settings-form').elements.system_prompt.value"),'Robocze zasady audytu');
  await evaluate('window.confirm=()=>false');await click("document.querySelector('[data-view=knowledge]')");
  assert.equal(await evaluate('state.view'),'settings');
  await evaluate('window.confirm=()=>true');await view('settings');
  await click("document.getElementById('technical-toggle')");
  assert.ok(await evaluate("document.querySelector('[data-view=evaluation]').getBoundingClientRect().width>0"));
  await click("document.getElementById('technical-toggle')");
  // Transient error and malformed response do not reset a form or break navigation.
  await evaluate(`window.fetch=async(...args)=>String(args[0])==='/desk/api/settings'&&args[1]?.method==='PUT'?new Response(JSON.stringify({detail:'Unavailable'}),{status:503,headers:{'Content-Type':'application/json'}}):window.realFetch(...args);document.getElementById('settings-form').elements.baseline_minutes.value=27`);
  await submit("document.getElementById('settings-form')");
  assert.match(await evaluate("document.getElementById('notice').textContent"),/chwilowo niedostępna/);
  assert.equal(await evaluate("document.getElementById('settings-form').elements.baseline_minutes.value"),'27');
  await evaluate(`window.fetch=async(...args)=>String(args[0])==='/desk/api/settings'&&args[1]?.method==='PUT'?new Response(JSON.stringify({detail:[{loc:['body','system_prompt'],msg:'Invalid'}]}),{status:422,headers:{'Content-Type':'application/json'}}):window.realFetch(...args)`);
  await submit("document.getElementById('settings-form')");
  assert.match(await evaluate("document.getElementById('notice').textContent"),/Sprawdź pola/);
  await evaluate(`window.fetch=async(...args)=>String(args[0])==='/desk/api/settings'&&args[1]?.method==='PUT'?new Response('invalid json',{status:200}):window.realFetch(...args)`);
  await submit("document.getElementById('settings-form')");
  assert.match(await evaluate("document.getElementById('notice').textContent"),/poprawnej odpowiedzi/);
  await evaluate(`window.fetch=async(...args)=>String(args[0])==='/desk/api/settings'&&args[1]?.method==='PUT'?new Promise(resolve=>{window.finishSave=()=>resolve(new Response(JSON.stringify({detail:'Unavailable'}),{status:503,headers:{'Content-Type':'application/json'}}));}):window.realFetch(...args);document.getElementById('settings-form').requestSubmit()`);
  assert.equal(await evaluate("document.getElementById('app-progress').hidden"),false,'Visible loading state');
  assert.equal(await evaluate("document.getElementById('settings-form').inert"),true,'Prevent editing a submitted snapshot while saving');
  await evaluate('window.finishSave()');await ready();
  assert.equal(await evaluate("document.getElementById('settings-form').inert"),false,'Editing recovers after failure');
  await evaluate('window.fetch=window.realFetch');await view('analytics');
  assert.match(await evaluate("document.getElementById('view-analytics').textContent"),/Szacowane oszczędności netto/);
  await screenshot('resolveai-reports-redesign.png');
  // Comfort: live filters, tiles leading to work, row click, one-click start, prev/next and detail refresh with focus inside.
  await evaluate("document.querySelector('#kpi-cards button:nth-child(2)').click()");await ready();
  await until(()=>evaluate("state.view==='tickets'&&!state.busy&&document.getElementById('only-awaiting').checked"),'tile opens the filtered queue');
  assert.equal(await evaluate("document.getElementById('filter-count').textContent"),'1');
  await click("document.getElementById('ticket-reset')");
  await evaluate("var q=document.getElementById('ticket-query');q.focus();q.value='Audyt 0';q.dispatchEvent(new Event('input',{bubbles:true}));q.value='Audyt 09';q.dispatchEvent(new Event('input',{bubbles:true}));void 0");
  await until(()=>evaluate("document.querySelectorAll('#ticket-table tbody tr').length===1"),'search while typing');
  assert.equal(await evaluate("document.activeElement.id"),'ticket-query','Typing keeps focus');
  await click("document.querySelector('#ticket-table tbody tr')");
  const quick=await evaluate('state.ticket.id');
  await click("Array.from(document.querySelectorAll('.quick-actions button')).find(b=>b.textContent==='Weź do obsługi')");
  assert.equal((await call('/desk/api/tickets/'+quick)).ticket.status,'in_progress');
  await evaluate("document.querySelector('[data-close=ticket-dialog]').focus();state.detailPolling=true");
  await call(`/tickets/${quick}`,'PATCH',{title:'Audyt 09 zmieniony w tle'});
  await until(()=>evaluate("document.getElementById('detail-title').textContent.includes('w tle')"),'detail refreshes with focus on a dialog button');
  await click("Array.from(document.querySelectorAll('.quick-actions button')).find(b=>b.textContent==='Rozwiąż…')");
  assert.equal(await evaluate("document.querySelector('[data-work-form]').elements.status.value+document.activeElement.name"),'resolvednote');
  // A solved ticket leads on: to the next one, or into a draft article that stays inactive.
  await evaluate("state.queue=[state.ticket.id,state.ticket.id-1];document.querySelector('[data-work-form]').elements.note.value='Wymieniono przewód';document.querySelector('[data-work-form]').requestSubmit()");await ready();
  assert.ok(await evaluate("Array.from(document.querySelectorAll('.quick-actions button')).some(b=>b.textContent.startsWith('Następne'))"));
  await click("Array.from(document.querySelectorAll('.quick-actions button')).find(b=>b.textContent==='Zapisz jako instrukcję')");
  assert.deepEqual(await evaluate("(()=>{const f=document.getElementById('document-form').elements;return [state.view,f.active.checked,f.content.value.includes('Rozwiązanie: Wymieniono przewód')]})()"),['knowledge',false,true]);
  await click("document.querySelector('[data-close=document-dialog]')");await view('tickets');
  await click("document.getElementById('ticket-reset')");await click("document.querySelector('#ticket-table tbody tr')");
  await click("document.querySelector('[data-close=ticket-dialog]')");
  await click("document.getElementById('ticket-reset')");
  await click("document.querySelector('#ticket-table tbody tr')");
  const opened=await evaluate('state.ticket.id');
  assert.equal(await evaluate("document.getElementById('detail-prev').disabled"),true);
  await click("document.getElementById('detail-next')");
  assert.notEqual(await evaluate('state.ticket.id'),opened);
  assert.equal(await evaluate("document.getElementById('detail-prev').disabled"),false,'Previous unlocks after moving on');
  await click("document.querySelector('[data-close=ticket-dialog]')");
  // Invalid value in collapsed settings must become visible instead of silently blocking the save.
  await view('settings');
  await evaluate("document.getElementById('settings-form').elements.confidence_threshold.value='2'");await submit("document.getElementById('settings-form')");
  assert.equal(await evaluate("document.querySelector('.advanced').open"),true);
  await view('analytics');
  // Browser history restores a view; loading never invokes AI.
  await view('knowledge');await evaluate('history.back()');
  await until(()=>evaluate("state.view==='analytics' && !state.busy"),'history restores reports');
  await cdp('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:false});
  for(const name of ['overview','tickets','analyses','sla','knowledge','analytics','settings']){
    await view(name);
    assert.equal(await evaluate('document.documentElement.scrollWidth<=window.innerWidth'),true,`No page overflow: ${name}`);
    if(name==='tickets')await screenshot('resolveai-queue-mobile-redesign.png');
  }
  await screenshot('resolveai-settings-mobile-redesign.png');
  await cdp('Emulation.clearDeviceMetricsOverride');await view('tickets');
  await screenshot('resolveai-queue-redesign.png');
  for(const path of ['/portal','/playground','/docs'])assert.equal((await fetch(origin+path)).status,200,'Existing link: '+path);
  assert.equal(requests.filter(r=>r.method==='POST'&&/\/advance$|\/semantic-search$|\/playground\/generate$/.test(r.url)).length,0);
  console.log('PASS: UX audit - five navigation areas, hidden tools, skip focus, Enter/reset filters, pagination, lost-response idempotency, rejected recommendation, manual routing/SLA/time, readable audit, dirty-close/navigation, KB lifecycle, settings conflict/503 preservation, history and seven mobile views. No paid API.');
});
