"""Authenticated pilot on disposable PostgreSQL. No real API key or paid request."""
from datetime import datetime, timedelta, timezone
import http.cookiejar
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler, Request
from uuid import uuid4
from unittest.mock import patch

import psycopg
from psycopg import sql
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.config import get_database_url
from app.desk_models import AuthSession,AuthUser,Analysis,AuditEvent,DeskSettings,PortalCase
from app.auth import PASSWORDS

ROOT=Path(__file__).resolve().parents[1]
PASSWORD='Isolated test password 2026'


class Client:
    def __init__(self,origin):
        self.origin=origin;self.csrf=None
        self.cookies=http.cookiejar.CookieJar()
        self.opener=build_opener(ProxyHandler({}),HTTPCookieProcessor(self.cookies))

    def call(self,method,path,body=None,csrf=True,headers=None):
        data=json.dumps(body).encode() if body is not None else None
        fields=dict(headers or {})
        if data is not None:fields['Content-Type']='application/json'
        if csrf and self.csrf:fields['X-CSRF-Token']=self.csrf
        request=Request(self.origin+path,method=method,data=data,headers=fields)
        try:response=self.opener.open(request,timeout=30)
        except HTTPError as error:response=error
        with response:
            content=response.read()
            body=json.loads(content) if content and 'application/json' in response.headers.get('Content-Type','') else content
            return response.status,body,response.headers

    def login(self,name,password=PASSWORD):
        status,me,_=self.call('GET','/auth/me');assert status==200
        self.csrf=me['csrf']
        result=self.call('POST','/auth/login',{'login':name,'password':password})
        if result[0]==200:self.csrf=self.call('GET','/auth/me')[1]['csrf']
        return result


class PilotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source=get_database_url()
        cls.admin_connection=psycopg.connect(host=source.host,port=source.port or 5432,dbname='postgres',user='n8n',password=os.environ['POSTGRES_PASSWORD'],autocommit=True)
        cls.addClassCleanup(cls.admin_connection.close)
        cls.name='resolveai_pilot_test_'+uuid4().hex[:16]
        cls.url=source.set(database=cls.name,username=cls.name,password=uuid4().hex+uuid4().hex)
        cls.migration=cls.url.set(username=cls.name+'_ddl',password=uuid4().hex+uuid4().hex)
        from scripts.pilot import provision,grant_runtime
        provision(cls.url,cls.migration)
        def drop_roles():
            for role in (cls.url.username,cls.migration.username):
                cls.admin_connection.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(role)))
        cls.addClassCleanup(drop_roles)
        cls.addClassCleanup(lambda:cls.admin_connection.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(cls.name))))
        cls.admin_connection.execute(sql.SQL('COMMENT ON DATABASE {} IS {}').format(sql.Identifier(cls.name),sql.Literal('ResolveAI operational pilot v1')))
        cls.owner_engine=create_engine(cls.migration);cls.addClassCleanup(cls.owner_engine.dispose)
        cls.engine=create_engine(cls.url);cls.addClassCleanup(cls.engine.dispose)
        listener=socket.socket();listener.bind(('127.0.0.1',0));port=listener.getsockname()[1];listener.close()
        cls.origin='http://127.0.0.1:'+str(port)
        cls.env=dict(os.environ,DATABASE_URL=cls.url.render_as_string(hide_password=False),RESOLVEAI_ENV='pilot',
            AUTH_SESSION_SECRET='test-session-'+uuid4().hex,AUTH_COOKIE_SECURE='false',APP_BASE_URL=cls.origin,
            APP_ALLOWED_NETWORKS='127.0.0.1/32,::1/128',OPENAI_API_KEY='',OPENAI_MODEL='gpt-6-luna',OPENAI_PAID_ENABLED='false',OPENAI_EVALUATION_ENABLED='false',
            AUTOMATION_TOKEN='test-worker-'+uuid4().hex)
        result=subprocess.run([sys.executable,'-m','alembic','upgrade','head'],cwd=ROOT,env=dict(cls.env,DATABASE_URL=cls.migration.render_as_string(hide_password=False)),capture_output=True,timeout=90)
        if result.returncode:raise RuntimeError('Pilot test migration failed')
        grant_runtime(cls.url,cls.migration)
        cls.log=tempfile.TemporaryFile();cls.addClassCleanup(cls.log.close)
        cls.process=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(port),'--log-level','warning'],cwd=ROOT,env=cls.env,stdout=cls.log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        cls.addClassCleanup(cls.stop)
        for _ in range(400):
            if cls.process.poll() is not None:raise RuntimeError('Pilot fixture stopped before startup')
            try:
                if Client(cls.origin).call('GET','/health')[0]==200:return
            except (URLError,ConnectionError,TimeoutError):pass
            time.sleep(.05)
        raise RuntimeError('Pilot fixture did not start')

    @classmethod
    def stop(cls):
        if cls.process.poll() is None:
            if os.name=='nt':subprocess.run(['taskkill','/PID',str(cls.process.pid),'/T','/F'],capture_output=True,timeout=20)
            else:cls.process.terminate()
            cls.process.wait(timeout=20)

    def setUp(self):
        if self.engine.url.database!=self.name or not self.name.startswith('resolveai_pilot_test_'):raise RuntimeError('Invalid test database')
        from app.models import Base
        with self.owner_engine.begin() as connection:
            tables=','.join(self.engine.dialect.identifier_preparer.quote(t.name) for t in Base.metadata.sorted_tables)
            connection.exec_driver_sql('TRUNCATE '+tables+' RESTART IDENTITY CASCADE')
        with Session(self.engine) as session:
            self.users={}
            for name,role in [('admin','admin'),('it','consultant'),('employee','employee'),('other','employee')]:
                user=AuthUser(id=str(uuid4()),login=name,name='Test '+name,role=role,active=True,revision=1,password_hash=PASSWORDS.hash(PASSWORD),must_change_password=False)
                session.add(user);self.users[name]=user.id
            session.add(DeskSettings(id=1,revision=1,values=__import__('app.desk_schemas',fromlist=['SettingsInput']).SettingsInput(automation_mock=False,sla_enabled=True,daily_budget_usd=0,request_cap_usd=0).model_dump()))
            session.commit()
        self.admin=Client(self.origin);self.assertEqual(self.admin.login('admin')[0],200)
        self.it=Client(self.origin);self.assertEqual(self.it.login('it')[0],200)
        self.employee=Client(self.origin);self.assertEqual(self.employee.login('employee')[0],200)

    def test_authentication_csrf_roles_and_private_tools(self):
        anonymous=Client(self.origin)
        for path in ['/tickets','/desk/api/overview','/portal/api/cases','/auth/users']:
            self.assertEqual(anonymous.call('GET',path)[0],401,path)
        self.assertEqual(anonymous.call('POST','/auth/login',{'login':'admin','password':PASSWORD})[0],403)
        for path in ['/tickets','/desk/api/tickets','/desk/api/settings','/desk/api/knowledge','/auth/users']:
            self.assertEqual(self.employee.call('GET',path)[0],403,path)
        self.assertEqual(self.it.call('GET','/tickets')[0],200)
        self.assertEqual(self.it.call('GET','/desk/api/tickets')[0],200)
        for path,method in [('/desk/api/settings','GET'),('/auth/users','GET'),('/desk/api/sla','PUT'),('/desk/api/knowledge','POST')]:
            self.assertEqual(self.it.call(method,path,{} if method!='GET' else None)[0],403)
        self.assertEqual(self.it.call('POST','/tickets',{'title':'Test','description':'Test'},csrf=False)[0],403)
        self.assertEqual(self.admin.call('GET','/docs')[0],404)
        self.assertEqual(self.admin.call('GET','/playground')[0],403)
        self.assertEqual(self.admin.call('POST','/desk/api/automation/jobs/claim',{})[0],401,'Browser admin cannot impersonate worker')

    def test_employee_ownership_is_account_bound_and_ai_off_still_accepts(self):
        request={'request_id':str(uuid4()),'title':'Test urządzenia','description':'Problem po restarcie','mock':False}
        status,case,_=self.employee.call('POST','/portal/api/cases',request)
        self.assertEqual(status,201);self.assertEqual(case['state'],'escalated');self.assertFalse(case['mock'])
        self.assertEqual(self.employee.call('POST','/portal/api/cases',request)[1]['id'],case['id'])
        another=Client(self.origin);self.assertEqual(another.login('employee')[0],200)
        self.assertEqual(another.call('GET','/portal/api/cases/'+case['id'])[0],200)
        other=Client(self.origin);other.login('other')
        self.assertEqual(other.call('GET','/portal/api/cases/'+case['id'])[0],404)
        reply={'request_id':str(uuid4()),'body':'Sprawdzamy'}
        self.assertEqual(self.employee.call('POST',f"/desk/api/tickets/{case['ticket_id']}/messages",reply)[0],403)
        self.assertEqual(self.it.call('POST',f"/desk/api/tickets/{case['ticket_id']}/messages",reply)[0],201)
        self.assertEqual(self.it.call('GET',f"/desk/api/tickets/{case['ticket_id']}")[1]['messages'][0]['name'],'Test it')
        self.assertEqual(other.call('POST',f"/portal/api/cases/{case['id']}/messages",{'request_id':str(uuid4()),'body':'Obcy'})[0],404)
        self.assertEqual(self.employee.call('GET','/portal/api/cases/'+case['id'])[1]['messages'][0]['body'],'Sprawdzamy')
        with Session(self.engine) as session:
            self.assertEqual(len(session.scalars(select(PortalCase)).all()),1)
            self.assertEqual(len(session.scalars(select(Analysis)).all()),0)
            audit=session.scalar(select(AuditEvent).where(AuditEvent.action=='portal.submitted'))
            self.assertEqual(audit.actor,'usr:'+self.users['employee'])

    def test_mock_and_paid_calls_are_blocked_before_sdk(self):
        self.assertEqual(self.employee.call('POST','/portal/api/cases',{'request_id':str(uuid4()),'title':'Test','description':'Test','mock':True})[0],422)
        status,ticket,_=self.it.call('POST','/tickets',{'title':'Test','description':'Test'})
        self.assertEqual(status,201)
        for mock,status in [(True,422),(False,403)]:
            self.assertEqual(self.it.call('POST',f"/desk/api/tickets/{ticket['id']}/analyses",{'request_id':str(uuid4()),'expected_revision':1,'mock':mock})[0],status)
        with Session(self.engine) as session:self.assertEqual(len(session.scalars(select(Analysis)).all()),0)

    def test_role_changes_disable_sessions_and_last_admin_is_protected(self):
        self.assertEqual(self.admin.call('PATCH','/auth/users/'+self.users['it'],{'revision':1,'role':'employee','active':False})[0],200)
        self.assertEqual(self.it.call('GET','/tickets')[0],401)
        self.assertEqual(Client(self.origin).login('it')[0],401)
        self.assertEqual(self.admin.call('PATCH','/auth/users/'+self.users['admin'],{'revision':1,'role':'employee','active':False})[0],409)

    def test_initial_password_change_and_logout_revoke_sessions(self):
        status,user,_=self.admin.call('POST','/auth/users',{'login':'new','name':'Test new','role':'employee','password':PASSWORD})
        self.assertEqual(status,201);self.assertNotIn('password_hash',user)
        client=Client(self.origin);self.assertIn('#password',client.login('new')[1]['next'])
        self.assertEqual(client.call('GET','/portal/api/cases')[0],403)
        self.assertEqual(client.call('POST','/auth/password',{'current_password':PASSWORD,'new_password':'Changed isolated password 2026'})[0],200)
        self.assertEqual(client.call('GET','/portal/api/cases')[0],401)
        self.assertEqual(client.login('new','Changed isolated password 2026')[0],200)
        self.assertEqual(client.call('POST','/auth/logout')[0],200)
        self.assertEqual(client.call('GET','/portal/api/cases')[0],401)

    def test_login_throttle_cookie_flags_origin_and_expiry(self):
        client=Client(self.origin)
        for _ in range(10):self.assertEqual(client.login('unknown','wrong')[0],401)
        status,_,headers=client.login('unknown','wrong');self.assertEqual(status,429);self.assertEqual(headers['Retry-After'],'900')
        response=self.admin.call('POST','/tickets',{'title':'Test','description':'Test'},headers={'Origin':'https://outside.example'})
        self.assertEqual(response[0],403)
        cookies=self.admin.cookies
        self.assertTrue(any(c.name=='resolveai_session' and c.has_nonstandard_attr('HttpOnly') for c in cookies))
        with Session(self.engine) as session:
            row=session.scalar(select(AuthSession).where(AuthSession.user_id==self.users['it']))
            row.last_seen_at=datetime.now(timezone.utc)-timedelta(minutes=31);session.commit()
        self.assertEqual(self.it.call('GET','/tickets')[0],401)

    def test_worker_is_authenticated_and_maintenance_is_free(self):
        self.assertEqual(Client(self.origin).call('POST','/desk/api/automation/jobs/claim',{},headers={'X-ResolveAI-Token':self.env['AUTOMATION_TOKEN']})[0],200)
        self.assertEqual(self.admin.call('GET','/ready')[0],200)
        with Session(self.engine) as session:self.assertEqual(len(session.scalars(select(Analysis)).all()),0)

    def test_database_least_privilege_and_append_only_audit(self):
        from sqlalchemy.exc import DBAPIError
        with self.engine.connect() as connection:
            self.assertFalse(connection.scalar(text("SELECT has_schema_privilege('public','CREATE')")))
            self.assertFalse(connection.scalar(text("SELECT has_table_privilege('desk_audit','UPDATE,DELETE,TRUNCATE')")))
        with self.assertRaises(DBAPIError):
            with self.engine.begin() as connection:connection.execute(text('DELETE FROM desk_audit'))
        with self.assertRaises(DBAPIError):
            with self.engine.begin() as connection:connection.execute(text('CREATE TABLE forbidden_test(id integer)'))
        ticket=self.it.call('POST','/tickets',{'title':'Delete test','description':'Audit must survive'})[1]
        self.assertEqual(self.admin.call('DELETE','/tickets/'+str(ticket['id']))[0],204)
        with Session(self.engine) as session:self.assertIsNotNone(session.scalar(select(AuditEvent).where(AuditEvent.action=='ticket.deleted')))

    def test_sso_without_configuration_never_authenticates(self):
        client=Client(self.origin)
        self.assertEqual(client.call('GET','/auth/sso/start')[0],503)
        self.assertEqual(client.call('GET','/auth/sso/callback?state=unknown&code=unknown')[0],401)
        self.assertEqual(client.call('GET','/auth/me')[1]['authenticated'],False)

    def test_real_service_contract_rag_routing_budget_and_timeout_with_sdk_stub(self):
        from fastapi import HTTPException
        from app.desk_models import Team,KnowledgeDocument,AutomationJob
        from app.models import TicketRecord
        from app.desk_schemas import AnalysisRequest
        from app.services.desk_support import index_document,retrieve
        from app.services.openai_service import GenerationResult,OpenAIServiceTimeoutError
        from app.services.desk_analysis import run_analysis
        from app.services import automation
        with patch.dict(os.environ,RESOLVEAI_ENV='pilot',OPENAI_PAID_ENABLED='true',OPENAI_MODEL='gpt-6-luna',OPENAI_API_KEY=''):
            with Session(self.engine,expire_on_commit=False) as session:
                settings=session.get(DeskSettings,1)
                settings.values=dict(settings.values,live_enabled=True,automation_enabled=True,automation_mock=False,auto_route=True,daily_budget_usd=1,request_cap_usd=.03)
                team=Team(name='Isolated network team',description='VPN',active=True);session.add(team)
                document=KnowledgeDocument(title='VPN test procedure',content='VPN: zweryfikuj stan połączenia i komunikat błędu.',active=True,employee_visible=False,version=1)
                session.add(document);index_document(session,document);session.commit()
                source=retrieve(session,'VPN')[0]
                answer=dict(categories=['network'],primary_team_id=team.id,supporting_team_ids=[],priority='medium',summary='Problem VPN',proposed_response='Zweryfikuj komunikat VPN.',confidence=.98,requires_human=False,reason='Dopasowano procedurę.',citations=[source['chunk_id']])
                result=GenerationResult(json.dumps(answer),'gpt-6-luna',25,150,50,200,0,'completed',service_tier='default')
                ticket=TicketRecord(title='VPN test',description='VPN nie łączy');session.add(ticket);session.flush()
                automation.enqueue(session,ticket);session.commit()
                with patch('app.services.desk_analysis.generate_response',return_value=result) as sdk:
                    job=automation.claim(session)[0]
                    disposition=automation.analyze(session,job['id'],job['lease_token'])
                    self.assertEqual(disposition['disposition'],'route')
                    self.assertEqual(automation.finish(session,job['id'],job['lease_token'],'route')['status'],'done')
                    automation.finish(session,job['id'],job['lease_token'],'route')
                    sdk.assert_called_once()
                    record=session.get(AutomationJob,job['id']);analysis=session.get(Analysis,record.analysis_id)
                    self.assertFalse(analysis.mock);self.assertEqual(analysis.review,'auto_applied');self.assertEqual(len(analysis.sources),1)
                    second=TicketRecord(title='VPN second',description='VPN timeout');session.add(second);session.commit()
                    settings.values=dict(settings.values,daily_budget_usd=0);session.commit()
                    with self.assertRaises(HTTPException) as limited:
                        run_analysis(session,second.id,AnalysisRequest(request_id=uuid4(),expected_revision=1,mock=False))
                    self.assertEqual(limited.exception.status_code,429);session.rollback();sdk.assert_called_once()
                    settings=session.get(DeskSettings,1);settings.values=dict(settings.values,daily_budget_usd=1);session.commit()
                    sdk.side_effect=OpenAIServiceTimeoutError('Test timeout')
                    request=AnalysisRequest(request_id=uuid4(),expected_revision=1,mock=False)
                    failed=run_analysis(session,second.id,request)
                    self.assertEqual(failed.status,'failed');self.assertIsNone(failed.cost_usd);self.assertGreater(failed.reserved_usd,0)
                    self.assertEqual(run_analysis(session,second.id,request).id,failed.id)
                    self.assertEqual(sdk.call_count,2,'Timeout is never retried')


if __name__=='__main__':unittest.main()
