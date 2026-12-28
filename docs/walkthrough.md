# Przewodnik po ResolveAI

Uruchomienie: [Instrukcja](guide-pl.md#uruchomienie). `scripts.start` pozostaje otwarte w terminalu, zatrzymuje je Ctrl+C.
Nie wykonuj `docker compose down -v`: usunęłoby wolumeny z danymi.

- Pracownik: **http://127.0.0.1:8001/portal**
- Konsultant: **http://127.0.0.1:8001/desk**

## Główne przepływy

1. **Samoobsługa.** W portalu wpisz „VPN nie łączy się z domu. Internet działa” i kliknij „Wyślij”.
   Pojawi się instrukcja z bazy wiedzy. „Działa - problem rozwiązany” zamyka sprawę bez konsultanta.
2. **Eskalacja.** Zgłoś „Podejrzane MFA i problem VPN”. Sprawa trafia od razu do Security Operations
   z wysokim priorytetem, bez proponowania zmian dostępu.
3. **Automatyczny triage.** W konsoli utwórz „VPN i monitor” z opisem „VPN timeout, monitor stacji
   dokującej nie działa”. Po kilku sekundach pojawią się kategorie, zespół sieci i wsparcie Workplace.
4. **Odpowiedź konsultanta.** Otwórz zgłoszenie. W „Rozmowie” popraw gotowy szkic i wybierz „Wyślij i zakończ”.
   „Rekomendacje” pokazują źródła, a „Historia” każdą decyzję. Ręcznej korekty automat nie nadpisze.
5. **Terminy.** **Raporty → Terminy SLA** pokazują czasy reakcji i rozwiązania oraz sprawę
   „Dział księgowości nie otwiera folderu rozliczeń”, która jest po terminie i została eskalowana.
6. **Raporty.** Potwierdzenia pracowników, zgodność SLA, czas pracy i koszty.
   Oszczędność to scenariusz z ustawionego czasu bazowego i stawki, nie pomiar.
7. **Ewaluacja.** **Ustawienia → Pokaż narzędzia techniczne** pozwala ocenić reguły na 50 przypadkach
   i zaplanować płatne porównanie z OpenAI ([protokół](controlled-evaluation.md)). Plan nic nie kosztuje.

Portal pokazuje do 50 ostatnich spraw z danej sesji przeglądarki. Cookie nie jest firmowym kontem.

## Samodzielna weryfikacja

```powershell
.\.venv\Scripts\python.exe -m scripts.check_itsm_demo
.\.venv\Scripts\python.exe -m scripts.evaluate_ai --mode text --output demo/reports/text.json
.\.venv\Scripts\python.exe -m scripts.evaluate_ai --mode hybrid_demo --output demo/reports/hybrid.json
```

Pierwsze polecenie dodaje trzy zgłoszenia i sprawdza potwierdzenie, eskalację i routing; wymaga działającego n8n
([konfiguracja](../n8n/README.md)). Nie usuwa rekordów i nie płaci za API.
Raporty zawierają tylko klucze przypadków i metryki.
Zestaw testów opisuje [instrukcja techniczna](reference.md#testy-integracyjne).
