# ResolveAI

Lokalny AI Service Desk do portfolio: obsługa zgłoszeń IT, RAG na bazie firmowej wiedzy,
kontrolowany triage AI, historia decyzji i biznesowe KPI. FastAPI + PostgreSQL,
interfejs HTML/CSS/JavaScript bez frameworków.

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

## Nawigacja i obsługa

Konsola ma pięć głównych obszarów: **Start**, **Zgłoszenia**, **Baza wiedzy**,
**Raporty** i **Ustawienia**. Start pokazuje cztery klikalne liczby i pięć najpilniejszych spraw.
Rekomendacje AI i terminy SLA są w Raportach.
Lista domyślnie pokazuje otwarte sprawy od najpilniejszych: po terminie, termin w ciągu 30 minut, czekające na odpowiedź, eskalacje, priorytet.
Wyszukiwanie obejmuje tytuł, opis i `#numer`, a filtry działają od razu. Skróty: `/` szukaj, `N` nowe zgłoszenie.

**Ustawienia → Pokaż narzędzia techniczne** udostępnia ewaluację, Playground,
dokumentację API i szczegóły diagnostyczne. Wybór jest zapamiętany w sesji przeglądarki.
To porządkowanie widoku, a nie autoryzacja: aplikacja nadal jest przeznaczona wyłącznie
do lokalnego użytku. Wybór bezpłatnej symulacji lub płatnej analizy pozostaje jawny;
zmiana zakładki ani ustawień nie uruchamia modelu.

Formularze chronią niezapisane zmiany przy zamykaniu i nawigacji. Zapis pokazuje stan
ładowania, błędy połączenia i konflikty wersji zachowują edycję, a odświeżanie kolejki
w tle nie blokuje przycisków. Portal pozwala potwierdzić rozwiązanie albo przekazać
sprawę konsultantowi z opisem tego, co nadal nie działa. Sam routing nie jest rozwiązaniem.
W zakładce **Rozmowa** konsultant odpisuje pracownikowi, a pracownik odpowiada w portalu; wiadomość do
zamkniętej sprawy otwiera ją ponownie. Wiadomości nie trafiają do AI. Wymagana migracja: `alembic upgrade head`.

## IT Service Management: portal, SLA, ewaluacja i analityka

Dodano portal pracownika z rekomendacjami RAG, potwierdzeniem rozwiązania i eskalacją,
konfigurowalne SLA, benchmark AI na 50 przypadkach oraz oddzielne KPI samoobsługi,
SLA i kosztów. Konsola ma zwarte tabele i spójną nawigację. Bez nowych zależności.

Bezpłatne demo (osobna baza, zwykłe dane pozostają nietknięte):

```powershell
docker compose up -d --wait
.\.venv\Scripts\python.exe -m scripts.run_demo
```

Jedno polecenie tworzy bazę, dane, instrukcje dla pracowników i uruchamia automatyzację w tle.
n8n jest opcjonalne: korzysta z tej samej kolejki (`scripts.setup_n8n --scope demo`).

Pracownik: **http://127.0.0.1:8001/portal** · Konsultant: **http://127.0.0.1:8001/desk**.
Demo blokuje płatną obsługę zgłoszeń; osobna ręczna ewaluacja ma domyślnie wyłączony opt-in. Przygotowanie jest idempotentne; pierwotne 6/20/50 fixture
pozostaje osobne od dodatkowych scenariuszy ITSM. Zatrzymaj poprzedni proces demo
przed ponownym uruchomieniem. Zwykła baza nie została w tym etapie zmigrowana.

- [Architektura, bezpieczeństwo i definicje KPI](docs/architecture.md).
- [Uruchomienie i scenariusz prezentacji 8–10 min](docs/demo-scenario.md).
- [Wyniki ewaluacji i ograniczenia](docs/validation-report.md).

Wyszukiwanie tekstowe pozostaje domyślne. Opcjonalny `hybrid_demo` jest lokalnym
symulatorem adaptera embeddingów, a nie semantycznym modelem ML. Rzeczywiste embeddingi
OpenAI są dostępne w kontrolowanym eksperymencie opisanym poniżej. Portal i konsola są
wyłącznie lokalne; cookie pracownika nie zastępuje firmowego logowania.

## Semantyczny RAG i kontrolowana ewaluacja OpenAI

W demo otwórz **Ustawienia → Pokaż narzędzia techniczne → Narzędzia techniczne → Kontrolowana ewaluacja OpenAI**.
Wybierz 1–50 przypadków i budżet do 5 USD, następnie **Przygotuj plan bez wywołań API**.
Plan pokazuje model, liczbę wywołań i konserwatywny szacunek pełnego porównania.
Przygotowanie planu, odczyt raportów i darmowe przyciski mock nie wykonują OpenAI.

Płatny eksperyment wymaga osobnego, świadomego włączenia w **lokalnym, ignorowanym `.env`**:

```dotenv
OPENAI_EVALUATION_ENABLED=true
# Opcjonalnie: osobny model z lokalnej tabeli zweryfikowanych cen.
OPENAI_EVALUATION_MODEL=
```

Klient używa istniejącego `OPENAI_API_KEY`; model to powyższy override albo `OPENAI_MODEL`
z `.env`. Klucz pozostaje na serwerze. Włącznik nie odblokowuje płatnego portalu,
n8n, Playground ani analiz operacyjnych demo. Pozostaw `false` podczas bezpłatnej prezentacji.
Po zaplanowaniu zaznacz zgodę i kliknij **Uruchom płatne porównanie / kontynuuj**.
Sama zmiana konfiguracji nigdy nie uruchamia API.

- Te same przypadki, zamrożony prompt i 20 artykułów fixture; dwa ramiona: PostgreSQL
  full-text oraz kosinusowe top-3 rzeczywistych embeddingów `text-embedding-3-small`,
  512 wymiarów. Kolejność ramion jest naprzemienna, dobór przypadków deterministyczny.
- Jedno zbiorcze wywołanie brakujących embeddingów wiedzy i zapytań, potem dwie
  analizy Responses na przypadek. Maksymalnie 100 analiz dla 50 przypadków.
  Cache zależy od modelu, wymiaru i treści; symulator ma osobny cache.
- Rezerwacja kosztu jest zapisana przed każdym wywołaniem. Limit budżetu może
  zatrzymać eksperyment przed ukończeniem obu ramion; pokrycie pozostaje widoczne.
  SDK nie ponawia wywołań. Po timeout/awarii niepewna rezerwacja pozostaje zachowana.
- Przycisk zatrzymania wstrzymuje po bieżącym wywołaniu. Zamknięcie strony nie
  anuluje już wysłanego żądania. Odświeżenie pokazuje stan, lecz nie kontynuuje API.
  **Anuluj plan** oznacza trwale niepewny krok jako `abandoned`; nie uruchamiaj go nowym UUID
  tylko po to, aby ponowić timeout. Przywracanie takiego kroku jest celowo zablokowane.
- Raport JSON: klasyfikacja, routing, priorytet, F1, recall/precision/MRR@3,
  trafność cytowań, tokeny, koszt, średni/p95 czas, wyniki i źródła każdego przypadku.
  Koszt/czas embeddingów jest osobnym etapem, wspólnym dla porównania.
- Rozwiązania i wynik testu samoobsługi ocenia operator w szczegółach odpowiedzi.
  Brak oceny daje `null`, a nie sukces. To deklaracje recenzenta na fikcyjnych danych,
  nie rzeczywiste potwierdzenia pracowników ani KPI produkcyjne. Wzorce nie trafiają do promptów.

Rozwiń **Ręczny test rzeczywistego RAG dla własnego zapytania**, aby jawnie
opłacić brakujące embeddingi aktywnych artykułów demo i własnego tekstu, w tym samym
limicie budżetu. Nie generuje to odpowiedzi ani zgłoszenia. Ponowne użycie identycznej
treści korzysta z cache. `retrieve(..., mode="semantic_openai")` używa tylko cache,
respektuje aktywność i odbiorcę artykułów, a przy braku aktualnych wektorów zwraca 409.
Nie wykonuje ukrytego API ani nie przełącza po cichu na tekst. Domyślna obsługa zgłoszeń
zachowuje wyszukiwanie tekstowe; automatyczne finansowanie embeddingów nowych zgłoszeń
pozostaje poza tym etapem.

Nowa migracja `72cf1a8b0031` dodaje tylko `semantic_vectors` i `evaluation_experiments`.
`scripts.run_demo` migruje osobne demo; zwykła baza nie jest przy tym modyfikowana.
Nie dodano zależności ani pgvector. Skanowanie wektorów w Pythonie jest celowe dla
małego lokalnego korpusu; nie jest indeksem ANN dla wdrożenia korporacyjnego.
Metody API i zasady oceny: [protokół ewaluacji](docs/controlled-evaluation.md).

Po rzeczywistej próbie pięciu przypadków dopracowano 20 artykułów demo i prompt.
Uruchom `.\.venv\Scripts\python.exe -m scripts.prepare_itsm_demo`, aby nałożyć
idempotentną korektę wyłącznie na rozpoznaną bazę demo, bez płatnego API.
Zachowuje własne zmiany operatora, oryginalne fixture i historię ewaluacji.
Dashboard oddziela ukończony triage od propozycji samoobsługi; sam routing do IT
nie kwalifikuje się jako rozwiązanie. Kandydat wymaga cytowanych, zatwierdzonych
kroków pracownika i testu powodzenia; sukces nadal wymaga potwierdzenia.
Portal stosuje tę samą bramkę. [Wnioski i ograniczenia próby](docs/controlled-evaluation.md#dopracowanie-wiedzy-na-podstawie-rzeczywistej-próby).

## Dashboard Service Desk

Po aktualizacji uruchom migrację i backend:

```powershell
docker compose up -d --wait postgres
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Otwórz **http://127.0.0.1:8000/desk**. Dotychczasowy Playground jest pod `/playground`.
Kontrakty `/health` i CRUD `/tickets` pozostają bez zmian.

1. W ustawieniach dodaj rzeczywiste zespoły i ich zakres odpowiedzialności.
2. W bazie wiedzy dodaj zatwierdzone artykuły; początkowo baza jest pusta.
3. Utwórz zgłoszenie, otwórz szczegóły i uruchom bezpłatną analizę **mock**.
4. Sprawdź źródła, przyjmij lub odrzuć triage; ręcznie obsłuż zgłoszenie i zapisz czas pracy.
5. Opcjonalnie włącz płatne analizy w ustawieniach. Korzystają z istniejących
   `OPENAI_API_KEY` i `OPENAI_MODEL` w `.env`, z limitem kosztu żądania i budżetem dziennym.

Edytowalny prompt, automatyczny routing, progi pewności, budżety i parametry KPI są
zapisywane w PostgreSQL. Płatne analizy i automatyczny triage są domyślnie wyłączone.
Mock nigdy nie wywołuje OpenAI ani nie podwyższa KPI automatyzacji.
Przyjęcie mocka może zmienić demonstracyjne zgłoszenie — jest wyraźnie oznaczone w historii.

Ta edycja służy do własnego użytku: **bez logowania, wyłącznie loopback**.
Middleware odrzuca zewnętrzne adresy klienta, obce nagłówki Host i zapisy cross-origin.
Nie wdrażaj jej przez publiczny reverse proxy; potrzebne będą SSO/RBAC, HTTPS i polityki danych.
Wyjątkiem od granicy loopback są trzy endpointy integracji n8n, chronione osobnym
sekretem i ograniczone do obsługi kolejki. Nie dodano nowych zależności.

Szczegóły działania, granice automatyzacji, wzory KPI, koszty, API i ograniczenia:
[dokumentacja Service Desk](docs/service-desk.md).

## Automatyczna analiza i routing przez n8n

Klasyfikacja obsługuje wiele kategorii, jeden główny zespół odpowiedzialny i zespoły
wspierające. Dashboard pokazuje rekomendacje, stan workflow i historię; pozwala
poprawić klasyfikację ręcznie. Kategorie `security` lub `access`, także dodatkowe,
wymagają konsultanta. Dotychczasowy kontrakt CRUD pozostaje zgodny.

Bezpłatne uruchomienie na osobnym demo:

```powershell
docker compose up -d --wait
.\.venv\Scripts\python.exe -m scripts.setup_n8n --scope demo
# Uruchom ponownie proces demo, aby odczytał wygenerowany lokalny token:
.\.venv\Scripts\python.exe -m scripts.run_demo
```

W ustawieniach **demo na porcie 8001** włącz „Automatycznie analizuj nowe
zgłoszenia” i „Automatycznie przydzielaj zespoły”; pozostaw „Używaj bezpłatnej symulacji”. Harmonogram n8n odbiera
zadania co 10 sekund. Utwórz nowe zgłoszenie — nie trzeba klikać „Analizuj”.
Widok odświeża się co 5 sekund i zachowuje niezapisane edycje formularza.
Istniejące 50 zgłoszeń nie jest automatycznie analizowane po włączeniu przełącznika.

```powershell
.\.venv\Scripts\python.exe -m scripts.check_n8n_demo
```

Ten test włącza wyłącznie darmową automatyzację demo i zostawia dwa oznaczone
zgłoszenia pokazujące routing oraz eskalację. Ponowne uruchomienie wykorzystuje te
same ID zgłoszeń. Nie wysyła ręcznej analizy ani nie wywołuje OpenAI.

Kolejka, dzierżawy i stałe identyfikatory analizy są zapisane w PostgreSQL.
Ponowienie workflow nie powtarza wywołania SDK; timeout lub przerwanie z niepewnym
wynikiem kończy się eskalacją i zachowaniem rezerwacji budżetu. Formularz tworzenia
zgłoszeń wysyła `Idempotency-Key`; równoczesne ponowienia nie tworzą kolejnych rekordów.

Instrukcja poświadczeń, obsługi awarii i osobnego włączenia płatnego środowiska:
[n8n/README.md](n8n/README.md). Klucz OpenAI pozostaje wyłącznie w backendzie.

## Środowisko demonstracyjne: 6 zespołów, 20 artykułów, 50 zgłoszeń

```powershell
.\.venv\Scripts\python.exe -m scripts.run_demo
```

Demo: **http://127.0.0.1:8001/desk**. Ten sam backend korzysta z osobnej bazy
`resolveai_demo` w istniejącym PostgreSQL. Regularny backend na porcie 8000 i jego
KPI pozostają oddzielone; nie zmieniaj `DATABASE_URL` w `.env`.
Rekordy mają oznaczenia `[DEMO]`, a dashboard wyraźny baner fikcyjnych danych i KPI.
Płatne wywołania są blokowane, także w Playgroundzie. Ponowne uruchomienie nie
duplikuje danych i zachowuje edycje konsultanta. Demo używa tych samych migracji co backend.

Wzorcowa klasyfikacja do późniejszej ewaluacji jest w `demo/expected.json`, poza
zgłoszeniami i RAG. Instrukcja, rozkład scenariuszy i mapowanie ID:
[demo/README.md](demo/README.md).

Polecenia uruchamiaj w PowerShell, w katalogu projektu.

## Przygotowanie

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

`.venv` izoluje zależności projektu. Używamy jego interpretera bez aktywowania środowiska.
Wymagane biblioteki bazy to SQLAlchemy 2, psycopg 3 (wariant `binary`, bez
kompilowania sterownika), Alembic oraz `python-dotenv` do odczytu `.env`.

## Przygotowanie bazy backendu

Uruchom istniejący PostgreSQL:

```powershell
docker compose up -d --wait postgres
```

Jeśli `.env` jeszcze nie istnieje, przygotuj go zgodnie z sekcją usług lokalnych
poniżej. Do istniejącego `.env` dodaj `DATABASE_URL` według `.env.example`,
z osobnym, losowym hasłem użytkownika backendu:

```dotenv
DATABASE_URL=postgresql+psycopg://resolveai:replace-with-separate-password@127.0.0.1:5432/resolveai
```

Zastąp przykładowe hasło. Znaki specjalne w haśle muszą być zakodowane w URL
(np. `@` jako `%40`); losowe hasło szesnastkowe nie wymaga kodowania.
Aplikacja i Alembic czytają `.env` z katalogu projektu. Zmienne środowiskowe
mają pierwszeństwo, co pozwala wskazać osobną bazę dla testów.
Wymagany jest prefiks `postgresql+psycopg://`.

Utwórz bazę, użytkownika i schemat:

```powershell
.\.venv\Scripts\python.exe -m scripts.init_database
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic current
```

`scripts.init_database` korzysta z istniejącego konta administracyjnego `n8n`
i `POSTGRES_PASSWORD` z `.env` dla lokalnego Compose. Tworzy brakującego
użytkownika i bazę wskazane przez `DATABASE_URL`; nie zmienia istniejących haseł.
Użytkownik `resolveai` jest właścicielem swojej bazy, bez uprawnień superusera.
Dane i tabele n8n pozostają w oddzielnej bazie `n8n`.

Migracja `0001_create_tickets` tworzy tabelę `tickets`. Aplikacja nie tworzy
tabel automatycznie przy starcie; przed jej uruchomieniem wykonaj migracje.
`alembic downgrade base` usuwa tabelę wraz ze zgłoszeniami — używaj tylko wtedy,
gdy świadomie chcesz wycofać migrację i usunąć dane.

## Uruchomienie

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

`app.main:app` wskazuje obiekt `app` w pliku `app/main.py`.
`--reload` uruchamia serwer ponownie po zmianie kodu. Zatrzymanie: Ctrl+C.

## Sprawdzenie

W drugim terminalu:

```powershell
Invoke-WebRequest http://127.0.0.1:8000/health -UseBasicParsing | Select-Object StatusCode, Content
```

Oczekiwany wynik: HTTP 200 oraz `{"status":"ok"}`.
Dokumentacja interaktywna: http://127.0.0.1:8000/docs.

`GET http://127.0.0.1:8000/tickets` zwraca listę zgłoszeń, początkowo `[]`.
Zgłoszenia są przechowywane w tabeli `tickets` w bazie backendu i zwracane
w kolejności rosnących ID.
`POST /tickets` przyjmuje dane zgodne z modelem `TicketCreate`, bez pola `id`.
PostgreSQL przydziela dodatni identyfikator kolumną `GENERATED ALWAYS AS IDENTITY`.
Backend zatwierdza transakcję i zwraca model `Ticket` ze statusem HTTP 201.
Pole `id` przesłane przez klienta
jest ignorowane.
Domyślne wartości to `status="new"` i `priority="medium"`.
Walidacja pozostaje bez zmian: tytuł ma 1–100 znaków, opis jest niepusty,
status to `new`, `in_progress` lub `resolved`, a priorytet to `low`, `medium` lub `high`.
Błędne dane zwracają HTTP 422 i nie są zapisywane.
Każde żądanie otrzymuje osobną sesję SQLAlchemy, zamykaną po jego obsłużeniu.
ID są unikalne także przy równoczesnych zapisach; mogą mieć przerwy.
Restart backendu nie usuwa zgłoszeń ani nie resetuje numeracji.

```powershell
$ticket = @{ title = 'Awaria drukarki'; description = 'Nie drukuje' } | ConvertTo-Json
$created = Invoke-RestMethod http://127.0.0.1:8000/tickets -Method Post -ContentType 'application/json' -Body $ticket
$created
Invoke-RestMethod http://127.0.0.1:8000/tickets
```

## Pojedyncze zgłoszenie

| Metoda i ścieżka | Wynik |
| --- | --- |
| `GET /tickets/{ticket_id}` | HTTP 200 i obiekt `Ticket`. |
| `PATCH /tickets/{ticket_id}` | HTTP 200 i pełny obiekt `Ticket` po aktualizacji. |
| `DELETE /tickets/{ticket_id}` | HTTP 204 z pustym body po zatwierdzeniu usunięcia. |

`ticket_id` musi być dodatnią liczbą całkowitą; niepoprawne ID zwraca HTTP 422.
Dla poprawnego ID, którego nie ma w bazie, każda z tych trzech metod zwraca
HTTP 404 i `{"detail":"Ticket not found"}`. Po usunięciu zgłoszenie znika
także z listy, a kolejne GET, PATCH lub DELETE dla jego ID zwracają 404.

PATCH przyjmuje dowolny podzbiór pól `title`, `description`, `status`, `priority`.
Zmienia wyłącznie przesłane pola, pozostawiając pozostałe wartości i ID bez zmian.
Obowiązują te same ograniczenia wartości co przy tworzeniu zgłoszenia.
Jawne `null`, nieznane pola i próba zmiany `id` zwracają HTTP 422.
Całe żądanie jest walidowane przed zapisem: błąd jednego pola nie zapisze pozostałych.
Pusty obiekt `{}` jest dozwolony i zwraca bieżące zgłoszenie bez zmian.
Aktualizacje i usunięcia są trwałe po restarcie backendu.

Przykład dla zgłoszenia utworzonego powyżej:

```powershell
$ticketUrl = "http://127.0.0.1:8000/tickets/$($created.id)"
Invoke-RestMethod $ticketUrl
$patch = @{ status = 'in_progress' } | ConvertTo-Json
Invoke-RestMethod $ticketUrl -Method Patch -ContentType 'application/json' -Body $patch
Invoke-WebRequest $ticketUrl -Method Delete -UseBasicParsing | Select-Object StatusCode, Content
```

## AI Playground

Po uruchomieniu backendu otwórz **http://127.0.0.1:8000/playground**.
Strona używa wyłącznie HTML, CSS i JavaScript serwowanych przez FastAPI:
nie wymaga npm, bundlera ani frameworka frontendowego.

Wypełnij instrukcje systemowe (opcjonalne), treść zgłoszenia i limit tokenów
wyjściowych (16–4096, domyślnie 256), wybierz tryb i kliknij przycisk wysłania.
Otwarcie strony, edycja pól ani zmiana trybu nie uruchamiają zapytania do API.
Przycisk jest blokowany podczas oczekiwania; nie ma automatycznych ponowień.

- **Mock** jest domyślny i bezpłatny. Nie inicjuje klienta OpenAI i nie wymaga
  jego klucza. Odpowiedź, czas i przybliżone tokeny są oznaczone jako symulacja,
  a koszt wynosi 0 USD.
- **OpenAI** korzysta z `OPENAI_API_KEY` i `OPENAI_MODEL` wyłącznie na serwerze.
  Instrukcje są przekazywane w polu `instructions`, a treść w `input` Responses API.
  Każde kliknięcie wykonuje jedno zapytanie z `store=False`, bez narzędzi
  i bez zapisywania treści w bazie lub localStorage.

`POST /playground/generate` przyjmuje `instructions`, `ticket`, `max_output_tokens`
i `mock` (domyślnie `true`). Zwraca tekst, faktyczną nazwę modelu, czas wywołania,
tokeny wejściowe/wyjściowe/łączne, wejście z cache i szacunkowy koszt USD.
Limit instrukcji to 10 000 znaków, treści 20 000; błędne dane zwracają 422.
Brak konfiguracji zwraca 503, timeout 504, pozostałe błędy API 502, bez sekretów.

W trybie OpenAI tokeny pochodzą z `usage` API, także dla odpowiedzi przerwanych
limitem. Interfejs oznacza taką odpowiedź jako nieukończoną i pozostawia jej
metryki, również jeśli model zużył limit na rozumowanie bez widocznego tekstu.
Dotychczasowe `generate_text()` nadal zgłasza nieukończoną odpowiedź jako błąd.
`generate_response()` udostępnia szczegółowy wynik potrzebny Playground.

Koszt to szacunek standardowego przetwarzania tekstowego USD, bez podatków,
indywidualnych rabatów i dodatkowych usług. Playground żąda `service_tier="default"`.
Stawki sprawdzono 17.12.2026 w [oficjalnym cenniku OpenAI](https://developers.openai.com/api/docs/pricing?latest-pricing=standard):

| Model | Wejście / 1 mln | Wejście z cache / 1 mln | Wyjście / 1 mln |
| --- | --- | --- | --- |
| `gpt-6-luna` | 0,10 USD | 0,01 USD | 0,50 USD |
| `gpt-6.1-terra` | 1,00 USD | 0,05 USD | 5,00 USD |
| `gpt-6.2-sol` | 2,00 USD | 0,10 USD | 10,00 USD |
| `gpt-6.3-astra` | 8,00 USD | 0,40 USD | 40,00 USD |

Wzór: `((wejście - cache) × stawka wejścia + cache × stawka cache + wyjście × stawka wyjścia) / 1 000 000`.
Stawki dotyczą krótkiego kontekstu; ograniczenia rozmiaru formularza utrzymują
wejście poniżej progu długiego kontekstu. Dla nieznanego modelu albo brakującego
zużycia tokenów zwracane jest `null` i wyświetlane „Brak wyceny”, zamiast fikcyjnej
kwoty. Przy zmianie cennika zaktualizuj `app/services/openai_pricing.py` i datę weryfikacji.

## Testy integracyjne

Po przygotowaniu bazy i migracji:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Testy używają `unittest` i klienta HTTP z biblioteki standardowej, bez dodatkowych
zależności testowych. Łączą się z prawdziwym PostgreSQL, tworzą osobną bazę
`resolveai_test_<losowy identyfikator>` i usuwają ją po zakończeniu.
Wymagają lokalnego konta administracyjnego Compose i `POSTGRES_PASSWORD` z `.env`.
Nie czyszczą docelowej bazy backendu ani bazy n8n.

Sprawdzają kontrakty endpointów, zapis i odczyt, domyślne i jawne pola, walidację,
50 równoczesnych POST z unikalnymi ID oraz odczyt i dalszy zapis po zatrzymaniu
i ponownym uruchomieniu osobnego procesu backendu. Obejmują również GET po ID,
częściowy PATCH, brak zapisu przy błędnej aktualizacji, odpowiedzi 404/422,
DELETE z pustym body 204 oraz trwałość aktualizacji i usunięć po restarcie.
Sprawdzają także zgodność modelu z migracją oraz wycofanie i ponowne wykonanie
migracji na bazie testowej.

Testy Playground używają lokalnego HTTP i mocków SDK: sprawdzają domyślny brak
wywołań OpenAI, przekazywanie instrukcji i limitu, metadane, koszt z cache,
nieznane stawki, odpowiedzi nieukończone, walidację, błędy i brak dostępu do `.env`.
Opcjonalny test prawdziwej przeglądarki wykorzystuje już zainstalowane Node.js
z obsługą WebSocket oraz Chrome/Edge/Chromium, bez instalowania pakietów:

```powershell
node tests/playground_browser.mjs
node tests/desk_browser.mjs
node tests/itsm_browser.mjs
node tests/ux_browser.mjs
node tests/experiments_browser.mjs
node tests/pilot_browser.mjs
```

Można ustawić `PLAYGROUND_BROWSER` na ścieżkę do Chromium. Test uruchamia
tymczasowy lokalny backend i osobny profil przeglądarki. Sprawdza kliknięcia,
walidację formularza, podwójne kliknięcie, mock, metryki, błędy, ochronę przed
wykonaniem HTML odpowiedzi i układ mobilny. Żądania w trybie OpenAI przechwytuje
w przeglądarce i zastępuje odpowiedziami testowymi, więc nie nalicza opłat.

## Lokalne usługi: PostgreSQL i n8n

Compose uruchamia tylko PostgreSQL i n8n. Backend nadal działa osobno i łączy się
z oddzielną bazą `resolveai` w istniejącym PostgreSQL. Nie uruchamiamy Ollama; docelowa integracja
z OpenAI API jest dostępna jako osobny serwis opisany poniżej. CRUD nie wymaga klucza API.

Obrazy mają przypięte wersje i digesty: `postgres:18.7-bookworm` oraz
`docker.n8n.io/n8nio/n8n:3.5.6`. Wersje zweryfikowano 12.12.2026 w
[oficjalnym wykazie obrazów PostgreSQL](https://hub.docker.com/_/postgres) i
[wydaniach n8n](https://github.com/n8n-io/n8n/releases/tag/n8n%403.5.6).
PostgreSQL 18 jest [wspierany przez n8n](https://docs.n8n.io/hosting/configuration/supported-databases-settings/).

Jeśli plik `.env` jeszcze nie istnieje, utwórz go z `.env.example` i ustaw
`POSTGRES_PASSWORD` oraz `N8N_ENCRYPTION_KEY` na dwie różne, losowe wartości.
Przykład generujący oba sekrety bez dodatkowych instalacji (nie nadpisuje `.env`):

```powershell
if (Test-Path .env) { throw 'Plik .env już istnieje.' }
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try {
    $secrets = 1..2 | ForEach-Object {
        $bytes = New-Object byte[] 32
        $rng.GetBytes($bytes)
        ([BitConverter]::ToString($bytes)).Replace('-', '').ToLowerInvariant()
    }
    @("POSTGRES_PASSWORD=$($secrets[0])", "N8N_ENCRYPTION_KEY=$($secrets[1])") |
        Set-Content -Encoding ascii .env
} finally {
    $rng.Dispose()
}
```

`.env` jest ignorowany przez Git. Zachowaj jego kopię w bezpiecznym miejscu:
klucz szyfrowania jest potrzebny do odczytu poświadczeń zapisanych w n8n.
Zmiana hasła w `.env` nie zmienia hasła już zainicjalizowanej bazy PostgreSQL.

```powershell
docker compose config --quiet
docker compose up -d --wait --wait-timeout 180
docker compose ps
Invoke-WebRequest http://127.0.0.1:5678/healthz/readiness -UseBasicParsing |
    Select-Object StatusCode, Content
docker compose exec postgres psql -U n8n -d n8n -c 'SELECT version(), current_database();'
```

Obie usługi powinny mieć status `healthy`; endpoint gotowości zwraca HTTP 200
po połączeniu n8n z bazą i wykonaniu migracji.

- n8n: http://localhost:5678 — przy pierwszym wejściu utwórz lokalne konto właściciela.
- PostgreSQL: `127.0.0.1:5432`, baza i użytkownik `n8n`, hasło z `.env`.
  To połączenie n8n; backend używa osobnej bazy i użytkownika z `DATABASE_URL`.

Oba opublikowane porty są przypisane wyłącznie do `127.0.0.1`.
n8n łączy się z bazą przez nazwę usługi `postgres` w sieci Compose i czeka
na jej gotowość. Strefa czasowa usług to `Europe/Warsaw`.
`N8N_SECURE_COOKIE=false` umożliwia lokalne logowanie przez HTTP.
W tym etapie nie konfigurujemy wykonywania kodu Python w n8n. Log startowy
może zgłaszać brak runnera Python oraz wycofywanie wewnętrznego trybu runnerów;
nie blokuje to edytora ani połączenia z bazą. Osobny runner pozostaje na etap,
w którym workflow będzie wymagał wykonywania kodu.

Dane są przechowywane w wolumenach `resolveai_postgres_data` (bazy backendu i n8n)
i `resolveai_n8n_data` (konfiguracja n8n). Przetrwają odtworzenie kontenerów
oraz `docker compose down`. Polecenie `docker compose down -v` usuwa je wraz z danymi.

```powershell
docker compose logs --tail 50 postgres n8n
docker compose stop
# Ponowne uruchomienie:
docker compose up -d --wait --wait-timeout 180
```

Jeśli bieżący PowerShell nie widzi `docker`, otwórz nowy terminal lub dodaj
do `PATH` tej sesji katalog istniejącej instalacji, np.:

```powershell
$env:Path = "$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin;$env:Path"
```

## Serwis OpenAI

`app/services/openai_service.py` udostępnia `generate_text(prompt, max_output_tokens=256)`
i metryki przez `generate_response()`. Korzysta z oficjalnego OpenAI SDK oraz Responses API.
Sam klient nie czyta ani nie zmienia bazy; warstwa Service Desk uruchamia analizę
na żądanie konsultanta lub przez włączony workflow n8n, zapisuje wynik i stosuje zasady kontroli decyzji.

Wpisz `OPENAI_API_KEY` i `OPENAI_MODEL` wyłącznie w lokalnym `.env`.
W `.env.example` oba pola pozostają puste. Ustaw model obsługujący Responses API;
serwis nie wybiera ani nie zmienia modelu automatycznie. Zmienne środowiskowe mają
pierwszeństwo przed plikiem. Brak konfiguracji zwraca `OpenAIConfigurationError`.
Integracja jest używana przez ręczny Playground oraz analizy Service Desk.
Przy wyłączonej automatyzacji CRUD nie uruchamia AI. Po jej włączeniu `POST /tickets`
zapisuje także zadanie n8n w tej samej transakcji; odczyt, PATCH, DELETE i `/health`
nie tworzą analiz. Płatny tryb wymaga dodatkowego jawnego włączenia.

Sprawdzenie rzeczywistego połączenia z konfiguracją z `.env`:

```powershell
.\.venv\Scripts\python.exe -m scripts.check_openai
```

Polecenie wykonuje jedno małe zapytanie Responses API z limitem 256 tokenów,
bez ponowień i bez danych zgłoszeń. Korzysta z modelu ustawionego w `.env`,
więc jest rozliczane przez OpenAI. Sukces zwraca kod wyjścia `0` i komunikat
`OpenAI Responses API connection: OK`; błąd konfiguracji, timeout lub błąd API
zwraca kod `1` i bezpieczny opis. Narzędzie nie wypisuje klucza, promptu ani
treści odpowiedzi modelu.

```python
from app.services.openai_service import generate_text

text = generate_text("Reply with the single word OK.")
```

Serwis wysyła zapytania wyłącznie do `https://api.openai.com/v1`, ustawia timeout
30 sekund, wyłącza automatyczne ponowienia i przekazuje `store=False`.
Limit tokenów wyjściowych obejmuje także ewentualne tokeny rozumowania modelu.
Timeout jest zgłaszany jako `OpenAIServiceTimeoutError`; błędy połączenia i API
jako `OpenAIServiceError`. Komunikaty nie zawierają treści błędu SDK, żądania ani
klucza. W `generate_text()` odpowiedź nieukończona lub bez tekstu jest błędem;
Playground może pokazać częściowy wynik z metrykami po osiągnięciu limitu.
Klient SDK jest zamykany po zakończeniu wywołania, także w razie błędu.
Zachowanie SDK opisuje [oficjalna dokumentacja OpenAI](https://developers.openai.com/api/reference/python).

Standardowy zestaw testów obejmuje mocki sukcesu, timeoutu, błędów połączenia,
HTTP 400/401/403/429/500/503, brakującej konfiguracji i odpowiedzi nieukończonych.
Nie wykonuje płatnych wywołań API.
Rzeczywiste połączenie sprawdza wyłącznie ręczne `scripts.check_openai`.

### Ochrona klucza przed commitem

`.env` i jego kopie `.env.*` są ignorowane przez Git; wyjątkiem jest pusty
szablon `.env.example`. Po sklonowaniu repozytorium włącz lokalny hook:

```powershell
git config --local core.hooksPath .githooks
```

Hook `pre-commit` uruchamia `scripts/check_secrets.py`, który sprawdza zawartość
indeksu Git. Blokuje także wymuszone dodanie `.env`, rozpoznane klucze OpenAI
oraz aktualny lokalny klucz i oba tokeny automatyzacji w dowolnym dodawanym pliku. Nie wypisuje wykrytego
sekretu. `.env.example` może zawierać tylko nazwy zmiennych i bezpieczne przykłady.
Jeżeli skaner nie potrafi odczytać przypisania `OPENAI_API_KEY` w lokalnym `.env`
(np. przez niedomknięty cudzysłów), również blokuje commit. Sprawdza klucz zarówno
z pliku, jak i ze środowiska procesu. Testy ochrony używają wyłącznie sztucznych
wartości w tymczasowych repozytoriach, bez prawdziwych sekretów.
Nie umieszczaj klucza w kodzie, README, testach ani w argumentach poleceń.

## Pliki

- `app/__init__.py`: pusty plik oznaczający pakiet Pythona.
- `app/main.py`: aplikacja FastAPI, `GET /health` oraz CRUD zgłoszeń pod `/tickets` i `/tickets/{ticket_id}`.
- `app/schemas.py`: modele `TicketCreate`, `TicketUpdate` i `Ticket` oraz reguły walidacji danych zgłoszenia.
- `app/config.py`: odczyt i sprawdzenie `DATABASE_URL` z `.env` lub środowiska.
- `app/database.py`: silnik połączenia i sesja SQLAlchemy dla każdego żądania.
- `app/models.py`: model tabeli `tickets` i ograniczenia bazy.
- `alembic.ini`, `alembic/`: konfiguracja i migracje schematu PostgreSQL.
- `scripts/init_database.py`: przygotowanie osobnej bazy i użytkownika backendu.
- `tests/test_tickets.py`: testy HTTP i trwałości danych w prawdziwym PostgreSQL.
- `app/services/openai_service.py`: niezależny klient Responses API i bezpieczne błędy.
- `app/playground.py`: strona Playground, walidacja żądania, mock i endpoint generowania.
- `app/static/playground/`: HTML, CSS i JavaScript interfejsu bez frameworka.
- `app/services/openai_pricing.py`: zweryfikowane stawki i szacowanie kosztu z cache.
- `tests/test_playground.py`, `tests/playground_browser.mjs`: testy API i przeglądarki bez opłat.
- `tests/test_openai_service.py`: testy serwisu z mockami, bez dostępu do API.
- `scripts/check_openai.py`: jedno rzeczywiste sprawdzenie połączenia z bezpiecznym wynikiem.
- `tests/test_check_openai.py`: testy polecenia diagnostycznego z mockami.
- `scripts/check_secrets.py`, `.githooks/`: kontrola sekretów przed lokalnym commitem.
- `requirements.txt`: wersje bibliotek potrzebnych do uruchomienia aplikacji.
- `docker-compose.yml`: lokalne usługi PostgreSQL i n8n z trwałymi wolumenami.
- `.env.example`: konfiguracja połączenia backendu i sekrety Compose; wartości ustaw w `.env`.
- `.gitignore`: pliki i katalogi pomijane przez Git.
- `README.md`: instrukcja przygotowania, uruchomienia i sprawdzenia projektu.

`/health` potwierdza działanie procesu API; jego odpowiedź pozostaje niezależna
od dostępności bazy. Odczyt i zapis zgłoszeń wymagają działającego PostgreSQL.
