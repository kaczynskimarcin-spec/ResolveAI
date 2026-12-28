# Wyniki weryfikacji - 28.12.2026

## Zakres testów

| Obszar | Sprawdzone przepływy |
| --- | --- |
| Portal | jedno pole zgłoszenia, instrukcja, potwierdzenie, eskalacja z notatką, rozmowa na żywo, brak dostępu do cudzych spraw |
| Konsultant | odpowiedź i zamknięcie jednym krokiem, konflikt z nową wiadomością, korekta przydziału, następne zgłoszenie, szkic instrukcji |
| Automatyzacja | triage portalu i kolejki, przydział także spraw bezpieczeństwa, pierwszeństwo ręcznej korekty, odzyskiwanie po awarii |
| SLA i raporty | terminy, eskalacja po terminie, osobne liczniki reguł lokalnych i OpenAI, scenariusz oszczędności |
| Formularze | podwójne kliknięcie, niezapisane zmiany, odpowiedzi 409, 422 i 503, utrata sieci |
| Koszty | blokada płatnych wywołań, limity, rezerwacja budżetu, brak ponowień po timeout |
| Bezpieczeństwo | host i origin, XSS, sekrety w commitach, role i logowanie w trybie pilotażowym |
| Dane | migracje, 50 równoczesnych zapisów, restart, ponowne uruchomienie bez duplikatów |

Testy korzystają z prawdziwego PostgreSQL w tymczasowych bazach, prawdziwej przeglądarki i podstawionego
klienta OpenAI. Koszt płatnych API: **0 USD**. Nie obejmują obciążenia ani formalnej certyfikacji dostępności.

## Trafność reguł lokalnych

50 zgłoszeń i 20 artykułów z [zestawu przykładowego](../demo/README.md), wersja 2.
Te liczby nie opisują OpenAI ani rzeczywistej firmy.

| Metryka | Wyszukiwanie tekstowe | Tekst i indeks lokalny |
| --- | ---: | ---: |
| Główna kategoria | 70% | 70% |
| Główny zespół | 72% | 72% |
| Priorytet | 80% | 80% |
| Wykrycie spraw dla człowieka | 81% | 81% |
| Recall właściwych artykułów@3 | 75% | 77% |
| MRR@3 | 0,70 | 0,67 |

Reguły priorytetu v2 trafiły w 40 z 50 przypadków (wcześniej 27). Na tych samych przykładach dobierano reguły. Dwa z 17 zgłoszeń o wysokim priorytecie dostały średni. Wynik wymaga sprawdzenia na niezależnym zbiorze.

Wniosek: wyszukiwanie tekstowe pozostaje domyślne. Trafność priorytetu i pominięte eskalacje
pokazują, że decyzje reguł wymagają kontroli człowieka. Procedury dla pracowników, dłuższe od
pierwotnych artykułów, obniżyły recall z 89% do 75%.

Wzorzec zawiera jedną główną kategorię i zespół, dlatego zespołów wspierających nie oceniamy.
Pomiar powtórzysz poleceniem `scripts.evaluate_ai` ([przewodnik](walkthrough.md#samodzielna-weryfikacja)).

## Próba z OpenAI

Pięć przypadków, dziesięć odpowiedzi: kategoria, zespół i priorytet poprawne 5/5 w obu wariantach wyszukiwania.
Próba jest zbyt mała, by wnioskować o skuteczności.

Przepływ portalu z `--ai` sprawdzono na jednym zgłoszeniu VPN (`gpt-6-luna`): właściwa kategoria, zespół i artykuł,
odpowiedź po 11 s, koszt 0,0006 USD. [Wnioski](controlled-evaluation.md#dopracowanie-wiedzy-na-podstawie-rzeczywistej-próby).

## Ograniczenia

1. Skuteczność wymaga oceny na niezależnym zestawie firmowym i przeglądu odpowiedzi przez eksperta.
2. Udostępnienie poza jednym komputerem wymaga trybu pilotażowego, HTTPS, kopii zapasowych i polityki danych.
3. SLA liczy czas całodobowo, bez kalendarza pracy i przerw. Powiadomienia zewnętrzne nie są wysyłane.
4. Duża baza wiedzy będzie wymagała indeksu wektorowego i testów obciążenia.
