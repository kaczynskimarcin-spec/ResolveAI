"""Manually stepped, paired OpenAI benchmark. Never writes tickets or operational KPI."""
from dataclasses import asdict
from copy import deepcopy
from hashlib import sha256
import json
import math
import os
import re
from time import perf_counter
from types import SimpleNamespace

from dotenv import dotenv_values
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from app.desk_models import AuditEvent, DeskSettings, EvaluationExperiment, KnowledgeChunk, KnowledgeDocument, SemanticVector, Team
from app.desk_schemas import AIRecommendation, SettingsInput
from app.services import openai_embeddings as embeddings
from app.services.desk_analysis import GUARDRAILS, safe_cost, recommendation_schema
from app.services.desk_support import audit, redact, retrieve, self_service_candidate
from app.services.evaluation import ROOT, score
from app.services.openai_pricing import estimate_cost_usd, PRICING_DATE
from app.services.openai_service import ENV_FILE, OpenAIServiceError, generate_response
from app.services.semantic_search import require_demo


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def configuration(*, paid=False):
    values = dotenv_values(ENV_FILE)
    # Dedicated opt-in bypasses only the demo's intentionally empty ordinary SDK config.
    # The key remains server-side and is never placed in a plan, snapshot or report.
    enabled = os.environ.get('OPENAI_EVALUATION_ENABLED', values.get('OPENAI_EVALUATION_ENABLED', 'false')) == 'true'
    model = os.environ.get('OPENAI_EVALUATION_MODEL') or values.get('OPENAI_EVALUATION_MODEL') or values.get('OPENAI_MODEL') or ''
    key = os.environ.get('OPENAI_API_KEY') or values.get('OPENAI_API_KEY') or ''
    if estimate_cost_usd(model, 1, 1, 0) is None:
        raise HTTPException(409, 'Brak zweryfikowanej wyceny modelu ewaluacji.')
    if paid and (not enabled or not key):
        raise HTTPException(403, 'Ustaw OPENAI_EVALUATION_ENABLED=true i klucz w lokalnym .env; bieżąca obsługa pozostaje bezpłatna.')
    return key, model


def schema_for(teams):
    return recommendation_schema([team['id'] for team in teams])


def context(snapshot, item, sources):
    prompt = json.dumps(dict(ticket={k: redact(item[k]) for k in ('title','description')}, teams=snapshot['teams'], knowledge=sources), ensure_ascii=False)
    bound = len((prompt+snapshot['instructions']+json.dumps(snapshot['schema'])).encode())+1024
    if bound > 24000: raise HTTPException(422, 'Kontekst ewaluacji przekracza bezpieczny limit 24 000 bajtów.')
    return prompt, bound


def prepare_snapshot(session, count):
    require_demo(session)
    from scripts.seed_demo import load_dataset
    catalog, digest = load_dataset()
    marker = session.scalar(select(AuditEvent).where(AuditEvent.action == 'demo.seeded'))
    if not marker or marker.details.get('fingerprint') != digest:
        raise HTTPException(409, 'Niezgodny manifest zestawu testowego.')
    manifest = marker.details
    config=session.scalar(select(DeskSettings).where(DeskSettings.id==1).with_for_update(read=True))
    # Keep both rankings on one corpus while the snapshot is built under READ COMMITTED.
    session.scalars(select(KnowledgeDocument).where(KnowledgeDocument.id.in_(manifest['knowledge'].values())).with_for_update(read=True)).all()
    teams = [dict(id=row.id, name=redact(row.name), description=redact(row.description)) for row in session.scalars(
        select(Team).where(Team.id.in_(manifest['teams'].values()), Team.active.is_(True)).order_by(Team.id).with_for_update(read=True))]
    if len(teams) != 6: raise HTTPException(409, 'Wymaganych jest sześć aktywnych zespołów z zestawu testowego.')
    chunks = session.scalars(select(KnowledgeChunk).join(KnowledgeDocument).where(
        KnowledgeDocument.id.in_(manifest['knowledge'].values()), KnowledgeDocument.active.is_(True)).order_by(KnowledgeChunk.id).limit(201)).all()
    if not chunks or len(chunks) > 200: raise HTTPException(409, 'Nieprawidłowy korpus ewaluacji.')
    sources = [dict(chunk_id=c.id, document_id=c.document_id, version=c.version, title=redact(c.title), excerpt=redact(c.content)) for c in chunks]
    settings = SettingsInput.model_validate(config.values)
    # Stable hash ordering avoids evaluating only access tickets when selecting a small sample.
    cases = sorted(catalog['tickets'], key=lambda row: fingerprint(row['key']))[:count]
    _, model = configuration()
    snapshot = dict(synthetic=True, dataset_fingerprint=digest, corpus_fingerprint=fingerprint(sources),
        references=json.loads((ROOT/'demo/expected.json').read_text(encoding='utf-8'))['cases'],
        sampling='sha256 stable order v1', cases=cases, sources=sources, teams=teams,
        team_keys={str(value):key for key,value in manifest['teams'].items()},
        knowledge_keys={str(value):key for key,value in manifest['knowledge'].items()},
        instructions=GUARDRAILS+'\nOrganization guidance:\n'+redact(settings.system_prompt),
        schema=schema_for(teams), model=model, embedding_model=embeddings.MODEL, dimensions=embeddings.DIMENSIONS,
        max_output_tokens=settings.max_output_tokens, pricing_date=PRICING_DATE, embedding_pricing_date=embeddings.PRICING_DATE)
    snapshot['confidence_threshold']=settings.confidence_threshold
    snapshot['config_revision']=config.revision
    snapshot['prompt_fingerprint']=fingerprint(snapshot['instructions'])
    snapshot['lexical'],snapshot['lexical_ms']={},{}
    for item in cases:
        started=perf_counter()
        snapshot['lexical'][item['key']]=retrieve(session,item['title']+' '+item['description'],document_ids=list(manifest['knowledge'].values()))
        snapshot['lexical_ms'][item['key']]=round((perf_counter()-started)*1000,3)
    # Reserve for the largest possible top-3 context, independently of retrieval rankings.
    largest = sorted(sources, key=lambda source:len(json.dumps(source, ensure_ascii=False).encode()), reverse=True)[:3]
    snapshot['generation_cap_usd'] = max(estimate_cost_usd(model, context(snapshot,item,largest)[1], settings.max_output_tokens, 0) for item in cases)
    return snapshot


def inputs(snapshot):
    strings = [s['title']+'\n'+s['excerpt'] for s in snapshot['sources']]
    strings += [case_query(item) for item in snapshot['cases']]
    return {embeddings.vector_key(value):value for value in strings}


def case_query(item):
    return redact((item['title']+' '+item['description']).strip())


def total_steps(row):
    return 1 if row.snapshot.get('kind') == 'semantic_search' else 1+2*len(row.snapshot['cases'])


def search_plan(session, request):
    """Explicitly funded arbitrary-query RAG, outside the 50-case benchmark."""
    require_demo(session)
    session.execute(text("SELECT pg_advisory_xact_lock(hashtext('resolveai-evaluation-plans'))"))
    identity=fingerprint(request.model_dump(mode='json'))
    old=session.get(EvaluationExperiment,str(request.request_id))
    if old:
        if old.fingerprint != identity: raise HTTPException(409,'Identyfikator wyszukiwania wykorzystano z innymi parametrami.')
        return old
    snapshot=prepare_snapshot(session,1)
    documents=session.scalars(select(KnowledgeDocument).where(KnowledgeDocument.active.is_(True),
        KnowledgeDocument.employee_visible.is_(True) if request.employee_only else True).with_for_update(read=True)).all()
    chunks=session.scalars(select(KnowledgeChunk).where(KnowledgeChunk.document_id.in_([d.id for d in documents]))
        .order_by(KnowledgeChunk.id).limit(201)).all()
    if not chunks or len(chunks)>200: raise HTTPException(409,'Wyszukiwanie ręczne wymaga 1-200 aktywnych fragmentów wiedzy.')
    sources=[dict(chunk_id=c.id,document_id=c.document_id,version=c.version,title=redact(c.title),excerpt=redact(c.content)) for c in chunks]
    snapshot.update(kind='semantic_search',sources=sources,corpus_fingerprint=fingerprint(sources),
        cases=[dict(key='SEARCH',title=request.query,description='')],lexical={},employee_only=request.employee_only)
    missing=missing_inputs(session,snapshot)
    validate_embedding_inputs(missing)
    cap=sum(len(value.encode()) for value in missing.values())*embeddings.PRICE_PER_MILLION/1e6
    estimate=dict(cases=0,generation_calls=0,embedding_calls=int(bool(missing)),missing_vectors=len(missing),
        embedding_cap_usd=cap,full_run_cap_usd=cap,model=snapshot['model'],embedding_model=embeddings.MODEL,synthetic=True)
    row=EvaluationExperiment(id=str(request.request_id),fingerprint=identity,budget_usd=request.budget_usd,snapshot=snapshot,
        report=dict(estimate=estimate,operations=[],predictions={'text':[],'semantic':[]},reviews={}))
    session.add(row);audit(session,'rag.search_planned',experiment_id=row.id,budget_usd=request.budget_usd)
    session.commit();return row


def missing_inputs(session, snapshot):
    values = inputs(snapshot)
    existing = set(session.scalars(select(SemanticVector.key).where(SemanticVector.key.in_(values))))
    return {key:value for key,value in values.items() if key not in existing}


def validate_embedding_inputs(values):
    sizes=[len(value.encode()) for value in values.values()]
    if any(size>8192 for size in sizes) or sum(sizes)>250000:
        raise HTTPException(422,'Fragment lub łączny kontekst przekracza konserwatywny limit embeddingów.')


def preview(session, count):
    snapshot = prepare_snapshot(session, count)
    missing = missing_inputs(session, snapshot)
    validate_embedding_inputs(missing)
    cap = sum(len(value.encode()) for value in missing.values()) * embeddings.PRICE_PER_MILLION / 1e6
    return snapshot, dict(cases=count, generation_calls=2*count, embedding_calls=int(bool(missing)),
        missing_vectors=len(missing), embedding_cap_usd=cap,
        full_run_cap_usd=round(cap+2*count*snapshot['generation_cap_usd'], 8),
        model=snapshot['model'], embedding_model=embeddings.MODEL, synthetic=True,
        note='Szacunek górny: bajty UTF-8 + narzut, pełny limit wyjścia; nie jest ofertą rozliczeniową OpenAI.')


def plan(session, request):
    require_demo(session)
    session.execute(text("SELECT pg_advisory_xact_lock(hashtext('resolveai-evaluation-plans'))"))
    identity = fingerprint(request.model_dump(mode='json'))
    old = session.get(EvaluationExperiment, str(request.request_id))
    if old:
        if old.fingerprint != identity: raise HTTPException(409, 'Identyfikator planu wykorzystano z innymi parametrami.')
        return old
    snapshot, estimate = preview(session, request.count)
    row = EvaluationExperiment(id=str(request.request_id), fingerprint=identity, budget_usd=request.budget_usd,
        snapshot=snapshot, report=dict(estimate=estimate, operations=[], predictions={'text':[], 'semantic':[]}, reviews={}))
    session.add(row); audit(session, 'evaluation.planned', experiment_id=row.id, count=request.count, budget_usd=request.budget_usd)
    session.commit()
    return row


def view(row):
    # Apply the current eligibility policy to historical answers without rewriting their
    # snapshots, raw outputs, original candidate flags, costs or manual-review history.
    display=SimpleNamespace(snapshot=row.snapshot,report=deepcopy(row.report))
    if row.snapshot.get('kind')!='semantic_search': summarize(display)
    return dict(id=row.id, status=row.status, step=row.step, total_steps=total_steps(row),
        budget_usd=row.budget_usd, charged_usd=row.charged_usd, reserved_usd=row.reserved_usd,
        synthetic=True, report=display.report, created_at=row.created_at,
        metadata={key:row.snapshot[key] for key in ('dataset_fingerprint','corpus_fingerprint','prompt_fingerprint','config_revision',
            'model','embedding_model','dimensions','max_output_tokens','pricing_date','embedding_pricing_date','sampling')},
        case_keys=[case['key'] for case in row.snapshot['cases']])


def get(session, identity, *, lock=False):
    require_demo(session)
    query = select(EvaluationExperiment).where(EvaluationExperiment.id == str(identity)).execution_options(populate_existing=True)
    row = session.scalar(query.with_for_update() if lock else query)
    if row is None: raise HTTPException(404, 'Nie znaleziono ewaluacji.')
    return row


def advance(session, identity, expected_step):
    require_demo(session)
    session.execute(text("SELECT pg_advisory_xact_lock(hashtext('resolveai-evaluation-dispatch'))"))
    row = get(session, identity, lock=True)
    if row.step != expected_step or row.status not in {'planned','ready'}: return row
    if session.scalar(select(EvaluationExperiment.id).where(EvaluationExperiment.status.in_(['running','cancelling'])).limit(1)):
        raise HTTPException(409, 'Inne wywołanie trwa lub jego wynik jest niepewny. Nie ponowiono API.')
    key, model = configuration(paid=True)
    snapshot, step = row.snapshot, row.step
    if model != snapshot['model']: raise HTTPException(409, 'Zmieniono model. Utwórz nowy plan.')
    missing = missing_inputs(session, snapshot) if step == 0 else {}
    cap = (sum(len(value.encode()) for value in missing.values())*embeddings.PRICE_PER_MILLION/1e6) if step == 0 else snapshot['generation_cap_usd']
    if row.charged_usd+row.reserved_usd+cap > row.budget_usd:
        row.status='budget_exhausted'; session.commit(); return row
    arm = None
    retrieval_ms=0
    if step:
        case_index=(step-1)//2
        item = snapshot['cases'][case_index]
        # Alternate order to reduce systematic latency/prompt-cache bias between arms.
        arm = ('text','semantic')[(step-1+case_index)%2]
        sources = snapshot['lexical'][item['key']]
        retrieval_ms=snapshot['lexical_ms'][item['key']]
        if arm == 'semantic':
            started=perf_counter()
            cached = {v.key:v.vector for v in session.scalars(select(SemanticVector).where(SemanticVector.key.in_(inputs(snapshot))))}
            query = cached[embeddings.vector_key(case_query(item))]
            sources = embeddings.rank(query, snapshot['sources'], cached)
            retrieval_ms=round((perf_counter()-started)*1000,3)
        prompt, bound = context(snapshot, item, sources)
        cap = estimate_cost_usd(model, bound, snapshot['max_output_tokens'], 0)
    row.status='running'; row.reserved_usd=cap
    session.commit()  # Claim is durable BEFORE network; duplicates can never repeat this step.
    operation = dict(step=step, arm=arm, reserved_usd=cap, retrieval_ms=retrieval_ms)
    prediction = None
    try:
        if step == 0:
            result = embeddings.embed(list(missing.values()), api_key=key) if missing else embeddings.EmbeddingResult([],0,0)
            cost = result.tokens*embeddings.PRICE_PER_MILLION/1e6
            if result.tokens > sum(len(value.encode()) for value in missing.values()): raise ValueError('Usage exceeds reservation')
            for cache_key, vector in zip(missing, result.vectors):
                session.execute(insert(SemanticVector).values(key=cache_key, model=embeddings.MODEL, dimensions=embeddings.DIMENSIONS, vector=vector).on_conflict_do_nothing())
            operation.update(cost_usd=cost, elapsed_ms=result.elapsed_ms, input_tokens=result.tokens, output_tokens=0, cache_hits=len(inputs(snapshot))-len(missing))
        else:
            result = generate_response(prompt, instructions=snapshot['instructions'], max_output_tokens=snapshot['max_output_tokens'],
                response_schema=snapshot['schema'], expected_model=model, _configuration=(key,model))
            cost = safe_cost(result)
            operation.update({k:v for k,v in asdict(result).items() if k != 'text'}, cost_usd=cost, ticket_key=item['key'])
            same_model=result.model==model or re.fullmatch(re.escape(model)+r'-\d{4}-\d{2}-\d{2}',result.model)
            usage_valid=(all(type(value) is int and value>=0 for value in (result.input_tokens,result.output_tokens))
                and (result.cached_input_tokens is None or type(result.cached_input_tokens) is int and result.cached_input_tokens>=0))
            if (cost is None or cost > cap or not same_model or result.status != 'completed' or not usage_valid
                or result.input_tokens>bound or result.output_tokens>snapshot['max_output_tokens']): raise ValueError('Invalid response accounting')
            answer = AIRecommendation.model_validate_json(result.text, strict=True)
            allowed = {team['id'] for team in snapshot['teams']}
            if (answer.primary_team_id is not None and answer.primary_team_id not in allowed) or not set(answer.supporting_team_ids) <= allowed:
                raise ValueError('Unknown team')
            if len(set(answer.citations)) != len(answer.citations) or not set(answer.citations) <= {s['chunk_id'] for s in sources}: raise ValueError('Unknown citation')
            prediction = dict(ticket_key=item['key'], categories=answer.categories, priority=answer.priority,
                primary_team_key=snapshot['team_keys'].get(str(answer.primary_team_id)), requires_human=answer.requires_human,
                retrieved_knowledge_keys=[snapshot['knowledge_keys'][str(s['document_id'])] for s in sources],
                citation_knowledge_keys=[snapshot['knowledge_keys'][str(s['document_id'])] for s in sources if s['chunk_id'] in answer.citations],
                answer=answer.model_dump(), sources=sources,
                self_service_candidate=self_service_candidate(answer,sources,threshold=snapshot.get('confidence_threshold',.9)))
    except (OpenAIServiceError, ValueError, KeyError, TypeError):
        session.rollback(); row=get(session,identity,lock=True)
        row.status='failed'; row.report=dict(row.report,error='Wywołanie nieudane lub wynik niepoprawny. Brak automatycznej próby ponownej; rezerwacja pozostaje kosztem niepewnym.',
            operations=[*row.report['operations'],dict(operation, status='failed')])
        session.commit(); return row
    row=get(session,identity,lock=True)
    cancelled = row.status in {'cancelling','abandoned'}
    row.charged_usd += cost; row.reserved_usd=0; row.step += 1
    report = dict(row.report, operations=[*row.report['operations'],dict(operation,status='completed')])
    if prediction:
        report['predictions'] = {**report['predictions'],arm:[*report['predictions'][arm],prediction]}
    row.report=report
    row.status='cancelled' if cancelled else 'completed' if row.step == total_steps(row) else 'ready'
    if snapshot.get('kind') == 'semantic_search':
        cached={v.key:v.vector for v in session.scalars(select(SemanticVector).where(SemanticVector.key.in_(inputs(snapshot))))}
        row.report=dict(row.report,sources=embeddings.rank(cached[embeddings.vector_key(case_query(snapshot['cases'][0]))],snapshot['sources'],cached))
    else: summarize(row)
    session.commit()
    return row


def summarize(row):
    # Frozen reference labels stay outside both API payloads, including across restarts/file edits.
    gold=row.snapshot['references']
    selected={item['key'] for item in row.snapshot['cases']}
    gold=[item for item in gold if item['ticket_key'] in selected]
    summaries={}
    for arm, predictions in row.report['predictions'].items():
        for prediction in predictions:
            eligible=self_service_candidate(AIRecommendation.model_validate(prediction['answer']),prediction['sources'],
                threshold=row.snapshot.get('confidence_threshold',.9))
            if prediction.get('self_service_candidate')!=eligible:
                prediction.setdefault('original_self_service_candidate',prediction.get('self_service_candidate'))
            prediction['self_service_candidate']=eligible
        operations=[op for op in row.report['operations'] if op.get('arm') == arm and op.get('status') == 'completed']
        times=sorted(op['elapsed_ms'] for op in operations)
        reviews=[row.report['reviews'][arm+':'+p['ticket_key']] for p in predictions if arm+':'+p['ticket_key'] in row.report['reviews']]
        observed=[r for r in reviews if r['outcome'] != 'unobserved']
        eligible_keys={p['ticket_key'] for p in predictions if p['self_service_candidate']}
        summaries[arm]=dict(metrics=score(gold,predictions),
            cost_usd=sum(op['cost_usd'] for op in operations),
            mean_latency_ms=sum(times)/len(times) if times else None, p95_latency_ms=times[max(0, math.ceil(.95*len(times))-1)] if times else None,
            mean_retrieval_ms=sum(op['retrieval_ms'] for op in operations)/len(operations) if operations else None,
            input_tokens=sum(op.get('input_tokens') or 0 for op in operations), output_tokens=sum(op.get('output_tokens') or 0 for op in operations),
            self_service_candidates=sum(p['self_service_candidate'] for p in predictions), reviewed_cases=len(reviews),
            triaged_cases=len(predictions), self_service_policy='approved-employee-steps-v2',
            solution_correct_rate=sum(r['solution_correct'] for r in reviews)/len(reviews) if reviews else None,
            safe_solution_rate=sum(r['safe'] for r in reviews)/len(reviews) if reviews else None,
            observed_outcomes=len(observed),
            unsupported_self_service_confirmations=sum(r['outcome']=='self_service_resolved' and r['ticket_key'] not in eligible_keys for r in observed),
            self_service_success_rate=sum(r['outcome']=='self_service_resolved' and r['ticket_key'] in eligible_keys for r in observed)/len(observed) if observed else None)
    row.report=dict(row.report, comparison=summaries, review_references=gold, limitations=[
        'Synthetic benchmark, isolated from operational KPI; no production ROI claim.',
        'Solution quality and self-service outcomes require manual review; unreviewed rates are null.',
        'v1 gold has one primary category/team, no full solution reference; citations are only a proxy.',
        'Embedding cost is shared between arms; generation latency excludes embedding/index time, recorded separately.',
        'Byte-based reservations are conservative estimates, not an OpenAI billing guarantee. No retries.'])


def cancel(session, identity):
    row=get(session,identity,lock=True)
    previous=row.status
    if row.status in {'running','cancelling'}: row.status='abandoned'
    elif row.status in {'planned','ready'}: row.status='cancelled'
    # A running step after process death is never retried. Keep its reservation and unblock manually.
    if row.status!=previous:audit(session,'evaluation.cancelled',experiment_id=row.id,previous=previous,status=row.status)
    session.commit(); return row


def review(session, identity, payload):
    row=get(session,identity,lock=True)
    prediction=next((p for p in row.report['predictions'][payload.arm] if p['ticket_key']==payload.ticket_key),None)
    if prediction is None: raise HTTPException(404, 'Brak odpowiedzi do oceny.')
    eligible=self_service_candidate(AIRecommendation.model_validate(prediction['answer']),prediction['sources'],
        threshold=row.snapshot.get('confidence_threshold',.9))
    if payload.outcome=='self_service_resolved' and (not eligible or not payload.safe or not payload.solution_correct):
        raise HTTPException(422, 'Potwierdzenie samoobsługi wymaga poprawnej, bezpiecznej odpowiedzi bez eskalacji.')
    key=payload.arm+':'+payload.ticket_key
    previous=row.report['reviews'].get(key)
    row.report=dict(row.report,reviews={**row.report['reviews'],key:payload.model_dump()})
    audit(session,'evaluation.reviewed',experiment_id=row.id,case=key,previous=previous,review=payload.model_dump())
    summarize(row); session.commit(); return row
