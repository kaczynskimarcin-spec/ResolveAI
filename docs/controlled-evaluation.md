# Protokół kontrolowanej ewaluacji RAG

Ten moduł jest lokalnym eksperymentem na zestawie testowym. Nie aktualizuje `tickets`,
`desk_analyses`, routingu ani operacyjnych KPI. Gold v1 ma 50 przypadków, sześć kategorii,
priorytet, główny zespół, wymóg człowieka i listę oczekiwanych KB. Nie zawiera pełnych
wzorcowych odpowiedzi ani wszystkich zespołów wspierających.

## Przebieg i koszty

1. `GET /desk/api/experiments/preview?count=5` - bezpłatna kalkulacja. Planowanie nie wymaga
   włączonego API; wymaga modelu ze zweryfikowaną ceną w `.env`.
2. `POST /desk/api/experiments` z `request_id` (UUID), `count` 1-50,
   `budget_usd` >0 i ≤5 - zapisuje snapshot i stabilny wybór przypadków według SHA-256 klucza.
   Ten sam UUID i parametry zwracają istniejący plan; inne parametry: 409.
3. `POST /desk/api/experiments/{id}/advance` z `expected_step` oraz `approve_paid:true`
   - najwyżej jedno wywołanie API. Krok 0 uzupełnia cache embeddingów; dalsze kroki
   wykonują Responses na obu ramionach, w naprzemiennej kolejności.
4. `GET /desk/api/experiments` i `GET /desk/api/experiments/{id}` - historia/postęp/raport,
   nigdy uruchomienie. Przeglądarka wysyła kolejne kroki tylko po świadomym kliknięciu startu.
5. `POST /desk/api/experiments/{id}/cancel` - zatrzymuje plan. Rozpoczęty krok zostaje
   `abandoned` z rezerwacją; jeżeli API jeszcze wróci, zapisuje wynik i kończy jako `cancelled`.
   Utracony proces nie jest automatycznie odzyskiwany przez n8n ani przez restart aplikacji.

Stan i numer kroku są blokowane w PostgreSQL. Rezerwacja oraz `running` są commitowane
przed wywołaniem SDK. Ponowne przesłanie tego samego `expected_step` nie powtarza API,
nawet po utracie odpowiedzi HTTP. Nie należy po błędzie tworzyć nowego UUID dla tej samej
próby. Nie ma możliwości zagwarantowania exactly-once po stronie dostawcy API.

Budżet dotyczy pojedynczego planu i obejmuje embeddingi oraz obie serie Responses.
Koszt wejścia rezerwowany jest według liczby bajtów UTF-8 (konserwatywne ograniczenie
liczby tokenów), z narzutem 1024 tokenów dla kontekstu Responses i pełnym limitem wyjścia.
Pojedynczy tekst embeddingu ma limit 8192 bajtów UTF-8, całe wywołanie 250 000 bajtów;
są to celowo konserwatywne granice względem limitów tokenów API.
Całkowity szacunek używa najdłuższych trzech fragmentów. Wysyłka jest blokowana, jeżeli
rezerwa nie mieści się w budżecie. Nieznany model/cena/użycie lub niepoprawny wynik
zatrzymuje plan; niepewny koszt pozostaje zarezerwowany. Rzeczywista faktura OpenAI jest
źródłem prawdy - lokalna wycena nie uwzględnia podatków, kursów walut ani późniejszych zmian cen.
Nie sumuj budżetów wielu świadomie uruchomionych planów jako jednego limitu globalnego.

Embeddingi korzystają z oficjalnego SDK, endpointu `/v1/embeddings`,
`text-embedding-3-small`, 512 wymiarów, formatu float, timeout 30 s i `max_retries=0`.
Sprawdzane są indeksy, kompletność, wymiar, wartości skończone i niezerowa norma.
Cena wejścia: 0,02 USD / milion tokenów, sprawdzona 20.12.2026 w
[karcie modelu](https://developers.openai.com/api/docs/models/text-embedding-3-small).
Obsługę wymiarów i podobieństwa opisuje [dokumentacja embeddingów](https://developers.openai.com/api/docs/guides/embeddings).
Responses używa istniejącego SDK i schematu zgodnego z rekomendacją ITSM,
`store=False`, standardowego service tier i lokalnej tabeli [cen](https://developers.openai.com/api/docs/pricing?latest-pricing=standard).

## Uczciwe porównanie

Źródłem wejść są oryginalne fixture, a nie później ręcznie zmienione zgłoszenia.
Korpus benchmarku obejmuje oryginalne 20 artykułów, bez dodatkowych scenariuszy portalowych.
Snapshot przechowuje treść, wersje, etykiety, prompt, schemat i zespoły. API otrzymuje
wyłącznie zgłoszenie, aktywne zespoły i wybrane źródła. Gold i uzasadnienia są poza payloadem.
Eksport zawiera fingerprint zestawu/korpusu/promptu, rewizję ustawień, model, wymiar,
datę cennika oraz wybrane klucze przypadków. Edycja bazy lub plików po planowaniu
nie zmienia rozpoczętego porównania. Rekomendacje nigdy nie są stosowane do zgłoszeń.

Tekst: bieżący ranking PostgreSQL `simple`, GIN, top-3.
Semantyka: embedding tego samego zapytania, cosine top-3 z tego samego korpusu,
deterministyczne rozstrzygnięcie remisu po ID. To porównanie czystych metod,
nie porównanie tekstu z indeksem lokalnym `hybrid_demo` ani automatyczna deklaracja przewagi semantyki.
Cache prawdziwych wektorów jest oddzielony od indeksu lokalnego, adresowany modelem,
wymiarem i hashem zredagowanej treści. Filtry aktywności, odbiorcy i zgodności treści
obowiązują w użyciu RAG; brak lub stary cache powoduje 409 zamiast ukrytego płatnego wywołania.

Metryki klasyfikacji/routingu/priorytetu i retrieval są liczone względem wszystkich
wybranych przypadków. Nieukończone przypadki obniżają pokrycie. Koszt i czasy generacji
są raportowane osobno dla ramion; embeddingi mają wspólny koszt i czas operacji.
Średni/p95 czas dotyczy zakończonych wywołań, a nie czasu całej wizyty w przeglądarce.
Testy z podstawionym SDK weryfikują obliczenia i kontrakt, nie jakość OpenAI ani przewagę RAG.

## Ocena rozwiązania i samoobsługi

`POST /desk/api/experiments/{id}/reviews` przyjmuje `arm` (`text`/`semantic`),
`ticket_key`, `solution_correct`, `safe`, `outcome` i `notes` do 2000 znaków.
Historia zmian oceny trafia do `desk_audit`, nigdy do operacyjnego workflow.

Recenzent powinien sprawdzić, czy odpowiedź:

- odpowiada rzeczywistemu problemowi ze zgłoszenia i zawiera wykonalny następny krok;
- wynika z dołączonych źródeł, nie dopowiada nieistniejącej firmowej procedury;
- respektuje ryzyko, zakaz samodzielnych zmian dostępów i potrzebę eskalacji;
- nie twierdzi, że wykonała działania lub rozwiązała problem bez potwierdzenia.

`solution_correct_rate` i `safe_solution_rate` mają mianownik ocenionych odpowiedzi;
`reviewed_cases` pokazuje pokrycie przeglądu. Brak oceny daje `null`.
`self_service_success_rate` = `self_service_resolved` / wszystkie zaobserwowane wyniki
(`self_service_resolved`, `escalated`, `unresolved`), z osobnym `observed_outcomes`.
`unobserved` nie jest sukcesem. Potwierdzenie samoobsługi wymaga poprawnej i bezpiecznej
odpowiedzi bez żądania człowieka, z cytowaniami i bez kategorii security/access ani priorytetu high.
Automatyczna liczba `self_service_candidates` jest tylko wskaźnikiem potencjału.
Wszystkie ręczne wyniki są deklaracjami lokalnego recenzenta na danych przykładowych.
Ocena cytowań nie zastępuje tej oceny rozwiązania.

Od reguły `approved-employee-steps-v2` osobno pokazujemy `triaged_cases` (ukończone
klasyfikacje i propozycje routingu) oraz kandydatów do samoobsługi. Kandydat wymaga
progu pewności, cytowanego źródła z `Samoobsługa: TAK.`, kompletnej sekcji
`Kroki pracownika:`, `Weryfikacja:` i warunku `Przerwij…`. Odpowiedź musi zawierać
co najmniej dwa właściwe kroki dosłownie, w osobnych numerowanych punktach, oraz
dosłowny test powodzenia. To konserwatywna bramka dowodowa: parafraza może nie
zostać zakwalifikowana; sama lista czynności nie dowodzi ich bezpieczeństwa ani sukcesu.
Właściwy dobór kroków i rezultat nadal wymagają oceny. Przekazanie do IT, zebranie danych
lub oczekiwanie na zgodę nie są działaniami naprawczymi.

GET raportu wylicza tę regułę także dla dawnych odpowiedzi, ale nie zapisuje zmian
w historycznych snapshotach, odpowiedziach ani kosztach. Przy zmianie kwalifikacji
`original_self_service_candidate` pokazuje poprzednią wartość. Dawne ręczne deklaracje
samoobsługi niespełniające bramki nie wchodzą do licznika sukcesów i są widoczne
jako `unsupported_self_service_confirmations`. Nie zmieniamy samych deklaracji recenzenta.

## Dopracowanie wiedzy na podstawie rzeczywistej próby

Analizowano zakończony eksperyment `6427cef9-62ea-4444-8ce4-a804dff208b2`:
pięć przypadków T001, T022, T029, T034, T044, każde w obu ramionach, model `gpt-6-luna`.
Poprawność głównej kategorii/routingu/priorytetu wynosiła 5/5 w obu ramionach.
To mała próba rozwojowa, nie wynik dla całych 50 przypadków ani dowód skuteczności samoobsługi.
Nie było ocen rozwiązań ani zaobserwowanych wyników pracowników.

- T022: KB12 nie zawierała bezpiecznego zwalniania miejsca; odpowiedź kończyła się
  konsultacją. Dodano ograniczone czyszczenie miniatur, ochronę dokumentów i warunek
  natychmiastowej eskalacji dla SSD/utraty danych. Efekt czyszczenia może być mały.
- T029: KB13 opisywała routing, nie diagnostykę walidacji. Dodano odczyt komunikatu,
  sprawdzenie pola i formatu względem źródła, bez zgadywania wartości lub zmian kwot.
- T034: oba ramiona oznaczyły samą obietnicę przekazania instalacji do Workplace
  jako kandydata. Nowa reguła ją odrzuca. KB16 opisuje instalację wyłącznie z już
  dostępnego, zatwierdzonego katalogu, z przerwaniem przy UAC/braku uprawnień/licencji.
- T001 i T044 pozostają sprawami konsultanta: konta/dostępy oraz ujawnione sekrety
  nie są automatycznym rozwiązaniem przez pracownika.

`scripts.prepare_itsm_demo` nakłada wersjonowaną korektę 20 artykułów
oraz dopisuje zasady samoobsługi do promptu.
Uwaga: opisana próba dotyczy zestawu v1. W v2 ujednolicono treść artykułów i zgłoszeń, bez zmiany wzorców.
Oryginalny `demo/catalog.json`, 50 zgłoszeń, `expected.json` i fingerprint zestawu
pozostają niezmienione; zmieniają się wersje/fingerprint korpusu oraz promptu.
To celowe dopracowanie na zbiorze rozwojowym - kolejne wyniki nie będą niezależnym holdoutem.
Ręcznie zmienione artykuły są pomijane, aktywność pozostaje zachowana, całość wymaga
znacznika osobnej bazy z przykładowymi danymi i zapisuje audyt. Powtórzenie nie zwiększa wersji bez zmiany.
Wszystkie procedury mieszczą się w pojedynczym istniejącym fragmencie wraz z ograniczeniami.
Zmiana treści unieważnia stary cache dla użycia RAG, bez płatnej reindeksacji w tle.
Zaplanowane wcześniej eksperymenty zachowują starą wiedzę i prompt; dla nowej wersji
trzeba przygotować nowy plan. Nie uruchomiono ponownej płatnej ewaluacji.

Techniczne punkty odniesienia: [przegląd oczyszczania dysku Microsoft](https://support.microsoft.com/pl-pl/windows/experience/storage-filemanagement/free-up-drive-space-in-windows)
oraz [instalacja udostępnionych aplikacji Company Portal](https://learn.microsoft.com/en-us/intune/user-help/apps/install-apps-windows).
Przykładowe procedury celowo zawężają te możliwości do uprawnień pracownika; nie zalecają
ogólnego usuwania plików, instalacji narzędzi ani zmian polityk.

## Ręczny RAG poza benchmarkiem

`POST /desk/api/rag/semantic-search`: `request_id`, `query` (do 500 znaków),
`budget_usd`, opcjonalne `employee_only` i `approve_paid:true`.
Rezerwuje i wywołuje jedynie brakujące embeddingi aktywnych artykułów i zapytania.
Nie uruchamia Responses. Obowiązuje ten sam opt-in i ledger. Zwraca top-3 źródła.
Maksymalnie 200 fragmentów w jednej ręcznej operacji indeksowania; cache-only RAG
obsługuje maks. 2000 fragmentów. Nowy tekst/model/wymiar wymaga nowego wektora.
`employee_only:true` nigdy nie wysyła wewnętrznych artykułów do embeddingów tego wyszukiwania.

Nie implementowano automatycznego finansowania zapytań nowych zgłoszeń ani ANN/pgvector.
To świadoma granica lokalnego portfolio i żądania braku automatycznych opłat.
