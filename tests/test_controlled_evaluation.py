"""Real PostgreSQL + HTTP, synthetic fixtures, SDK/network strictly mocked."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import socket
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker
import uvicorn

import test_demo as fixture
import test_desk as http_fixture
from app.desk_models import EvaluationExperiment, KnowledgeDocument, SemanticVector
from app.services import controlled_evaluation as service, openai_embeddings as embeddings
from app.services.desk_support import retrieve, index_document
from app.services.mock_triage import recommend
from app.services.openai_service import GenerationResult, OpenAIServiceError


class EmbeddingSDKTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        self.sdk=patch('app.services.openai_embeddings.OpenAI').start()
        self.client=self.sdk.return_value.__enter__.return_value
        vector=[1.]+[0.]*(embeddings.DIMENSIONS-1)
        self.response=SimpleNamespace(model=embeddings.MODEL,usage=SimpleNamespace(total_tokens=2),data=[SimpleNamespace(index=0,embedding=vector)])
        self.client.embeddings.create.return_value=self.response

    def test_sdk_configuration_usage_and_validation(self):
        result=embeddings.embed(['VPN'],api_key='unit-test-credential')
        self.assertEqual(result.tokens,2)
        self.sdk.assert_called_once_with(api_key='unit-test-credential',base_url='https://api.openai.com/v1',timeout=30,max_retries=0)
        self.client.embeddings.create.assert_called_once_with(model=embeddings.MODEL,input=['VPN'],dimensions=512,encoding_format='float')
        for data in ([SimpleNamespace(index=1,embedding=[1.]*512)], [SimpleNamespace(index=0,embedding=[float('nan')]*512)],
                     [SimpleNamespace(index=0,embedding=[1.])], []):
            self.response.data=data
            with self.assertRaises((ValueError,OpenAIServiceError)): embeddings.embed(['VPN'],api_key='unit-test-credential')
        with self.assertRaises(ValueError): embeddings.embed(['a'*8193],api_key='unit-test-credential')


class ControlledEvaluationTests(unittest.TestCase):
    stop=classmethod(fixture.DemoIntegrationTests.stop.__func__)
    cleanup_databases=classmethod(fixture.DemoIntegrationTests.cleanup_databases.__func__)
    request=classmethod(fixture.DemoIntegrationTests.request.__func__)

    @classmethod
    def setUpClass(cls):
        # Not .start(): patch.stopall in per-test cleanup would also undo it after the first test.
        cls.enterClassContext(patch.dict(os.environ,{'RESOLVEAI_ENV':'test','AUTH_COOKIE_SECURE':'false'}))
        fixture.DemoIntegrationTests.setUpClass.__func__(cls)
        cls.sessions=sessionmaker(bind=cls.engine,expire_on_commit=False)
        from app.main import app
        from app.database import get_session
        def dependency():
            with cls.sessions() as session: yield session
        app.dependency_overrides[get_session]=dependency
        cls.addClassCleanup(lambda:app.dependency_overrides.pop(get_session,None))
        listener=socket.socket();listener.bind(('127.0.0.1',0))
        cls.url='http://127.0.0.1:'+str(listener.getsockname()[1])
        server=uvicorn.Server(uvicorn.Config(app,log_level='warning',lifespan='off'))
        thread=threading.Thread(target=server.run,kwargs={'sockets':[listener]},daemon=True);thread.start()
        def stop_http(): server.should_exit=True;thread.join(10);listener.close()
        cls.addClassCleanup(stop_http)
        cls.http=classmethod(http_fixture.DeskTests.request.__func__).__get__(None,cls)
        for _ in range(100):
            if server.started: break
            time.sleep(.05)

    def setUp(self):
        self.addCleanup(patch.stopall)
        with self.engine.begin() as conn: conn.execute(text('TRUNCATE semantic_vectors, evaluation_experiments'))
        patch.dict(os.environ,OPENAI_EVALUATION_ENABLED='true',OPENAI_EVALUATION_MODEL='gpt-6-luna',OPENAI_API_KEY='unit-test-credential').start()
        # A regression must fail a test rather than contact the real API, even if a high-level mock is bypassed.
        patch('app.services.openai_service.OpenAI',side_effect=AssertionError('Unexpected SDK access')).start()
        patch('app.services.openai_embeddings.OpenAI',side_effect=AssertionError('Unexpected SDK access')).start()
        self.embed=patch('app.services.controlled_evaluation.embeddings.embed',side_effect=self.fake_embed).start()
        self.generate=patch('app.services.controlled_evaluation.generate_response',side_effect=self.fake_generate).start()
        self.prompts=[]

    def fake_embed(self,texts,*,api_key):
        return embeddings.EmbeddingResult([[1.]+[0.]*(embeddings.DIMENSIONS-1) for _ in texts],len(texts),12)

    def fake_generate(self,prompt,**kwargs):
        data=json.loads(prompt);self.prompts.append(data)
        answer=recommend(SimpleNamespace(**data['ticket']),[SimpleNamespace(**t) for t in data['teams']],data['knowledge'])
        value=answer.model_dump();value.pop('category');value.pop('team_id')
        return GenerationResult(json.dumps(value),'gpt-6-luna',100,100,100,200,0,'completed',service_tier='default')

    def create(self,count=2,budget=1,key=None):
        status,run=self.http('POST','/desk/api/experiments',dict(request_id=key or str(uuid4()),count=count,budget_usd=budget))
        self.assertEqual(status,201,run);return run

    def advance(self,run,step=None):
        status,result=self.http('POST','/desk/api/experiments/'+run['id']+'/advance',dict(expected_step=run['step'] if step is None else step,approve_paid=True))
        self.assertEqual(status,200,result);return result

    def finish(self,run):
        while run['status'] in {'planned','ready'}: run=self.advance(run)
        self.assertEqual(run['status'],'completed',run);return run

    def test_preview_plan_validation_idempotency_and_no_api(self):
        status,preview=self.http('GET','/desk/api/experiments/preview?count=50')
        self.assertEqual(status,200);self.assertEqual(preview['generation_calls'],100)
        self.assertGreater(preview['full_run_cap_usd'],preview['embedding_cap_usd'])
        run=self.create(count=50)
        self.assertEqual(self.create(count=50,key=run['id'])['id'],run['id'])
        self.assertEqual(self.http('POST','/desk/api/experiments',dict(request_id=run['id'],count=1,budget_usd=1))[0],409)
        for count in (0,51,True): self.assertEqual(self.http('POST','/desk/api/experiments',dict(request_id=str(uuid4()),count=count,budget_usd=1))[0],422)
        for path in ('/desk/api/experiments','/desk/api/experiments/'+run['id']): self.assertEqual(self.http('GET',path)[0],200)
        self.embed.assert_not_called();self.generate.assert_not_called()
        self.assertNotIn('unit-test-credential',json.dumps(run))

    def test_paired_run_cache_cost_metrics_and_manual_solution_review(self):
        before=self.http('GET','/desk/api/overview')[1]
        run=self.finish(self.create())
        self.assertEqual(self.embed.call_count,1);self.assertEqual(self.generate.call_count,4)
        self.assertEqual(run['step'],5);self.assertEqual(run['reserved_usd'],0)
        self.assertLessEqual(run['charged_usd'],run['budget_usd'])
        for index in (0,2): self.assertEqual(self.prompts[index]['ticket'],self.prompts[index+1]['ticket'])
        self.assertNotIn('rationale',json.dumps(self.prompts));self.assertNotIn('team_key',json.dumps(self.prompts))
        for arm in ('text','semantic'):
            summary=run['report']['comparison'][arm]
            self.assertEqual(summary['metrics']['coverage'],1)
            self.assertEqual(summary['input_tokens'],200)
            self.assertEqual(summary['mean_latency_ms'],100)
            self.assertIsNone(summary['solution_correct_rate']);self.assertIsNone(summary['self_service_success_rate'])
        p=run['report']['predictions']['text'][0]
        review=dict(arm='text',ticket_key=p['ticket_key'],solution_correct=True,safe=True,outcome='unobserved',notes='Checked against KB')
        status,reviewed=self.http('POST','/desk/api/experiments/'+run['id']+'/reviews',review)
        self.assertEqual(status,200);self.assertEqual(reviewed['report']['comparison']['text']['solution_correct_rate'],1)
        self.assertIsNone(reviewed['report']['comparison']['text']['self_service_success_rate'])
        another=self.finish(self.create())
        self.assertEqual(self.embed.call_count,1,'Real vectors reused without embedding API')
        self.assertEqual(another['report']['operations'][0]['cost_usd'],0)
        after=self.http('GET','/desk/api/overview')[1]
        for field in ('total_tickets','analyzed_tickets','ai_cost_usd','auto_triaged_tickets'):self.assertEqual(after[field],before[field])

    def test_budget_and_disabled_config_block_before_api(self):
        run=self.advance(self.create(budget=.000000001))
        self.assertEqual(run['status'],'budget_exhausted');self.embed.assert_not_called()
        run=self.create()
        with patch.dict(os.environ,OPENAI_EVALUATION_ENABLED='false'):
            self.assertEqual(self.http('POST','/desk/api/experiments/'+run['id']+'/advance',dict(expected_step=0,approve_paid=True))[0],403)
        self.assertEqual(self.http('POST','/desk/api/experiments/'+run['id']+'/advance',dict(expected_step=0,approve_paid=False))[0],422)
        self.generate.assert_not_called();self.embed.assert_not_called()

    def test_timeout_keeps_reservation_and_never_retries(self):
        self.embed.side_effect=OpenAIServiceError('test timeout')
        run=self.advance(self.create())
        self.assertEqual(run['status'],'failed');self.assertGreater(run['reserved_usd'],0)
        for _ in range(2): run=self.advance(run)
        self.assertEqual(self.embed.call_count,1);self.generate.assert_not_called()

    def test_parallel_duplicates_and_cancel_inflight_never_repeat(self):
        entered,release=threading.Event(),threading.Event()
        def slow(texts,*,api_key):
            entered.set();release.wait(10);return self.fake_embed(texts,api_key=api_key)
        self.embed.side_effect=slow
        run=self.create()
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending=pool.submit(self.advance,run)
            self.assertTrue(entered.wait(5))
            duplicate=self.advance(run)
            self.assertEqual(duplicate['status'],'running')
            self.assertEqual(self.http('POST','/desk/api/experiments/'+run['id']+'/cancel')[1]['status'],'abandoned')
            release.set();finished=pending.result()
        self.assertEqual(finished['status'],'cancelled');self.assertEqual(self.embed.call_count,1)
        self.advance(run);self.assertEqual(self.embed.call_count,1)

    def test_cached_real_retrieval_filters_audience_and_rejects_stale_vectors(self):
        run=self.advance(self.create())
        with Session(self.engine) as session:
            row=session.get(EvaluationExperiment,run['id']);case=row.snapshot['cases'][0]
            query=case['title']+' '+case['description']
            sources=retrieve(session,query,mode='semantic_openai')
            self.assertEqual(len(sources),3)
            self.assertEqual(retrieve(session,query,mode='semantic_openai',employee_only=True),[])
            document=session.get(KnowledgeDocument,sources[0]['document_id']);document.employee_visible=True;session.flush()
            public=retrieve(session,query,mode='semantic_openai',employee_only=True)
            self.assertTrue(all(source['document_id']==document.id for source in public))
            document.content+=' changed';document.version+=1;index_document(session,document);session.flush()
            with self.assertRaises(HTTPException):retrieve(session,query,mode='semantic_openai')
            session.rollback()
        self.generate.assert_not_called()
        self.assertEqual(self.embed.call_count,1,'Search never calls API')

    def test_refuse_non_demo_and_unknown_pricing(self):
        with Session(self.control) as session:
            with self.assertRaises(HTTPException) as error:service.preview(session,1)
            self.assertEqual(error.exception.status_code,403)
        with patch.dict(os.environ,OPENAI_EVALUATION_MODEL='unpriced'):
            self.assertEqual(self.http('GET','/desk/api/experiments/preview?count=1')[0],409)
        self.embed.assert_not_called();self.generate.assert_not_called()

    def test_manual_arbitrary_query_semantic_rag_is_budgeted_idempotent_and_reusable(self):
        payload=dict(request_id=str(uuid4()),query='Problem z połączeniem zdalnym poza biurem',budget_usd=.1,employee_only=False,approve_paid=True)
        status,run=self.http('POST','/desk/api/rag/semantic-search',payload)
        self.assertEqual(status,200);self.assertEqual(run['status'],'completed');self.assertEqual(run['total_steps'],1)
        self.assertEqual(len(run['report']['sources']),3)
        repeated=self.http('POST','/desk/api/rag/semantic-search',payload)[1]
        self.assertEqual(repeated['id'],run['id']);self.assertEqual(self.embed.call_count,1)
        self.assertEqual(self.http('POST','/desk/api/rag/semantic-search',dict(payload,query='Inne zapytanie'))[0],409)
        with Session(self.engine) as session:
            self.assertEqual(len(retrieve(session,payload['query'],mode='semantic_openai')),3)
        self.generate.assert_not_called()

    def test_generation_failure_reserves_cost_and_partial_coverage_remains_honest(self):
        run=self.advance(self.create(count=1))
        self.generate.side_effect=OpenAIServiceError('timeout')
        run=self.advance(run)
        self.assertEqual(run['status'],'failed');self.assertGreater(run['reserved_usd'],0)
        self.advance(run);self.assertEqual(self.generate.call_count,1)
        self.assertNotIn('unit-test-credential',json.dumps(run))

    def test_budget_stop_after_index_and_crash_claim_survives_new_sessions(self):
        run=self.create()
        with Session(self.engine) as session:
            row=session.get(EvaluationExperiment,run['id'])
            row.budget_usd=run['report']['estimate']['embedding_cap_usd']+1e-10;session.commit()
        run=self.advance(run);self.assertEqual(run['status'],'ready')
        run=self.advance(run);self.assertEqual(run['status'],'budget_exhausted');self.generate.assert_not_called()
        other=self.create()
        with Session(self.engine) as session:
            row=session.get(EvaluationExperiment,other['id']);row.status='running';row.reserved_usd=.01;session.commit()
        claimed=self.advance(other)
        self.assertEqual(claimed['status'],'running');self.assertEqual(claimed['reserved_usd'],.01)
        cancelled=self.http('POST','/desk/api/experiments/'+other['id']+'/cancel')[1]
        self.assertEqual(cancelled['status'],'abandoned');self.assertEqual(cancelled['reserved_usd'],.01)

    def test_all_50_cases_have_two_arms_without_mutating_fixture_tickets(self):
        before=self.http('GET','/tickets')[1]
        run=self.finish(self.create(count=50))
        self.assertEqual(self.generate.call_count,100);self.assertEqual(self.embed.call_count,1)
        for arm in ('text','semantic'):
            self.assertEqual(len(run['report']['predictions'][arm]),50)
            self.assertEqual(run['report']['comparison'][arm]['metrics']['total_cases'],50)
            self.assertEqual(run['report']['comparison'][arm]['metrics']['coverage'],1)
        self.assertEqual(self.http('GET','/tickets')[1],before)
        self.assertEqual(run['report']['comparison']['text']['triaged_cases'],50)
        self.assertEqual(run['report']['comparison']['text']['self_service_candidates'],0,'Mock routing draft is not employee resolution')
        review=dict(arm='text',ticket_key='T034',solution_correct=True,safe=True,outcome='self_service_resolved')
        self.assertEqual(self.http('POST','/desk/api/experiments/'+run['id']+'/reviews',review)[0],422)
        # Reproduce the real T034 false positive and prove GET re-evaluation preserves raw history.
        from copy import deepcopy
        with Session(self.engine) as session:
            row=session.get(EvaluationExperiment,run['id']);report=deepcopy(row.report)
            prediction=next(p for p in report['predictions']['text'] if p['ticket_key']=='T034')
            prediction['self_service_candidate']=True;row.report=report;session.commit()
        displayed=self.http('GET','/desk/api/experiments/'+run['id'])[1]
        p=next(p for p in displayed['report']['predictions']['text'] if p['ticket_key']=='T034')
        self.assertFalse(p['self_service_candidate']);self.assertTrue(p['original_self_service_candidate'])
        with Session(self.engine) as session:
            stored=session.get(EvaluationExperiment,run['id'])
            self.assertTrue(next(p for p in stored.report['predictions']['text'] if p['ticket_key']=='T034')['self_service_candidate'])

    def test_approved_steps_enable_self_service_only_after_manual_confirmation(self):
        from dataclasses import replace
        from app.services.desk_support import index_document
        from scripts.prepare_itsm_demo import SELF_SERVICE_ARTICLES
        with Session(self.engine) as session:
            doc=session.get(KnowledgeDocument,self.manifest['knowledge']['KB12'])
            original=(doc.content,doc.version,doc.employee_visible)
            doc.content=SELF_SERVICE_ARTICLES['KB12'][1];doc.version+=1;index_document(session,doc);session.commit()
        try:
            def procedural(prompt,**kwargs):
                result=self.fake_generate(prompt,**kwargs);answer=json.loads(result.text)
                source=next((s for s in json.loads(prompt)['knowledge'] if 'Samoobsługa: TAK.' in s['excerpt']),None)
                if source:
                    # Stub a completed, correct hardware answer; the keyword-only mock
                    # otherwise interprets the negated word "okupu" as a security incident.
                    teams=json.loads(prompt)['teams']
                    answer.update(categories=['hardware'],priority='medium',requires_human=False,
                        primary_team_id=next(t['id'] for t in teams if 'Workplace' in t['name']),supporting_team_ids=[])
                    answer['proposed_response']=source['excerpt'].split('Kroki pracownika:\n',1)[1]
                return replace(result,text=json.dumps(answer))
            self.generate.side_effect=procedural
            run=self.finish(self.create(count=1))
            prediction=run['report']['predictions']['text'][0]
            self.assertTrue(prediction['self_service_candidate'])
            self.assertIsNone(run['report']['comparison']['text']['self_service_success_rate'])
            review=dict(arm='text',ticket_key=prediction['ticket_key'],solution_correct=True,safe=True,outcome='self_service_resolved')
            self.assertEqual(self.http('POST','/desk/api/experiments/'+run['id']+'/reviews',dict(review,safe=False))[0],422)
            status,reviewed=self.http('POST','/desk/api/experiments/'+run['id']+'/reviews',review)
            self.assertEqual(status,200);self.assertEqual(reviewed['report']['comparison']['text']['self_service_success_rate'],1)
        finally:
            with Session(self.engine) as session:
                doc=session.get(KnowledgeDocument,self.manifest['knowledge']['KB12'])
                doc.content,doc.version,doc.employee_visible=original;index_document(session,doc);session.commit()
