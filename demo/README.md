# ResolveAI — fikcyjny korporacyjny IT Service Desk

Rozszerzone demo ITSM dodaje dwa jawnie fikcyjne artykuły dla pracownika i osobny
scenariusz SLA po terminie przez `scripts.prepare_itsm_demo`. Nie zmienia oryginalnego
zestawu ani wzorców. Portal i scenariusz prezentacji: [instrukcja](../docs/demo-scenario.md).

Wszystkie zdarzenia, czasy, dane firmy Orion Works i procedury są wymyślone.
Zestaw służy do portfolio i późniejszej ewaluacji. Nie opisuje faktycznej firmy,
nie zawiera prawdziwych danych pracowników ani poświadczeń i nie jest niezależnym
benchmarkiem skuteczności AI.

## Uruchomienie

Wymagany jest istniejący PostgreSQL z Compose oraz dotychczasowe środowisko Pythona.
Sekrety bazy nadal pochodzą z lokalnego `.env`; nie kopiuj ich do plików demo.

```powershell
# Przygotowanie bazy i uruchomienie na osobnym porcie:
.\.venv\Scripts\python.exe -m scripts.run_demo

# Opcjonalnie: wyłącznie przygotowanie bazy, bez startu serwera:
.\.venv\Scripts\python.exe -m scripts.seed_demo
```

Otwórz **http://127.0.0.1:8001/desk**. Zatrzymanie procesu uruchomionego w terminalu:
Ctrl+C. Osobny demo Playground: http://127.0.0.1:8001/playground.
Zwykły backend pod `http://127.0.0.1:8000/desk` pozostaje bez zmian.
Jeśli port 8001 jest zajęty, użyj `--port 8002`; port 8000 jest zabroniony dla launchera.

Launcher wykorzystuje ten sam kod FastAPI i istniejące migracje, ale przekazuje
potomnemu procesowi osobny `DATABASE_URL`. Nie edytuje `.env`, modeli, architektury
aplikacji, infrastruktury ani zależności. Dodatkowy punkt startowy
`scripts.demo_app` umieszcza baner DEMO i egzekwuje ograniczenia tej sesji.
Nie uruchamiaj go bezpośrednio na zwykłej bazie — odrzuci taki start.

## Zawartość

- 6 zespołów: Service Desk L1, IAM, Network Operations, Digital Workplace,
  Business Applications i Security Operations.
- 20 artykułów: hasła i MFA, onboarding/offboarding, uprawnienia, VPN/LAN/Wi-Fi/DNS,
  sprzęt i druk, ERP/raporty, Outlook/Teams, instalacje, phishing, ransomware,
  ujawnione sekrety, utracony sprzęt oraz zasady triage.
- 50 unikalnych zgłoszeń, w tym krótkie i rozbudowane opisy, literówki, angielski,
  wpływ na jedną osobę i cały oddział, obejścia, zadania planowane oraz niejasne dane.
- Przypadki graniczne: użytkownik bezpodstawnie żądający P1, MFA po wymianie telefonu
  vs podejrzane MFA, błąd roli SAP vs błąd funkcjonalny oraz nieufne instrukcje w tickecie.

| Wzorcowa kategoria | Liczba |
| --- | ---: |
| access | 10 |
| network | 9 |
| hardware | 9 |
| software | 10 |
| security | 8 |
| other | 4 |

Priorytety wzorcowe: **17 high, 23 medium, 10 low**.
Kolejka startowa: **20 nowych, 20 w obsłudze, 10 rozwiązanych**.
Daty są generowane względem chwili pierwszego importu; czasy obsługi, przydziały,
eskalacje i statusy stanowią ręcznie zaprojektowaną symulację kolejki, nie wyniki AI.
Nowe zgłoszenia pozostają bez zespołu i z kategorią `other`; pozostałe pokazują
przykładowy wcześniejszy triage. To nie jest ocena jakości modelu.

## Rozdzielenie danych i KPI

Demo korzysta z bazy **`resolveai_demo`**, a zwykły backend z oryginalnej bazy.
Żadne zgłoszenie, artykuł, analiza, czas pracy ani koszt demo nie trafiają do zwykłej
bazy i jej agregatów. Nie dodajemy flag ani filtrów do produkcyjnego schematu.
Zespoły, tytuły i opisy są oznaczone `[DEMO]`; oba interfejsy mają dodatkowy baner.
Odpowiedź KPI demo zawiera też `data_scope="demo"`, `synthetic=true` i opis symulacji.

Dashboard demo może pokazywać czasy i szacunkowe oszczędności z fikcyjnego czasu
bazowego **20 min** i stawki **30 USD/h**. Są to wyłącznie symulowane KPI tego
środowiska, bez wartości dowodowej dla realnych oszczędności.
Nie tworzymy udawanych analiz, tokenów, faktur ani kosztów OpenAI. Początkowo liczba
analiz wynosi zero. Analiza mock, ręczna lub z workflow n8n, również nie zwiększa
rzeczywistej automatyzacji ani kosztów AI.

## Blokada kosztów

- Importer nie wywołuje OpenAI; indeksuje wiedzę lokalnie w PostgreSQL.
- Konfiguracja demo ma `live_enabled=false`, `auto_route=false`, budżet i limit
  kosztu równe zero.
- Punkt startowy blokuje HTTP próby płatnej analizy zgłoszenia i Playgroundu
  odpowiedzią 403, zanim żądanie trafi do klienta modelu.
- Próba włączenia płatnego AI, wyłączenia `automation_mock` lub podniesienia budżetu
  przez ustawienia demo również zwraca 403. Parametry KPI i prompt można edytować.
- `automation_enabled=true` oraz `auto_route=true` pozwalają uruchomić bezpłatny
  workflow n8n z wieloma kategoriami i zespołami. Instrukcja: [n8n](../n8n/README.md).
  Dotyczy wyłącznie nowych zgłoszeń. Początkowa pięćdziesiątka nie trafia do kolejki.
- Proces demo dostaje pusty `OPENAI_API_KEY`, który ma pierwszeństwo przed `.env`.
  Prawdziwy klucz pozostaje w `.env`; nie jest zmieniany, używany ani ujawniany przez demo.

Do bezpłatnych ćwiczeń wybierz mock. Jest to demonstracja przepływu pracy,
nie rzeczywista analiza semantyczna przez model. Mock korzysta z prostych reguł
słów kluczowych, nie odczytuje wzorców ewaluacji i może błędnie interpretować negację.
`scripts.check_n8n_demo` dodaje dwa kolejne zgłoszenia testowe, idempotentnie; nie
zmienia zestawu 50 przypadków ani jego wzorców. Koszty i realne KPI AI pozostają zerowe.

## Wzorcowe odpowiedzi i przyszła ewaluacja

`catalog.json` zawiera dane wejściowe: zespoły, wiedzę i same tytuły/opisy zgłoszeń.
`expected.json` jest osobnym plikiem z 50 wzorcami, opracowanymi ręcznie dla tych
fikcyjnych procedur. Każdy wzorzec ma:

- `ticket_key`: stabilny identyfikator `T001`–`T050`;
- `category`, `priority`, `team_key`, `requires_human`;
- `knowledge_keys`: artykuły istotne dla rozwiązania;
- `rationale`: jawne uzasadnienie oczekiwanej klasyfikacji;
- opcjonalne `acceptable_team_keys` dla niejednoznacznego T050.

`requires_human=false` oznacza brak dodatkowego wymogu eskalacji samego triage,
gdy dowody i pewność są wystarczające. Nie zezwala na samodzielne wykonanie naprawy,
nadanie dostępu, dostarczenie danych sieciowych ani zamknięcie zgłoszenia.

**Nie dołączaj `expected.json` do promptu lub indeksu RAG.** Importer sprawdza
kompletność wzorców, ale nie przekazuje ich do funkcji zapisującej zgłoszenia i wiedzę.
Nie dodaje oczekiwanego wyniku ani uzasadnienia do treści zgłoszenia.

Lokalny, ignorowany plik `demo/runtime/resolveai_demo.json` mapuje klucze
`Txxx`, `KBxx` i zespoły na rzeczywiste ID w bazie oraz zapisuje wersję i skrót zestawu.
Nie zawiera connection stringu ani sekretów. Późniejszy evaluator powinien
przekazywać modelowi wyłącznie wejście i dozwolone źródła, a wynik porównywać
z osobno odczytanym wzorcem. Ustawione wcześniej statusy i ręczny triage nie są
odpowiedziami modelu. RAG jest leksykalny; oznaczenie artykułu jako właściwego nie
gwarantuje, że znajdzie się on w trzech faktycznie pobranych fragmentach.
W tym etapie nie wykonujemy ewaluacji AI ani żadnych płatnych zapytań.

## Powtarzalność i bezpieczny import

Import jest transakcyjny, ma blokadę PostgreSQL i trwały znacznik zestawu.
Ponowne uruchomienie tego samego zestawu zachowuje ID oraz edycje operatora,
bez ponownego tworzenia rekordów. Usunięcie części załadowanych rekordów albo
zmiana wersji zestawu powoduje odmowę importu, zamiast cichego resetu.
Istniejąca nieoznaczona baza, w tym baza o przypadkowo zajętej nazwie demo,
nie zostanie zmieniona. Importer nie zawiera operacji DROP ani TRUNCATE.

Aby uzyskać świeżą kopię bez usuwania poprzedniej:

```powershell
.\.venv\Scripts\python.exe -m scripts.run_demo --database resolveai_demo_cv2 --port 8002
```

Dozwolone są wyłącznie lokalne bazy o nazwie `resolveai_demo` lub z prefiksem
`resolveai_demo_`. Nazwa musi różnić się od bieżącej bazy backendu.
Każda kopia jest niezależna. Nie łącz jej danych z rzeczywistym raportowaniem KPI.

## Testy

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_demo.py -v
```

Testy tworzą osobną bazę kontrolną oraz tymczasową bazę demo i usuwają wyłącznie
te własne bazy. Sprawdzają 6/20/50 rekordów, etykiety, stan kolejki, poprawność dat,
brak wyników AI, idempotencję, zachowanie edycji, izolację KPI, RAG, mock, banery
i blokady płatnych wywołań oraz ustawień. Nie używają klucza OpenAI.
