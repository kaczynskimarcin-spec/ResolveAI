from itertools import count
from threading import Lock

from app.schemas import Ticket

tickets: list[Ticket] = []

_ticket_ids = count(1)
_id_lock = Lock()


def next_ticket_id() -> int:
    with _id_lock:
        return next(_ticket_ids)
