"""The statistics, written out: intervals, agreement and a correction for judge mistakes."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import NormalDist

import numpy as np


@dataclass(frozen=True)
class Interval:
    estimate: float
    low: float
    high: float


def wilson(successes: int, n: int, alpha: float = 0.05) -> Interval:
    """Wilson score interval for a share. It behaves well near 0% and 100%."""
    if n <= 0 or not 0 <= successes <= n:
        raise ValueError("wilson needs 0 <= successes <= n and n > 0")
    z = NormalDist().inv_cdf(1 - alpha / 2)
    p = successes / n
    scale = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / scale
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / scale
    return Interval(p, max(0.0, centre - half), min(1.0, centre + half))


def paired_bootstrap(
    differences: np.ndarray,
    strata: Sequence[str] | None = None,
    alpha: float = 0.05,
    resamples: int = 2000,
    seed: int = 0,
) -> Interval:
    """Percentile bootstrap for the mean of per-case differences.

    It redraws cases, not runs. With strata, each stratum keeps its own size in every redraw.
    """
    if len(differences) == 0:
        raise ValueError("bootstrap needs at least one case")
    rng = np.random.default_rng(seed)
    labels = np.array(strata if strata is not None else ["all"] * len(differences))
    totals = np.zeros(resamples)
    for label in dict.fromkeys(labels.tolist()):
        group = differences[labels == label]
        picks = rng.integers(0, len(group), size=(resamples, len(group)))
        totals += group[picks].sum(axis=1)
    low, high = np.quantile(totals / len(differences), [alpha / 2, 1 - alpha / 2])
    return Interval(float(differences.mean()), float(low), float(high))


@dataclass(frozen=True)
class Confusion:
    """Judge against human. "Positive" means that the answer is acceptable."""

    tp: int
    fp: int
    fn: int
    tn: int

    @classmethod
    def count(cls, human: Sequence[bool], judge: Sequence[bool]) -> "Confusion":
        pairs = list(zip(human, judge, strict=True))
        return cls(
            tp=pairs.count((True, True)),
            fp=pairs.count((False, True)),
            fn=pairs.count((True, False)),
            tn=pairs.count((False, False)),
        )

    @property
    def n(self) -> int:
        return self.tp + self.fp + self.fn + self.tn

    @property
    def agreement(self) -> float:
        return (self.tp + self.tn) / self.n

    @property
    def sensitivity(self) -> float:
        return self.tp / (self.tp + self.fn)

    @property
    def specificity(self) -> float:
        return self.tn / (self.tn + self.fp)

    @property
    def kappa(self) -> float:
        """Agreement beyond what two raters would reach by chance (Cohen's kappa)."""
        both_yes = (self.tp + self.fp) * (self.tp + self.fn)
        both_no = (self.fn + self.tn) * (self.fp + self.tn)
        chance = (both_yes + both_no) / self.n**2
        return 1.0 if chance == 1 else (self.agreement - chance) / (1 - chance)


def corrected_rate(judge_rate: float, sensitivity: float, specificity: float) -> float:
    """Rogan-Gladen: undo known judge errors to estimate the true share of good answers."""
    informedness = sensitivity + specificity - 1
    if informedness <= 0:
        raise ValueError("this judge is no better than chance, so nothing can be corrected")
    return min(1.0, max(0.0, (judge_rate + specificity - 1) / informedness))


def corrected_interval(
    judged: Sequence[bool], calibration: Confusion, resamples: int = 4000, seed: int = 0
) -> Interval:
    """Carry both kinds of doubt: few judged answers and few human labels."""
    rng = np.random.default_rng(seed)
    c = calibration
    rates = rng.binomial(len(judged), float(np.mean(judged)), resamples) / len(judged)
    sens = rng.binomial(c.tp + c.fn, c.sensitivity, resamples) / (c.tp + c.fn)
    spec = rng.binomial(c.tn + c.fp, c.specificity, resamples) / (c.tn + c.fp)
    useful = sens + spec > 1
    values = np.clip((rates + spec - 1)[useful] / (sens + spec - 1)[useful], 0, 1)
    low, high = np.quantile(values, [0.025, 0.975])
    point = corrected_rate(float(np.mean(judged)), c.sensitivity, c.specificity)
    return Interval(point, float(low), float(high))
