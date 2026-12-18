"""Deterministic workflow simulator. No SDK, expected.json or external calls."""
import re

from app.desk_schemas import AIRecommendation


def recommend(ticket, teams, sources):
    text = (ticket.title + " " + ticket.description).lower()
    patterns = [
        ("security", r"phishing|ransomware|okup|podejrzan|wyciek|zgubion|zagubion|ujawnion|niezamówion|nie inicjowa"),
        ("access", r"mfa|hasł|hasl|uprawnie|access denied|onboarding|offboarding|konto|konta"),
        ("network", r"vpn|wi-fi|wifi|\blan\b|\bdns\b|voip|łączno|sieci"),
        ("hardware", r"laptop|monitor|drukark|dock|dysku|ssd|klawiatur|bateri|kamer"),
        ("software", r"\berp\b|\bsap\b|outlook|teams|aplikac|http 500|eksport|oprogramowan"),
    ]
    categories = [category for category, pattern in patterns if re.search(pattern, text)] or ["other"]
    names = {"security": r"security|\bsoc\b", "access": r"identity|\biam\b", "network": r"network|sieć|sieci",
             "hardware": r"workplace|sprzęt", "software": r"business applications|aplikacje", "other": r"service desk|\bl1\b"}
    if categories[0] == "software" and re.search(r"outlook|teams|katalog|dodatek", text):
        names["software"] = names["hardware"]
    mapped = [next((team.id for team in teams if re.search(names[category], team.name.lower())), None) for category in categories]
    primary = mapped[0]
    support = list(dict.fromkeys(value for value in mapped[1:] if value is not None and value != primary)) if primary else []
    human = bool(set(categories) & {"security", "access"}) or primary is None or not sources or categories == ["other"]
    priority = "high" if categories[0] == "security" or re.search(r"cał[ey] (oddział|dział)|brak obejścia|zatrzyman|120|35 osób|45 osób", text) else "medium"
    return AIRecommendation(categories=categories, primary_team_id=primary, supporting_team_ids=support,
        priority=priority, summary="[MOCK] Symulacja wielokategorialnego triage zgłoszenia.",
        proposed_response="[MOCK] Zgłoszenie zostało sklasyfikowane do demonstracji workflow. Konsultant weryfikuje dalsze działania.",
        confidence=.95 if sources and primary else .4, requires_human=human,
        reason="[MOCK] Reguły słów kluczowych, bez analizy modelu i bez gwarancji trafności.",
        citations=[source["chunk_id"] for source in sources])
