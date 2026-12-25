"""Simulate pods on GPU nodes through a crash, a lost node and a planned drain.

Time moves in ticks of 30 simulated seconds. This is a teaching model of a few controller rules,
not a Kubernetes emulator.
"""

from dataclasses import dataclass, field
from typing import Literal

TICK_SECONDS = 30
Incident = Literal["pod-crash", "node-loss", "drain"]


@dataclass
class Node:
    name: str
    gpus: int
    ready: bool = True
    cordoned: bool = False


@dataclass
class Pod:
    name: str
    node: str | None = None
    ready_at: int | None = None  # the tick when the model has finished loading


@dataclass(frozen=True)
class Plan:
    replicas: int = 4
    nodes: int = 3
    gpus_per_node: int = 2
    min_available: int = 3
    model_load_ticks: int = 4
    # Kubernetes evicts pods from an unreachable node after 300 seconds by default.
    eviction_ticks: int = 10
    node_boot_ticks: int = 8


@dataclass
class Cluster:
    plan: Plan
    now: int = 0
    nodes: list[Node] = field(default_factory=list)
    pods: list[Pod] = field(default_factory=list)
    log: list[str] = field(default_factory=list)
    lost_at: dict[str, int] = field(default_factory=dict)
    replacements: dict[int, Node] = field(default_factory=dict)
    created: int = 0

    def __post_init__(self) -> None:
        plan = self.plan
        self.nodes = [Node(f"node-{i + 1}", plan.gpus_per_node) for i in range(plan.nodes)]
        self._reconcile()
        for pod in self.pods:  # the story starts with a warm fleet
            pod.ready_at = 0 if pod.node else None
        self.log.clear()

    def note(self, text: str) -> None:
        self.log.append(f"{self.now * TICK_SECONDS:>5}s  {text}")

    def serving(self) -> list[Pod]:
        up = {n.name for n in self.nodes if n.ready}
        return [
            p
            for p in self.pods
            if p.node in up and p.ready_at is not None and p.ready_at <= self.now
        ]

    def busiest(self) -> Node:
        """The node whose loss hurts most."""
        return max(self.nodes, key=lambda n: sum(p.node == n.name for p in self.pods))

    def _free(self, node: Node) -> int:
        return node.gpus - sum(p.node == node.name for p in self.pods)

    def _reconcile(self) -> None:
        """Create missing pods, then place waiting ones on the emptiest usable node."""
        while len(self.pods) < self.plan.replicas:
            self.created += 1
            self.pods.append(Pod(f"chat-{self.created}"))
        for pod in (p for p in self.pods if p.node is None):
            usable = [n for n in self.nodes if n.ready and not n.cordoned and self._free(n) > 0]
            if usable:
                best = max(usable, key=lambda n: (self._free(n), n.name))
                pod.node, pod.ready_at = best.name, self.now + self.plan.model_load_ticks
                self.note(f"{pod.name} placed on {best.name}, loading the model")

    def crash_pod(self) -> None:
        victim = self.pods[0]
        self.note(f"{victim.name} crashes")
        self.pods.remove(victim)

    def lose_node(self, name: str) -> None:
        next(n for n in self.nodes if n.name == name).ready = False
        self.lost_at[name] = self.now
        self.note(f"{name} stops answering")

    def try_evict(self, node: Node) -> bool:
        """A voluntary eviction must leave `min_available` pods serving."""
        serving = self.serving()
        victim = next((p for p in serving if p.node == node.name), None)
        if victim is None or len(serving) - 1 < self.plan.min_available:
            return False
        self.pods.remove(victim)
        self.note(f"{victim.name} evicted from {node.name}, {len(serving) - 1} still serving")
        return True

    def tick(self) -> None:
        self.now += 1
        for name, since in list(self.lost_at.items()):
            if self.now - since >= self.plan.eviction_ticks:
                gone = [p for p in self.pods if p.node == name]
                self.pods = [p for p in self.pods if p.node != name]
                self.note(f"{len(gone)} pod(s) on {name} given up, a new node is requested")
                fresh = Node(f"{name}-new", self.plan.gpus_per_node)
                self.replacements[self.now + self.plan.node_boot_ticks] = fresh
                del self.lost_at[name]
        if node := self.replacements.pop(self.now, None):
            self.nodes.append(node)
            self.note(f"{node.name} joins")
        self._reconcile()


@dataclass(frozen=True)
class Report:
    log: tuple[str, ...]
    lowest_serving: int
    short_seconds: int
    finished: bool


def simulate(incident: Incident, plan: Plan | None = None, max_ticks: int = 60) -> Report:
    """`short_seconds` counts time with fewer than `min_available` pods serving."""
    plan = plan or Plan()
    cluster = Cluster(plan)
    cluster.now = 1
    draining: Node | None = None
    if incident == "pod-crash":
        cluster.crash_pod()
    elif incident == "node-loss":
        cluster.lose_node(cluster.busiest().name)
    else:
        draining = cluster.busiest()
        draining.cordoned = True
        cluster.note(f"{draining.name} cordoned for an upgrade")
    lowest, short, finished = len(cluster.serving()), 0, False
    while cluster.now < max_ticks:
        if draining:
            cluster.try_evict(draining)
        serving = len(cluster.serving())
        lowest = min(lowest, serving)
        short += serving < plan.min_available
        drained = draining is None or not any(p.node == draining.name for p in cluster.pods)
        if serving == plan.replicas and drained:
            finished = True
            cluster.note(f"recovered, {serving} of {plan.replicas} serving")
            break
        cluster.tick()
    if not finished:
        cluster.note("gave up waiting" + (", the budget allows no eviction" if draining else ""))
    return Report(tuple(cluster.log), lowest, short * TICK_SECONDS, finished)
