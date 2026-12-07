# ResolveAI

Pierwszy etap: minimalne API ze sprawdzeniem działania.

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

## Pliki

- `app/__init__.py`: pusty plik oznaczający pakiet Pythona.
- `app/main.py`: aplikacja FastAPI i funkcja `health` obsługująca `GET /health`.
- `requirements.txt`: wersje bibliotek potrzebnych do uruchomienia aplikacji.
- `.gitignore`: pliki i katalogi pomijane przez Git.
- `README.md`: instrukcja przygotowania, uruchomienia i sprawdzenia projektu.

Endpoint potwierdza działanie API; nie sprawdza jeszcze żadnych usług zewnętrznych.
