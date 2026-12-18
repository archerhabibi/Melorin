"""tickets: ``closed`` is final - status CHECK, data clean-up and a database guard against re-opening.

The application refuses to re-open a closed ticket (409 ``TICKET_CLOSED``, ``domain/ticket_state.py``), takes a row lock while it
decides (``tickets.service.get_ticket_for_update``) and has an ORM guard. This revision adds the last line of defence, in the
database itself, so a script, a console session or a stale copy of the row cannot undo it either:

* any status outside open / answered / closed (there should be none) is put back to ``open`` before the CHECK is added;
* ``CHECK (status IN ('open', 'answered', 'closed'))``;
* a trigger that rejects ``UPDATE tickets SET status = <not closed>`` on a row that is closed.

The trigger is the same idea as the append-only guards of ``0001_initial_baseline`` (PostgreSQL function + trigger, SQLite trigger).
"""

from __future__ import annotations

from alembic import op

revision = "0003_tickets_closed_is_final"
down_revision = "0002_backup_runs_history"
branch_labels = None
depends_on = None

_CHECK = "ck_tickets_status_valid"
_FN = "tickets_closed_is_final"


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    op.execute("UPDATE tickets SET status = 'open' WHERE status NOT IN ('open', 'answered', 'closed')")
    with op.batch_alter_table("tickets") as batch:
        batch.create_check_constraint(op.f(_CHECK), "status IN ('open', 'answered', 'closed')")
    if dialect == "postgresql":
        op.execute(
            f"CREATE FUNCTION {_FN}() RETURNS trigger AS $$ BEGIN "
            "IF OLD.status = 'closed' AND NEW.status <> 'closed' THEN "
            "RAISE EXCEPTION 'ticket % is closed and cannot be re-opened', OLD.id USING ERRCODE = '23514'; "
            "END IF; RETURN NEW; END; $$ LANGUAGE plpgsql"
        )
        op.execute(f"CREATE TRIGGER {_FN} BEFORE UPDATE OF status ON tickets FOR EACH ROW EXECUTE FUNCTION {_FN}()")
    elif dialect == "sqlite":
        op.execute(
            f"CREATE TRIGGER {_FN} BEFORE UPDATE OF status ON tickets WHEN OLD.status = 'closed' AND NEW.status <> 'closed' "
            "BEGIN SELECT RAISE(ABORT, 'ticket is closed and cannot be re-opened'); END"
        )


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        op.execute(f"DROP TRIGGER IF EXISTS {_FN} ON tickets")
        op.execute(f"DROP FUNCTION IF EXISTS {_FN}()")
    elif dialect == "sqlite":
        op.execute(f"DROP TRIGGER IF EXISTS {_FN}")
    with op.batch_alter_table("tickets") as batch:
        batch.drop_constraint(op.f(_CHECK), type_="check")
