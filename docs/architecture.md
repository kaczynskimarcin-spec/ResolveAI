# Architektura lokalnego ResolveAI ITSM

Wersja portfolio, dostępna wyłącznie lokalnie. Cel produktu: zmniejszać pracę L1
przez samoobsługę i kontrolowany triage, a następnie mierzyć efekty bez przypisywania
AI fikcyjnych oszczędności. Nie jest to wdrożenie dla wielu pracowników z SSO.

```mermaid
flowchart LR
  Employee[Przeglądarka pracownika /portal] --> API[FastAPI]
  Operator[Konsola /desk] --> API
  API --> PG[(PostgreSQL: zgłoszenia, SLA, analiza, audyt)]
  API --> RAG[RAG: aktywne artykuły i filtr odbiorcy]
  RAG --> Text[GIN i wyszukiwanie tekstowe]
  RAG --> DemoVector[Opcjonalny symulator wektorów]
  API --> Mock[Bezpłatny mock]
  API -. jawnie włączony tryb i rezerwacja kosztu .-> SDK[Istniejący OpenAI Responses SDK]
  N8N[n8n: co 10 sekund] -->|osobny token| Worker[Odzyskiwanie portalu, monitoring SLA, kolejka triage]
  Worker --> PG
  Evaluation[Ewaluacja offline: 50 fikcyjnych wejść] --> RAG
  Evaluation --> Metrics[Porównanie z osobnym plikiem wzorców]
```

## Granice danych

- Zwykła baza pochodzi z `DATABASE_URL`. Zadanie rozwojowe nie migruje jej ani nie
  zmienia jej rekordów. Aktualny schemat wdraża operator po przygotowaniu kopii.
- Demo używa `resolveai_demo` z dokładnym znacznikiem bazy i osobnym procesem na 8001.
  Launcher ustawia pusty klucz OpenAI, model mock i osobny token n8n.
- `prepare_itsm_demo` dodaje tylko do oznaczonego demo dwa artykuły samoobsługi,
  jeden jawnie przeterminowany przypadek SLA i raporty. Powtórzenie nie nadpisuje
  edycji ani nie tworzy kolejnego takiego zestawu.
- Oryginalny katalog 6 zespołów, 20 artykułów i 50 przypadków pozostaje osobnym
  zestawem. Ewaluacja ogranicza korpus do tych 20 mapowanych artykułów; dodatkowe
  artykuły portalu nie zmieniają benchmarku.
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
kosztów, limitami i brakiem retry co Service Desk. W demo ta ścieżka jest blokowana.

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
mapy synonimów. To **symulator adaptera, nie semantyczny model ML**. Maks. 2000
fragmentów, 128 wymiarów, bez API, modeli do pobrania i dodatkowych instalacji.
Indeksowanie i eksperyment wymagają oznaczonego demo. Zwykła baza zachowuje wyszukiwanie tekstowe.

Przygotowany kontrakt umożliwia późniejszy provider OpenAI embeddings. Według
[oficjalnej dokumentacji OpenAI](https://developers.openai.com/api/docs/guides/embeddings)
embeddingi reprezentują relacje tekstów jako wektory i wymagają osobnego wywołania
rozliczanego od wejścia. Przed ich aktywacją potrzebne są: rejestr i limity kosztów
indeksowania/zapytań, wersjonowanie modelu, ponowna indeksacja, polityka danych oraz
ewaluacja. Na większym korpusie należy rozważyć indeks wektorowy PostgreSQL zamiast
skanowania JSONB w Pythonie. Nie aktywowano płatnego providera ani nie instalowano pgvector.

## Ewaluacja i analityka

`evaluation_runs` przechowuje syntetyczne raporty z hashem zestawu, korpusu,
promptu, rewizją ustawień i nazwą predyktora. `scripts.evaluate_ai` potrafi wykonać
ten sam pomiar w transakcji READ ONLY lub ocenić osobno dostarczone predykcje.
Nie tworzy analiz, zgłoszeń ani opłat. Wzorce są odczytywane po generowaniu mocka.

Metryki: główna kategoria/zespół/priorytet, F1 kategorii, recall wymaganej eskalacji,
macierz pomyłek priorytetu, recall/precision/MRR źródeł@3 i pokrycie cytowań.
Brakujące predykcje obniżają wynik; duplikaty i obce klucze są odrzucane.
Gold v1 nie zawiera pełnych wielu kategorii i zespołów wspierających, więc wynik
multilabel jest diagnostyczny, a skuteczność wspierających pozostaje `null`.
Zgodne cytowania nie dowodzą poprawności merytorycznej odpowiedzi.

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

Do rzeczywistego wdrożenia pozostają SSO/RBAC, HTTPS, audyt tożsamości i retencja,
kopia/restore, kalendarze SLA, powiadomienia i testy obciążenia. Portfolio nie ma
SLA dostępności, gwarancji exactly-once dostawcy ani zweryfikowanej skuteczności AI.
