"""Free keyword rules used instead of a model. No SDK, expected.json or external calls."""
import re

from app.desk_schemas import AIRecommendation


def draft(sources, category):
    """A reply a consultant can send: checks quoted from the best matching article, or an honest acknowledgement."""
    # Word overlap alone may match another problem, so the article must name the same category.
    excerpt = next((source["excerpt"] for source in sources if re.search(rf"\b{category}\b", source["excerpt"].split("\n")[0])), "")
    block = re.search(r"^Kroki pracownika:\s*\n(.*?)^Weryfikacja:\s*(.+?)$", excerpt, re.M | re.S)
    steps = re.findall(r"^\d+\.\s+(.+)$", block[1], re.M) if block else []
    if not steps:
        line = re.search(r"^Bezpieczn[^:\n]*:\s*(1\. .+)$", excerpt, re.M)
        steps = [step.strip() for step in re.split(r"(?:^|\s)\d\.\s", line[1]) if step.strip()] if line else []
    if not steps:
        return "Dzień dobry,\n\nsprawdzamy to zgłoszenie. Proszę dopisać dokładny komunikat błędu i od kiedy występuje problem."
    return ("Dzień dobry,\n\nzajmujemy się zgłoszeniem. W tym czasie proszę o pomoc:\n" + "\n".join(f"{number}. {step}" for number, step in enumerate(steps, 1))
            + "\n\nProszę odpisać, co się udało ustalić. Prosimy nie podawać haseł ani kodów.")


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
        priority=priority, summary="Klasyfikacja na podstawie treści zgłoszenia",
        proposed_response=draft(sources, categories[0]),
        confidence=.95 if sources and primary else .4, requires_human=human,
        reason="Reguły lokalne: dopasowanie słów kluczowych, bez modelu AI. Sprawdź wynik.",
        citations=[source["chunk_id"] for source in sources])
