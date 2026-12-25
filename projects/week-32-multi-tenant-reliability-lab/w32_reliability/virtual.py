"""An asyncio loop whose clock jumps. Ordinary async code runs unchanged and never waits.

When every task is waiting for a timer, a normal loop sleeps until the next one is due. This one
moves its clock there instead. Two minutes of traffic take under a second and repeat exactly.
"""

import asyncio
import selectors
from collections.abc import Coroutine
from typing import Any


class _JumpingSelector(selectors.DefaultSelector):
    loop: "VirtualLoop"

    def select(self, timeout: float | None = None) -> list[Any]:
        ready = super().select(0)
        if not ready:
            if timeout is None:
                raise RuntimeError("deadlock: nothing is running and no timer is set")
            self.loop.now += max(0.0, timeout)
        return ready


class VirtualLoop(asyncio.SelectorEventLoop):
    def __init__(self) -> None:
        self.now = 0.0
        selector = _JumpingSelector()
        selector.loop = self
        super().__init__(selector)
        # asyncio treats timers this close together as due at once. Fixed, so that every computer
        # groups them the same way.
        self._clock_resolution = 1e-9

    def time(self) -> float:
        return self.now


def run_virtual[T](main: Coroutine[Any, Any, T]) -> T:
    with asyncio.Runner(loop_factory=VirtualLoop) as runner:
        return runner.run(main)


def now() -> float:
    return asyncio.get_running_loop().time()
