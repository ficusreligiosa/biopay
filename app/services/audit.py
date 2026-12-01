import json
from flask import request, has_request_context
from flask_login import current_user
from ..extensions import db
from ..models import AuditLog


def log(action, entity_type, entity_id=None, details=None, user_id=None):
    """Add an audit row to the current session (caller commits, so it shares the caller's transaction)."""
    if user_id is None and has_request_context() and getattr(current_user, "is_authenticated", False):
        user_id = current_user.id
    ip = request.remote_addr if has_request_context() else None
    if isinstance(details, (dict, list)):
        details = json.dumps(details, default=str)
    db.session.add(AuditLog(user_id=user_id, action=action, entity_type=entity_type,
                            entity_id=str(entity_id) if entity_id is not None else None,
                            details=details, ip_address=ip))
