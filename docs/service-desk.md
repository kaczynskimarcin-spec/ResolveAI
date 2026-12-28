# ResolveAI Service Desk

Aktualne rozszerzenia ITSM (portal, SLA, ewaluacja i nowe KPI):
[architektura](architecture.md), [przewodnik](walkthrough.md).
Dotychczasowe API zgłoszeń pozostaje zgodne. Samodzielne zamknięcie przez AI nie
jest wykonywane; portal pozwala zamknąć sprawę po potwierdzeniu pracownika.

Wersja lokalna, bez uwierzytelniania. Dashboard jest dostępny
pod `/desk`, a API pod `/desk/api`. Do wielu użytkowników służy tryb pilotażowy;
przed udostępnieniem pracownikom potrzebne są SSO, RBAC, HTTPS, kopie zapasowe,
retencja, zgody na przetwarzanie danych i ewaluacja skuteczności na firmowych zgłoszeniach.

## Przepływ obsługi

1. Zgłoszenie powstaje przez istniejący `POST /tickets` lub formularz dashboardu.
   Przy włączonej automatyzacji transakcja zapisuje też zadanie do kolejki PostgreSQL.
   Odczyty i edycje CRUD nie tworzą nowych analiz.
2. n8n odbiera nowe zadania co 10 sekund i uruchamia analizę bez kliknięcia.
   Przy wyłączonej automatyzacji konsultant wybiera reguły lokalne lub OpenAI i klika analizę.
3. Serwer pobiera maksymalnie trzy fragmenty aktywnej wiedzy i opisy aktywnych zespołów.
4. Responses API otrzymuje oddzielne instrukcje i dane JSON, `store=False`, limit
   tokenów i schemat Structured Outputs. Brak automatycznych ponowień.
5. Wynik zawiera kategorie, priorytet, główny zespół i zespoły wspierające, podsumowanie, szkic odpowiedzi,
   deklarowaną pewność, uzasadnienie i cytowane fragmenty. Jest walidowany ponownie
   przez Pydantic oraz sprawdzany względem przekazanych ID zespołów i źródeł.
6. Konsultant przyjmuje albo odrzuca rekomendację z komentarzem, lub obsługuje
   zgłoszenie ręcznie: przydziały, kategorie, priorytet, status, eskalacja i czas pracy.

AI nie wysyła szkicu do zgłaszającego, nie wykonuje komend, nie nadaje uprawnień
i nie zamyka zgłoszenia. Zapisany szkic nie oznacza rozwiązania problemu.
Kategorie: `access`, `network`, `hardware`, `software`, `security`, `other`.
Priorytety zachowują istniejące `low`, `medium`, `high`.
Lista kategorii jest niepusta, bez powtórzeń; pierwsza jest główną. Jeden główny
zespół odpowiada za zgłoszenie, a lista wspierających nie zawiera go ani duplikatów.
Brak odpowiedniego zespołu oznacza brak przydziału i konieczność ręcznej obsługi.
Starsze `category` i `team_id` pozostają aliasami pierwszej kategorii i głównego zespołu.
Historyczne wyniki pojedynczej klasyfikacji są nadal czytelne i możliwe do zatwierdzenia.

## Automatyzacja i kontrola konsultanta

Domyślnie wyłączone są zarówno `automation_enabled` (automatyczne uruchamianie),
jak i `auto_route` (stosowanie rekomendacji). Domyślny tryb kolejki to reguły lokalne (`mock` w API).
n8n wywołuje analizę, rozgałęzienie routing/eskalacja i zakończenie zadania.
Backend ponownie sprawdza każdą decyzję. Routing stosuje kategorie,
priorytet i zespoły wyłącznie dla ukończonej analizy, gdy:

- wszystkie wskazane zespoły są aktywne, a wynik cytuje przekazane źródło;
- pewność osiąga skonfigurowany próg (domyślnie 0,9, minimum 0,8);
- model nie wymaga konsultanta, a żadna kategoria nie dotyczy bezpieczeństwa ani dostępu;
- zgłoszenie, prompt i wersje źródeł są nadal aktualne.

Pozostałe wyniki kolejki (w tym błędy API i przekroczenie budżetu) eskalują zgłoszenie
do konsultanta. Nie stosują niepewnej klasyfikacji, priorytetu ani zespołów z rekomendacji.
Wynik z wystarczającą pewnością i źródłami ustala zespół także przy eskalacji. Jeśli nadal nie ma przydziału, n8n kieruje eskalację do aktywnego Service Desk L1, o ile istnieje.
Wyłączenie `auto_route` nadal pozwala na automatyczną analizę, ale wymusza konsultanta.
Ręczne zatwierdzenie może zastosować
triage, ale nie usuwa automatycznie eskalacji - zamyka ją konsultant.
Pewność jest deklaracją modelu; nie jest skalibrowanym prawdopodobieństwem.
Nie wykrywamy wszystkich fałszywych diagnoz ani sprzeczności ze źródłami.
Reguły lokalne mogą przydzielać sprawy; są oznaczone w każdej analizie i historii,
nie wywołują OpenAI i nie podnoszą KPI AI. Ręczna analiza tymi regułami nadal
czeka na decyzję konsultanta. To dopasowanie słów kluczowych, bez
gwarancji trafności i bez dostępu do pliku wzorców ewaluacji.

Automatyzacja obejmuje tylko nowe, nierozwiązane zgłoszenia utworzone po jej włączeniu.
Nie ma automatycznego backfillu, ponownej analizy po każdej edycji ani zamknięć przez AI.
Szczegóły uruchomienia: [workflow n8n](../n8n/README.md).

Każda zmiana zgłoszenia podnosi `revision`. Ręczne operacje dashboardu wymagają
`expected_revision`, a edycja artykułu - `version`. Konflikt zwraca 409.
Zmiana w trakcie generowania oznacza wynik jako `stale`; nie stosuje go automatycznie.
Zmiana listy zespołów lub ich opisów również podnosi wersję konfiguracji.
Przyjęcie starszej analizy po zmianie zgłoszenia, promptu lub źródeł jest blokowane.
Historia zawiera inicjowanie analiz, błędy, decyzje, eskalacje, zmiany konfiguracji
i ręczną obsługę. W edycji lokalnej identyfikator aktora nie jest dowodem tożsamości
ani niezmiennym audytem regulacyjnym.

## Wiedza i RAG

Artykuły są wprowadzane ręcznie jako tekst; nie pobieramy URL ani plików z sieci.
Treść do 50 000 znaków jest dzielona na fragmenty do 1500 znaków z nakładaniem
300 znaków. PostgreSQL indeksuje `tsvector` konfiguracją `simple` i indeksem GIN.
Zapytanie wyszukuje maks. 24 słowa po usunięciu podstawowych słów pospolitych,
łączy je OR i wybiera trzy fragmenty według `ts_rank_cd`.

To lokalny RAG leksykalny, bez embeddingów i dodatkowej bazy. Nie rozpoznaje
automatycznie synonimów ani pełnej polskiej fleksji. Test wyszukiwania w dashboardzie
jest bezpłatny. Aktualizacja i archiwizacja przebudowują indeks w jednej transakcji;
usunięcie dokumentu usuwa fragmenty. Historyczna analiza zachowuje użyte fragmenty,
wersje i cytowania. Usunięcie artykułu nie usuwa historycznych kopii z analiz.

Baza wiedzy, zespoły i firmowe procedury zwykłego backendu nie są wypełniane przykładowymi
danymi. Te istnieją w izolowanych testach i osobnej [bazie przykładowej](../demo/README.md).

## Koszty i odporność

- Domyślnie: reguły lokalne, płatne analizy wyłączone, 1200 tokenów wyjściowych,
  budżet 1 USD/dzień UTC i limit 0,03 USD/żądanie. Wartości można zmienić w dashboardzie.
- Sekrety i model pozostają w `.env`; model jest wybierany na serwerze. Nieznana
  stawka blokuje płatną analizę. Obowiązuje wersjonowany cennik z poprzedniego etapu
  (`app/services/openai_pricing.py`); należy go aktualizować przy zmianach stawek.
- Przed siecią transakcja rezerwuje koszt: zachowawczy limit wejścia z liczby bajtów
  promptu, schematu i instrukcji + 1024 tokeny narzutu oraz limit wyjścia. Całość
  kontekstu jest ograniczona do 24 000 bajtów z narzutem. To szacunek, nie limit
  finansowy egzekwowany przez OpenAI. Ustaw również limity projektu u dostawcy.
- Rezerwacje są serializowane blokadą w PostgreSQL, więc wiele workerów nie przyzna
  równocześnie tego samego budżetu. Maksymalnie cztery płatne analizy mają stan `running`.
  Nie trzymamy transakcji bazy podczas wywołania sieciowego.
- UUID żądania jest trwałym kluczem idempotencji. Ten sam UUID nie wywoła API drugi
  raz; inny bilet/tryb/wersja dla tego UUID zwraca 409. Przycisk jest blokowany w czasie
  oczekiwania. Po utracie odpowiedzi klient zachowuje klucz w pamięci otwartej strony.
- Po sukcesie koszt jest wyliczany z użycia wejścia, cache i wyjścia. Błędny JSON
  lub nieukończona odpowiedź również mogą kosztować i są ujmowane w rejestrze.
  Timeout, brak metryk i nieznany faktyczny tier pozostawiają koszt nieznany;
  rezerwacja nadal obciąża budżet. Nie deklarujemy zerowego kosztu błędów.
- Usunięcie zgłoszenia nie usuwa historii kosztów. Dzień rozliczeniowy to dzień
  utworzenia analizy w UTC, nie moment ujęcia kosztu na fakturze dostawcy.
- Restart w trakcie żądania może pozostawić `running` i rezerwację. Nie ponawiamy
  takich żądań automatycznie ani nie zwalniamy niepewnego kosztu. Na tym etapie
  wymagana jest weryfikacja operatora w bazie i w rozliczeniu dostawcy. Kolejka
  eskaluje przerwane zadanie, ale nie uzgadnia automatycznie faktury dostawcy.

Budżety i KPI dotyczą **analiz Service Desk**. Dotychczasowy Playground, polecenie
diagnostyczne i wywołania innych klientów API są poza tym rejestrem.
n8n okresowo odbiera zadania, ale nie ponawia wywołań SDK. Dzierżawa trwa 120 sekund;
po jej utracie nowy worker wykorzystuje ten sam identyfikator analizy i trwały wynik.
Przerwany stan `analyzing` bez wyniku również wymaga konsultanta, zamiast ryzykować
drugie naliczenie. To ochrona przed ponownym wysłaniem z aplikacji, nie gwarancja
rozliczeń exactly-once po stronie dostawcy.

`POST /tickets` opcjonalnie przyjmuje nagłówek `Idempotency-Key` (UUID). Ten sam klucz
i wejście zwracają to samo zgłoszenie (201), inne wejście daje 409, a powtórka po
usunięciu pierwotnego zgłoszenia - 410. Równoczesne powtórki są serializowane blokadą
PostgreSQL; zgłoszenie i zadanie powstają w jednej transakcji. Dashboard zachowuje
klucz podczas ponowienia nieudanej wysyłki. Bez nagłówka zachowany jest stary kontrakt
tworzenia; identyczna treść z różnymi kluczami może opisywać dwa prawidłowe zgłoszenia.

## KPI i ich definicje

Dashboard pokazuje dane od początku działania, poza dziennym budżetem UTC.

| KPI | Definicja |
| --- | --- |
| Automatyzacja triage | Unikalne istniejące zgłoszenia z automatycznie zastosowanym triage / unikalne istniejące zgłoszenia z ukończoną analizą OpenAI × 100%. Reguły lokalne są wykluczone. Brak analiz = brak wartości. |
| Całkowicie automatyczne rozwiązania | Zawsze 0: rozwiązanie wymaga konsultanta. |
| Średni czas pracy | Zarejestrowane minuty pracy / rozwiązane zgłoszenia z dodatnim zarejestrowanym czasem. |
| Czas do rozwiązania | Średni czas kalendarzowy od utworzenia do rozwiązania, wyłącznie gdy obie daty są znane i poprawne. |
| Koszt AI | Suma oszacowanych kosztów z tokenów OpenAI, osobno liczba żądań z nieznanym kosztem. |
| Zaangażowany budżet | Suma kosztów, a dla nieznanych kosztów - pozostawionych rezerwacji. |
| Zaoszczędzone minuty | Liczba rozwiązanych zgłoszeń z czasem × czas bazowy - ich zarejestrowane minuty. Wynik może być ujemny. |
| Oszczędności brutto | Zaoszczędzone minuty / 60 × stawka konsultanta w USD. |
| Oszczędności netto | Oszczędności brutto - zaangażowany budżet AI (wszystkie analizy Service Desk). |

Czas bazowy i stawka domyślnie wynoszą 0. Bez ich konfiguracji lub bez czasu pracy
oszczędności nie są wyceniane. To scenariusz biznesowy oparty na zadanych założeniach,
nie dowód przyczynowej redukcji kosztów przez AI. Nie dolicza kosztów infrastruktury,
wdrożenia ani utrzymania. Dat historycznych zgłoszeń migracja nie wymyśla.
Ponowne otwarcie usuwa bieżącą datę rozwiązania; ponowne zamknięcie zapisuje nową.

## Bezpieczeństwo i skalowanie

Serwer powinien nasłuchiwać na `127.0.0.1`. Middleware weryfikuje klienta loopback
i Host (`127.0.0.1`, `localhost`, `::1`), odrzuca zapisy z obcych Origin/Sec-Fetch-Site
i ogranicza treść żądań Service Desk do 256 KiB. Brak CORS dla obcych stron.
Wyłącznie `/desk/api/automation/*` dopuszcza połączenie z n8n przez
`host.docker.internal` z nagłówkiem `X-ResolveAI-Token`. Token ma minimum 32 znaki,
jest porównywany w stałym czasie i nie daje dostępu do dashboardu ani innych API.
Instalacja z przykładowymi danymi ma osobny token. Nigdzie nie udostępniamy n8n klucza OpenAI.
Dashboard ma CSP, kod i style z własnego serwera; renderuje treść przez `textContent`.
Brak zewnętrznych fontów, CDN, frameworków frontendowych i skryptów analitycznych.

Prompt oddziela instrukcje od nieufnej treści zgłoszenia i wiedzy. Nie udostępniamy
modelowi narzędzi wykonawczych. Maskujemy podstawowe wzorce kluczy, haseł i adresów
e-mail przed przekazaniem kontekstu; nie jest to pełny DLP ani gwarancja anonimizacji.
Nigdy nie wprowadzaj prawdziwych sekretów do zgłoszeń, notatek ani artykułów.
Treść zgłoszenia i dopasowane fragmenty w trybie OpenAI opuszczają komputer.
`store=False` nie zastępuje polityk retencji dostawcy. `.env` pozostaje ignorowany,
a hook `scripts/check_secrets.py` chroni commit.

Listy dashboardu mają paginację (domyślnie 30, maks. 100); RAG korzysta z indeksu GIN,
spójność i budżety są w PostgreSQL. Oryginalny `GET /tickets` zachowuje starszy kontrakt
pełnej listy. KPI skanują historię; duże wdrożenie będzie wymagało agregatów, paginacji
kursorem i retencji. Aktualne rozwiązanie nie obiecuje SLA ani obsługi wielotenantowej.

## API

Interaktywne schematy są pod `/docs`.

| Ścieżka `/desk/api` | Operacje |
| --- | --- |
| `/overview` | GET: KPI i budżet |
| `/settings` | GET, PUT: prompt, limity, KPI, wersja konfiguracji |
| `/teams`, `/teams/{id}` | GET/POST listy, PUT zespołu i archiwizacja |
| `/knowledge`, `/knowledge/{id}` | GET/POST listy, GET/PUT/DELETE artykułu |
| `/search?q=...` | GET: do trzech pasujących fragmentów |
| `/tickets` | GET: paginacja; `q` (tytuł, opis, `#numer`), `status` (także `open`), `priority`, `team_id`, `unassigned`, `escalated`, `overdue`, `awaiting`, `sort` (`newest`, `oldest`, `urgent`) |
| `/tickets/{id}` | GET: zgłoszenie, ostatnie 30 analiz, 10 zadań n8n i 50 zdarzeń |
| `/tickets/{id}/work` | PATCH: ręczna obsługa z `expected_revision` |
| `/tickets/{id}/messages` | POST: `{request_id, body, resolve, seen_messages}`; odpowiedź do pracownika, `resolve` kończy sprawę; tylko zgłoszenia z portalu |
| `/tickets/{id}/analyses` | POST: `{request_id, expected_revision, mock}`; domyślnie `true`, czyli reguły lokalne |
| `/analyses` | GET: rejestr analiz i kosztów z paginacją |
| `/analyses/{id}/review` | POST: `{decision: accept/reject, expected_revision, note}` |
| `/automation/jobs/claim` | POST: odbiór maks. jednego zadania, wymagany token integracji |
| `/automation/jobs/{uuid}/analyze` | POST: `{lease_token}`, trwałe ID analizy |
| `/automation/jobs/{uuid}/finish` | POST: `{lease_token, decision: route/escalate}`, ponowna walidacja polityki |

`PATCH /tickets/{id}/work` przyjmuje `categories`, `primary_team_id` i
`supporting_team_ids` razem z dotychczasowymi polami obsługi. Starsze `category`
i `team_id` nadal są akceptowane, ale nie mogą przeczyć nowym polom.
Brakujące lub nieaktywne zespoły, powtórzenia i sprzeczne aliasy dają 422.
Oryginalny CRUD `/tickets` zachowuje ten sam JSON odpowiedzi; nowe pola są w API dashboardu.
`category_counts` w KPI liczy kategorię główną, aby nie dublować liczby zgłoszeń.

Operacja generowania zwraca 200 z trwałym stanem (`completed`, `failed`, `running`)
i metrykami; błąd modelu jest w bezpiecznym `error`. Braki zasobów: 404; walidacja:
422; konflikt wersji/idempotencji/cennika: 409; wyłączony tryb płatny: 403;
przekroczony koszt lub liczba równoczesnych analiz: 429.

## Testy

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node tests/desk_browser.mjs
node tests/playground_browser.mjs
```

Testy HTTP używają prawdziwego PostgreSQL w tymczasowych bazach, z podstawionym klientem OpenAI.
Obejmują klasyfikację, priorytet, routing, RAG, eskalacje, decyzje, konflikty wersji,
błędy modelu, koszty, timeouty, idempotencję i równoczesną rezerwację budżetu.
Testy automatyzacji sprawdzają wiele kategorii, role zespołów, obie gałęzie n8n,
równoczesny odbiór zadania i zgłaszanie tego samego biletu, utratę workera,
zachowanie kosztu po timeout i pierwszeństwo korekty konsultanta w trakcie analizy.
`scripts.check_n8n_demo` sprawdza rzeczywisty harmonogram w kontenerze, bez SDK.
Istniejące testy CRUD nadal sprawdzają 50 równoczesnych zapisów, migracje i restart.
Przeglądarkowe testy wymagają istniejącego Node z WebSocket oraz Chrome/Edge;
nie instalują paczek ani przeglądarki. `PLAYGROUND_BROWSER` może wskazać plik Chromium.
Nowy test dashboardu tworzy osobną bazę, blokuje użycie prawdziwego klucza API,
sprawdza przepływ, KPI, brak XSS i układ mobilny, a następnie usuwa testową bazę.
Płatne zapytanie wykonuje wyłącznie ręczne `scripts.check_openai`.

Implementacja Structured Outputs opiera się na
[oficjalnej dokumentacji OpenAI](https://developers.openai.com/api/docs/guides/structured-outputs?api-mode=responses).
