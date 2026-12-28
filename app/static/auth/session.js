"use strict";
// Shared session boundary; CSRF tokens stay in memory, credentials stay HttpOnly.
(()=>{
  const nativeFetch=window.fetch.bind(window);
  window.resolveai=null;
  window.fetch=async(input,options={})=>{
    const url=new URL(typeof input==='string'?input:input.url,location.origin);
    const method=(options.method||'GET').toUpperCase();
    if(url.origin===location.origin&&window.resolveai?.csrf&&!['GET','HEAD','OPTIONS'].includes(method)){
      const headers=new Headers(options.headers);headers.set('X-CSRF-Token',window.resolveai.csrf);
      options={...options,headers};
    }
    const response=await nativeFetch(input,options);
    if(response.status===401&&window.resolveai?.authenticated&&!location.pathname.startsWith('/auth/')){
      location.assign('/auth/login');
    }
    return response;
  };
  window.resolveaiReady=(async()=>{
    const response=await nativeFetch('/auth/me',{cache:'no-store'});
    if(!response.ok)throw Error('Nie można sprawdzić sesji. Odśwież stronę po przywróceniu usługi.');
    const user=await response.json();window.resolveai=user;
    if(user.login_required&&!location.pathname.startsWith('/auth/')){
      if(!user.authenticated){location.replace('/auth/login');return false;}
      if(user.must_change_password){location.replace('/auth/login#password');return false;}
    }
    document.querySelectorAll('[data-admin-only]').forEach(item=>{item.hidden=user.role!=='admin';});
    document.querySelectorAll('[data-pilot-only]').forEach(item=>{item.hidden=user.environment!=='pilot';});
    if(user.environment==='pilot'){
      document.body.classList.add('pilot-mode');const edition=document.querySelector('.sidebar-bottom small');if(edition)edition.textContent='Środowisko pilotażowe · dostęp chroniony';document.querySelector('.brand small')?.replaceChildren('OBSŁUGA IT');
      if(user.role!=='admin'){
        document.body.classList.remove('technical-mode');
        document.querySelectorAll('.technical-only,.technical-switch').forEach(item=>{item.hidden=true;});
      }
      document.querySelectorAll('a[href="/docs"],a[href="/playground"]').forEach(item=>{item.hidden=true;});
    }
    if(user.authenticated&&!location.pathname.startsWith('/auth/')){
      const host=document.querySelector('.topbar')||document.querySelector('header');
      const bar=document.createElement('span');bar.className='user-session';
      const name=document.createElement('span');name.textContent=user.name;
      const password=document.createElement('a');password.href='/auth/login#password';password.textContent='Hasło';
      const logout=document.createElement('button');logout.type='button';logout.textContent='Wyloguj';logout.className='text-button';
      logout.onclick=async()=>{logout.disabled=true;try{const result=await fetch('/auth/logout',{method:'POST'});if(!result.ok)throw Error();location.assign('/auth/login');}catch{logout.disabled=false;logout.textContent='Ponów wylogowanie';}};
      password.hidden=user.authentication==='sso';bar.append(name,password,logout);host?.append(bar);
    }
    return true;
  })();
})();
