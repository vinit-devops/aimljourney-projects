"""Score each policy on the same documents, against the invoice the vendor really issued."""

from dataclasses import dataclass

from .contracts import FIELDS, Case, Extraction, Reading, load_cases
from .render import Document, Invoice, add_noise, build, draw, lay_out, make_invoice
from .router import VERIFY_ABOVE, Policy, extract, read_image

# Example numbers for comparing policies, not anybody's current price list.
USD_PER_MILLION_TOKENS = 3.0
USD_PER_REVIEW = 0.60


@dataclass(frozen=True)
class Outcome:
    case: Case
    extraction: Extraction
    correct: dict[str, bool]

    @property
    def wrong_and_accepted(self) -> bool:
        return not self.extraction.needs_review and not all(self.correct.values())


@dataclass(frozen=True)
class Score:
    policy: Policy
    outcomes: tuple[Outcome, ...]

    @property
    def field_accuracy(self) -> float:
        marks = [ok for o in self.outcomes for ok in o.correct.values()]
        return sum(marks) / len(marks)

    def accuracy_of(self, field: str) -> float:
        return sum(o.correct[field] for o in self.outcomes) / len(self.outcomes)

    @property
    def reviews(self) -> int:
        return sum(o.extraction.needs_review for o in self.outcomes)

    @property
    def wrong_accepted(self) -> list[str]:
        return [o.case.id for o in self.outcomes if o.wrong_and_accepted]

    @property
    def model_cost(self) -> float:
        tokens = sum(o.extraction.input_tokens for o in self.outcomes)
        return tokens * USD_PER_MILLION_TOKENS / 1e6 / len(self.outcomes)

    @property
    def cost_with_review(self) -> float:
        return self.model_cost + self.reviews * USD_PER_REVIEW / len(self.outcomes)


def grade(reading: Reading, issued: Invoice) -> dict[str, bool]:
    truth = issued.truth()
    marks = {n: n in reading.fields and reading.fields[n].value == truth[n] for n in FIELDS}
    return marks | {"lines": tuple(reading.lines) == issued.lines}


class Bench:
    """Builds every document once and reads each image once, whichever policies are compared."""

    def __init__(self, cases: list[Case] | None = None) -> None:
        self.cases = cases or load_cases()
        built = {case.id: build(case) for case in self.cases}
        self.documents: dict[str, Document] = {k: d for k, (d, _) in built.items()}
        self.issued: dict[str, Invoice] = {k: i for k, (_, i) in built.items()}
        self._images: dict[str, Reading] = {}

    def _read(self, document: Document) -> Reading:
        if document.id not in self._images:
            self._images[document.id] = read_image(document)
        return self._images[document.id]

    def score(self, policy: Policy, verify_above: int = VERIFY_ABOVE) -> Score:
        outcomes: list[Outcome] = []
        for case in self.cases:
            result = extract(self.documents[case.id], policy, verify_above, self._read)
            outcomes.append(Outcome(case, result, grade(result.reading, self.issued[case.id])))
        return Score(policy, tuple(outcomes))


def noise_sweep(levels: list[float], repeats: int = 6) -> list[tuple[float, float, int, int]]:
    """For each noise level: field accuracy, documents sent to review, wrong ones accepted."""
    rows: list[tuple[float, float, int, int]] = []
    for level in levels:
        marks: list[bool] = []
        reviewed = accepted_wrong = 0
        for seed in range(repeats):
            issued = make_invoice(100 + seed, large=False)
            page = add_noise(draw(lay_out(issued, "rows")), level, seed)
            result = extract(Document(f"noise-{seed}", page, None))
            correct = list(grade(result.reading, issued).values())
            marks += correct
            reviewed += result.needs_review
            accepted_wrong += not result.needs_review and not all(correct)
        rows.append((level, sum(marks) / len(marks), reviewed, accepted_wrong))
    return rows
