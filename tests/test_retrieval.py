"""Offline evaluation math and an isolated marked demo database. No network models."""
import copy
import unittest
from types import SimpleNamespace

from app.services.evaluation import score
from app.services.semantic_search import DemoEmbeddingProvider, cosine
import test_demo as demo_fixture


class EvaluationMathTests(unittest.TestCase):
    def test_self_service_requires_approved_actions_and_success_check_not_handoff(self):
        from app.services.desk_support import self_service_candidate
        from scripts.prepare_itsm_demo import SELF_SERVICE_ARTICLES
        procedure=SELF_SERVICE_ARTICLES['KB05'][1]
        source=dict(chunk_id=1,excerpt=procedure)
        rec=SimpleNamespace(requires_human=False,priority='medium',confidence=.98,categories=['network'],citations=[1],proposed_response=procedure)
        self.assertTrue(self_service_candidate(rec,[source]))
        for reply in ('Przekażemy prośbę do zespołu Digital Workplace w celu instalacji aplikacji.',
                      '1. Podaj kod błędu.\n2. Poczekaj na konsultanta.',
                      '1. Sprawdź Internet.\n2. Zrestartuj serwer.\nWeryfikacja: Gotowe.',
                      'Zgłoszenie zostało sklasyfikowane i przypisane do IT.'):
            rec.proposed_response=reply;self.assertFalse(self_service_candidate(rec,[source]))
        rec.proposed_response=procedure
        for field,value in (('requires_human',True),('priority','high'),('categories',['access']),('confidence',.5),('citations',[])):
            old=getattr(rec,field);setattr(rec,field,value)
            self.assertFalse(self_service_candidate(rec,[source]));setattr(rec,field,old)
        self.assertFalse(self_service_candidate(rec,[dict(source,excerpt=procedure.replace('Samoobsługa: TAK.','Samoobsługa: NIE.'))]))
        rec.proposed_response=procedure.split('Weryfikacja:')[0]
        self.assertFalse(self_service_candidate(rec,[source]))

    def setUp(self):
        self.gold=[dict(ticket_key='T001',category='security',priority='high',team_key='soc',requires_human=True,knowledge_keys=['KB01']),
                   dict(ticket_key='T002',category='network',priority='low',team_key='network',requires_human=False,knowledge_keys=['KB02'])]
        self.predictions=[dict(ticket_key=row['ticket_key'],categories=[row['category']],priority=row['priority'],primary_team_key=row['team_key'],
            requires_human=row['requires_human'],retrieved_knowledge_keys=row['knowledge_keys'],citation_knowledge_keys=row['knowledge_keys']) for row in self.gold]

    def test_perfect_and_missing_predictions_have_honest_denominators(self):
        perfect=score(self.gold,self.predictions)
        for field in ('coverage','primary_category_accuracy','primary_routing_accuracy','priority_accuracy','category_micro_f1','retrieval_recall_at_3','retrieval_mrr_at_3','human_review_recall'):
            self.assertEqual(perfect[field],1)
        partial=score(self.gold,self.predictions[:1])
        self.assertEqual(partial['coverage'],.5)
        self.assertEqual(partial['priority_accuracy'],.5)
        self.assertIsNone(partial['supporting_team_accuracy'])

    def test_wrong_labels_unsupported_citations_and_duplicate_keys(self):
        wrong=copy.deepcopy(self.predictions)
        wrong[0].update(categories=['network','hardware'],priority='low',primary_team_key='l1',requires_human=False,citation_knowledge_keys=['KB99'])
        result=score(self.gold,wrong)
        self.assertEqual(result['human_review_recall'],0)
        self.assertEqual(result['primary_routing_accuracy'],.5)
        self.assertEqual(result['citation_supported_precision'],.5)
        with self.assertRaises(ValueError): score(self.gold,wrong+wrong)
        wrong[0]['ticket_key']='UNKNOWN'
        with self.assertRaises(ValueError): score(self.gold,wrong)

    def test_cosine_validation_and_free_embedding_provider(self):
        provider=DemoEmbeddingProvider()
        self.assertEqual(provider.embed(['VPN'])[0],provider.embed(['remote'])[0])
        self.assertAlmostEqual(cosine([1.,0.],[1.,0.]),1)
        self.assertEqual(cosine([0.,0.],[1.,0.]),0)
        for first,second in (([1],[1,2]),([float('nan')],[1]),([True],[1])):
            with self.assertRaises(ValueError): cosine(first,second)


class RetrievalDemoTests(unittest.TestCase):
    setUpClass=classmethod(demo_fixture.DemoIntegrationTests.setUpClass.__func__)
    stop=classmethod(demo_fixture.DemoIntegrationTests.stop.__func__)
    cleanup_databases=classmethod(demo_fixture.DemoIntegrationTests.cleanup_databases.__func__)
    request=classmethod(demo_fixture.DemoIntegrationTests.request.__func__)

    def test_self_service_overlay_is_idempotent_preserves_custom_articles_and_fixtures(self):
        from sqlalchemy import select
        from sqlalchemy.orm import Session
        from app.desk_models import DeskSettings, KnowledgeDocument, KnowledgeChunk
        from app.models import TicketRecord
        from app.services.desk_support import index_document
        from scripts.prepare_itsm_demo import improve_self_service, SELF_SERVICE_ARTICLES
        from scripts.seed_demo import load_dataset
        fingerprint=load_dataset()[1]
        with Session(self.engine) as session:
            before=[(t.id,t.title,t.description,t.status,t.priority,t.revision) for t in session.scalars(select(TicketRecord).order_by(TicketRecord.id))]
            custom=session.get(KnowledgeDocument,self.manifest['knowledge']['KB20'])
            custom.content='DEMO — custom operator procedure';custom.version+=1;index_document(session,custom);session.commit()
            first=improve_self_service(session);session.commit()
            self.assertEqual(first['updated'],19);self.assertEqual(first['skipped'],['KB20'])
            revision=session.get(DeskSettings,1).revision
            second=improve_self_service(session);session.commit()
            self.assertEqual(second['updated'],0);self.assertFalse(second['prompt_changed'])
            self.assertEqual(session.get(DeskSettings,1).revision,revision)
            self.assertEqual(session.get(KnowledgeDocument,custom.id).content,'DEMO — custom operator procedure')
            self.assertEqual(before,[(t.id,t.title,t.description,t.status,t.priority,t.revision) for t in session.scalars(select(TicketRecord).order_by(TicketRecord.id))])
            self.assertEqual(load_dataset()[1],fingerprint)
            for key,(visible,content) in SELF_SERVICE_ARTICLES.items():
                if key=='KB20':continue
                doc=session.get(KnowledgeDocument,self.manifest['knowledge'][key])
                self.assertEqual(doc.content,content);self.assertEqual(doc.employee_visible,visible)
                chunks=session.scalars(select(KnowledgeChunk).where(KnowledgeChunk.document_id==doc.id)).all()
                self.assertEqual(len(chunks),1);self.assertIn('Przerwij',chunks[0].content)
        with Session(self.control) as session:
            from fastapi import HTTPException
            with self.assertRaises(HTTPException):improve_self_service(session)

    def test_index_idempotency_hybrid_evaluation_and_no_operational_mutation(self):
        before=self.request('GET','/desk/api/overview')[1]
        status,result=self.request('POST','/desk/api/rag/index-demo')
        self.assertEqual(status,200)
        self.assertGreater(result['indexed'],0)
        self.assertEqual(self.request('POST','/desk/api/rag/index-demo')[1]['changed'],0)
        for mode in ('text','hybrid_demo'):
            status,run=self.request('POST','/desk/api/evaluations',dict(mode=mode))
            self.assertEqual(status,201)
            self.assertTrue(run['report']['synthetic'])
            self.assertEqual(run['report']['metrics']['total_cases'],50)
            self.assertEqual(run['report']['metrics']['coverage'],1)
        after=self.request('GET','/desk/api/overview')[1]
        for field in ('total_tickets','analyzed_tickets','ai_cost_usd','auto_triaged_tickets'):
            self.assertEqual(after[field],before[field])

    def test_index_and_evaluation_refuse_unmarked_database(self):
        from app.services.semantic_search import index_demo
        from app.services.evaluation import evaluate_demo
        from fastapi import HTTPException
        from sqlalchemy.orm import Session
        with Session(self.control) as session:
            for operation in (index_demo,evaluate_demo):
                with self.assertRaises(HTTPException): operation(session)

    def test_benchmark_supports_a_read_only_transaction(self):
        from sqlalchemy import text
        from sqlalchemy.orm import Session
        from app.services.evaluation import evaluate_demo
        with Session(self.engine) as session:
            session.execute(text('SET TRANSACTION READ ONLY'))
            report=evaluate_demo(session)
            self.assertEqual(report['metrics']['total_cases'],50)
