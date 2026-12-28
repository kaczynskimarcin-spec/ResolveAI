# Uruchomienie i prezentacja ResolveAI

Kontrolowane OpenAI i prawdziwe embeddingi są dostępne przez
**Ustawienia → Pokaż narzędzia techniczne → Narzędzia techniczne**.
Na bezpłatnej prezentacji pozostaw `OPENAI_EVALUATION_ENABLED=false`: przygotuj plan
dla 5 z 50 przypadków, pokaż koszt i budżet oraz rozdzielenie wyników od KPI.
Nie klikaj startu płatnego eksperymentu. [Protokół i ocena odpowiedzi](controlled-evaluation.md).

Wymagane: istniejący Docker/Compose, `.venv` i zależności z `requirements.txt`.
Nie są potrzebne npm, nowe biblioteki, modele lokalne ani instalacje systemowe.
Polecenia w PowerShell, w katalogu repozytorium. Nie zmieniaj `DATABASE_URL` na demo.

```powershell
docker compose up -d --wait
# Opcjonalnie, aby pokazać tę samą kolejkę także w n8n:
# .\.venv\Scripts\python.exe -m scripts.setup_n8n --scope demo
.\.venv\Scripts\python.exe -m scripts.run_demo
```

`run_demo` pozostaje uruchomione i samo przygotowuje dane oraz automatyzację. Zatrzymanie: Ctrl+C. Przed ponownym
uruchomieniem zatrzymaj poprzedni proces demo; nie uruchamiaj dwóch na tym samym porcie.
Importer zachowuje istniejące rekordy i edycje, a migracje wykonuje tylko w osobnej
bazie demo. Nie wykonuj `docker compose down -v` — usunęłoby wolumeny.

Adresy:

- Pracownik: **http://127.0.0.1:8001/portal**.
- Konsultant: **http://127.0.0.1:8001/desk**.
- n8n: **http://localhost:5678**, workflow `ResolveAIDemoV1`.

Demo ma budżety operacyjne 0, płatną obsługę zgłoszeń zablokowaną i pusty zwykły klucz w procesie. Konfigurator
n8n wykorzystuje osobny sekret z ignorowanego `.env`; nie kopiuj go do workflow.
Zwykła baza i ewentualny stary proces na 8000 nie są aktualizowane przez te polecenia.
Uruchomienie nowej wersji na zwykłej bazie wymaga osobnego `alembic upgrade head`;
nie wykonano go w tym etapie, aby zachować rzeczywiste dane bez zmian.

## Scenariusz 8–10 minut

1. **Kontekst biznesowy.** W konsoli pokaż oznaczenie fikcyjnych danych, kolejkę,
   główny zespół i wsparcie. Wyjaśnij różnicę między routingiem a rozwiązaniem sprawy.
2. **Samoobsługa.** W portalu wpisz „VPN nie łączy się z domu. Internet działa”.
   Kliknij „Wyślij”. Pokaż zatwierdzone materiały oraz oznaczenie mocka.
   Wybierz „Działa — problem rozwiązany”. Nie jest potrzebny konsultant.
3. **Bezpieczna eskalacja.** Zgłoś „Podejrzane MFA i problem VPN”. Portal skieruje
   sprawę od razu do Security Operations z wysokim priorytetem, zamiast proponować zmiany dostępu. Dla zwykłego problemu
   pokaż też możliwość „Nie pomogło — przekaż konsultantowi”.
4. **Automatyzacja L1.** W konsoli utwórz „VPN i monitor”, opis „VPN timeout,
   monitor stacji dokującej nie działa”. Nie klikaj analizy. Po kilku sekundach
   pokaż wynik: wiele kategorii, główny zespół sieci i wsparcie Workplace.
5. **Kontrola konsultanta.** Otwórz szczegóły. W „Rekomendacjach” pokaż źródła
   i koszty, w „Historii” decyzje. W „Rozmowie” popraw gotowy szkic
   i wybierz „Wyślij i zakończ”. W „Obsłudze” możesz skorygować przydział i czas pracy. Korekta nie zostanie nadpisana starym wynikiem AI.
6. **SLA.** W **Raporty → Terminy SLA** rozwiń czasy reakcji/rozwiązania
   i pokaż fikcyjne zgłoszenie `[DEMO SLA]`.
   Jego daty celowo leżą sześć godzin wstecz. Automat zapisuje naruszenia i eskalację
   jednokrotnie. Zmiana polityki nie przesuwa jego terminów.
7. **Ewaluacja RAG.** W narzędziach technicznych porównaj raport tekstowy i hybrydowy
   na 50 przypadkach. Pokaż błędy priorytetów i pominięte eskalacje. Nie obiecuj,
   że symulator embeddingów poprawia wyniki; tekst pozostaje domyślny.
8. **Wartość i uczciwe KPI.** W „Raportach” pokaż potwierdzenia pracownika, odrębną
   kolumnę „Symulacja”, zgodność SLA i koszty. Scenariusz oszczędności zależy od czasu bazowego
   i stawki. To demonstracja pomiaru, nie dowód realnych oszczędności firmy.

Portal pokazuje do 50 ostatnich spraw danej sesji. Cookie jest HttpOnly i nie jest
firmowym kontem. Nie prezentuj tej wersji jako systemu już udostępnionego pracownikom.

## Samodzielna weryfikacja

```powershell
.\.venv\Scripts\python.exe -m scripts.check_itsm_demo
.\.venv\Scripts\python.exe -m scripts.evaluate_ai --mode text --output demo/reports/baseline-text.json
.\.venv\Scripts\python.exe -m scripts.evaluate_ai --mode hybrid_demo --output demo/reports/baseline-hybrid-demo.json
```

Test HTTP dodaje trzy jawnie fikcyjne sprawy: potwierdzenie, ryzyko oraz routing n8n.
W obrębie testu sprawdza ponowienie tego samego UUID; nowy przebieg to nowe sprawy.
Nie usuwa rekordów operatora i nie płaci za API. Raporty offline zawierają tylko
syntetyczne klucze i metryki. Klasyfikacje wzorcowe nigdy nie trafiają do promptu.

Zestaw testowy automatycznie zakłada i usuwa tylko własne bazy:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node tests/desk_browser.mjs
node tests/itsm_browser.mjs
node tests/ux_browser.mjs
node tests/experiments_browser.mjs
node tests/playground_browser.mjs
```

Nie uruchamiaj `scripts.check_openai` w bezpłatnej prezentacji. Wyłączone n8n oznacza,
że kolejka, recovery i eskalacje SLA czekają na powrót harmonogramu; odczyt konsoli
pokazuje terminy, ale sam nie zapisuje eskalacji. Sprawdź aktywność workflow i jego
poświadczenie, nie ponawiaj analizy płatnej nowym UUID po timeout.
