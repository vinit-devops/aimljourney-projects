"""A paged KV cache: fixed-size blocks handed out on demand, as in PagedAttention."""


class BlockAllocator:
    """Tracks which sequence owns which block.

    Pages remove the need for one contiguous reservation per sequence. The only waste left is
    the unused end of each sequence's last block.
    """

    def __init__(self, total: int, block_tokens: int) -> None:
        if total < 1 or block_tokens < 1:
            raise ValueError("the cache needs at least one block of at least one token")
        self.total = total
        self.block_tokens = block_tokens
        self._free = list(range(total - 1, -1, -1))
        self._owned: dict[int, list[int]] = {}
        self.peak_used = 0

    @property
    def used(self) -> int:
        return self.total - len(self._free)

    def blocks_for(self, tokens: int) -> int:
        return -(-tokens // self.block_tokens)

    def table(self, sequence: int) -> tuple[int, ...]:
        """The block table: logical position in the sequence to physical block number."""
        return tuple(self._owned.get(sequence, ()))

    def grow(self, sequence: int, tokens: int) -> bool:
        """Make room for `tokens` in total. All or nothing, so a failure changes no state."""
        owned = self._owned.get(sequence, [])
        missing = self.blocks_for(tokens) - len(owned)
        if missing > len(self._free):
            return False
        if missing > 0:
            taken = [self._free.pop() for _ in range(missing)]
            self._owned[sequence] = owned + taken
            self.peak_used = max(self.peak_used, self.used)
        return True

    def release(self, sequence: int) -> int:
        blocks = self._owned.pop(sequence, [])
        self._free.extend(reversed(blocks))
        return len(blocks)
