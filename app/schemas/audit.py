# Import Pydantic BaseModel and datetime typing for serializing immutable audit log records.
from pydantic import BaseModel
from typing import Optional
from datetime import datetime


# Serialize AuditEvent ORM rows into read-only API responses for administrators reviewing system activity (Module I, AC-15).
class AuditEventResponse(BaseModel):
    id: int
    actor_id: Optional[int]
    actor_email: Optional[str]
    action: str
    entity_type: Optional[str]
    entity_id: Optional[int]
    detail: Optional[str]
    ip_address: Optional[str]
    timestamp: datetime
    status: str

    # Enable direct Pydantic serialization from SQLAlchemy AuditEvent ORM instances.
    model_config = {"from_attributes": True}
