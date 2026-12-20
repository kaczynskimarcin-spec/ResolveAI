"""Offline classification/retrieval evaluation. References never enter generation inputs."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import select

from app.desk_models import AuditEvent, Team, DeskSettings, KnowledgeDocument
from app.services.desk_support import retrieve, settings_record
from app.services.mock_triage import recommend
from app.services.semantic_search import require_demo

ROOT = Path(__file__).resolve().parents[2]
CATEGORIES = ("access", "network", "hardware", "software", "security", "other")


def ratio(numerator, denominator): return numerator/denominator if denominator else None


def score(expected, predictions):
    gold = {case["ticket_key"]: case for case in expected}
    if len(gold) != len(expected): raise ValueError("Duplicate reference keys")
    found = {}
    for row in predictions:
        key = row["ticket_key"]
        if key in found or key not in gold: raise ValueError("Duplicate or unknown prediction key")
        if (not isinstance(row.get("categories"),list) or not row["categories"] or not set(row["categories"]) <= set(CATEGORIES)
            or len(set(row["categories"])) != len(row["categories"]) or row.get("priority") not in {"low","medium","high"}
            or type(row.get("requires_human")) is not bool): raise ValueError("Invalid prediction")
        for field in ("retrieved_knowledge_keys","citation_knowledge_keys"):
            if not isinstance(row.get(field),list) or any(not isinstance(value,str) for value in row[field]): raise ValueError("Invalid knowledge keys")
        found[key] = row
    total = len(gold); hits = Counter(); confusion = {}; details = []; counts = {key: Counter() for key in CATEGORIES}
    retrieval_recalls=[]; retrieval_precisions=[]; reciprocal=[]; citations=Counter()
    for key,reference in gold.items():
        prediction = found.get(key)
        categories = set(prediction["categories"]) if prediction else set()
        reference_categories = set(reference.get("categories",[reference["category"]]))
        for category in CATEGORIES:
            counts[category]["tp"] += category in categories and category in reference_categories
            counts[category]["fp"] += category in categories and category not in reference_categories
            counts[category]["fn"] += category not in categories and category in reference_categories
        correct_category = bool(prediction and prediction["categories"][0] == reference["category"])
        correct_priority = bool(prediction and prediction["priority"] == reference["priority"])
        accepted = {reference["team_key"], *reference.get("acceptable_team_keys",[])}
        correct_routing = bool(prediction and prediction.get("primary_team_key") in accepted)
        hits["category"] += correct_category; hits["priority"] += correct_priority; hits["routing"] += correct_routing
        hits["category_set"] += categories == reference_categories
        hits["human_required"] += reference["requires_human"]
        hits["human_detected"] += bool(reference["requires_human"] and prediction and prediction["requires_human"])
        label = f"{reference['priority']}->{prediction['priority'] if prediction else 'missing'}"
        confusion[label] = confusion.get(label,0)+1
        relevant = set(reference["knowledge_keys"])
        retrieved = list(dict.fromkeys(prediction["retrieved_knowledge_keys"]))[:3] if prediction else []
        cited = set(prediction["citation_knowledge_keys"]) if prediction else set()
        if relevant:
            retrieval_recalls.append(len(relevant & set(retrieved))/len(relevant))
            reciprocal.append(next((1/rank for rank,value in enumerate(retrieved,1) if value in relevant),0))
        retrieval_precisions.append(len(relevant & set(retrieved))/len(retrieved) if retrieved else 0)
        citations["all"] += len(cited); citations["relevant"] += len(cited & relevant)
        citations["supported"] += len(cited & set(retrieved))
        details.append(dict(ticket_key=key, present=prediction is not None, category_correct=correct_category,
            priority_correct=correct_priority, routing_correct=correct_routing, retrieved_knowledge_keys=retrieved,
            expected_knowledge_keys=sorted(relevant), requires_human=reference["requires_human"],
            missed_human_review=bool(reference["requires_human"] and not (prediction and prediction["requires_human"]))))
    aggregate = Counter()
    per_category = {}
    for category,count in counts.items():
        aggregate.update(count)
        per_category[category] = dict(precision=ratio(count['tp'],count['tp']+count['fp']), recall=ratio(count['tp'],count['tp']+count['fn']),
            f1=ratio(2*count['tp'],2*count['tp']+count['fp']+count['fn']))
    average = lambda values: sum(values)/len(values) if values else None
    return dict(total_cases=total, predicted_cases=len(found), coverage=ratio(len(found),total),
        primary_category_accuracy=ratio(hits['category'],total), priority_accuracy=ratio(hits['priority'],total),
        primary_routing_accuracy=ratio(hits['routing'],total), category_set_accuracy=ratio(hits['category_set'],total),
        category_micro_f1=ratio(2*aggregate['tp'],2*aggregate['tp']+aggregate['fp']+aggregate['fn']), per_category=per_category,
        human_review_recall=ratio(hits['human_detected'],hits['human_required']),
        retrieval_recall_at_3=average(retrieval_recalls), retrieval_precision_at_3=average(retrieval_precisions), retrieval_mrr_at_3=average(reciprocal),
        citation_relevance_precision=ratio(citations['relevant'],citations['all']), citation_supported_precision=ratio(citations['supported'],citations['all']),
        supporting_team_accuracy=None, priority_confusion=confusion, cases=details,
        limitations=["Gold v1 labels only one primary category/team; multilabel scores are diagnostic, supporting teams are not scored.",
            "Citation overlap does not establish factual answer quality; expert review remains required.",
            "Synthetic fixtures are not an independent production benchmark; mock results are not OpenAI quality."])


def evaluate_demo(session, *, mode="text", predictions=None):
    require_demo(session)
    from scripts.seed_demo import load_dataset
    catalog, fingerprint = load_dataset()
    marker = session.scalar(select(AuditEvent).where(AuditEvent.action=="demo.seeded"))
    if marker is None or marker.details.get('fingerprint') != fingerprint: raise ValueError("Dataset manifest mismatch")
    manifest = marker.details
    teams = session.scalars(select(Team).where(Team.active.is_(True)).order_by(Team.id)).all()
    team_keys = {value:key for key,value in manifest['teams'].items()}
    knowledge_keys = {value:key for key,value in manifest['knowledge'].items()}
    predicted = []
    if predictions is None:
        # Deliberately separate generation from loading/looking up gold classifications.
        for item in catalog['tickets']:
            ticket = SimpleNamespace(title=item['title'], description=item['description'])
            sources = retrieve(session,ticket.title+' '+ticket.description,mode=mode,document_ids=list(manifest['knowledge'].values()))
            result = recommend(ticket,teams,sources)
            predicted.append(dict(ticket_key=item['key'], categories=result.categories, priority=result.priority,
                primary_team_key=team_keys.get(result.primary_team_id), requires_human=result.requires_human,
                retrieved_knowledge_keys=[knowledge_keys.get(source['document_id'], 'unmapped') for source in sources],
                citation_knowledge_keys=[knowledge_keys.get(source['document_id'], 'unmapped') for source in sources if source['chunk_id'] in result.citations]))
    else: predicted = predictions
    expected = json.loads((ROOT/'demo/expected.json').read_text(encoding='utf-8'))
    config = session.get(DeskSettings, 1)
    corpus = [(row.id,row.title,row.content,row.version,row.active) for row in session.scalars(select(KnowledgeDocument).where(KnowledgeDocument.id.in_(manifest['knowledge'].values())).order_by(KnowledgeDocument.id))]
    return dict(dataset_id=catalog['dataset_id'], dataset_fingerprint=fingerprint, synthetic=True,
        knowledge_fingerprint=sha256(json.dumps(corpus,ensure_ascii=False).encode()).hexdigest(),
        predictor='mock-rules-v1' if predictions is None else 'imported-predictions-unverified', mock=predictions is None,
        retrieval_mode=mode, config_revision=config.revision,
        retrieval_scope="20 fixture documents only; extra self-service articles excluded from benchmark",
        prompt_fingerprint=sha256(config.values.get('system_prompt','').encode()).hexdigest(),
        metrics=score(expected['cases'],predicted))
