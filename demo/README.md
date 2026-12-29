# Przykładowe dane

Zestaw opisuje wymyśloną firmę Orion Works. Osoby, zdarzenia, procedury i czasy nie dotyczą żadnej rzeczywistej firmy.

## Zawartość

- 6 zespołów: Service Desk L1, IAM, Network Operations, Digital Workplace, Business Applications, Security Operations.
- 20 artykułów: hasła i MFA, uprawnienia, VPN/LAN/Wi-Fi/DNS, sprzęt i druk, ERP, Outlook/Teams, phishing, ransomware, utracony sprzęt, zasady triage.
- 50 zgłoszeń: 20 nowych, 20 w obsłudze, 10 rozwiązanych, w tym literówki, angielski, awarie całych oddziałów i niejasne opisy.
- Jedno dodatkowe zgłoszenie po terminie SLA.

| Wzorcowa kategoria | Liczba |
| --- | ---: |
| access | 10 |
| network | 9 |
| hardware | 9 |
| software | 10 |
| security | 8 |
| other | 4 |

Statusy, przydziały i czasy pracy początkowej kolejki są ułożone ręcznie, nie są wynikami AI.
Raporty liczone z tych danych, także oszczędności, pokazują działanie pomiaru, a nie wyniki firmy.

## Pliki

- `catalog.json`: zespoły, artykuły, tytuły i opisy zgłoszeń.
- `expected.json`: ręcznie opracowane wzorce do ewaluacji. **Nie dołączaj ich do promptu ani indeksu.** Importer ich nie zapisuje.
- `runtime/`: lokalna, ignorowana przez Git mapa kluczy na ID w bazie.

## Baza

`scripts.start` tworzy bazę `resolveai_demo_v2`. Ponowne uruchomienie zachowuje ID i edycje, niczego nie usuwa
i odmawia zmiany bazy, której nie założyło. Zwykła baza backendu pozostaje oddzielna.
Nowa wersja zestawu dostaje nową bazę; bazy z poprzednich wersji pozostają nienaruszone.

Świeża kopia obok istniejącej (dozwolony prefiks `resolveai_demo_`):

```powershell
.\.venv\Scripts\python.exe -m scripts.start --database resolveai_demo_local --port 8002
```

Bez opcji `--ai` płatne AI jest zablokowane na serwerze: próba włączenia go lub podniesienia budżetu zwraca 403,
a proces dostaje pusty `OPENAI_API_KEY`.
