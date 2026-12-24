"""Three candidate architectures, described by the work each one does per question."""

from dataclasses import dataclass

from .contracts import Need, PatternName


@dataclass(frozen=True)
class Step:
    """One model call, with the tokens it reads and writes."""

    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class Pattern:
    name: PatternName
    title: str
    components: tuple[str, ...]
    retrieves: bool
    tool_calls: dict[Need, int]
    steps: dict[Need, tuple[Step, ...]]

    @property
    def cites_sources(self) -> bool:
        return self.retrieves


NEEDS: tuple[Need, ...] = ("general", "policy", "account", "multi_step")
NO_TOOLS: dict[Need, int] = dict.fromkeys(NEEDS, 0)


def _agent_steps(turns: int) -> tuple[Step, ...]:
    # Each turn resends the conversation so far, so input grows with every tool result.
    planning = [Step(input_tokens=900 + 700 * i, output_tokens=60) for i in range(turns - 1)]
    return (*planning, Step(input_tokens=900 + 700 * (turns - 1), output_tokens=180))


DIRECT = Pattern(
    name="direct",
    title="Managed model with a prompt",
    components=("Web app", "Model gateway", "Managed model"),
    retrieves=False,
    tool_calls=NO_TOOLS,
    steps=dict.fromkeys(NEEDS, (Step(input_tokens=400, output_tokens=180),)),
)

RAG = Pattern(
    name="rag",
    title="Retrieval, then one model call",
    components=("Web app", "Model gateway", "Managed model", "Policy index", "Ingestion job"),
    retrieves=True,
    tool_calls=NO_TOOLS,
    steps=dict.fromkeys(NEEDS, (Step(input_tokens=2200, output_tokens=180),)),
)

AGENT = Pattern(
    name="agent",
    title="Agent with read-only tools",
    components=(
        "Web app",
        "Model gateway",
        "Managed model",
        "Policy index",
        "Ingestion job",
        "Agent loop",
        "Order tools",
        "Run store",
    ),
    retrieves=True,
    tool_calls={"general": 0, "policy": 1, "account": 2, "multi_step": 4},
    steps={
        "general": _agent_steps(1),
        "policy": _agent_steps(2),
        "account": _agent_steps(3),
        "multi_step": _agent_steps(5),
    },
)

PATTERNS: tuple[Pattern, ...] = (DIRECT, RAG, AGENT)
