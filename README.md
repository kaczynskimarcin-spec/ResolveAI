# ResolveAI

Working in IT support, I kept seeing the same two questions. Can the person fix this themselves? If they can’t, who should pick it up?

I built ResolveAI so employees can describe the problem in their own words and skip the category dropdown.

## A day at Orion Works

For this walkthrough I used a fictional company with six IT teams. Of the 60 sample tickets, **52 are resolved and 8 are still open**.

![Resolved tickets for VPN, Wi-Fi, Outlook and hardware issues, with the teams that handled them](docs/screenshots/resolved.png)

## What happens after you hit Send?

| “My VPN won’t connect from home.” | “I got a suspicious email with an invoice link.” |
| --- | --- |
| [![Ticket 52 closed after the employee confirmed the VPN fix](docs/screenshots/vpn.png)](docs/screenshots/vpn.png) | [![High-priority ticket assigned to Security Operations](docs/screenshots/security.png)](docs/screenshots/security.png) |
| The portal showed three steps from the knowledge base. The ticket closed when I clicked “Działa” (“It works”). | The desk flagged the email as high priority and routed it to Security Operations. The reply stayed in draft for an agent to review. |

Both examples ran on local rules. OpenAI is optional. The model can suggest a reply, but only a person can send it.

## What’s still open?

Two of the eight open tickets were escalated. The queue shows who’s handling them. The SLA report tracks the first reply and the resolution separately.

| IT desk | Response and resolution deadlines |
| --- | --- |
| [![Eight open tickets, including two escalations](docs/screenshots/desk.png)](docs/screenshots/desk.png) | [![SLA report for ten tracked tickets](docs/screenshots/sla.png)](docs/screenshots/sla.png) |

## Run locally

**Python 3.13 · FastAPI · PostgreSQL · SQLAlchemy**

Create a virtual environment and configure [`.env`](docs/reference.md#przygotowanie-bazy-backendu) using [`.env.example`](https://github.com/kaczynskimarcin-spec/ResolveAI/blob/main/.env.example). Start Docker, then run these commands from the project root.

```sh
python -m pip install -r requirements.txt
docker compose up -d --wait postgres
python -m scripts.init_database
python -m scripts.start
```

Open the [employee portal](http://127.0.0.1:8001/portal) or the [IT desk](http://127.0.0.1:8001/desk). The local demo runs without login or an API key. Keep it on localhost.

[Polish guide and tests](docs/guide-pl.md) · [Architecture](docs/architecture.md) · [Evaluation results](docs/validation-report.md)
