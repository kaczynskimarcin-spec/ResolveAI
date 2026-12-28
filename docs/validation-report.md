# Raport weryfikacji ITSM — 21.12.2026

## Audyt funkcjonalny i redesign UX/UI

Zachowano istniejące API, schemat bazy, zależności i workflow n8n. Konsola ma pięć
głównych obszarów; analizy i SLA są częścią obsługi zgłoszeń. Narzędzia deweloperskie
ukryto za preferencją w ustawieniach. Portal i konsola korzystają ze spójnej typografii,
stonowanej kolorystyki, zwartych tabel i czytelnych formularzy. Przejrzano zrzuty
ekranów z rzeczywistego Chrome na komputerze i przy szerokości 390 px.

| Obszar | Zweryfikowany przepływ i poprawki |
| --- | --- |
| Nawigacja | pięć obszarów, wspólne podzakładki, historia adresu, skrót do treści i fokus, narzędzia domyślnie ukryte |
| Zgłoszenia | tworzenie, natywna walidacja, Enter/reset filtrów, status/priorytet/eskalacje, paginacja, brak duplikatu po utracie odpowiedzi POST |
| Konsultant | zatwierdzenie i odrzucenie rekomendacji mock, źródła, główny i wspierające zespoły, walidacja przydziału, eskalacja, czas pracy i pierwsza odpowiedź |
| Historia | czytelne nazwy decyzji i notatki; surowe payloady dostępne tylko w widoku technicznym |
| Formularze | anulowanie zamknięcia/nawigacji z niezapisanymi zmianami; 409, 422, 503, utrata sieci i niepoprawny JSON zachowują edycję |
| Ładowanie | widoczny stan zapisu, przywrócenie edycji po błędzie; polling nie blokuje kontrolek i pomija spóźnioną odpowiedź sprzed nowszej operacji |
| Baza wiedzy | dodanie, edycja, archiwizacja, widoczność dla pracownika, wyszukiwanie, usunięcie, korekta strony po usunięciu ostatniego wiersza |
| Portal | pojedynczy POST po dwukliku, zatwierdzone instrukcje, potwierdzenie rozwiązania, eskalacja z notatką, zachowanie notatki po awarii/odświeżeniu, brak potwierdzenia ryzykownego MFA |
| SLA i raporty | zapis polityki, monitor i sprawdzenie terminów; osobne kohorty OpenAI/mock, potwierdzenia pracownika, ewidencja czasu i scenariusze oszczędności |
| Ustawienia | grupowanie pól, zapis i zachowanie istniejącego trybu semantycznego, zespoły i archiwizacja, konflikt wersji bez utraty promptu |
| Narzędzia | dwa bezpłatne raporty po 50 przypadków; planowanie ewaluacji, zgoda, blokada opt-in przed SDK, brak automatycznego startu/wznowienia i stabilny UUID po utracie odpowiedzi |
| Regresja | istniejący Playground, bezpieczne renderowanie treści, siedem widoków konsoli bez poziomego przepełnienia strony na telefonie |

Pełna regresja backendu: **118 testów, 117 zaliczonych, 1 płatny celowo pominięty**.
Scenariusze przeglądarkowe są uruchamiane przez `desk_browser.mjs`, `itsm_browser.mjs`,
`ux_browser.mjs`, `experiments_browser.mjs` i `playground_browser.mjs` w katalogu `tests`.
Testy modyfikujące dane korzystają z własnych tymczasowych baz, usuwanych po zakończeniu.
Playground używa mocka oraz przechwyconych odpowiedzi HTTP. Koszt OpenAI tego etapu: **0 USD**.

Porównanie liczności, hashów wszystkich tabel i definicji kolumn potwierdziło brak
zmian w zwykłej bazie oraz w istniejącym demo. Po restarcie wyłącznie procesu demo
odczyty `/health`, `/desk`, `/portal` i stylów zwróciły HTTP 200; oznaczenie fikcyjnych
danych pozostało widoczne. PostgreSQL i n8n zachowały stan `healthy`.

Audyt obejmuje wymienione scenariusze, a nie formalną certyfikację dostępności,
test obciążenia ani pełną macierz silników przeglądarek. Widoczność narzędzi nie
zastępuje autoryzacji; lokalny charakter wersji portfolio pozostaje bez zmian.

## Poprzedni etap: procedury samoobsługi

## Aktualizacja: procedury samoobsługi po rzeczywistej ewaluacji

W istniejącej bazie demo odczytano zakończony eksperyment
`6427cef9-62ea-4444-8ce4-a804dff208b2`: **5 przypadków, 10 odpowiedzi OpenAI**.
W obu ramionach kategoria, routing i priorytet były poprawne 5/5. Nie było ocen
rozwiązań ani zaobserwowanych rezultatów pracowników. T034 był błędnie kandydatem
do samoobsługi mimo samego przekazania instalacji do IT; KB12/KB13 nie zawierały
wystarczających procedur dla T022/T029. Szczegóły: [wnioski z próby](controlled-evaluation.md#dopracowanie-wiedzy-na-podstawie-rzeczywistej-próby).

Dopracowano **20 artykułów i 2 starsze przykłady portalowe**, oznaczono dopuszczalne
kroki i ograniczenia, zaktualizowano prompt demo oraz dodano wspólną bramkę kwalifikacji
w ewaluacji i portalu. Triage i samoobsługa mają osobne liczniki. Surowe historyczne
wyniki zachowano; GET wylicza bieżącą kwalifikację, pokazując pierwotną flagę przy korekcie.
Na starej próbie nadal są 5/5 ukończone klasyfikacje, ale 0 kandydatów w obu ramionach
według nowej reguły — nie zmieniono odpowiedzi modelu ani nie wygenerowano nowych.

Weryfikacja: **118 testów, 117 zaliczonych, 1 płatny celowo pominięty**, oraz dwa
scenariusze przeglądarkowe (portal ITSM i kontrolowana ewaluacja). Nowe przypadki
sprawdzają blokadę potwierdzenia samego handoffu, poprawne kroki i weryfikację,
idempotencję aktualizacji, pomijanie własnych artykułów operatora, granicę demo
oraz korektę kwalifikacji bez zmiany surowej historii.

Zastosowanie aktualizacji w działającym demo odbyło się z twardą blokadą SDK.
Porównanie hashów potwierdziło brak zmian wszystkich 11 tabel zwykłej bazy oraz
zgłoszeń demo i `evaluation_experiments`. Nie zmieniono fixture ani gold, schematu
bazy lub zależności; nie dodano nowych modułów. **W tym etapie nie wykonano płatnych zapytań API**;
nie potwierdzono jeszcze poprawy skuteczności nowego promptu na rzeczywistym modelu.

## Poprzedni etap: integracja semantyczna

## Aktualizacja: semantyczny RAG i kontrolowane OpenAI

Pełna regresja: **114 testów, 113 zaliczonych, 1 świadomie pominięty test płatnego API**.
Po końcowych zmianach ponownie przeszły **54 testy zmienionych modułów i ich regresji**.
Nowy moduł ma 12 testów z rzeczywistym PostgreSQL/HTTP i zamockowanym SDK:
pełne 50 przypadków × dwa ramiona (100 analiz), izolacja KPI i fixture,
budżet przed API i po indeksowaniu, zgoda/opt-in, idempotencja, równoczesne żądania,
timeout, zapis stanu po utracie procesu, cache, filtr pracownika i nieaktualne źródła,
ocena rozwiązań i mianowniki wyników samoobsługi.

Przeszły cztery scenariusze przeglądarkowe: Service Desk, ITSM, Playground oraz
nowa ewaluacja. Nowy scenariusz sprawdza brak wywołań podczas pisania/ładowania,
pojedyncze planowanie po dwukliku, wymóg zgody, blokadę serwerową wyłączonego
opt-in i brak wznawiania po odświeżeniu. Nie korzysta z płatnego API.
Utrata odpowiedzi HTTP ręcznego RAG zachowuje UUID próby również w sesji przeglądarki;
ponowne kliknięcie nie tworzy automatycznie nowego płatnego żądania.

Zaimplementowano prawdziwy provider embeddingów, ale **nie wykonano płatnej ewaluacji
OpenAI ani rzeczywistego wywołania embeddingów**. Koszt tego etapu: **0 USD**.
Nie ma jeszcze wyników jakości rzeczywistego modelu, przewagi semantyki, realnego czasu
API ani skuteczności samoobsługi. Wartości z mocków służą wyłącznie weryfikacji kodu.
Uruchomienie eksperymentu pozostaje osobną, ręczną decyzją operatora.

Nowa migracja dotyczy osobnego demo i baz testowych. Zwykła baza nie jest migrowana;
porównanie schematu oraz liczebności/hashów wszystkich 11 tabel potwierdza brak zmian.
Protokół i ograniczenia: [kontrolowana ewaluacja](controlled-evaluation.md).

## Poprzedni etap ITSM — zachowana baza odniesienia

Środowisko lokalne Windows, istniejący PostgreSQL i n8n z Compose. Bez instalacji
nowych zależności. Wszystkie rzeczywiste wywołania testowe dotyczyły oznaczonego demo;
płatne OpenAI było zablokowane. Testy SDK używały mocków.

## Zakres

| Obszar | Sprawdzenie |
| --- | --- |
| Portal | sesja, właściciel, UUID/idempotencja, walidacja, zatwierdzone źródła, potwierdzenie, ryzyko i ręczna eskalacja |
| Współbieżność | równoczesna wysyłka, decyzja pracownika w trakcie generowania, pierwszeństwo ręcznej korekty |
| SLA | snapshot polityki, reakcja, terminy UTC, idempotentne naruszenia, wyłączenie, brak resetu terminów |
| Recovery | zapisany wynik po przerwaniu, eskalacja bez wyniku, brak kolejnego SDK i zachowanie rezerwacji |
| RAG | indeks/cache, zgodność treści, filtr odbiorcy i korpusu, cosine; rzeczywisty SDK testowany mockami |
| Ewaluacja | brakujące predykcje, duplikaty, błędy routingu i priorytetu, źródła, READ ONLY, zakaz użycia na zwykłej bazie |
| KPI | oddzielne kohorty live/mock, potwierdzenie bez konsultanta, ponowne otwarcie, poprawne mianowniki SLA |
| Regresja | CRUD, 50 równoczesnych zapisów, restart, migracje, koszty, SDK, Playground, sekrety |
| Bezpieczeństwo | brak cudzych spraw bez capability, nieaktualne/wewnętrzne artykuły, bezpieczne 503, zachowany `/health` |
| Przeglądarka | portal → potwierdzenie → KPI → SLA → dwa raporty po 50 przypadków, XSS, podwójne kliknięcie, układ mobilny |
| Rzeczywisty n8n | automatyczny routing główny/wspierający oraz audyt eskalacji SLA, bez ręcznego Analizuj |

Poprzedni zestaw: **102 testy, 101 zaliczonych, 1 celowo pominięty test płatnego API**.
Zaliczone również trzy scenariusze przeglądarkowe (Service Desk, ITSM, Playground)
oraz test rzeczywistego n8n w demo. Koszt płatnych API: **0 USD**.
Liczności i hashe wszystkich dziesięciu istniejących tabel operacyjnych są identyczne
z początkiem prac; zwykła baza zachowuje rewizję schematu `a3ec707f715d`.
Demo ma migrację `dfe519e96054`, zgodną z modelami SQLAlchemy.
Polecenia odtwarzające testy:
[scenariusz i uruchomienie](demo-scenario.md).

## Wyniki benchmarku — syntetyczne, predyktor mock-rules-v1

Raporty utrwalają hash korpusu, zestawu i promptu oraz rewizję ustawień. Korpus:
20 artykułów z fixture, 50 fikcyjnych opisów. Dodatkowe artykuły portalu są wyłączone
z benchmarku. Te liczby nie opisują OpenAI ani rzeczywistej firmy.

| Metryka | Tekst PostgreSQL | Hybrydowy symulator |
| --- | ---: | ---: |
| Główna kategoria | 70% | 70% |
| Główny zespół | 72% | 72% |
| Priorytet | 54% | 54% |
| Recall właściwych artykułów@3 | 89% | 89% |
| MRR@3 | 0,8233 | 0,7667 |

Wniosek: nie ma podstaw do zmiany domyślnego wyszukiwania na symulator hybrydowy.
Niska trafność priorytetu i pominięcia wymaganych konsultacji pokazują potrzebę
niezależnej ewaluacji i kontroli człowieka, a nie gotowość do autonomicznego rozwiązywania.
Pełne metryki i błędy przypadków wygenerujesz lokalnie poleceniem `scripts.evaluate_ai`
([instrukcja](demo-scenario.md#samodzielna-weryfikacja)); raporty nie są przechowywane w repozytorium.

Wzorzec v1 zawiera jedną główną kategorię/zespół, nie pełne etykiety multilabel.
F1 zestawu kategorii jest więc wyłącznie diagnostyczne. Zespoły wspierające nie mają
jeszcze etykiet do obliczenia poprawności. Pokrycie cytowań mierzy powiązanie ze źródłami,
nie prawdziwość ani przydatność odpowiedzi. Wyniki innych kopii demo mogą różnić się
po edycji artykułów; należy porównywać także fingerprint korpusu.

## Pozostałe prace

1. Ręczne przeprowadzenie płatnego porównania nowym modułem po osobnej decyzji operatora
   oraz przegląd odpowiedzi. Integracja embeddingów i osobny ledger są zaimplementowane;
   w tym etapie nie wykonano rzeczywistych płatnych zapytań. pgvector dopiero po pomiarze skali.
2. Niezależny firmowy zestaw z wieloma kategoriami i zespołami wspierającymi,
   testami bez poprawnych źródeł oraz oceną odpowiedzi przez eksperta.
3. SSO/RBAC, HTTPS, retencja, backup/restore, audyt tożsamości i polityki danych
   przed jakimkolwiek udostępnieniem poza komputerem autora.
4. Kalendarze/przerwy SLA, powiadomienia i wielopoziomowe eskalacje, jeśli produkt
   ma odwzorować rzeczywiste kontrakty. Aktualne SLA to zegar 24/7 i eskalacja wewnętrzna.
5. Testy obciążenia, indeks wektorowy dla dużej wiedzy, retencja raportów i agregaty
   KPI dla dużej historii. Portfolio nie deklaruje dostępności produkcyjnej.
6. Zwykła baza pozostaje niemigrowana i bez zmian danych. Jej aktualizacja to osobny,
   świadomy krok operatora po przygotowaniu kopii i polityk wdrożenia.
