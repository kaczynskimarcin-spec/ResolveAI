// The demo exactly as scripts.run_demo starts it: no n8n, no clicks by a consultant, no paid AI.
import assert from 'node:assert/strict';
import {browserScenario,until} from './browser_harness.mjs';

await browserScenario('showcase',async({evaluate,ready,navigate,requests,screenshot})=>{
 const report=async text=>{
  await evaluate(`var f=document.getElementById('issue-form');f.elements.description.value=${JSON.stringify(text)};f.requestSubmit()`);
  await until(()=>evaluate("!busy&&document.getElementById('issue-form').elements.description.value===''"),'submitted');
  return evaluate("fetch('/desk/api/tickets/'+current.ticket_id).then(r=>r.json()).then(d=>({...d.ticket,portal:current,review:d.analyses[0].review,policy:d.sla.policy.priority}))");
 };
 await navigate('/portal');await until(()=>evaluate("document.querySelector('#cases').textContent.includes('Nie masz')"),'portal');await ready();
 assert.equal(await evaluate("document.querySelectorAll('#issue-form input,#issue-form textarea').length"),1,'One field to fill in');

 const vpn=await report('VPN nie łączy się z domu. Internet działa.');
 assert.equal(vpn.title,'VPN nie łączy się z domu');assert.deepEqual(vpn.categories,['network']);assert.equal(vpn.portal.state,'recommended');
 const steps=await evaluate("document.querySelector('.answer').textContent");
 assert.match(steps,/^1\. /);assert.match(steps,/Sprawdź: /);assert.doesNotMatch(steps,/MOCK|Triage|fikcyjna/);
 await screenshot('resolveai-portal-steps.png');

 const phishing=await report('Dostałem podejrzany mail z linkiem do faktury');
 assert.deepEqual([phishing.priority,phishing.policy,phishing.escalated,phishing.status],['high','high',true,'new']);
 assert.equal(phishing.portal.team,'Security Operations');assert.equal(phishing.review,'auto_applied');
 assert.ok(await evaluate("document.getElementById('detail').textContent.includes('Zajmuje się: Security Operations')"));
 await screenshot('resolveai-portal-routed.png');

 const draft=await evaluate("fetch('/desk/api/tickets/"+phishing.id+"').then(r=>r.json()).then(d=>d.analyses[0].result.proposed_response)");
 assert.match(draft,/^Dzień dobry/);assert.doesNotMatch(draft,/laptop|MOCK|Triage/,'The draft never quotes an article about another problem');
 const printer=await report('Drukarka nie drukuje, papier jest');
 assert.equal(printer.portal.state,'recommended');
 await evaluate(`current=null;document.querySelector('.case[data-id="${phishing.portal.id}"]').click()`);await ready();

 // A ticket phoned in to the desk is routed by the built-in worker.
 const phoned=await evaluate("fetch('/tickets',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:'VPN rozłącza się',description:'VPN timeout, Internet działa'})}).then(r=>r.json())");
 await until(()=>evaluate(`fetch('/desk/api/tickets/${phoned.id}').then(r=>r.json()).then(d=>d.automation[0]?.status==='done'&&d.ticket.category==='network'&&!!d.ticket.team_id)`),'worker routes the ticket');

 // The reply reaches the open portal page by itself.
 await evaluate(`fetch('/desk/api/tickets/${phishing.id}/messages',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({request_id:crypto.randomUUID(),body:'Nie otwieraj linku.'})})`);
 await until(()=>evaluate("document.getElementById('detail').textContent.includes('Nie otwieraj linku.')"),'reply appears without refreshing');
 assert.ok(requests.every(r=>!r.url.includes('openai.com')));
 console.log('PASS: one-field portal, instruction steps, automatic triage with matching SLA, built-in worker, live replies and no paid API.');
});
