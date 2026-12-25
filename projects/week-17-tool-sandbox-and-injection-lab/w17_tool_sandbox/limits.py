"""Run a named command with limits on time, output and open files.

This file is also a tiny launcher: `python limits.py SECONDS BYTES program args...` sets the
limits on itself and then becomes the program, so the limits apply from its first instruction.
"""

import math
import os
import resource
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass


@dataclass(frozen=True)
class Outcome:
    output: str
    status: str  # "ok", "failed" or "killed: time limit"


def _launch(seconds: int, output_bytes: int, program: list[str]) -> None:
    resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds))
    resource.setrlimit(resource.RLIMIT_FSIZE, (output_bytes, output_bytes))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform == "linux":  # macOS doesn't enforce this one
        memory = 512 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    os.execv(program[0], program)  # noqa: S606 - fixed program from the broker's own list


def run_limited(program: list[str], stdin: str, seconds: float, output_bytes: int) -> Outcome:
    launcher = [sys.executable, "-I", "-B", __file__]
    # CPU time is the backstop, so it ends a little after the wall clock we wait for below.
    limits = [str(math.ceil(seconds) + 1), str(output_bytes)]
    with tempfile.TemporaryDirectory() as empty, tempfile.TemporaryFile() as output:
        # Output goes to a file, so the kernel stops a flood instead of our memory filling up.
        process = subprocess.Popen(  # noqa: S603
            [*launcher, *limits, *program],
            stdin=subprocess.PIPE,
            stdout=output,
            stderr=subprocess.DEVNULL,
            cwd=empty,
            env={"LC_ALL": "C"},  # nothing inherited, so no secret from the broker's environment
            start_new_session=True,
        )
        status = "ok"
        try:
            process.communicate(stdin.encode(), timeout=seconds)
            if process.returncode == -signal.SIGXCPU:
                status = "killed: time limit"
            elif process.returncode:
                status = "failed"
        except subprocess.TimeoutExpired:
            status = "killed: time limit"
        finally:
            try:  # the whole group, so that children don't outlive the command
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            process.wait()
        output.seek(0)
        return Outcome(output.read(output_bytes).decode(errors="replace"), status)


if __name__ == "__main__":
    _launch(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3:])
