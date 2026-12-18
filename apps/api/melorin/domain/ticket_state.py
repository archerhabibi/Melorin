"""Support-ticket lifecycle: a closed ticket is final.

``open`` and ``answered`` move back and forth as the conversation goes on. ``closed`` ends the ticket for good: nobody (customer,
staff, bot) can re-open it, answer it or change what the customer sees. A customer with a new question files a new ticket.
Pure functions, no imports from the rest of the project; the service layer turns a refusal into an HTTP error.
"""

OPEN = "open"
ANSWERED = "answered"
CLOSED = "closed"
STATUSES = (OPEN, ANSWERED, CLOSED)


def is_closed(status: str) -> bool:
    return status == CLOSED


def can_transition(current: str, new: str) -> bool:
    """``closed`` is terminal (staying closed is a no-op, so it is allowed); every other move between known statuses is fine."""
    if new not in STATUSES:
        return False
    return current != CLOSED or new == CLOSED


def accepts_messages(status: str, *, internal: bool = False) -> bool:
    """A closed ticket takes no conversation. Staff may still file an internal note (it never reaches the customer)."""
    return status != CLOSED or internal
