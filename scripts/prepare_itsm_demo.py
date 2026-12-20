"""Idempotent synthetic ITSM showcase. Never opens an operational engine for writes."""
from datetime import timedelta
import json
from uuid import uuid4

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.config import get_database_url
from app.desk_models import AuditEvent, EvaluationRun, KnowledgeDocument
from app.desk_schemas import SettingsInput
from app.models import TicketRecord
from app.services.desk_support import audit, index_document, now, settings_record
from app.services.evaluation import evaluate_demo
from app.services.semantic_search import index_demo, require_demo
from app.services.sla import start
from scripts.seed_demo import demo_url


def prepare(engine):
    with Session(engine,expire_on_commit=False) as session:
        require_demo(session)
        config=settings_record(session,lock=True)
        previous=session.scalar(select(AuditEvent).where(AuditEvent.action=='demo.itsm_prepared'))
        if previous is None:
            values=SettingsInput.model_validate(config.values).model_dump()
            values.update(sla_enabled=True,live_enabled=False,portal_live_enabled=False,automation_enabled=True,automation_mock=True,
                auto_route=True,daily_budget_usd=0,request_cap_usd=0,rag_mode='text')
            config.values=values;config.revision+=1
            articles=[
                ('[DEMO SELF-SERVICE] VPN: bezpieczne pierwsze kroki',
                 'DEMO — fikcyjny materiał dla pracownika. Jeśli VPN nie łączy: 1. Sprawdź, czy otwierają się zwykłe strony internetowe. '
                 '2. Sprawdź stan połączenia w zatwierdzonym kliencie VPN, bez zmieniania konfiguracji. '
                 '3. Jeśli nie ma aktywnego połączenia, spróbuj połączyć się ponownie jeden raz. '
                 '4. Jeśli problem pozostał, wybierz „Nadal potrzebuję pomocy” i podaj kod błędu. '
                 'Nie wyłączaj ochrony, nie zmieniaj reguł sieciowych ani MFA i nie podawaj hasła w zgłoszeniu.'),
                ('[DEMO SELF-SERVICE] Monitor i stacja dokująca: sprawdzenie',
                 'DEMO — fikcyjny materiał dla pracownika. Przy braku obrazu na monitorze sprawdź, czy monitor jest włączony i ma zasilanie. '
                 'Sprawdź zewnętrzne połączenie przewodu i wybrane wejście monitora, bez otwierania urządzeń. '
                 'Jeśli praca na ekranie laptopa jest możliwa, opisz to jako obejście. Jeśli problem trwa, przekaż sprawę konsultantowi. '
                 'Nie instaluj sterowników ani narzędzi z niezatwierdzonych źródeł.')]
            for title,content in articles:
                row=KnowledgeDocument(title=title,content=content,active=True,employee_visible=True,version=1)
                session.add(row);index_document(session,row)
            ticket=TicketRecord(title='[DEMO SLA] Fikcyjne zgłoszenie po terminie',description='Wyłącznie symulacja naruszenia SLA. Daty celowo ustawione sześć godzin wstecz.',
                priority='high',status='new',created_at=now()-timedelta(hours=6),updated_at=now()-timedelta(hours=6))
            session.add(ticket);session.flush();start(session,ticket)
            audit(session,'demo.itsm_prepared',ticket.id,synthetic=True,simulated_overdue=True)
            session.commit()
        else: session.commit()
        index_demo(session)
        reports=[]
        for mode in ('text','hybrid_demo'):
            report=evaluate_demo(session,mode=mode)
            runs=session.scalars(select(EvaluationRun).order_by(EvaluationRun.created_at.desc()).limit(10)).all()
            if not any(all(row.report.get(key)==report.get(key) for key in ('retrieval_mode','knowledge_fingerprint','config_revision','dataset_fingerprint')) for row in runs):
                session.add(EvaluationRun(id=str(uuid4()),report=report));session.commit()
            reports.append(report)
        return reports


def main():
    engine=create_engine(demo_url(get_database_url()))
    try:
        for report in prepare(engine):
            m=report['metrics']
            print(json.dumps({key:report[key] for key in ('synthetic','retrieval_mode','predictor')}|{key:m[key] for key in ('primary_category_accuracy','priority_accuracy','primary_routing_accuracy','retrieval_recall_at_3','retrieval_mrr_at_3')}))
    finally: engine.dispose()


if __name__=='__main__':
    try: main()
    except Exception: raise SystemExit('Demo preparation stopped safely; inspect the marked demo database. No credentials printed.')
