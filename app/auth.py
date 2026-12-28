"""Pilot identity, revocable sessions, RBAC and optional standards-based OIDC."""
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import hmac
import os
from pathlib import Path
import secrets
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from authlib.integrations.starlette_client import OAuth, OAuthError
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import Field, field_validator, model_validator
from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.config import ai_enabled, environment
from app.database import get_session
from app.desk_models import AuthSession, AuthThrottle, AuthUser
from app.desk_schemas import StrictModel

router = APIRouter(prefix='/auth', tags=['identity'])
ASSETS = Path(__file__).parent / 'static' / 'auth'
DB = Annotated[Session, Depends(get_session)]
COOKIE = 'resolveai_session'
PASSWORDS = PasswordHasher()
DUMMY_HASH = PASSWORDS.hash(secrets.token_urlsafe(32))
actor_context = ContextVar('resolveai_actor', default=None)
PUBLIC = {'/health','/ready','/auth/me','/auth/login','/auth/sso/start','/auth/sso/callback'}
CSP = "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"


def now():
    return datetime.now(timezone.utc)


def secure_cookie():
    return os.getenv('AUTH_COOKIE_SECURE','true').lower() == 'true'


def public_url():
    return os.getenv('APP_BASE_URL','http://127.0.0.1:8002').rstrip('/')


def identity(session, request):
    token = request.cookies.get(COOKIE,'')
    if not 40 <= len(token) <= 100:
        return None
    row = session.get(AuthSession, sha256(token.encode()).hexdigest())
    if row is None:
        return None
    user = session.get(AuthUser,row.user_id)
    if (user is None or not user.active or row.user_revision != user.revision
        or row.expires_at <= now() or row.last_seen_at <= now()-timedelta(minutes=30)):
        session.delete(row);session.commit();return None
    result = dict(id=user.id,login=user.login,name=user.name,role=user.role,csrf=row.csrf,
                  must_change_password=user.must_change_password,revision=user.revision,authentication='sso' if user.oidc_subject else 'local')
    if row.last_seen_at < now()-timedelta(minutes=1):
        row.last_seen_at=now();session.commit()
    return result


def permitted(role, path, method):
    if path=='/' and method=='GET':return True
    if role == 'admin':
        return True
    if path.startswith('/auth/'):
        return path in {'/auth/password','/auth/logout'}
    if path == '/portal' or path.startswith('/portal/'):
        return True
    if role == 'employee':
        return False
    if path == '/desk' or path == '/tickets' or path.startswith('/tickets/'):
        return method != 'DELETE'
    if path.startswith('/desk/api/'):
        suffix = path.removeprefix('/desk/api/')
        if suffix.startswith(('settings','users','experiments','evaluations','rag/')):
            return False
        if suffix.startswith(('teams','knowledge')):
            return method == 'GET'
        if suffix == 'sla' and method != 'GET':
            return False
        import re
        if suffix in {'overview','analytics','teams','knowledge','search','sla','analyses','tickets'}:
            return method=='GET'
        if suffix=='sla/sweep':return method=='POST'
        if re.fullmatch(r'tickets/\d+',suffix):return method=='GET'
        if re.fullmatch(r'tickets/\d+/work',suffix):return method=='PATCH'
        return method=='POST' and bool(re.fullmatch(r'(?:tickets/\d+/(?:analyses|messages)|analyses/[a-f0-9-]+/review)',suffix))
    return False


def load_identity(request):
    # Resolve only for authenticated routes; /health must not depend on the database.
    dependency=request.app.dependency_overrides.get(get_session,get_session)
    generator=dependency()
    try:return identity(next(generator),request)
    finally:generator.close()


async def authorize(request: Request):
    """Applied to every application API/page; static assets contain no private data."""
    path = request.url.path.rstrip('/') or '/'
    if environment() != 'pilot' or path in PUBLIC:
        yield
        return
    if path.startswith('/playground'):
        raise HTTPException(403,'Narzędzia eksperymentalne są dostępne w osobnym środowisku testowym.')
    if path.startswith('/desk/api/automation/'):
        # A browser session can never substitute for the separate worker credential.
        from app.automation_security import require_automation
        require_automation(request)
        yield
        return
    user = await run_in_threadpool(load_identity,request)
    if not user:
        if request.method == 'GET' and path in {'/','/desk','/portal','/playground'}:
            raise HTTPException(303,headers={'Location':'/auth/login'},detail='Zaloguj się.')
        raise HTTPException(401,'Sesja wygasła. Zaloguj się ponownie.')
    if not permitted(user['role'],path,request.method):
        raise HTTPException(403,'Nie masz uprawnień do tej operacji.')
    if user['must_change_password'] and path not in {'/auth/password','/auth/logout'}:
        raise HTTPException(403,'Przed rozpoczęciem pracy zmień hasło tymczasowe.')
    if request.method not in {'GET','HEAD','OPTIONS'}:
        supplied = request.headers.get('X-CSRF-Token','')
        if not hmac.compare_digest(supplied.encode(),user['csrf'].encode()):
            raise HTTPException(403,'Nieprawidłowy token formularza. Odśwież stronę.')
    request.state.identity=user
    token=actor_context.set(user)
    try:
        yield
    finally:
        actor_context.reset(token)


def user_view(user):
    return dict(id=user.id,login=user.login,name=user.name,role=user.role,active=user.active,
                revision=user.revision,must_change_password=user.must_change_password,
                authentication='sso' if user.oidc_subject else 'local',
                oidc_issuer=user.oidc_issuer,oidc_subject=user.oidc_subject)


def actor_names(session,rows):
    ids=[row.actor[4:] for row in rows if row.actor.startswith('usr:')]
    names=dict(session.execute(select(AuthUser.id,AuthUser.name).where(AuthUser.id.in_(ids))).all()) if ids else {}
    system={'n8n':'Automatyzacja','employee':'Pracownik','anonymous':'Niezalogowany',
            'local-consultant':'Konsultant lokalny','ai-policy':'Zasady klasyfikacji','sla-policy':'Monitoring SLA',
            'portal-policy':'Zasady samoobsługi','automation-policy':'Automatyzacja','portal-recommendation':'Rekomendacja dla pracownika'}
    return {row.actor:names.get(row.actor[4:],system.get(row.actor,row.actor)) for row in rows}


def audit_views(session,rows,details=False):
    rows=list(rows)
    names=actor_names(session,rows)
    return [dict(id=row.id,created_at=row.created_at,action=row.action,actor=row.actor,
                 actor_name=names[row.actor],ticket_id=row.ticket_id,
                 **({'details':row.details} if details else {})) for row in rows]


def issue_session(session,user,response,request):
    old=request.cookies.get(COOKIE,'')
    if old:
        session.execute(delete(AuthSession).where(AuthSession.token_hash==sha256(old.encode()).hexdigest()))
    session.execute(delete(AuthSession).where(AuthSession.expires_at<now()))
    token=secrets.token_urlsafe(48)
    session.add(AuthSession(token_hash=sha256(token.encode()).hexdigest(),user_id=user.id,
        user_revision=user.revision,csrf=secrets.token_urlsafe(32),expires_at=now()+timedelta(hours=8),last_seen_at=now()))
    from app.services.desk_support import audit
    audit(session,'auth.login',actor='usr:'+user.id,method='sso' if user.oidc_subject else 'local')
    session.commit()
    request.session.clear()
    response.set_cookie(COOKIE,token,httponly=True,secure=secure_cookie(),samesite='lax',path='/',max_age=28800)


@router.get('/me')
def me(request: Request, session: DB):
    if environment() != 'pilot':
        return dict(authenticated=False,login_required=False,role='admin',environment=environment(),ai=ai_enabled(),csrf=None)
    user=identity(session,request)
    if user:
        return dict(authenticated=True,login_required=True,environment='pilot',**user)
    csrf=request.session.setdefault('csrf',secrets.token_urlsafe(32))
    return dict(authenticated=False,login_required=True,csrf=csrf,environment='pilot',sso=bool(os.getenv('OIDC_ISSUER')))


@router.get('/login',include_in_schema=False)
def login_page():
    return FileResponse(ASSETS/'index.html',headers={'Content-Security-Policy':CSP,'Cache-Control':'no-store'})


class Login(StrictModel):
    login: str = Field(min_length=1,max_length=254)
    password: str = Field(min_length=1,max_length=128)


def login_throttles(session,request,login):
    keys=sorted([(sha256(('login:'+login).encode()).hexdigest(),10),
                 (sha256(('ip:'+(request.client.host if request.client else '')).encode()).hexdigest(),40)])
    rows=[]
    for key,limit in keys:
        session.execute(insert(AuthThrottle).values(key=key,failures=0,window_start=now()).on_conflict_do_nothing())
        row=session.scalar(select(AuthThrottle).where(AuthThrottle.key==key).with_for_update())
        if row.window_start<now()-timedelta(minutes=15):
            row.failures=0;row.window_start=now()
        if row.failures>=limit:
            session.commit()
            raise HTTPException(429,'Za dużo prób logowania. Spróbuj za 15 minut.',headers={'Retry-After':'900'})
        rows.append(row)
    return rows


@router.post('/login')
def login(payload: Login,request: Request,response: Response,session: DB):
    csrf=request.session.get('csrf','')
    if not csrf or not hmac.compare_digest(request.headers.get('X-CSRF-Token','').encode(),csrf.encode()):
        raise HTTPException(403,'Odśwież formularz logowania.')
    name=payload.login.strip().casefold()
    rows=login_throttles(session,request,name)
    user=session.scalar(select(AuthUser).where(AuthUser.login==name))
    valid=False
    try:
        valid=PASSWORDS.verify(user.password_hash if user and user.password_hash else DUMMY_HASH,payload.password)
    except (VerificationError,InvalidHashError):
        pass
    if not user or not user.active or not user.password_hash or not valid:
        for row in rows:row.failures+=1
        from app.services.desk_support import audit
        audit(session,'auth.login_failed',actor='anonymous',login_fingerprint=sha256(name.encode()).hexdigest())
        session.commit()
        raise HTTPException(401,'Nieprawidłowy login lub hasło.')
    for row in rows:row.failures=0
    if PASSWORDS.check_needs_rehash(user.password_hash):user.password_hash=PASSWORDS.hash(payload.password)
    issue_session(session,user,response,request)
    return dict(next='/auth/login#password' if user.must_change_password else '/portal' if user.role=='employee' else '/desk')


@router.post('/logout')
def logout(request: Request,response: Response,session: DB):
    token=request.cookies.get(COOKIE,'')
    session.execute(delete(AuthSession).where(AuthSession.token_hash==sha256(token.encode()).hexdigest()))
    from app.services.desk_support import audit
    audit(session,'auth.logout')
    session.commit();request.session.clear();response.delete_cookie(COOKIE,path='/')
    return {'next':'/auth/login'}


class PasswordChange(StrictModel):
    current_password: str = Field(min_length=1,max_length=128)
    new_password: str = Field(min_length=14,max_length=128)


@router.post('/password')
def change_password(payload: PasswordChange,request: Request,session: DB):
    throttles=login_throttles(session,request,request.state.identity['login'])
    user=session.get(AuthUser,request.state.identity['id'],with_for_update=True)
    try:
        if not user.password_hash or not PASSWORDS.verify(user.password_hash,payload.current_password):raise ValueError()
    except (VerificationError,InvalidHashError,ValueError):
        for row in throttles:row.failures+=1
        session.commit()
        raise HTTPException(400,'Aktualne hasło jest nieprawidłowe.') from None
    if payload.current_password==payload.new_password:raise HTTPException(422,'Nowe hasło musi różnić się od dotychczasowego.')
    user.password_hash=PASSWORDS.hash(payload.new_password);user.must_change_password=False;user.revision+=1
    for row in throttles:row.failures=0
    session.execute(delete(AuthSession).where(AuthSession.user_id==user.id))
    from app.services.desk_support import audit
    audit(session,'auth.password_changed')
    session.commit()
    return {'next':'/auth/login','detail':'Hasło zmieniono. Zaloguj się ponownie; poprzednie sesje unieważniono.'}


class UserInput(StrictModel):
    login: str = Field(min_length=1,max_length=254,pattern=r'^\S+$')
    name: str = Field(min_length=1,max_length=150,pattern=r'\S')
    role: Literal['employee','consultant','admin']
    password: str | None = Field(default=None,min_length=14,max_length=128)
    oidc_subject: str | None = Field(default=None,min_length=1,max_length=255)

    @model_validator(mode='after')
    def method(self):
        if bool(self.password)==bool(self.oidc_subject):raise ValueError('Choose password or OIDC subject')
        if self.oidc_subject and not os.getenv('OIDC_ISSUER'):raise ValueError('Configure OIDC issuer first')
        return self


class UserUpdate(StrictModel):
    revision: int = Field(ge=1)
    role: Literal['employee','consultant','admin']
    active: bool
    password: str | None = Field(default=None,min_length=14,max_length=128)


@router.get('/users')
def users(session: DB):
    return [user_view(row) for row in session.scalars(select(AuthUser).order_by(AuthUser.created_at).limit(1000))]


@router.get('/audit')
def security_audit(session: DB,limit: int=Query(50,ge=1,le=100),offset: int=Query(0,ge=0)):
    from app.desk_models import AuditEvent
    rows=session.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).offset(offset).limit(limit)).all()
    return {'total':session.scalar(select(func.count()).select_from(AuditEvent)),
            'items':audit_views(session,rows)}


@router.post('/users',status_code=201)
def add_user(payload: UserInput,session: DB):
    from sqlalchemy.exc import IntegrityError
    from app.services.desk_support import audit
    user=AuthUser(id=str(uuid4()),login=payload.login.strip().casefold(),name=payload.name.strip(),role=payload.role,
        active=True,revision=1,password_hash=PASSWORDS.hash(payload.password) if payload.password else None,
        must_change_password=bool(payload.password),oidc_issuer=os.getenv('OIDC_ISSUER') if payload.oidc_subject else None,
        oidc_subject=payload.oidc_subject)
    session.add(user)
    try:session.flush()
    except IntegrityError:raise HTTPException(409,'Konto lub tożsamość SSO już istnieje.') from None
    audit(session,'auth.user_created',user_id=user.id,role=user.role,method='sso' if payload.oidc_subject else 'local')
    session.commit();return user_view(user)


@router.patch('/users/{user_id}')
def update_user(user_id: str,payload: UserUpdate,session: DB):
    from app.services.desk_support import audit
    session.execute(text("SELECT pg_advisory_xact_lock(hashtext('resolveai-auth-administration'))"))
    user=session.get(AuthUser,user_id,with_for_update=True)
    if not user:raise HTTPException(404,'Konto nie istnieje.')
    if user.revision!=payload.revision:raise HTTPException(409,'Konto zmieniono. Odśwież listę.')
    if user.active and user.role=='admin' and (not payload.active or payload.role!='admin'):
        count=session.scalar(select(func.count()).select_from(AuthUser).where(AuthUser.active.is_(True),AuthUser.role=='admin'))
        if count<=1:raise HTTPException(409,'Nie można wyłączyć ostatniego administratora.')
    if payload.password and user.oidc_subject:raise HTTPException(422,'Hasłem konta SSO zarządza dostawca tożsamości.')
    user.active,user.role=payload.active,payload.role
    if payload.password:user.password_hash=PASSWORDS.hash(payload.password);user.must_change_password=True
    user.revision+=1
    session.execute(delete(AuthSession).where(AuthSession.user_id==user.id))
    audit(session,'auth.user_updated',user_id=user.id,role=user.role,active=user.active,password_reset=bool(payload.password))
    session.commit();return user_view(user)


def oidc_client():
    issuer=os.getenv('OIDC_ISSUER','').rstrip('/')
    if not issuer or urlsplit(issuer).scheme!='https' or not os.getenv('OIDC_CLIENT_ID') or not os.getenv('OIDC_CLIENT_SECRET'):
        raise HTTPException(503,'Logowanie firmowe nie zostało skonfigurowane.')
    oauth=OAuth()
    oauth.register('company',client_id=os.environ['OIDC_CLIENT_ID'],client_secret=os.environ['OIDC_CLIENT_SECRET'],
        server_metadata_url=issuer+'/.well-known/openid-configuration',
        client_kwargs={'scope':'openid profile email','code_challenge_method':'S256','timeout':10.0},
        claims_options={'iss':{'essential':True,'value':issuer}})
    return oauth.create_client('company')


@router.get('/sso/start')
async def sso_start(request: Request):
    try:return await oidc_client().authorize_redirect(request,public_url()+'/auth/sso/callback')
    except HTTPException:raise
    except Exception:raise HTTPException(503,'Dostawca logowania jest chwilowo niedostępny.') from None


@router.get('/sso/callback')
async def sso_callback(request: Request,session: DB):
    try:
        token=await oidc_client().authorize_access_token(request,claims_options={'iss':{'essential':True,'value':os.environ['OIDC_ISSUER'].rstrip('/')}})
        claims=token['userinfo']
        issuer=os.environ['OIDC_ISSUER'].rstrip('/')
        if claims.get('iss')!=issuer or not claims.get('sub'):raise ValueError()
    except Exception:
        request.session.clear()
        raise HTTPException(401,'Nie udało się potwierdzić logowania firmowego. Rozpocznij je ponownie.') from None
    # Never link accounts by an email supplied by the browser or by an unverified claim.
    user=session.scalar(select(AuthUser).where(AuthUser.oidc_issuer==issuer,AuthUser.oidc_subject==claims['sub'],AuthUser.active.is_(True)))
    if not user:raise HTTPException(403,'Administrator musi przypisać tożsamość firmową do aktywnego konta.')
    response=RedirectResponse('/portal' if user.role=='employee' else '/desk',status_code=303)
    await run_in_threadpool(issue_session,session,user,response,request)
    return response
