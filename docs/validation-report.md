# Raport weryfikacji ITSM — 20.12.2026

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
| RAG | indeks/cache, zgodność wersji, filtr odbiorcy i korpusu, cosine, brak płatnej ścieżki embeddingów |
| Ewaluacja | brakujące predykcje, duplikaty, błędy routingu i priorytetu, źródła, READ ONLY, zakaz użycia na zwykłej bazie |
| KPI | oddzielne kohorty live/mock, potwierdzenie bez konsultanta, ponowne otwarcie, poprawne mianowniki SLA |
| Regresja | CRUD, 50 równoczesnych zapisów, restart, migracje, koszty, SDK, Playground, sekrety |
| Bezpieczeństwo | brak cudzych spraw bez capability, nieaktualne/wewnętrzne artykuły, bezpieczne 503, zachowany `/health` |
| Przeglądarka | portal → potwierdzenie → KPI → SLA → dwa raporty po 50 przypadków, XSS, podwójne kliknięcie, układ mobilny |
| Rzeczywisty n8n | automatyczny routing główny/wspierający oraz audyt eskalacji SLA, bez ręcznego Analizuj |

Pełny zestaw: **102 testy, 101 zaliczonych, 1 celowo pominięty test płatnego API**.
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
Pełne metryki i błędy przypadków:
[tekst](../demo/reports/baseline-text.json), [hybryda](../demo/reports/baseline-hybrid-demo.json).

Wzorzec v1 zawiera jedną główną kategorię/zespół, nie pełne etykiety multilabel.
F1 zestawu kategorii jest więc wyłącznie diagnostyczne. Zespoły wspierające nie mają
jeszcze etykiet do obliczenia poprawności. Pokrycie cytowań mierzy powiązanie ze źródłami,
nie prawdziwość ani przydatność odpowiedzi. Wyniki innych kopii demo mogą różnić się
po edycji artykułów; należy porównywać także fingerprint korpusu.

## Pozostałe prace

1. Płatny provider embeddingów dopiero z osobnym budżetem, ledgerem kosztów i oceną
   semantyczną; ewentualny pgvector po pomiarze skali. Obecny adapter jest bezpłatną symulacją.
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
