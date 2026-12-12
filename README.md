# ResolveAI

Minimalne API ze sprawdzeniem działania oraz tworzeniem i odczytem zgłoszeń IT w pamięci.

Polecenia uruchamiaj w PowerShell, w katalogu projektu.

## Przygotowanie

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

`.venv` izoluje zależności projektu. Używamy jego interpretera bez aktywowania środowiska.

## Uruchomienie

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

`app.main:app` wskazuje obiekt `app` w pliku `app/main.py`.
`--reload` uruchamia serwer ponownie po zmianie kodu. Zatrzymanie: Ctrl+C.

## Sprawdzenie

W drugim terminalu:

```powershell
Invoke-WebRequest http://127.0.0.1:8000/health -UseBasicParsing | Select-Object StatusCode, Content
```

Oczekiwany wynik: HTTP 200 oraz `{"status":"ok"}`.
Dokumentacja interaktywna: http://127.0.0.1:8000/docs.

`GET http://127.0.0.1:8000/tickets` zwraca listę zgłoszeń, początkowo `[]`.
Zgłoszenia są przechowywane w liście `tickets` w `app/storage.py`.
Każdy proces serwera ma własną listę. Restart lub przeładowanie kodu usuwa dane.
`POST /tickets` przyjmuje dane zgodne z modelem `TicketCreate`, bez pola `id`.
Backend przydziela kolejny dodatni identyfikator, zapisuje zgłoszenie w pamięci
i zwraca model `Ticket` ze statusem HTTP 201. Pole `id` przesłane przez klienta
jest ignorowane.
Licznik jest chroniony blokadą dla równoczesnych żądań w jednym procesie.
Restart lub przeładowanie kodu resetuje zarówno licznik, jak i listę zgłoszeń.

## Lokalne usługi: PostgreSQL i n8n

Compose uruchamia tylko PostgreSQL i n8n. Backend nadal działa osobno i na tym
etapie nie jest połączony z bazą. Nie uruchamiamy Ollama; docelowa integracja
z OpenAI API będzie dodana w kolejnym etapie. Klucz API nie jest teraz potrzebny.

Obrazy mają przypięte wersje i digesty: `postgres:18.7-bookworm` oraz
`docker.n8n.io/n8nio/n8n:3.5.6`. Wersje zweryfikowano 12.12.2026 w
[oficjalnym wykazie obrazów PostgreSQL](https://hub.docker.com/_/postgres) i
[wydaniach n8n](https://github.com/n8n-io/n8n/releases/tag/n8n%403.5.6).
PostgreSQL 18 jest [wspierany przez n8n](https://docs.n8n.io/hosting/configuration/supported-databases-settings/).

Jeśli plik `.env` jeszcze nie istnieje, utwórz go z `.env.example` i ustaw
`POSTGRES_PASSWORD` oraz `N8N_ENCRYPTION_KEY` na dwie różne, losowe wartości.
Przykład generujący oba sekrety bez dodatkowych instalacji (nie nadpisuje `.env`):

```powershell
if (Test-Path .env) { throw 'Plik .env już istnieje.' }
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try {
    $secrets = 1..2 | ForEach-Object {
        $bytes = New-Object byte[] 32
        $rng.GetBytes($bytes)
        ([BitConverter]::ToString($bytes)).Replace('-', '').ToLowerInvariant()
    }
    @("POSTGRES_PASSWORD=$($secrets[0])", "N8N_ENCRYPTION_KEY=$($secrets[1])") |
        Set-Content -Encoding ascii .env
} finally {
    $rng.Dispose()
}
```

`.env` jest ignorowany przez Git. Zachowaj jego kopię w bezpiecznym miejscu:
klucz szyfrowania jest potrzebny do odczytu poświadczeń zapisanych w n8n.
Zmiana hasła w `.env` nie zmienia hasła już zainicjalizowanej bazy PostgreSQL.

```powershell
docker compose config --quiet
docker compose up -d --wait --wait-timeout 180
docker compose ps
Invoke-WebRequest http://127.0.0.1:5678/healthz/readiness -UseBasicParsing |
    Select-Object StatusCode, Content
docker compose exec postgres psql -U n8n -d n8n -c 'SELECT version(), current_database();'
```

Obie usługi powinny mieć status `healthy`; endpoint gotowości zwraca HTTP 200
po połączeniu n8n z bazą i wykonaniu migracji.

- n8n: http://localhost:5678 — przy pierwszym wejściu utwórz lokalne konto właściciela.
- PostgreSQL: `127.0.0.1:5432`, baza i użytkownik `n8n`, hasło z `.env`.
  To baza n8n; baza backendu będzie przygotowana osobno w kolejnym etapie.

Oba opublikowane porty są przypisane wyłącznie do `127.0.0.1`.
n8n łączy się z bazą przez nazwę usługi `postgres` w sieci Compose i czeka
na jej gotowość. Strefa czasowa usług to `Europe/Warsaw`.
`N8N_SECURE_COOKIE=false` umożliwia lokalne logowanie przez HTTP.
W tym etapie nie konfigurujemy wykonywania kodu Python w n8n. Log startowy
może zgłaszać brak runnera Python oraz wycofywanie wewnętrznego trybu runnerów;
nie blokuje to edytora ani połączenia z bazą. Osobny runner pozostaje na etap,
w którym workflow będzie wymagał wykonywania kodu.

Dane są przechowywane w wolumenach `resolveai_postgres_data` (baza)
i `resolveai_n8n_data` (konfiguracja n8n). Przetrwają odtworzenie kontenerów
oraz `docker compose down`. Polecenie `docker compose down -v` usuwa je wraz z danymi.

```powershell
docker compose logs --tail 50 postgres n8n
docker compose stop
# Ponowne uruchomienie:
docker compose up -d --wait --wait-timeout 180
```

Jeśli bieżący PowerShell nie widzi `docker`, otwórz nowy terminal lub dodaj
do `PATH` tej sesji katalog istniejącej instalacji, np.:

```powershell
$env:Path = "$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin;$env:Path"
```

## Pliki

- `app/__init__.py`: pusty plik oznaczający pakiet Pythona.
- `app/main.py`: aplikacja FastAPI i funkcje obsługujące `GET /health`, `GET /tickets` oraz `POST /tickets`.
- `app/schemas.py`: modele `TicketCreate` i `Ticket` oraz reguły walidacji danych zgłoszenia.
- `app/storage.py`: lista zgłoszeń i licznik ID przechowywane w pamięci procesu.
- `requirements.txt`: wersje bibliotek potrzebnych do uruchomienia aplikacji.
- `docker-compose.yml`: lokalne usługi PostgreSQL i n8n z trwałymi wolumenami.
- `.env.example`: nazwy sekretów wymaganych przez Compose; wartości ustaw w `.env`.
- `.gitignore`: pliki i katalogi pomijane przez Git.
- `README.md`: instrukcja przygotowania, uruchomienia i sprawdzenia projektu.

Endpoint potwierdza działanie API; nie sprawdza jeszcze żadnych usług zewnętrznych.
