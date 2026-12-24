"""Which combination of node management and device management is possible, as dated data."""

from dataclasses import dataclass

from .cluster import FIXTURES, Compute, Devices, Strict


class Row(Strict):
    compute: Compute
    devices: Devices
    minimum_kubernetes: str | None
    you_install: list[str]
    limits: list[str]
    source: str


class Matrix(Strict):
    snapshot: str
    note: str
    rows: list[Row]


@dataclass(frozen=True)
class Verdict:
    row: Row
    allowed: bool


def load_matrix() -> Matrix:
    return Matrix.model_validate_json((FIXTURES / "capabilities.json").read_text())


def version_key(version: str) -> tuple[int, int]:
    """Compare as numbers: as text, 1.9 would sort after 1.36."""
    major, _, minor = version.partition(".")
    if not (major.isdigit() and minor.isdigit()):
        raise ValueError(f"not a Kubernetes minor version: {version!r}")
    return int(major), int(minor)


def judge(matrix: Matrix, kubernetes: str) -> list[Verdict]:
    have = version_key(kubernetes)
    return [
        Verdict(r, not r.minimum_kubernetes or have >= version_key(r.minimum_kubernetes))
        for r in matrix.rows
    ]


def is_supported(matrix: Matrix, compute: Compute, devices: Devices, kubernetes: str) -> bool:
    return any(
        v.allowed and (v.row.compute, v.row.devices) == (compute, devices)
        for v in judge(matrix, kubernetes)
    )
