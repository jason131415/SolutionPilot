from pydantic import BaseModel


class AgentEvaluationRequest(BaseModel):
    fixture: str | None = None
    gold_requirements: list[str] | None = None
    gold_clarifications: list[str] | None = None
    gold_risks: list[str] | None = None


class MetricDetail(BaseModel):
    title: str
    in_gold: bool
    has_evidence: bool


class ClarificationDetail(BaseModel):
    title: str
    question: str
    relevant: bool


class FindingDetail(BaseModel):
    severity: str
    title: str
    hit_gold_risk: bool


class AgentEvaluationDetail(BaseModel):
    requirements: list[MetricDetail]
    clarifications: list[ClarificationDetail]
    review_findings: list[FindingDetail]


class AgentEvaluationRead(BaseModel):
    fixture: str | None
    isolated: bool = True
    gold_counts: dict
    metrics: dict
    detail: AgentEvaluationDetail
    runs: list[dict]
