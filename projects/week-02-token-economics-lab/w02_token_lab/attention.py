"""A tiny causal transformer that counts its own arithmetic, with and without a KV cache.

The weights are random, so the text it produces is meaningless. The mechanism is the real one:
each new token's query is compared with the keys of every earlier token.
"""

from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

from .sampling import softmax

Array = NDArray[np.float64]


@dataclass
class KVCache:
    """Keys and values for every token read so far, one pair of arrays per layer."""

    keys: list[Array] = field(default_factory=list)
    values: list[Array] = field(default_factory=list)

    @property
    def length(self) -> int:
        return self.keys[0].shape[1] if self.keys else 0

    @property
    def numbers_stored(self) -> int:
        return sum(a.size for a in [*self.keys, *self.values])


@dataclass
class TinyTransformer:
    vocab: int = 300
    width: int = 32
    heads: int = 4
    layers: int = 2
    max_length: int = 512
    seed: int = 7
    multiplications: int = 0

    def __post_init__(self) -> None:
        if self.width % self.heads:
            raise ValueError("width must be divisible by heads")
        rng = np.random.default_rng(self.seed)

        def weights(rows: int, columns: int) -> Array:
            return rng.normal(0, 1 / np.sqrt(columns), (rows, columns))

        w = self.width
        self.embed = weights(self.vocab, w)
        self.position = weights(self.max_length, w)
        self.qkv = [[weights(w, w) for _ in range(3)] for _ in range(self.layers)]
        self.out = [weights(w, w) for _ in range(self.layers)]
        self.up = [weights(w, 4 * w) for _ in range(self.layers)]
        self.down = [weights(4 * w, w) for _ in range(self.layers)]

    def _dot(self, a: Array, b: Array) -> Array:
        """Matrix product that counts multiplications: rows x shared x columns, per head."""
        self.multiplications += a.size * b.shape[-1]
        return a @ b

    def _split(self, x: Array) -> Array:
        return x.reshape(len(x), self.heads, -1).transpose(1, 0, 2)

    def forward(self, ids: list[int], cache: KVCache | None = None) -> Array:
        """Return logits for the last token. With a cache, `ids` holds only the unread tokens."""
        if not ids:
            raise ValueError("nothing to read")
        start = cache.length if cache else 0
        end = start + len(ids)
        if end > self.max_length:
            raise ValueError(f"{end} tokens do not fit in a context of {self.max_length}")
        x = self.embed[ids] + self.position[start:end]
        for layer in range(self.layers):
            normal = (x - x.mean(-1, keepdims=True)) / (x.std(-1, keepdims=True) + 1e-6)
            q, k, v = (self._split(self._dot(normal, w)) for w in self.qkv[layer])
            if cache is not None:
                if len(cache.keys) > layer:
                    k = np.concatenate([cache.keys[layer], k], axis=1)
                    v = np.concatenate([cache.values[layer], v], axis=1)
                    cache.keys[layer], cache.values[layer] = k, v
                else:
                    cache.keys.append(k)
                    cache.values.append(v)
            scores = self._dot(q, k.transpose(0, 2, 1)) / np.sqrt(self.width // self.heads)
            # Causal mask: a token at position p may look at positions 0..p and no further.
            future = np.arange(end)[None, :] > np.arange(start, end)[:, None]
            attended = self._dot(softmax(np.where(future, -np.inf, scores)), v)
            x = x + self._dot(attended.transpose(1, 0, 2).reshape(len(ids), -1), self.out[layer])
            x = x + self._dot(np.maximum(self._dot(x, self.up[layer]), 0), self.down[layer])
        return self._dot(x[-1:], self.embed.T)[0]


@dataclass(frozen=True)
class Generation:
    tokens: list[int]
    logits: list[Array]
    prefill_multiplications: int
    decode_multiplications: int
    cache_numbers: int


def generate(model: TinyTransformer, prompt: list[int], count: int, use_cache: bool) -> Generation:
    """Pick the top token `count` times, rereading everything unless a cache is used."""
    if count < 1:
        raise ValueError("generate at least one token")
    cache = KVCache() if use_cache else None
    text, unread = list(prompt), list(prompt)
    logits: list[Array] = []
    model.multiplications = prefill = 0
    for step in range(count):
        logits.append(model.forward(unread if use_cache else text, cache))
        text.append(int(np.argmax(logits[-1])))
        unread = text[-1:]
        if step == 0:
            prefill = model.multiplications
    return Generation(
        text[len(prompt) :],
        logits,
        prefill,
        model.multiplications - prefill,
        cache.numbers_stored if cache else 0,
    )
