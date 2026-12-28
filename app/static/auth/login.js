"use strict";
(async()=>{
  const $=id=>document.getElementById(id);
  const message=(text,error=false)=>{$('message').hidden=false;$('message').textContent=text;$('message').className=error?'error':'';};
  let busy=false;
  try{
    await window.resolveaiReady;
    const user=window.resolveai;
    const changing=user.authenticated&&(user.must_change_password||location.hash==='#password');
    $('password-form').hidden=!changing;$('login-form').hidden=changing;
    document.querySelector('h1').textContent=changing?'Zmień hasło':'Zaloguj się';
    $('sso-link').hidden=changing||!user.sso;
    if(!user.login_required)message('Ta instalacja nie wymaga logowania. Otwórz portal pracownika lub konsolę IT.');
    if(changing&&user.must_change_password)message('Zmień hasło tymczasowe przed rozpoczęciem pracy.');
    for(const id of ['login-form','password-form'])$(id).onsubmit=async event=>{
      event.preventDefault();if(busy)return;
      const form=event.target;
      if(id==='password-form'&&form.elements.new_password.value!==form.elements.confirmation.value){message('Nowe hasła muszą być jednakowe.',true);return;}
      busy=true;form.inert=true;form.querySelector('button').disabled=true;message('Trwa weryfikacja…');
      try{
        const body=Object.fromEntries(new FormData(form));delete body.confirmation;
        const response=await fetch('/auth/'+(id==='login-form'?'login':'password'),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
        const data=await response.json();
        if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:'Sprawdź dane formularza.');
        form.reset();
        const target=new URL(data.next,location.origin);
        // A hash-only change does not reload this page after session/password changes.
        if(target.pathname===location.pathname)target.searchParams.set('refresh',String(Date.now()));
        location.assign(target.pathname+target.search+target.hash);
      }catch(error){message(error instanceof TypeError?'Brak połączenia z usługą. Spróbuj ponownie.':error.message,true);}
      finally{busy=false;form.inert=false;form.querySelector('button').disabled=false;}
    };
  }catch(error){message(error.message,true);$('login-form').inert=true;}
})();
