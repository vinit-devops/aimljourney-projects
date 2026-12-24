"""Run a configuration over the dataset, tune on dev, report on test, compare case by case."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from statistics import fmean

from .answer import Writer, write_answer
from .dataset import Case, Dataset
from .grader import supported
from .metrics import all_found_at_k, ndcg_at_k, recall_at_k, reciprocal_rank
from .retrieve import GraphRetriever, Retriever, VectorRetriever, rank

REFUSAL_LEVELS = (0.0, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5)


@dataclass(frozen=True)
class Config:
    name: str
    graph_weight: float = 0.0
    refuse_below: float = 0.0
    k: int = 4
    writer: Writer = "copy"


@dataclass(frozen=True)
class Result:
    case: Case
    ranked: list[str]
    claims: list[str]  # empty means the system declined to answer
    grounded: list[bool]

    @property
    def correct(self) -> bool:
        """The expected answer appears in what was said, or a question with none was refused."""
        if self.case.answer is None:
            return not self.claims
        return any(self.case.answer.lower() in c.lower() for c in self.claims)


@dataclass(frozen=True)
class Summary:
    recall: float
    all_found: float
    mrr: float
    ndcg: float
    correct: float
    faithful: float | None
    answered_unanswerable: float


class Lab:
    def __init__(self, passages: dict[str, str]) -> None:
        self.passages = passages
        self.vectors = VectorRetriever(passages)

    def retriever(self, config: Config) -> Retriever:
        if config.graph_weight == 0:
            return self.vectors
        return GraphRetriever(self.passages, self.vectors, config.graph_weight)

    def run(self, config: Config, cases: Sequence[Case]) -> list[Result]:
        retriever = self.retriever(config)
        results: list[Result] = []
        for case in cases:
            ranked = rank(retriever.scores(case.question), len(self.passages))
            context = {i: self.passages[i] for i in ranked[: config.k]}
            confident = max(self.vectors.scores(case.question).values()) >= config.refuse_below
            claims = write_answer(case.question, context, config.writer) if confident else []
            grounded = [supported(c, context.values()) for c in claims]
            results.append(Result(case, ranked, claims, grounded))
        return results

    def tune(self, config: Config, cases: Sequence[Case]) -> Config:
        """Pick settings on dev cases only. Ties go to the smaller, simpler value."""
        weights = [0.2, 0.4, 0.6, 0.8] if config.graph_weight else [0.0]
        options = [
            replace(config, graph_weight=w, refuse_below=t) for w in weights for t in REFUSAL_LEVELS
        ]
        return max(options, key=lambda c: fmean(r.correct for r in self.run(c, cases)))


def summarize(results: Sequence[Result], k: int) -> Summary:
    """Retrieval metrics cover answerable cases. An unanswerable one has nothing to find."""
    answerable = [r for r in results if r.case.evidence]
    unanswerable = [r for r in results if not r.case.evidence]
    claims = [g for r in results for g in r.grounded]

    def mean(metric: Callable[[Sequence[str], Sequence[str], int], float]) -> float:
        return fmean(metric(r.ranked, r.case.evidence, k) for r in answerable)

    return Summary(
        recall=mean(recall_at_k),
        all_found=mean(all_found_at_k),
        mrr=fmean(reciprocal_rank(r.ranked, r.case.evidence) for r in answerable),
        ndcg=mean(ndcg_at_k),
        correct=fmean(r.correct for r in results),
        faithful=fmean(claims) if claims else None,
        answered_unanswerable=fmean(bool(r.claims) for r in unanswerable) if unanswerable else 0.0,
    )


def changed_cases(a: Sequence[Result], b: Sequence[Result]) -> tuple[list[str], list[str]]:
    """Ids that only b got right, then ids that only a got right. Same cases, same order."""
    pairs = list(zip(a, b, strict=True))
    if any(x.case.id != y.case.id for x, y in pairs):
        raise ValueError("compare runs over the same cases")
    gained = [y.case.id for x, y in pairs if y.correct and not x.correct]
    lost = [x.case.id for x, y in pairs if x.correct and not y.correct]
    return gained, lost


def diagnose(result: Result, k: int) -> str:
    """Name the first stage that failed, because each stage has a different fix."""
    if result.correct:
        return "correct"
    if result.case.answer is None:
        return "should have declined"
    if not result.claims:
        return "declined, but an answer exists"
    if set(result.case.evidence) - set(result.ranked[:k]):
        return "evidence not retrieved"
    return "evidence retrieved, wrong sentence quoted"


def compare(
    lab: Lab, dataset: Dataset, k: int, writer: Writer
) -> list[tuple[Config, list[Result]]]:
    """Tune each configuration on dev, then run it on test."""
    bases = [
        Config("vector", k=k, writer=writer),
        Config("vector+graph", graph_weight=0.5, k=k, writer=writer),
    ]
    tuned = [lab.tune(c, dataset.select("dev")) for c in bases]
    return [(c, lab.run(c, dataset.select("test"))) for c in tuned]
