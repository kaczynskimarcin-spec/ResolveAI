import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {existsSync} from 'node:fs';
import {mkdtemp,readFile,rm,writeFile} from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

export const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
export async function until(check,label){const end=Date.now()+90000;while(Date.now()<end){if(await check())return;await sleep(100);}throw Error('Timeout: '+label);}

export async function browserScenario(fixture,run){
 const root=path.resolve(import.meta.dirname,'..');
 const python=path.join(root,process.platform==='win32'?'.venv/Scripts/python.exe':'.venv/bin/python');
 const binary=process.env.PLAYGROUND_BROWSER||['C:/Program Files/Google/Chrome/Application/chrome.exe','C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe','/usr/bin/chromium'].find(existsSync);
 assert.ok(binary,'An installed Chromium browser is required');
 const profile=await mkdtemp(path.join(os.tmpdir(),'resolveai-itsm-browser-'));
 let server,chrome,socket,cdp,output='',errors='';
 try{
  server=spawn(python,['-u','tests/browser_server.py',fixture],{cwd:root,windowsHide:true,stdio:['pipe','pipe','pipe']});
  server.stdout.on('data',data=>{output+=data;});server.stderr.on('data',data=>{errors+=data;});
  let origin;
  await until(()=>{for(const line of output.split('\n'))try{origin=JSON.parse(line).url;if(origin)return true;}catch{}if(server.exitCode!==null)throw Error('Fixture stopped');return false;},'fixture');
  chrome=spawn(binary,['--headless=new','--disable-gpu','--disable-background-networking','--no-first-run','--no-default-browser-check','--remote-debugging-port=0',`--user-data-dir=${profile}`,'--window-size=1440,1050','about:blank'],{windowsHide:true,stdio:'ignore'});
  let port;
  await until(async()=>{try{port=Number((await readFile(path.join(profile,'DevToolsActivePort'),'utf8')).split('\n')[0]);return !!port;}catch{return false;}},'Chrome');
  const pages=await(await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  socket=new WebSocket(pages.find(page=>page.type==='page').webSocketDebuggerUrl);
  await new Promise((resolve,reject)=>{socket.onopen=resolve;socket.onerror=reject;});
  let sequence=0;const pending=new Map(),exceptions=[],requests=[];
  cdp=(method,params={})=>new Promise((resolve,reject)=>{const id=++sequence;const timer=setTimeout(()=>{pending.delete(id);reject(Error('Browser command timed out: '+method));},60000);timer.unref();pending.set(id,{resolve,reject,timer});socket.send(JSON.stringify({id,method,params}));});
  socket.onclose=()=>{for(const callback of pending.values()){clearTimeout(callback.timer);callback.reject(Error('Browser connection closed'));}pending.clear();};
  socket.onmessage=event=>{const message=JSON.parse(event.data);if(message.id){const callback=pending.get(message.id);if(!callback)return;pending.delete(message.id);clearTimeout(callback.timer);message.error?callback.reject(Error(message.error.message)):callback.resolve(message.result);}if(message.method==='Runtime.exceptionThrown')exceptions.push(message.params.exceptionDetails.text);if(message.method==='Network.requestWillBeSent')requests.push({method:message.params.request.method,url:message.params.request.url,body:message.params.request.postData});};
  const evaluate=async expression=>{const response=await cdp('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(response.exceptionDetails)throw Error(response.exceptionDetails.text);return response.result.value;};
  socket.addEventListener('message',event=>{
    const message=JSON.parse(event.data);
    if(message.method==='Page.javascriptDialogOpening'){
      exceptions.push('Unexpected browser dialog: '+message.params.type);
      cdp('Page.handleJavaScriptDialog',{accept:false}).catch(()=>{});
    }
  });
  const ready=()=>until(()=>evaluate("document.querySelector('[aria-busy=true]')===null"),'operation');
  const navigate=async route=>{await cdp('Page.navigate',{url:origin+route});await until(()=>evaluate(`location.pathname===${JSON.stringify(route)} && document.readyState==='complete'`),'navigation');};
  const screenshot=async name=>{const shot=await cdp('Page.captureScreenshot',{format:'png'});await writeFile(path.join(os.tmpdir(),name),Buffer.from(shot.data,'base64'));};
  await cdp('Page.enable');await cdp('Runtime.enable');await cdp('Network.enable');
  await run({origin,evaluate,ready,navigate,cdp,requests,screenshot});
  assert.deepEqual(exceptions,[],'No uncaught browser errors');
 }catch(error){if(errors)console.error(errors.slice(-2500));throw error;}
 finally{
  if(socket?.readyState===WebSocket.OPEN&&cdp)await Promise.race([cdp('Browser.close').catch(()=>{}),sleep(1500)]);
  socket?.close();chrome?.kill();
  if(server&&server.exitCode===null){server.stdin.end('stop\n');await until(()=>server.exitCode!==null,'fixture cleanup');}
  assert.equal(path.dirname(path.resolve(profile)),path.resolve(os.tmpdir()));assert.ok(path.basename(profile).startsWith('resolveai-itsm-browser-'));
  await rm(profile,{recursive:true,force:true,maxRetries:10,retryDelay:200});
 }
}
