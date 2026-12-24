"""Two schedulers on the same simulated GPU: static batches and continuous batching.

Time only moves when a step finishes, so every run with the same seed is identical.
"""

from collections import deque
from dataclasses import dataclass, field

from .blocks import BlockAllocator
from .workload import Arrivals, Profile, Request

# Without chunking, whole prompts still share a step up to this size.
WHOLE_PROMPT_STEP = 4096


@dataclass
class Sequence:
    request: Request
    issued: float
    cached: int = 0
    token_times: list[float] = field(default_factory=list)
    preemptions: int = 0

    @property
    def needed(self) -> int:
        """Tokens that must be in the cache before the next token can be produced."""
        return self.request.prompt + len(self.token_times)

    @property
    def decoding(self) -> bool:
        return bool(self.token_times) and self.needed - self.cached == 1

    @property
    def done(self) -> bool:
        return len(self.token_times) == self.request.output


@dataclass(frozen=True)
class Run:
    finished: list[Sequence]
    rejected: list[Request]
    seconds: float
    preemptions: int
    peak_blocks: int


def simulate_continuous(
    requests: list[Request],
    profile: Profile,
    concurrency: int | None,
    chunk: int | None = 512,
) -> Run:
    """Re-plan the batch at every step.

    `chunk` is the token budget of a step. Decodes are served first and prompts fill the rest.
    With `chunk=None`, prompts run whole and every running answer waits for them.
    """
    if chunk is not None and chunk < 1:
        raise ValueError("chunk must be at least 1 token")
    arrivals = Arrivals(requests, concurrency)
    cache = BlockAllocator(profile.kv_blocks, profile.block_tokens)
    waiting: deque[Sequence] = deque()
    running: list[Sequence] = []  # oldest admission first
    finished: list[Sequence] = []
    rejected: list[Request] = []
    now = 0.0
    preemptions = 0

    while True:
        for issued, request in arrivals.take(now):
            if cache.blocks_for(request.prompt + request.output) > cache.total:
                # It could never finish, even alone. Refuse it instead of looping forever.
                rejected.append(request)
                arrivals.client_is_free(now)
            else:
                waiting.append(Sequence(request, issued))

        # Existing answers get memory first. If there is none, the newest admission loses its
        # blocks and will recompute them later. The oldest can always continue, so work ends.
        evicted = False
        for sequence in list(running):
            while sequence in running and not cache.grow(sequence.request.id, sequence.needed):
                victim = running.pop()
                cache.release(victim.request.id)
                victim.cached = 0
                victim.preemptions += 1
                preemptions += 1
                evicted = True
                waiting.appendleft(victim)

        # Admitting straight after an eviction would only hand the blocks back and forth.
        while waiting and not evicted and len(running) < profile.max_sequences:
            if not cache.grow(waiting[0].request.id, waiting[0].needed):
                break
            running.append(waiting.popleft())

        if not running:
            upcoming = arrivals.next_time()
            if upcoming is None:
                break
            now = max(now, upcoming)
            continue

        plan = _plan_step(running, chunk)
        decoding = sum(s.decoding for s, _ in plan)
        prefill = sum(tokens for s, tokens in plan if not s.decoding)
        now += profile.step_seconds(prefill, decoding)
        for sequence, tokens in plan:
            sequence.cached += tokens
            if sequence.cached == sequence.needed:
                sequence.token_times.append(now)
            if sequence.done:
                running.remove(sequence)
                cache.release(sequence.request.id)
                finished.append(sequence)
                arrivals.client_is_free(now)

    return Run(finished, rejected, now, preemptions, cache.peak_used)


def _plan_step(running: list[Sequence], chunk: int | None) -> list[tuple[Sequence, int]]:
    decodes = [(s, 1) for s in running if s.decoding]
    prompts = [s for s in running if not s.decoding]
    if chunk is None:
        whole: list[tuple[Sequence, int]] = []
        for sequence in prompts:
            size = sequence.needed - sequence.cached
            if whole and sum(t for _, t in whole) + size > WHOLE_PROMPT_STEP:
                break
            whole.append((sequence, size))
        return whole or decodes
    plan = decodes
    # At least one prompt token per step, or a full set of decodes would starve new requests.
    budget = max(chunk - len(decodes), 1)
    for sequence in prompts:
        size = min(sequence.needed - sequence.cached, budget)
        if size == 0:
            break
        plan.append((sequence, size))
        budget -= size
    return plan


def static_batch_size(profile: Profile, max_prompt: int, max_output: int) -> int:
    """How many sequences fit when each one reserves its worst case up front."""
    capacity = profile.kv_blocks * profile.block_tokens
    return min(capacity // (max_prompt + max_output), profile.max_sequences)


def simulate_static(
    requests: list[Request], profile: Profile, concurrency: int | None, batch_size: int
) -> Run:
    """Take a group, pad it to its longest member, and admit nobody until all have finished."""
    if batch_size < 1:
        raise ValueError("the worst-case reservation does not fit in memory even once")
    arrivals = Arrivals(requests, concurrency)
    waiting: deque[Sequence] = deque()
    finished: list[Sequence] = []
    now = 0.0
    while True:
        waiting.extend(Sequence(request, issued) for issued, request in arrivals.take(now))
        if not waiting:
            upcoming = arrivals.next_time()
            if upcoming is None:
                break
            now = max(now, upcoming)
            continue
        batch = [waiting.popleft() for _ in range(min(batch_size, len(waiting)))]
        padded_prompt = max(s.request.prompt for s in batch) * len(batch)
        for step in range(max(s.request.output for s in batch)):
            # Finished rows still occupy their slot, so each step costs the full batch.
            now += (
                profile.step_seconds(padded_prompt, 0)
                if step == 0
                else profile.step_seconds(0, len(batch))
            )
            for sequence in batch:
                if not sequence.done:
                    sequence.token_times.append(now)
                    if sequence.done:
                        finished.append(sequence)
                        arrivals.client_is_free(now)
    return Run(finished, [], now, 0, 0)
