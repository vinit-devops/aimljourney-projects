"""A two-layer text classifier with hand-written gradients, plus low-rank adapters (LoRA)."""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from .data import FEATURES, LABELS, Dataset

Array = NDArray[np.floating]
Weights = dict[str, Array]
LAYERS = ("hidden", "output")


def new_weights(classes: int = len(LABELS), width: int = 48, seed: int = 0) -> Weights:
    rng = np.random.default_rng(seed)
    return {
        "hidden": rng.normal(0, 1 / np.sqrt(width), (FEATURES, width)),
        "output": rng.normal(0, 1 / np.sqrt(width), (width, classes)),
    }


def logits(weights: Weights, x: Array) -> Array:
    return np.maximum(x @ weights["hidden"], 0) @ weights["output"]


def accuracy(weights: Weights, data: Dataset) -> float:
    return float((logits(weights, data.inputs).argmax(1) == data.labels).mean())


def gradients(weights: Weights, x: Array, labels: NDArray[np.int64]) -> tuple[float, Weights]:
    """Cross-entropy loss and its gradient for both weight matrices."""
    hidden = np.maximum(x @ weights["hidden"], 0)
    scores = hidden @ weights["output"]
    p = np.exp(scores - scores.max(1, keepdims=True))
    p /= p.sum(1, keepdims=True)
    rows = np.arange(len(labels))
    loss = float(-np.log(p[rows, labels] + 1e-12).mean())
    error = p.copy()
    error[rows, labels] -= 1
    error /= len(labels)
    back = (error @ weights["output"].T) * (hidden > 0)
    return loss, {"hidden": x.T @ back, "output": hidden.T @ error}


def adam(params: Weights, slope: Callable[[Weights], Weights], steps: int, rate: float) -> Weights:
    """Full-batch Adam. Returns new arrays and leaves `params` untouched."""
    now = {k: v.copy() for k, v in params.items()}
    mean = {k: np.zeros_like(v) for k, v in params.items()}
    square = {k: np.zeros_like(v) for k, v in params.items()}
    for step in range(1, steps + 1):
        for name, g in slope(now).items():
            mean[name] = 0.9 * mean[name] + 0.1 * g
            square[name] = 0.999 * square[name] + 0.001 * g * g
            corrected = np.sqrt(square[name] / (1 - 0.999**step)) + 1e-8
            now[name] = now[name] - rate * mean[name] / (1 - 0.9**step) / corrected
    return now


def train(weights: Weights, data: Dataset, steps: int = 60, rate: float = 0.02) -> Weights:
    x = data.inputs
    return adam(weights, lambda w: gradients(w, x, data.labels)[1], steps, rate)


@dataclass(frozen=True)
class Adapter:
    """For each layer, a tall matrix times a wide one, added to frozen weights."""

    parts: Weights
    scale: float

    @property
    def parameters(self) -> int:
        return sum(p.size for p in self.parts.values())


def new_adapter(base: Weights, rank: int, scale: float = 2.0, seed: int = 1) -> Adapter:
    if not 1 <= rank <= min(min(base[name].shape) for name in LAYERS):
        raise ValueError("rank must be between 1 and the smallest layer dimension")
    rng = np.random.default_rng(seed)
    parts: Weights = {}
    for name in LAYERS:
        rows, columns = base[name].shape
        parts[f"{name}.down"] = rng.normal(0, 1 / np.sqrt(rows), (rows, rank))
        # Starting at zero means the adapted model begins exactly equal to the base.
        parts[f"{name}.up"] = np.zeros((rank, columns))
    return Adapter(parts, scale)


def merge(base: Weights, adapter: Adapter) -> Weights:
    return {
        name: base[name]
        + adapter.scale * adapter.parts[f"{name}.down"] @ adapter.parts[f"{name}.up"]
        for name in LAYERS
    }


def adapted_logits(base: Weights, adapter: Adapter, x: Array) -> Array:
    """Run the adapter beside the frozen layers, as a server does to swap adapters per request."""

    def layer(name: str, value: Array) -> Array:
        side = value @ adapter.parts[f"{name}.down"] @ adapter.parts[f"{name}.up"]
        return value @ base[name] + adapter.scale * side

    return layer("output", np.maximum(layer("hidden", x), 0))


def train_adapter(
    base: Weights, data: Dataset, rank: int, steps: int = 60, rate: float = 0.02
) -> Adapter:
    """Learn only the adapter. The chain rule turns a full gradient into two small ones."""
    start = new_adapter(base, rank)
    x = data.inputs

    def slope(parts: Weights) -> Weights:
        _, full = gradients(merge(base, Adapter(parts, start.scale)), x, data.labels)
        small: Weights = {}
        for name in LAYERS:
            small[f"{name}.down"] = start.scale * full[name] @ parts[f"{name}.up"].T
            small[f"{name}.up"] = start.scale * parts[f"{name}.down"].T @ full[name]
        return small

    return Adapter(adam(start.parts, slope, steps, rate), start.scale)
