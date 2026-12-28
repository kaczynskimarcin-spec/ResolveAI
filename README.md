# ResolveAI

Service Desk IT wspierany przez AI: portal pracownika, automatyczny triage i odpowiedzi z firmowej bazy wiedzy.
Integracja z OpenAI jest wbudowana i czeka na klucz API. Bez klucza te same kroki wykonują bezpłatne reguły lokalne.
FastAPI, PostgreSQL i interfejs HTML/CSS/JavaScript bez frameworków.

## Co dzieje się samo

| Krok | Kto to robi |
| --- | --- |
| Pracownik opisuje problem w jednym polu | pracownik |
| Kategoria, priorytet, zespół i termin SLA | automat, przy wystarczającej pewności i źródłach |
| Instrukcja z bazy wiedzy albo przekazanie zespołowi | automat |
| Potwierdzenie „Działa” zamyka sprawę | pracownik |
| Szkic odpowiedzi czeka w polu, status zmienia się po wysłaniu | automat |
| „Wyślij” albo „Wyślij i zakończ” | konsultant |
| Pilnowanie terminów, eskalacja po terminie, odświeżanie portalu | automat |
| Szkic instrukcji z rozwiązanego zgłoszenia | automat, publikuje człowiek |

Sprawy bezpieczeństwa i dostępów automat kieruje od razu do właściwego zespołu i oznacza jako eskalację,
ale nigdy ich nie rozwiązuje. AI nie wysyła odpowiedzi i nie zamyka zgłoszeń.

## Uruchomienie

Potrzebne: Docker, Python 3.13 i plik `.env` ([jak go przygotować](docs/reference.md#przygotowanie-bazy-backendu)).

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
docker compose up -d --wait
.\.venv\Scripts\python.exe -m scripts.init_database
.\.venv\Scripts\python.exe -m scripts.start
```

- Pracownik: **http://127.0.0.1:8001/portal**
- Konsultant IT: **http://127.0.0.1:8001/desk**

`scripts.start` zakłada osobną bazę z przykładowymi zgłoszeniami wymyślonej firmy Orion Works
(6 zespołów, 20 artykułów, 51 zgłoszeń) i uruchamia automatyzację w tle. Kolejne uruchomienia zachowują zmiany.

## AI w aplikacji

| | Reguły lokalne (domyślnie) | OpenAI |
| --- | --- | --- |
| Kategoria, priorytet, zespół | słowa kluczowe | model czyta treść zgłoszenia |
| Odpowiedź | gotowe kroki z artykułu | tekst modelu z cytowanymi artykułami |
| Koszt | 0 USD | według cennika, budżet 1 USD dziennie |

Podłączenie OpenAI:

1. Wpisz w lokalnym `.env` klucz `OPENAI_API_KEY` i model, np. `OPENAI_MODEL=gpt-6-luna`.
2. Uruchom `.\.venv\Scripts\python.exe -m scripts.start --ai`.

Bez `--ai` klucz nie jest używany, a płatne wywołania są zablokowane. Limity zmienisz w Ustawieniach.
Po wyczerpaniu budżetu lub błędzie API zgłoszenie przejmuje konsultant. Treść zgłoszeń trafia wtedy do OpenAI,
po usunięciu rozpoznanych sekretów.

Praca na [własnej bazie](docs/reference.md#przygotowanie-bazy-backendu), bez przykładowych danych:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## Konsola

Pięć obszarów: **Start**, **Zgłoszenia**, **Baza wiedzy**, **Raporty** i **Ustawienia**.
Lista zaczyna się od najpilniejszych: po terminie, termin w ciągu 30 minut, czekające na odpowiedź, eskalacje, priorytet.
Wyszukiwanie obejmuje tytuł, opis i `#numer`. Skróty: `/` szukaj, `N` nowe zgłoszenie.
**Ustawienia → Pokaż narzędzia techniczne** odsłania ewaluację, Playground i diagnostykę.

## Bezpieczeństwo

- Aplikacja działa wyłącznie na `127.0.0.1` i bez logowania; odrzuca obce hosty i zapisy cross-origin.
  Nie wystawiaj jej do internetu. Logowanie i role ma osobny tryb pilotażowy (`scripts.pilot`).
- Klucz OpenAI pozostaje na serwerze, a hook `pre-commit` blokuje sekrety w repozytorium.
- Każda decyzja automatu i konsultanta trafia do historii zgłoszenia.

## Testy

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node tests/automation_browser.mjs
```

Testy używają prawdziwego PostgreSQL w tymczasowych bazach i prawdziwej przeglądarki, bez płatnych wywołań.
[Pełna lista scenariuszy](docs/reference.md#testy-integracyjne).

## Jak powstał projekt

Kod, testy i dokumentacja powstały z pomocą AI (Claude Code), pod kierunkiem autora.

## Dokumentacja

- [Przewodnik po aplikacji](docs/walkthrough.md)
- [Service Desk: przepływ, KPI, koszty, API](docs/service-desk.md)
- [Architektura](docs/architecture.md)
- [Instrukcja techniczna](docs/reference.md) i [n8n](n8n/README.md)
- [Przykładowe dane](demo/README.md)
- [Wyniki weryfikacji](docs/validation-report.md) i [protokół ewaluacji](docs/controlled-evaluation.md)
