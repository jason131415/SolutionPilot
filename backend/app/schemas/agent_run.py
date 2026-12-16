from datetime import datetime

from pydantic import BaseModel


class AgentRunRead(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    project_id: str
    agent_name: str
    task: str
    input_context: str
    output: str
    # B2-02 (P1-01): legacy compatibility field. For newly created LLM runs it
    # mirrors requested_model; historical rows carry mixed semantics. New
    # audit-grade fields are requested_model / actual_model.
    model: str
    requested_model: str | None
    actual_model: str | None
    prompt_version: str
    tokens_in: int
    tokens_out: int
    latency_ms: float
    status: str
    created_at: datetime
