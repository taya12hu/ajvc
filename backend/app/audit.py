from sqlalchemy.orm import Session

from .models import AuditLog


def log(db: Session, actor: str, action: str, entity: str, entity_id: int | None = None, **details) -> None:
    """Record one action. Caller commits."""
    db.add(AuditLog(actor=actor, action=action, entity=entity, entity_id=entity_id, details=details))
