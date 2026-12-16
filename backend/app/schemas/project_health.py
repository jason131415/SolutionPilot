from pydantic import BaseModel


class HealthDimension(BaseModel):
    key: str
    label: str
    score: float
    weight: int
    detail: str
    status: str
    blocking: bool


class HealthGate(BaseModel):
    passed: bool
    blocked_by: list[str]


class ProjectHealthRead(BaseModel):
    score: int
    level: str
    gate: HealthGate
    dimensions: list[HealthDimension]
