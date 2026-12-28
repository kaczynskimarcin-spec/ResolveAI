# Automatyzacja ResolveAI przez n8n

Od etapu ITSM `jobs/claim` wykonuje także ograniczony monitoring SLA i odzyskiwanie
przerwanych spraw portalu. Te kroki działają przed sprawdzeniem przełącznika AI;
SLA ma własny przełącznik. Nie wywołują SDK. Nie trzeba importować dodatkowego
workflow ani udostępniać publicznych webhooków. Szczegóły: [architektura](../docs/architecture.md).

Workflow: harmonogram co 10 sekund → odbierz jedno zadanie → analiza z trwałym ID →
routing albo eskalacja do konsultanta. W bazie jest źródłowa kolejka i rejestr kosztów;
n8n nie wybiera modelu, nie przechowuje klucza OpenAI i nie obchodzi polityki backendu.
Nie wymaga dodatkowych bibliotek, webhooków publicznych, runnerów ani zmian Compose.

## Uruchomienie bezpłatne

1. Uruchom `docker compose up -d --wait` i wykonaj migracje zwykłego backendu:
   `.\.venv\Scripts\python.exe -m alembic upgrade head`.
2. Uruchom `.\.venv\Scripts\python.exe -m scripts.setup_n8n --scope demo`.
   Narzędzie generuje `DEMO_AUTOMATION_TOKEN` w ignorowanym `.env`, importuje
   poświadczenie Header Auth oraz publikuje tylko workflow `ResolveAIDemoV1`.
   Ponowne uruchomienie aktualizuje ten sam workflow i zachowuje token.
3. Uruchom ponownie `.\.venv\Scripts\python.exe -m scripts.start`.
   Zostaw port 8001. Dla innego portu podaj taki sam `--port` w obu poleceniach.
4. W `http://127.0.0.1:8001/desk` włącz automatyczną analizę n8n i routing;
   pozostaw reguły lokalne. Budżety są zerowe, płatne AI zablokowane.
5. Utwórz nowe zgłoszenie. Po odbiorze n8n wynik, przydziały lub eskalacja pojawią
   się w szczegółach automatycznie. Czas odbioru to zwykle do 10 sekund plus analiza.

Test całego przepływu: `.\.venv\Scripts\python.exe -m scripts.check_n8n_demo`.
Zostawia dwie sprawy (VPN + monitor oraz podejrzane MFA + VPN),
po jednej analizie regułami lokalnymi i wpisie decyzji n8n. Nie uruchamia ręcznej analizy.
Powtórne uruchomienie sprawdza te same sprawy, bez tworzenia następnych.
Pierwotne 50 zgłoszeń i ich osobne wzorce ewaluacji pozostają bez zmian.

## Poświadczenia i zwykły backend

Pliki `resolveai-demo.json` i `resolveai-live.json` zawierają wyłącznie definicje
workflow i referencje do poświadczeń. Nigdy nie wklejaj do nich sekretu. Narzędzie
przekazuje sekret przez stdin, używa prywatnego pliku tymczasowego w kontenerze,
importuje poświadczenie i usuwa plik. n8n szyfruje zapis swoim `N8N_ENCRYPTION_KEY`.
Nie zmieniaj tego klucza bez zaplanowanej migracji poświadczeń i kopii zapasowej.
Hook Git blokuje `.env`, lokalny klucz OpenAI i oba lokalne tokeny automatyzacji.
Poświadczenia i klucze nie są zwracane w API dashboardu ani historii.

Osobny workflow zwykłego backendu konfiguruje polecenie:

```powershell
.\.venv\Scripts\python.exe -m scripts.setup_n8n --scope live
# Następnie uruchom ponownie backend na 127.0.0.1:8000.
```

Generuje niezależny `AUTOMATION_TOKEN` i publikuje `ResolveAILiveV1`. Nazwa „live”
oznacza zwykłą bazę, nie automatyczną zgodę na płatne AI. Początkowo oba przełączniki
są wyłączone, a `automation_mock=true`. Można przetestować także ten workflow z regułami lokalnymi.
Płatna praca wymaga jawnego włączenia `automation_enabled`, wyłączenia
`automation_mock`, włączenia `live_enabled`, poprawnej konfiguracji modelu i klucza
oraz wystarczających limitów dziennego i pojedynczego żądania. Routing wymaga
oddzielnie `auto_route=true` i spełnienia warunków bezpieczeństwa. W tym etapie
przepływ analizy przetestowano wyłącznie na danych przykładowych; zwykła automatyzacja pozostaje wyłączona.

Po wyłączeniu automatyzacji backend nie odbiera zadań i nie rozpoczyna nowych analiz.
Trwające wywołanie może już kosztować; jego wynik jest zapisany, ale nie nadpisze
zgłoszenia po wyłączeniu. Oczekujące zadania pozostają w bazie do ponownego włączenia.
Aby zakończyć harmonogram, wyłącz właściwy workflow w lokalnym edytorze n8n.
Publikacja CLI może zastosować się po kilkunastu sekundach. Gdy nie jest aktywna,
zrestartuj wyłącznie n8n (`docker compose restart n8n`), zachowując wolumeny.

## Odporność i granice

- Unikalne zadanie na zgłoszenie i jego wersję; bez automatycznego backfillu.
- Trwały UUID analizy, blokady PostgreSQL, dzierżawa 120 sekund i jeden odbiór na
  przebieg harmonogramu. Kolejka przetrwa restart backendu i n8n.
- Ponowne żądanie z tym samym ID korzysta z istniejącego wyniku. Nie ma ponowień SDK.
  Awaria między oznaczeniem `analyzing` a rezerwacją analizy skutkuje ostrożną
  eskalacją, nawet jeśli dostawca faktycznie nie dostał żądania.
- Timeout lub niepewny wynik zachowuje rezerwację kosztu. Nowy worker nie próbuje
  ponownie płatnego API. Rozliczenie niepewnej analizy weryfikuje operator.
- Wygaśnięcie dzierżawy pozwala odebrać zadanie ponownie. Stary token dzierżawy
  daje 409; zakończenie tego samego zadania jest idempotentne.
- Ręczna korekta zmienia wersję zgłoszenia i wygrywa z trwającą automatyzacją.
  Zmiana promptu, zespołów lub źródeł blokuje automatyczne zastosowanie starego wyniku.
- Brak pewności, źródeł, aktywnych zespołów, budżetu albo kategoria security/access
  kieruje do konsultanta. Fallback to aktywny Service Desk L1, jeśli brak przydziału.
- n8n nie zapisuje pełnych danych wykonania sukcesów ani błędów; trwała historia
  decyzji i bezpieczne błędy są w backendzie. Węzły nie otrzymują treści
  zgłoszeń, promptów ani klucza API, tylko identyfikatory, dzierżawę i stan decyzji.

Dashboard i backend pozostają na loopback. `host.docker.internal` umożliwia dostęp
kontenera Docker Desktop do hosta. Wyjątek middleware obejmuje wyłącznie
`/desk/api/automation/*` i wymaga tokenu minimum 32 znaki. Pozostałe API i dashboard
nie dopuszczają takiego dostępu. Inny host Linux wymaga odrębnej konfiguracji
sieciowej - ten etap testowano z istniejącym Docker Desktop na Windows.

Schematy odpowiadają istniejącym węzłom Schedule Trigger, HTTP Request i IF.
Publikacja korzysta z [oficjalnego CLI n8n](https://docs.n8n.io/deploy/host-n8n/configure-n8n/use-the-command-line.md).

## Wyniki weryfikacji, 18.12.2026

- Pełny zestaw: 86 testów, 85 zaliczonych, 1 pominięty test płatnego OpenAI.
- Prawdziwy harmonogram n8n: routing wielokategorialny i eskalacja, po jednej
  analizie regułami lokalnymi, koszt 0 USD, bez ręcznego wywołania analizy.
- Powtórzenie wysyłki i restart backendu: zachowane zgłoszenia i decyzje,
  bez dodatkowych analiz. KPI zwykłej bazy niezmienione.
- Testy Chrome: dashboard (w tym korekty kategorii, wsparcie i niezapisany formularz)
  oraz dotychczasowy Playground; bez wywołań płatnego API.
- Migracje i zgodność modelu Alembic sprawdzone w obu lokalnych bazach; kontenery zdrowe.
- Lokalnie opublikowano oba workflow i skonfigurowano niezależne poświadczenia.
  Zwykły backend ma wyłączone `automation_enabled` i `live_enabled`; harmonogram
  nie odbiera zadań do czasu jawnego włączenia automatyzacji w dashboardzie.
