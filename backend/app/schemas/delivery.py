from datetime import datetime

from pydantic import BaseModel, model_validator


class DeliveryPlanRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    project_id: str
    phases: list
    milestones: list
    wbs: list
    dependencies: list
    resources: list
    risks: list
    assumptions: list
    status: str
    created_at: datetime
    updated_at: datetime
    # B2-05 (P1-05 / P1-06 / P1-07): deterministic provenance envelope computed
    # from live project data at read time. Optional and backward compatible —
    # legacy rows simply omit it and the UI degrades to safe defaults.
    schedule_basis: dict | None = None
    deployment_basis: dict | None = None
    migration_basis: dict | None = None
    environment_basis: dict | None = None

    @model_validator(mode="after")
    def normalize_legacy_shape(self) -> "DeliveryPlanRead":
        """Normalize persisted rows to the frontend contract.

        Legacy / externally-written rows may store phases as
        {name, duration, objective} and milestones as {name, due, criteria},
        while the frontend (and delivery_planner output) expects
        {name, order, duration, description, deliverables} and
        {name, due_week, criteria}. Normalize so the UI never crashes on
        missing keys.
        """
        normalized_phases: list = []
        for index, phase in enumerate(self.phases or [], start=1):
            if not isinstance(phase, dict):
                normalized_phases.append(phase)
                continue
            item = dict(phase)
            item.setdefault("order", index)
            if not item.get("description"):
                item["description"] = item.get("objective") or ""
            item.setdefault("deliverables", [])
            normalized_phases.append(item)
        self.phases = normalized_phases

        normalized_milestones: list = []
        for milestone in self.milestones or []:
            if not isinstance(milestone, dict):
                normalized_milestones.append(milestone)
                continue
            item = dict(milestone)
            if not item.get("due_week"):
                item["due_week"] = item.get("due") or ""
            normalized_milestones.append(item)
        self.milestones = normalized_milestones
        return self


class DeliveryPlanUpdate(BaseModel):
    phases: list | None = None
    milestones: list | None = None
    wbs: list | None = None
    dependencies: list | None = None
    resources: list | None = None
    risks: list | None = None
    assumptions: list | None = None
    status: str | None = None


class DeliveryPlanResponse(BaseModel):
    plan: DeliveryPlanRead | None


class CostRoleItem(BaseModel):
    role: str
    days: float
    rate: float
    cost: float
    pct: float


class CostEstimateRead(BaseModel):
    currency: str
    total_effort_days: float
    roles: list[CostRoleItem]
    cost: dict[str, float]
    basis: str
    assumptions: list[str]


class DeliveryBoardStats(BaseModel):
    tasks: int
    total_days: float
    critical_days: float


class DeliveryBoardRead(BaseModel):
    phases: list
    milestones: list
    wbs_by_phase: dict[str, list]
    critical_path: list[str]
    stats: DeliveryBoardStats

