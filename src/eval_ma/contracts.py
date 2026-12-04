"""Contratos públicos de la API. Las extensiones del proveedor se preservan en el archivo."""
from typing import Annotated, Any, Literal
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator

Mode = Literal["historical", "production", "regression"]
Amount = Annotated[FiniteFloat, Field(ge=0)]
Count = Annotated[int, Field(ge=0, strict=True)]
Identifier = Annotated[str, Field(min_length=1, max_length=256)]
Metric = Literal["retrieval", "trajectory", "causal", "task", "tools", "policy", "judge", "handoffs", "grounding"]


class Usage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    origin: Literal["application", "evaluator"] = "application"
    call_id: Identifier
    kind: Literal["leaf", "aggregate"] = "leaf"
    input_tokens: Count | None = None
    output_tokens: Count | None = None
    cached_input_tokens: Count | None = None
    reasoning_tokens: Count | None = None
    cost_usd: Amount | None = None
    cost_basis: Literal["measured", "estimated"] | None = None

    @model_validator(mode="after")
    def cost_pair(self):
        if (self.cost_usd is None) != (self.cost_basis is None):
            raise ValueError("Indique el importe y su procedencia juntos")
        return self


class Span(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)
    span_id: Identifier
    parent_span_id: Identifier | None = None
    trace_id: Identifier
    agent_id: Identifier | None = None
    kind: str
    duration_ms: Amount | None = None
    status: Literal["ok","error","unknown"] = "unknown"
    links: list[dict[str,str]] = Field(default_factory=list)
    attributes: dict[str,Any] = Field(default_factory=dict)


class Evidence(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)
    schema_version: Literal[1]
    run_id: Identifier
    conversation_id: Identifier | None = None
    agent_id: Identifier | None = None
    trace_id: Identifier | None = None
    model: str | None = None
    prompt_version: str | None = None
    instructions: str | None = None
    dataset_version: Identifier | None = None
    case_id: Identifier | None = None
    contexts: list[Any] | None = None
    response: str | None = None
    messages: list[dict[str,Any]] | None = None
    events: list[dict[str,Any]] | None = None
    trace_complete: bool = False
    otlp: dict[str,Any] | None = None
    spans: list[Span] = Field(default_factory=list)
    application_version: Identifier | None = None
    duration_ms: Amount | None = None
    # Completo significa que la fuente contabilizó todas las llamadas de la ejecución.
    usage_complete: bool = False
    usage: list[Usage] = Field(default_factory=list)
    task_verified: bool | None = None
    critical_incident: bool | None = None
    tool_calls_complete: bool = False
    tool_calls: list[dict[str, Any]] | None = None


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    metrics: tuple[Metric, ...] = ("grounding", "retrieval", "trajectory", "causal", "task", "tools", "policy")
    prohibited_tools: tuple[Identifier, ...] | None = None
    revision: Identifier = "baseline-v1"
    # expected_path, handoff_edges, agent_slugs y max_handoffs los aporta la carpeta del equipo (bundles.Team).
    references: dict[Literal["reference_context_ids","reference_messages","valid_paths",
                             "expected_path","handoff_edges","agent_slugs","max_handoffs"], Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def unique_metrics(self):
        if not self.metrics or len(set(self.metrics)) != len(self.metrics):
            raise ValueError("Seleccione métricas únicas")
        return self


class RunItem(BaseModel):
    id: int
    # Organización dueña: la vista de plataforma mezcla varias y necesita distinguirlas.
    tenant: str
    run_id: str
    mode: Mode
    agent_id: str | None
    application_version: str | None
    recorded_at: str
    duration_ms: float | None
    task_verified: bool | None
    critical_incident: bool | None
    sha256: str


class Result(BaseModel):
    metric: str
    version: str
    state: Literal["scored","missing_evidence","not_applicable","abstained","evaluation_error"]
    score: float | None
    reason: str


class Job(BaseModel):
    id: int
    status: Literal["queued","running","done","error"]
    profile_hash: str
    config: dict[str, Any]
    results: list[Result]
    evaluator_usage: dict[str, Any] | None


class Detail(BaseModel):
    run: RunItem
    evidence: dict[str, Any]
    jobs: list[Job]
    consumption: dict[str, Any]


class Page(BaseModel):
    items: list[RunItem]
    next_cursor: int | None


class Receipt(BaseModel):
    id: int
    sha256: str
    job_id: int | None
    sampling: str


class VersionCounts(BaseModel):
    version: str | None
    total: int
    resolved: int
    verified: int
    critical: int
    safety_reviewed: int


class MetricAggregate(BaseModel):
    # Sólo lo puntuado: un estado sin puntuación no entra ni en la media ni en el denominador.
    scored: int
    mean: float | None


class AgentCounts(BaseModel):
    agent_id: str | None
    total: int
    metrics: dict[str, MetricAggregate]


class DailyCounts(BaseModel):
    day: str
    total: int
    metrics: dict[str, MetricAggregate]


class Summary(BaseModel):
    total: int
    evaluated: int
    resolved: int
    verified: int
    critical: int
    safety_reviewed: int
    latency_count: int
    p50_ms: float | None
    p95_ms: float | None
    cost_known: int
    cost_usd: float | None
    cost_per_resolved_usd: float | None
    estimated_cost_runs: int
    verdict_states: dict[str,int]
    by_version: list[VersionCounts]
    # Media por métrica de la evaluación más reciente de cada ejecución.
    metrics: dict[str, MetricAggregate]
    by_agent: list[AgentCounts]
    # Por día UTC de recepción, en orden.
    daily: list[DailyCounts]


# -- regresión pedida por la API (contracts/03) ---------------------------------

# El slug es el nombre de la carpeta (contracts/01): sin separadores, nunca sale de tenants/<org>/.
Slug = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,99}$")]
Tag = Annotated[str, Field(pattern=r"^[A-Za-z0-9._-]{1,100}$")]


class RegressionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["agent", "team"]
    slug: Slug
    tag: Tag
    # Corrida de la versión anterior con la que comparar; de la misma organización.
    baseline: int | None = Field(None, ge=1)
    # La configuración que se exportó al pedirla. La carpeta se reescribe con cada
    # versión: si al ejecutar ya es otra, la corrida termina en error en vez de
    # puntuar otra versión con esta etiqueta.
    config_hash: str | None = Field(None, pattern=r"^sha256:[0-9a-f]{64}$")


class GateFailure(BaseModel):
    case_id: str
    metric: str
    score: float | None
    threshold: float | None
    reason: str


class MetricChange(BaseModel):
    baseline: float
    candidate: float
    delta: float


class Comparison(BaseModel):
    baseline: int
    baseline_config_hash: str | None
    # Sólo se compara el mismo agente, con el mismo perfil, sobre los casos que no cambiaron.
    comparable: bool
    reason: str | None
    cases: int
    metrics: dict[str, MetricChange]
    worse: list[str]


class RegressionOutcome(BaseModel):
    # worse: alguna métrica cae frente a la referencia; failed: algún caso no pasa su umbral.
    verdict: Literal["passed", "failed", "worse"]
    failures: list[GateFailure]
    metrics: dict[str, MetricAggregate]
    comparison: Comparison | None


class Regression(BaseModel):
    id: int
    kind: Literal["agent", "team"]
    slug: str
    tag: str
    baseline: int | None
    status: Literal["queued", "running", "scoring", "done", "error"]
    created: str
    updated: str
    target_id: str | None
    config_hash: str | None
    outcome: RegressionOutcome | None
    error: str | None


# -- etiquetas humanas -----------------------------------------------------------

class LabelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_ids: list[Identifier] = Field(min_length=1, max_length=200)
    task_verified: bool


class LabelReceipt(BaseModel):
    labeled: list[str]
    unknown: list[str]
