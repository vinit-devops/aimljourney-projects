"""Wrong on purpose: sorts by priority and runs jobs that have not arrived yet."""


def schedule(jobs: list[tuple[str, int, int, int]]) -> list[str]:
    return [job[0] for job in sorted(jobs, key=lambda j: (-j[1], j[2], j[0]))]
