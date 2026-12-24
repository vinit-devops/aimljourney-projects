"""Store weights in 8, 4 or fewer bits: small integers plus one scale for each block."""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from .model import Array, Weights


@dataclass(frozen=True)
class Quantized:
    packed: NDArray[np.uint8]
    scales: NDArray[np.float32]
    shape: tuple[int, int]
    bits: int
    block: int

    @property
    def bytes(self) -> int:
        return self.packed.nbytes + self.scales.nbytes


def pack(values: NDArray[np.uint8], bits: int) -> NDArray[np.uint8]:
    """Put several small integers in each byte. Without this, int4 saves nothing over int8."""
    every_bit = np.unpackbits(values[:, None], axis=1, bitorder="little")
    return np.packbits(every_bit[:, :bits], bitorder="little")


def unpack(packed: NDArray[np.uint8], bits: int, count: int) -> NDArray[np.uint8]:
    every_bit = np.unpackbits(packed, bitorder="little")[: count * bits].reshape(count, bits)
    return np.packbits(every_bit, axis=1, bitorder="little")[:, 0]


def quantize(matrix: Array, bits: int, block: int = 32) -> Quantized:
    """Symmetric rounding: each block of weights shares a scale set by its largest value."""
    if not 2 <= bits <= 8:
        raise ValueError("bits must be between 2 and 8")
    top = 2 ** (bits - 1) - 1
    flat = matrix.astype(np.float32).ravel()
    blocks = np.pad(flat, (0, -len(flat) % block)).reshape(-1, block)
    scales = np.abs(blocks).max(axis=1) / top
    scales[scales == 0] = 1  # An all-zero block rounds to zero at any scale.
    whole = np.clip(np.rint(blocks / scales[:, None]), -top, top).astype(np.int16)
    rows, columns = matrix.shape
    packed = pack((whole.ravel()[: len(flat)] + top).astype(np.uint8), bits)
    return Quantized(packed, scales, (rows, columns), bits, block)


def restore(q: Quantized) -> NDArray[np.float32]:
    count = q.shape[0] * q.shape[1]
    top = 2 ** (q.bits - 1) - 1
    whole = unpack(q.packed, q.bits, count).astype(np.float32) - top
    return (whole * np.repeat(q.scales, q.block)[:count]).reshape(q.shape)


def quantize_all(weights: Weights, bits: int, block: int = 32) -> dict[str, Quantized]:
    return {name: quantize(w, bits, block) for name, w in weights.items()}


def restore_all(layers: dict[str, Quantized]) -> Weights:
    return {name: restore(q) for name, q in layers.items()}


def as_tensors(layers: dict[str, Quantized]) -> dict[str, NDArray[np.generic]]:
    """Name the arrays that go in a checkpoint file."""
    out: dict[str, NDArray[np.generic]] = {}
    for name, q in layers.items():
        out[f"{name}.packed"] = q.packed
        out[f"{name}.scales"] = q.scales
    return out


def weight_gigabytes(parameters: float, bits: float) -> float:
    """Memory for weights alone. The KV cache and working memory come on top."""
    return parameters * bits / 8 / 1e9
