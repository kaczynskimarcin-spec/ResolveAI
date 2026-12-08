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

## Pliki

- `app/__init__.py`: pusty plik oznaczający pakiet Pythona.
- `app/main.py`: aplikacja FastAPI i funkcje obsługujące `GET /health`, `GET /tickets` oraz `POST /tickets`.
- `app/schemas.py`: modele `TicketCreate` i `Ticket` oraz reguły walidacji danych zgłoszenia.
- `app/storage.py`: lista zgłoszeń i licznik ID przechowywane w pamięci procesu.
- `requirements.txt`: wersje bibliotek potrzebnych do uruchomienia aplikacji.
- `.gitignore`: pliki i katalogi pomijane przez Git.
- `README.md`: instrukcja przygotowania, uruchomienia i sprawdzenia projektu.

Endpoint potwierdza działanie API; nie sprawdza jeszcze żadnych usług zewnętrznych.
