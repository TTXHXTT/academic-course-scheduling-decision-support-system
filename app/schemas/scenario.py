# Import Pydantic BaseModel, field_validator, and typing primitives for what-if scenario API validation and serialization.
from pydantic import BaseModel, field_validator
from typing import Optional, List, Dict, Any
from datetime import datetime


# Define the canonical set of supported what-if scenario transformations (FR-07) enforced during request validation.
VALID_SCENARIO_TYPES = [
    "add_section",
    "change_capacity",
    "change_modality",
    "demand_increase",
    "limit_sections",
]

# Map legacy or UI-friendly scenario type aliases to canonical names so API callers remain compatible.
TYPE_ALIASES = {
    "adjust_capacity": "change_capacity",
    "cancel_section": "limit_sections",
    "reduce_section": "limit_sections",
}


# Validate request payloads when creating a new non-destructive what-if scenario against a baseline analysis run (FR-07).
class ScenarioCreate(BaseModel):
    name: str
    description: Optional[str] = None
    baseline_analysis_id: int
    scenario_type: str
    parameters: Dict[str, Any]

    # Normalize supported scenario type aliases and reject unknown scenario types before running simulations.
    @field_validator("scenario_type")
    @classmethod
    def valid_type(cls, v):
        mapped = TYPE_ALIASES.get(v, v)
        if mapped not in VALID_SCENARIO_TYPES:
            raise ValueError(f"scenario_type must be one of: {VALID_SCENARIO_TYPES}")
        return mapped


# Serialize per-course baseline versus projected scenario metrics, deltas, and warnings for comparison tables (FR-08).
class ScenarioResultResponse(BaseModel):
    id: int
    course_id: str
    course_name: Optional[str]
    baseline_utilization_pct: Optional[float]
    scenario_utilization_pct: Optional[float]
    baseline_capacity: Optional[int]
    scenario_capacity: Optional[int]
    baseline_sections: Optional[int]
    scenario_sections: Optional[int]
    baseline_demand_trend: Optional[str]
    scenario_demand_trend: Optional[str]
    is_affected: bool
    baseline_value_json: Optional[str]
    scenario_value_json: Optional[str]
    changes_json: Optional[str]
    warnings_json: Optional[str]

    # Enable direct Pydantic serialization from SQLAlchemy ScenarioResult ORM instances.
    model_config = {"from_attributes": True}


# Serialize a Scenario header record together with its nested course-level comparison results.
class ScenarioResponse(BaseModel):
    id: int
    name: str
    description: Optional[str]
    baseline_analysis_id: int
    dataset_id: Optional[int]
    created_by_id: Optional[int]
    created_at: datetime
    scenario_type: str
    parameters_json: str
    status: str
    results: List[ScenarioResultResponse] = []

    # Enable direct Pydantic serialization from SQLAlchemy Scenario ORM instances.
    model_config = {"from_attributes": True}
