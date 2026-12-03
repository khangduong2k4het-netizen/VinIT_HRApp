"""Write one row to the append-only audit log (``app_private.audit_events``).

Call it inside the same transaction as the change it records, so both commit or roll back together. Never put
secrets, passwords, tokens or candidate CV text in ``metadata``.
"""

import json
from typing import Any

from sqlalchemy import text

_INSERT = text("""
    INSERT INTO app_private.audit_events
        (actor_user_id, action_type, object_type, object_id, position_id, outcome, metadata)
    VALUES (:actor, :action, :object_type, :object_id, :position_id, :outcome, CAST(:metadata AS jsonb))
""")


def record(
    db,
    action: str,
    object_type: str,
    *,
    actor: Any = None,
    object_id: Any = None,
    position_id: Any = None,
    outcome: str = "SUCCESS",
    metadata: dict | None = None,
) -> None:
    """``actor`` is the acting user's id (``None`` for anonymous or system actions)."""
    db.execute(
        _INSERT,
        {
            "actor": None if actor is None else str(actor),
            "action": action,
            "object_type": object_type,
            "object_id": None if object_id is None else str(object_id),
            "position_id": None if position_id is None else str(position_id),
            "outcome": outcome,
            "metadata": None if metadata is None else json.dumps(metadata),
        },
    )
