# Architektura lokalnego ResolveAI ITSM

Aplikacja działa lokalnie. Cel produktu: zmniejszać pracę L1
przez samoobsługę i kontrolowany triage, a następnie mierzyć efekty bez przypisywania
AI niezmierzonych oszczędności. Nie jest to wdrożenie dla wielu pracowników z SSO.

```mermaid
flowchart LR
  Employee[Przeglądarka pracownika /portal] --> API[FastAPI]
  Operator[Konsola /desk] --> API
  API --> PG[(PostgreSQL: zgłoszenia, SLA, analiza, audyt)]
  API --> RAG[RAG: aktywne artykuły i filtr odbiorcy]
  RAG --> Text[GIN i wyszukiwanie tekstowe]
  RAG --> LocalVector[Opcjonalny lokalny indeks pojęć]
  RAG --> CachedVector[Rzeczywiste wektory OpenAI: cache i cosine]
  API --> Rules[Bezpłatne reguły lokalne]
  API -. jawnie włączony tryb i rezerwacja kosztu .-> SDK[Istniejący OpenAI Responses SDK]
  N8N[n8n: co 10 sekund] -->|osobny token| Worker[Odzyskiwanie portalu, monitoring SLA, kolejka triage]
  Worker --> PG
  Evaluation[Ewaluacja offline: 50 przypadków testowych] --> RAG
  Evaluation --> Metrics[Porównanie z osobnym plikiem wzorców]
  Operator -->|jawny start i budżet| Experiment[Kontrolowana ewaluacja: snapshot i rezerwacje]
  Experiment --> SDK
  Experiment --> Embeddings[OpenAI embeddings]
  Embeddings --> CachedVector
```

## Interfejs i stan pracy

Dotychczasowe zasoby HTML/CSS/JavaScript obsługują pięć głównych obszarów konsoli.
Kolejka, analizy i SLA mają wspólną nawigację, a szczegóły zgłoszenia osobne widoki
obsługi, rekomendacji i historii. Hash adresu odtwarza widok, także po użyciu „Wstecz”.
Ewaluacja, Playground i diagnostyka wymagają włączenia widoczności w ustawieniach;
`sessionStorage` zapisuje wyłącznie tę preferencję. Nie jest to mechanizm uprawnień.

Formularze pamiętają bazową treść i pytają przed odrzuceniem zmian. Podczas zapisu
widoczny jest stan ładowania, a przesłany formularz czasowo nie przyjmuje edycji.
Odpowiedzi 409, 422, 503 i utrata połączenia zachowują wpisane dane. Próba ponowienia
utworzenia zgłoszenia używa tego samego identyfikatora żądania. Odświeżanie w tle
nie blokuje kontrolek; odpowiedź rozpoczęta przed nowszą operacją jest pomijana.
Portal zachowuje roboczą notatkę eskalacji przy odświeżeniu sprawy w tej samej stronie.

Rozmowa z pracownikiem ma tabelę `ticket_messages` (migracja `b7c2d9e41f60`) i moduł
`app/services/conversation.py`. Odpowiedź konsultanta rejestruje pierwszą reakcję SLA i podejmuje zgłoszenie,
a z `resolve` także je zamyka, o ile nie przyszła nieprzeczytana wiadomość. Zmiana statusu, SLA lub eskalacji
przenosi oczekującą rekomendację na nową wersję; ręczna zmiana kategorii, zespołu lub priorytetu ją unieważnia. Audyt zapisuje sam fakt, bez treści.
Automatyczny triage (`auto_triage`) wymaga włączonego `auto_route`, progu pewności, cytowanych i aktualnych
źródeł oraz aktywnych zespołów. Obejmuje też bezpieczeństwo i dostępy, które pozostają eskalowane do człowieka.
Termin SLA dopasowuje się do priorytetu tylko przed pierwszą odpowiedzią i przekroczeniem, licząc od zgłoszenia.
`RESOLVEAI_WORKER=true` uruchamia w procesie aplikacji tę samą kolejkę z dzierżawą co n8n; `scripts.start`
włącza go domyślnie, w pozostałych trybach jest wyłączony.
Warunki użycia modelu, budżety, walidacja źródeł i automatyzacje n8n pozostają po stronie
istniejącego backendu. Zmiana widoku nie wykonuje generowania ani płatnego wyszukiwania.

## Granice danych

- Zwykła baza pochodzi z `DATABASE_URL`. Zadanie rozwojowe nie migruje jej ani nie
  zmienia jej rekordów. Aktualny schemat wdraża operator po przygotowaniu kopii.
- `scripts.start` używa `resolveai_demo_v2` z dokładnym znacznikiem bazy i osobnym procesem na 8001.
  Launcher ustawia pusty klucz OpenAI, reguły lokalne i osobny token n8n. Opcja `--ai` przekazuje klucz
  i model z `.env`, włącza analizę OpenAI z budżetem 1 USD dziennie; zwykły start przywraca reguły lokalne.
- `prepare_itsm_demo` dodaje tylko do oznaczonej bazy instrukcje samoobsługi,
  jedno zgłoszenie po terminie SLA i raporty. Powtórzenie nie nadpisuje
  edycji ani nie tworzy kolejnego takiego zestawu.
- Oryginalny katalog 6 zespołów, 20 artykułów i 50 przypadków pozostaje osobnym
  zestawem. Ewaluacja ogranicza korpus do tych 20 mapowanych artykułów; własne
  artykuły nie zmieniają benchmarku.
- Wyniki ewaluacji nie są analizami operacyjnymi i nie zwiększają KPI automatyzacji.

## Portal pracownika

`POST /portal/api/session` ustanawia losową capability przeglądarki w cookie
`HttpOnly`, `SameSite=Strict`, ścieżka `/portal`, maksymalnie 24 godziny. Baza zapisuje
wyłącznie SHA-256 capability. Identyfikator sprawy nie zastępuje cookie: odczyt
cudzej sprawy zwraca 404. Cookie nie jest firmową tożsamością ani autoryzacją do konsoli.
Cała edycja pozostaje lokalna; osoba z dostępem do komputera ma też konsolę operatora.

Formularz wysyła trwały UUID. Transakcja zapisuje zgłoszenie, sprawę portalu i SLA.
Następnie istniejący serwis analizy wykonuje jedną analizę z deterministycznym UUID.
Duplikat tego samego formularza korzysta z istniejącej sprawy i analizy; inne dane
dla tego UUID zwracają 409. GET, odświeżenie i zmiana zakładki nie generują odpowiedzi.

Portal pobiera wyłącznie aktywne artykuły z `employee_visible=true`. Domyślnie nowy
artykuł jest wewnętrzny. To pole edytuje konsultant. Przed potwierdzeniem rozwiązania
ponownie sprawdzane są wersje zgłoszenia, konfiguracji i źródeł, odbiorca artykułu,
eskalacja, cytowania, pewność i kategorie ryzyka. Wycofany artykuł nie jest dalej
wyświetlany jako aktualna rekomendacja. Stan nie jest ponawiany w OpenAI.

Stany: `open` (w trakcie), `recommended`, `confirmed`, `escalated`,
`operator_resolved`. Odczyt może dodatkowo pokazać `processing`, `handoff_required`
lub `unavailable`. `confirmed` wymaga jawnej decyzji pracownika. Security/access,
brak źródeł, błąd lub nieaktualność oznaczają konsultanta. Nierozwiązany przypadek
można eskalować przyciskiem. Konsultant może poprawić zgłoszenie i rozwiązać je ręcznie.
Ponowne otwarcie usuwa je z bieżącej kohorty samoobsługowych rozwiązań.

Po awarii HTTP worker n8n sprawdza przerwane sprawy starsze niż dwie minuty, do 50
na przebieg. Wykorzystuje zapisany wynik lub eskaluje; nie powtarza SDK. Gotowe sprawy
opuszczają kolejkę odzyskiwania. Ręczna decyzja w trakcie generowania ma pierwszeństwo.

Interfejs portalu wysyła `mock=true`. API obsługuje jawne `mock=false` dopiero po
włączeniu zarówno `portal_live_enabled`, jak i `live_enabled`, z tym samym rejestrem
kosztów, limitami i brakiem retry co Service Desk. W `scripts.start` ta ścieżka działa tylko z opcją `--ai`; wybór OpenAI podejmuje wtedy serwer.

## SLA

`sla_policies` zawiera minuty reakcji i rozwiązania według priorytetu. Domyślne
wartości: high 15/240, medium 60/480, low 240/1440. SLA wymaga włączenia.
`sla_clocks` zapisuje snapshot polityki i konkretne terminy przy tworzeniu nowego
nierozwiązanego zgłoszenia. Nie ma domyślnego backfillu historycznych rekordów.

Terminy to minuty kalendarzowe UTC 24/7. Zmiana priorytetu lub polityki, wyłączenie
monitorowania i ponowne otwarcie nie resetują zegara. Pierwszą reakcję rejestruje
konsultant jawną opcją formularza albo portal po opublikowaniu bezpiecznej rekomendacji.
Routing, szkic i samo uruchomienie analizy nie stanowią reakcji.

n8n wywołuje istniejące `jobs/claim`. Przed pobraniem analizy backend sprawdza SLA
i odzyskiwanie portalu, nawet gdy automatyzacja AI jest wyłączona. Wyłączone SLA
nie zapisuje nowych eskalacji. Jeden przebieg sprawdza do 100 należnych zegarów;
blokady PostgreSQL i pola `*_breached_at` zapobiegają powielaniu zdarzeń.
Naruszenie zapisuje audyt i kieruje sprawę do człowieka/L1, jeśli zespół istnieje.
Nie wysyła maili ani komunikatów zewnętrznych. Konsola pozwala też uruchomić kontrolę ręcznie.

## RAG i przygotowanie embeddingów

Domyślna ścieżka nadal używa PostgreSQL `simple`, GIN, rankingu tekstowego i trzech
fragmentów. Ma niskie koszty, ale słabo radzi sobie z odmianą, synonimami i opisem
problemu bez wspólnych słów. [Raport](validation-report.md) zawiera pomiar, nie ocenę na oko.

Rozszerzenie składa się z protokołu `EmbeddingProvider`, cache `knowledge_embeddings`
z modelem, wymiarem i hashem zawartości, walidacji wektorów, podobieństwa kosinusowego
oraz fuzji rankingów RRF. Zmiana artykułu usuwa stare fragmenty i cache przez FK;
niezgodny hash/model/wymiar nie jest używany. Archiwizacja i filtr pracownika
obowiązują również w ścieżce wektorowej. Brak cache zachowuje wyniki tekstowe.

`hybrid_demo` używa lokalnego `demo-hash-concepts-v1`: wektorów słów i małej jawnej
mapy synonimów. To **lokalny indeks pojęć, nie semantyczny model ML**. Maks. 2000
fragmentów, 128 wymiarów, bez API, modeli do pobrania i dodatkowych instalacji.
Indeksowanie i eksperyment wymagają bazy z zestawem testowym. Zwykła baza zachowuje wyszukiwanie tekstowe.

Rzeczywisty provider `openai_embeddings` używa `text-embedding-3-small`, 512 wymiarów
i oficjalnego SDK. `semantic_vectors` przechowuje wektory adresowane modelem,
wymiarem i hashem treści, osobno od indeksu lokalnego. `semantic_openai` używa cache,
filtruje aktywność i odbiorcę, a brak aktualnego wektora daje 409 bez ukrytej opłaty.
Jawny POST wyszukiwania lub krok kontrolowanego eksperymentu uzupełnia indeks i
wektor zapytania dopiero po trwałej rezerwacji budżetu. Nie ma płatnego indeksowania w tle.
Na większym korpusie należy rozważyć pgvector/ANN zamiast skanowania JSONB w Pythonie;
nie instalowano rozszerzeń. Szczegóły: [protokół ewaluacji](controlled-evaluation.md).

## Ewaluacja i analityka

`evaluation_runs` przechowuje raporty z hashem zestawu, korpusu,
promptu, rewizją ustawień i nazwą predyktora. `scripts.evaluate_ai` potrafi wykonać
ten sam pomiar w transakcji READ ONLY lub ocenić osobno dostarczone predykcje.
Nie tworzy analiz, zgłoszeń ani opłat. Wzorce są odczytywane po wygenerowaniu klasyfikacji.

Metryki: główna kategoria/zespół/priorytet, F1 kategorii, recall wymaganej eskalacji,
macierz pomyłek priorytetu, recall/precision/MRR źródeł@3 i pokrycie cytowań.
Brakujące predykcje obniżają wynik; duplikaty i obce klucze są odrzucane.
Gold v1 nie zawiera pełnych wielu kategorii i zespołów wspierających, więc wynik
multilabel jest diagnostyczny, a skuteczność wspierających pozostaje `null`.
Zgodne cytowania nie dowodzą poprawności merytorycznej odpowiedzi.

`evaluation_experiments` przechowuje osobny budżet, niepewną rezerwację, status i krok,
snapshot wejść/wiedzy/etykiet/promptu oraz wyniki porównania tekst-semantyka.
Planowanie i GET nie wywołują API. Każdy krok ma `expected_step` i jawną zgodę;
blokady PostgreSQL chronią przed podwójną wysyłką. Timeout/utrata procesu nie są ponawiane.
Raport obejmuje jakość klasyfikacji, koszty, tokeny, średni/p95 czas, ręczną ocenę rozwiązań
i obserwowane wyniki samoobsługi. Brak ręcznej oceny pozostawia metrykę `null`.
Domyślnie wyłączony `OPENAI_EVALUATION_ENABLED` dotyczy tylko tego modułu i ręcznego RAG;
nie osłabia blokad portalu, n8n ani analiz zgłoszeń. Eksperymenty nie są wpisami `Analysis`
i nie są doliczane do operacyjnego KPI/ROI. API jest ograniczone do bazy z zestawem testowym.

Opcja CLI `--predictions plik.json` przyjmuje listę niezależnie przygotowanych
wyników w poniższym formacie (poniżej tylko przykład jednego rekordu; pozostałe
brakujące przypadki obniżą pokrycie). Import nie wykonuje API ani nie potwierdza
pochodzenia danych od konkretnego modelu:

```json
[{"ticket_key":"T010","categories":["network"],"priority":"medium",
  "primary_team_key":"network","requires_human":false,
  "retrieved_knowledge_keys":["KB05"],"citation_knowledge_keys":["KB05"]}]
```

`/desk/api/analytics` rozdziela `self_service.live` i `.mock`, a `data_scope` oraz
`synthetic` opisują całą bazę. Potwierdzenia bez konsultanta / wszystkie sprawy to
wskaźnik samoobsługi. Zamknięcia w pełni autonomiczne pozostają zerowe.
SLA liczy zakończone lub przeterminowane, mierzalne przypadki; brak danych nie jest
sukcesem. Dane usuniętych zgłoszeń nie wchodzą do bieżących mianowników SLA/obsługi;
rejestr kosztów zachowuje ich koszty i rezerwacje.

Uniknięte minuty L1 = potwierdzenia bez konsultanta × skonfigurowany czas bazowy.
Brutto = minuty × stawka/60. Netto odejmuje koszty/rezerwacje portalu. To osobny
scenariusz, którego nie wolno sumować z wcześniejszym scenariuszem ewidencji czasu.
Oba nie uwzględniają kosztu infrastruktury, wdrożenia i utrzymania ani nie dowodzą
przyczynowej oszczędności. Budżet Service Desk obejmuje portal, poza nim pozostaje Playground.

## Bezpieczeństwo i granice wdrożenia

Zachowano loopback, kontrolę Host/Origin, CSP, brak CORS, limit 256 KiB dla API
konsoli i portalu oraz renderowanie przez `textContent`. Token n8n działa tylko
na endpointach automatyzacji. Nie trafia do frontendu. SDK ma timeout i brak retry;
niepewny koszt pozostaje zarezerwowany. Awaria bazy zwraca bezpieczne 503, bez SQL,
parametrów i connection stringów. `/health` nadal oznacza żywotność procesu.

Lokalne demo działa bez logowania. Tryb pilotażowy ma osobną bazę, logowanie i role.
Moduł [auth.py](../app/auth.py) obsługuje również opcjonalne logowanie przez OIDC.

Przed wdrożeniem poza środowiskiem lokalnym trzeba sprawdzić konfigurację HTTPS,
uprawnienia, retencję danych, kopie zapasowe i odtwarzanie oraz zachowanie pod obciążeniem.
[Wyniki testów](validation-report.md) dotyczą danych przykładowych.
