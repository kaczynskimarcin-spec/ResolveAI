import assert from 'node:assert/strict';
import {browserScenario,until} from './browser_harness.mjs';

await browserScenario('tests/itsm_browser_server.py',async({origin,evaluate,navigate,requests,screenshot})=>{
  await navigate('/desk');
  await until(()=>evaluate("document.querySelectorAll('.metric').length===4 && !state.busy"),'desk');
  await evaluate("document.querySelector('[data-view=settings]').click()");
  await until(()=>evaluate("state.view==='settings' && !state.busy"),'settings');
  await evaluate("if(!state.technical)document.getElementById('technical-toggle').click();document.querySelector('[data-view=evaluation]').click()");
  await until(()=>evaluate("document.getElementById('experiment-count') && !state.busy"),'experiment form');
  const paid=()=>requests.filter(r=>r.method==='POST'&&(/\/advance$|\/semantic-search$/.test(r.url)));
  assert.equal(paid().length,0,'Entering evaluation never invokes paid API');
  await evaluate("document.getElementById('experiment-count').value=3;document.getElementById('experiment-budget').value=.01;document.getElementById('semantic-query').value='Awaria połączenia zdalnego'");
  assert.equal(paid().length,0,'Typing and changing settings never invokes paid API');
  await evaluate("var plan=Array.from(document.querySelectorAll('#controlled-evaluation button')).find(b=>b.textContent.includes('Przygotuj plan'));plan.click();plan.click()");
  await until(()=>evaluate("document.getElementById('experiment-consent') && !state.busy"),'planned');
  assert.equal(requests.filter(r=>r.method==='POST'&&r.url.endsWith('/experiments')).length,1,'Double click creates one plan');
  assert.equal(paid().length,0,'Planning is free');
  assert.equal(await evaluate("Array.from(document.querySelectorAll('#experiment-detail button')).find(b=>b.textContent.includes('Uruchom płatne')).disabled"),true);
  await evaluate("var c=document.getElementById('experiment-consent');c.checked=true;c.dispatchEvent(new Event('change'));Array.from(document.querySelectorAll('#experiment-detail button')).find(b=>b.textContent.includes('Uruchom płatne')).click()");
  await until(()=>evaluate("!experimentExecuting && document.getElementById('notice').textContent.includes('OPENAI_EVALUATION_ENABLED')"),'server opt-in blocks');
  assert.equal(paid().length,1,'One explicit dispatch, server rejects disabled opt-in before SDK');
  assert.equal(await evaluate("document.getElementById('experiment-consent').checked"),false,'Consent resets after error');
  await evaluate(`window.originalFetch=window.fetch;window.searchBodies=[];window.fetch=async(...args)=>{
    if(String(args[0]).endsWith('/rag/semantic-search')){window.searchBodies.push(JSON.parse(args[1].body));throw new TypeError('Simulated lost HTTP response');}
    return window.originalFetch(...args);
  };document.getElementById('semantic-query').closest('details').open=true`);
  for(let attempt=1;attempt<=2;attempt++){
    await evaluate("document.getElementById('semantic-consent').checked=true;Array.from(document.querySelectorAll('#controlled-evaluation button')).find(b=>b.textContent.includes('Wyszukaj semantycznie')).click()");
    await until(()=>evaluate(`window.searchBodies.length===${attempt} && !state.busy`),'lost response '+attempt);
    assert.equal(await evaluate("document.getElementById('semantic-consent').checked"),false);
  }
  assert.equal(await evaluate('window.searchBodies[0].request_id===window.searchBodies[1].request_id'),true,'Lost search response retains its request ID');
  await evaluate('window.fetch=window.originalFetch');
  const response=await fetch(origin+'/desk/api/experiments');const runs=await response.json();
  assert.equal(runs.length,1);assert.equal(runs[0].step,0);assert.equal(runs[0].charged_usd,0);
  await screenshot('resolveai-controlled-evaluation.png');
  await navigate('/desk');
  await until(()=>evaluate("document.querySelectorAll('.metric').length===4 && !state.busy"),'reloaded');
  await evaluate("document.querySelector('[data-view=evaluation]').click()");
  await until(()=>evaluate("document.getElementById('experiment-count') && !state.busy"),'restored list');
  assert.equal(paid().length,1,'Reload never resumes paid work');
  console.log('PASS: manual count/budget planning, single submit, no API on typing/page load, explicit consent, disabled server opt-in, stable search ID after lost response, no automatic resume.');
});
