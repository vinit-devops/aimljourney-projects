"""All invented numbers in one validated place."""

from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
Positive = Annotated[float, Field(gt=0)]
Share = Annotated[float, Field(gt=0, le=1)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ReplicaSpec(Strict):
    """One copy of the model server on one whole GPU."""

    tokens_in_flight: Positive  # memory: prompt plus answer tokens of all running requests
    work_per_second: Positive  # compute shared by all running requests
    fastest_request_per_second: Positive
    prompt_work_share: Share  # reading a prompt token costs this part of writing a token
    cold_start_seconds: Annotated[float, Field(ge=0)]


class Targets(Strict):
    wait_seconds: Positive
    give_up_seconds: Positive
    good_share: Share  # below this, a service is too unreliable to compare its price


class Prices(Strict):
    gpu_hour_on_demand: Positive
    gpu_hour_spot: Positive
    managed_input_per_million: Positive
    managed_output_per_million: Positive
    managed_success_share: Share
    monthly_operations: Annotated[float, Field(ge=0)]


class Level(Strict):
    requests_per_second: Positive
    minimum_gpus: Annotated[int, Field(ge=1)]


class Assumptions(Strict):
    note: str
    replica: ReplicaSpec
    targets: Targets
    prices: Prices
    traffic_levels: dict[str, Level]


def load_assumptions(path: Path = FIXTURES / "assumptions.json") -> Assumptions:
    return Assumptions.model_validate_json(path.read_text())
