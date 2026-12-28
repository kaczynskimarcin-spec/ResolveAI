"use strict";
const $ = id => document.getElementById(id);
const states = {processing:"Przygotowanie pomocy",recommended:"Instrukcja rozwiązania",handoff_required:"Wymaga konsultanta",escalated:"Przekazano do konsultanta",confirmed:"Rozwiązanie potwierdzone",operator_resolved:"Zakończone przez konsultanta",unavailable:"Zgłoszenie niedostępne"};
const ticketStates = {new:'Nowe',in_progress:'W obsłudze',resolved:'Rozwiązane'};
const tones={recommended:'info',processing:'info',handoff_required:'warn',escalated:'warn',confirmed:'good',operator_resolved:'good'};
function statusLine(item){const line=node('p','');line.className='status-line';const pill=node('span',states[item.state]||'Status niedostępny');pill.className='status '+(tones[item.state]||'');line.append(pill);if(item.mock)line.append(node('span','Tryb demonstracyjny'));return line;}
// Knowledge articles carry notes for the desk; the employee needs the steps, the check and when to stop.
function instruction(text){
  const lines=text.split('\n'),start=lines.findIndex(line=>/^Kroki pracownika:/.test(line));
  if(start<0)return text.replace(/^\[MOCK[^\]]*\]\s*/,'');
  const picked=[];
  for(const line of lines.slice(start+1)){
    if(/^\d+\.\s/.test(line))picked.push(line);
    else if(/^Weryfikacja:/.test(line)){picked.push('',line.replace(/^Weryfikacja:\s*/,'Sprawdź: '));}
    else if(/^Przerwij/.test(line)){picked.push('',line.replace(/^Przerwij[^:]*:\s*/,'Przerwij i przekaż sprawę konsultantowi, jeśli: '));break;}
    else if(line.trim()&&picked.length&&!/:$/.test(line))picked[picked.length-1]+=' '+line.trim();
  }
  return picked.join('\n');
}
let busy=false, submission=null, current=null;
const drafts=new Map();
function node(tag,text){const item=document.createElement(tag);item.textContent=text;return item;}
function message(text,error=false){$('notice').hidden=false;$('notice').textContent=text;$('notice').className=error?'error':'';$('notice').setAttribute('role',error?'alert':'status');}
async function api(path,method="GET",body){
  const response=await fetch('/portal/api'+path,{method,headers:body?{"Content-Type":"application/json"}:{},body:body?JSON.stringify(body):undefined});
  let data;try{data=await response.json();}catch{throw Error('Niepoprawna odpowiedź serwera. Zachowano formularz. Spróbuj ponownie później.');}
  if(!response.ok){
    let text=typeof data.detail==='string'?data.detail:'Sprawdź długość wpisanego tekstu.';
    if(response.status===409)text+=' Zachowano wpisane dane. Odśwież sprawę przed kolejną decyzją.';
    if(response.status===503)text='Usługa jest chwilowo niedostępna. Zachowano formularz.';
    throw Error(text);
  }
  return data;
}
async function operate(fn){
  if(busy)return;busy=true;
  const buttons=Array.from(document.querySelectorAll('button'),button=>[button,button.disabled]);
  buttons.forEach(([button])=>{button.disabled=true;});
  $('issue-form').inert=true;$('portal-progress').hidden=false;document.querySelector('main').setAttribute('aria-busy','true');
  $('notice').hidden=true;
  try{await fn();}catch(error){message(error instanceof TypeError?'Brak połączenia. Ponowienie formularza zachowa identyfikator sprawy.':error.message,true);}
  finally{busy=false;buttons.forEach(([button,disabled])=>{if(button.isConnected)button.disabled=disabled;});$('issue-form').inert=false;$('portal-progress').hidden=true;document.querySelector('main').setAttribute('aria-busy','false');}
}
function markCurrent(){document.querySelectorAll('.case').forEach(button=>button.setAttribute('aria-current',button.dataset.id===current?.id?'true':'false'));}
// The first sentence is the title: one field less to fill in.
function titleFrom(text){const first=text.split(/[\n.!?]/).map(part=>part.trim()).find(Boolean)||text;return first.length>100?first.slice(0,99).trimEnd()+'…':first;}
let shown='';
async function list(cases){
  cases=cases||await api('/cases');shown=JSON.stringify(cases);$('cases').replaceChildren();
  if(!cases.length)$('cases').append(node('p','Nie masz jeszcze spraw w tej przeglądarce.'));
  for(const item of cases){const button=node('button',item.title||'Sprawa niedostępna');button.className='case';button.dataset.id=item.id;const line=statusLine({...item,mock:false});if(item.ticket_status!=='resolved'&&item.messages?.at(-1)?.author==='consultant'){const fresh=node('span','Nowa odpowiedź');fresh.className='status info';line.append(fresh);}button.append(line);button.onclick=()=>operate(()=>open(item.id,true));$('cases').append(button);}
  markCurrent();
}
function rememberDraft(){const note=$('escalation-note')||$('reply');if(note&&current){if(note.value)drafts.set(current.id,note.value);else drafts.delete(current.id);}}
async function open(id,focus=false){
  rememberDraft();const item=await api('/cases/'+id);current=item;markCurrent();
  const detail=$('detail');detail.hidden=false;detail.replaceChildren(statusLine(item),node('h2',item.title||'Sprawa niedostępna'));
  if(item.ticket_id)detail.append(node('p',`Zgłoszenie #${item.ticket_id} · ${ticketStates[item.ticket_status]||'Status niedostępny'}`));
  if(item.description&&item.description!==item.title)detail.append(Object.assign(node('p',item.description),{className:'case-description'}));
  if(item.state==='escalated'&&item.ticket_status!=='resolved'){
    const when=value=>new Date(value).toLocaleString('pl-PL',{dateStyle:'medium',timeStyle:'short'}),facts=[];
    if(item.team)facts.push('Zajmuje się: '+item.team);
    if(item.sla?.response_pending&&!item.sla.response_breached)facts.push('Odpowiedź do: '+when(item.sla.response_due));
    else if(item.sla&&!item.sla.resolution_breached)facts.push('Planowane rozwiązanie do: '+when(item.sla.resolution_due));
    if(facts.length)detail.append(node('p',facts.join(' · ')));
  }
  if(item.answer){
    const answer=node('div',instruction(item.answer));answer.className='answer';detail.append(node('h3','Zrób to teraz'),answer);
    const sources=node('details','');sources.className='source';sources.append(node('summary','Pełna instrukcja z bazy wiedzy'));if(item.sources.length)detail.append(sources);
    for(const source of item.sources){const sourceDetail=node('details','');sourceDetail.className='source';sourceDetail.append(node('summary',source.title+' · wersja '+source.version),node('p',source.excerpt));sources.append(sourceDetail);}
  }else{
    const descriptions={processing:'Przygotowujemy instrukcję. Pojawi się tu sama, nie wysyłaj kolejnego zgłoszenia.',confirmed:'Rozwiązanie potwierdzone. Sprawa jest zakończona.',operator_resolved:'Konsultant zakończył obsługę tej sprawy.',escalated:'Sprawa trafiła do konsultanta. Nie musisz zgłaszać jej ponownie.',unavailable:'Ta sprawa nie jest już dostępna w tej sesji.'};
    detail.append(node('p',descriptions[item.state]||'Brak zatwierdzonej instrukcji samoobsługi. Przekaż sprawę do konsultanta. Nie podawaj haseł ani kodów dostępu.'));
  }
  if(item.messages?.length){
    const thread=node('div','');thread.className='thread';detail.append(node('h3','Rozmowa'),thread);
    for(const entry of item.messages){const box=node('div','');box.className='message '+entry.author;box.append(node('small',(entry.author==='employee'?'Ty':'Konsultant')+' · '+new Date(entry.created_at).toLocaleString('pl-PL',{dateStyle:'short',timeStyle:'short'})),node('p',entry.body));thread.append(box);}
  }
  const actions=node('div','');actions.className='actions';
  if(['escalated','confirmed','operator_resolved'].includes(item.state)){
    const closed=item.ticket_status==='resolved';
    const label=node('label',closed?'Problem wrócił? Napisz, a otworzymy sprawę ponownie.':'Napisz do konsultanta');label.className='escalation-note';
    const reply=node('textarea','');reply.id='reply';reply.maxLength=4000;reply.rows=3;reply.value=drafts.get(id)||'';reply.oninput=rememberDraft;label.append(reply);detail.append(label);
    const send=node('button',closed?'Otwórz ponownie':'Wyślij wiadomość');send.id='send-reply';send.onclick=()=>sendReply(closed);actions.append(send);
  }
  if(item.state==='recommended'){const button=node('button','Działa — problem rozwiązany');button.id='confirm';button.onclick=()=>decide('confirm');actions.append(button);}
  if(['recommended','processing','handoff_required'].includes(item.state)){
    const label=node('label','Co nadal nie działa? (opcjonalnie)');label.className='escalation-note';const note=node('textarea','');note.id='escalation-note';note.maxLength=2000;note.rows=3;note.value=drafts.get(id)||'';note.oninput=rememberDraft;label.append(note);detail.append(label);
    const button=node('button','Nie pomogło — przekaż konsultantowi');button.id='escalate';button.className='secondary';button.onclick=()=>decide('escalate');actions.append(button);
  }
  const close=node('button','Zamknij');close.className='secondary';close.onclick=()=>{rememberDraft();current=null;detail.hidden=true;markCurrent();$('issue-form').elements.description.focus();};actions.append(close);detail.append(actions);
  if(focus){detail.focus();detail.scrollIntoView({block:'start',behavior:'smooth'});}
}
function decide(action){operate(async()=>{rememberDraft();const id=current.id;await api(`/cases/${id}/${action}`,'POST',{expected_revision:current.revision,note:action==='escalate'?(drafts.get(id)||''):''});drafts.delete(id);current=null;await list();await open(id);message(action==='confirm'?'Dziękujemy za potwierdzenie rozwiązania.':'Zgłoszenie przekazano do konsultanta.');});}
let outgoing=null;
function sendReply(closed){operate(async()=>{
  const id=current.id,body=$('reply').value.trim();if(!body){$('reply').focus();throw Error('Wpisz treść wiadomości.');}
  const text=id+body;if(outgoing?.text!==text)outgoing={text,id:crypto.randomUUID()};
  await api(`/cases/${id}/messages`,'POST',{request_id:outgoing.id,body});
  drafts.delete(id);current=null;await list();await open(id);message(closed?'Sprawa jest ponownie otwarta. Konsultant wróci z odpowiedzią.':'Wiadomość wysłana.');
});}
$('issue-form').onsubmit=event=>{event.preventDefault();operate(async()=>{
  const fields=event.target.elements,text=fields.description.value.trim(),body={title:titleFrom(text),description:text,mock:window.resolveai?.environment!=='pilot'};
  if(!text)throw Error('Napisz, co się dzieje.');
  if(submission?.text!==text)submission={text,id:crypto.randomUUID()};
  const item=await api('/cases','POST',{...body,request_id:submission.id});
  await list();await open(item.id,true);submission=null;event.target.reset();
});};
operate(async()=>{if(!await window.resolveaiReady)return;if(window.resolveai?.environment==='pilot'){document.querySelector('#my-cases .hint').textContent='Zgłoszenia przypisane do Twojego konta.';document.querySelector('footer span').textContent='ResolveAI · Środowisko operacyjne';}await api('/session','POST');await list();});
// Replies and status changes appear by themselves; text being written is never replaced.
async function sync(){
  if(document.hidden||busy||!window.resolveai)return;
  try{
    const cases=await api('/cases');if(busy||JSON.stringify(cases)===shown)return;
    await list(cases);
    if(current&&!busy&&!document.activeElement?.closest('.escalation-note'))await open(current.id);
  }catch{/* The next attempt or action reports a lasting problem. */}
}
document.addEventListener('visibilitychange',sync);
// In the pilot an interval would defeat the idle session timeout, so there only returning to the tab refreshes.
window.resolveaiReady?.then(()=>{if(window.resolveai?.environment!=='pilot')setInterval(sync,10000);});
window.addEventListener('beforeunload',event=>{
  const fields=$('issue-form').elements;
  if(fields.description.value.trim()||drafts.size){event.preventDefault();event.returnValue='';}
});