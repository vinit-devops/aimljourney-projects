"""Command line entry point. Run `uv run python -m w20_eks_gpu --help`."""

import argparse
import json
import sys
from pathlib import Path

from .capabilities import is_supported, judge, load_matrix
from .cluster import FIXTURES, Node, Pod, load_instance_types, load_nodes, load_pods
from .lint import lint
from .manifest import Manifest, Model, build, pods_from, smallest_gpu
from .provision import Plan, provision
from .scheduler import Strategy, explain, place


def show_placement(pods: list[Pod], nodes: list[Node], strategy: Strategy) -> int:
    placements = place(pods, nodes, strategy)
    for placement in placements:
        print(f"  {explain(placement, len(nodes))}")
    return sum(p.node is None for p in placements)


def show_plan(plan: Plan) -> None:
    for node, kind, names in plan.nodes:
        print(f"  {node.name}: {kind.name} in zone {node.zone} for {', '.join(names)}")
    for name, reason in plan.unsolved.items():
        print(f"  {name} stays pending: {reason}")
    print(f"  example price ${plan.hour_price:.2f} per hour")


def show_findings(bundle: Manifest) -> int:
    findings = lint(bundle)
    for finding in findings:
        print(f"  [{finding.area}] {finding.where}: {finding.message}")
    print(f"  {len(findings)} findings")
    return len(findings)


def demo() -> None:
    nodes, types = load_nodes(), load_instance_types()
    pods = load_pods()
    print("OFFLINE PLAN: invented cluster and prices. Nothing here contacts Kubernetes or AWS.\n")
    print("1. The same three pods, two ways of choosing a node")
    for strategy in ("spread", "binpack"):
        print(f" {strategy}")
        show_placement(pods[:3], nodes, strategy)
    print("\n2. Why pods stay pending (each tried on the empty cluster)")
    for pod in pods[3:]:
        show_placement([pod], nodes, "binpack")
    model = Model()
    gpu = smallest_gpu(model, types)
    print(f"\n3. A generated vLLM Deployment: {model.gib_per_gpu} GiB per GPU, so {gpu}")
    for devices in ("plugin", "dra"):
        bundle = build(model, gpu, compute="auto", devices=devices)
        planned = pods_from(bundle)
        print(f" auto + {devices}: {', '.join(i['kind'] for i in bundle['items'])}")
        show_placement(planned, nodes, "binpack")
        print("  lint findings:", len(lint(bundle)))
        print("  on new nodes")
        show_plan(provision(planned, types, compute="auto", devices=devices))
    print("\n4. Lint of a careless Deployment")
    show_findings(json.loads((FIXTURES / "unsafe-deployment.json").read_text()))


def show_capabilities(kubernetes: str) -> None:
    matrix = load_matrix()
    print(f"Kubernetes {kubernetes}, snapshot from {matrix.snapshot}. {matrix.note}\n")
    for verdict in judge(matrix, kubernetes):
        row = verdict.row
        state = "supported" if verdict.allowed else f"needs {row.minimum_kubernetes} or later"
        print(f"{row.compute} + {row.devices}: {state}")
        print(f"  you install: {'; '.join(row.you_install) or 'nothing'}")
        print(f"  limits: {'; '.join(row.limits) or 'none listed'}")
        print(f"  verify before use: {row.source}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="w20_eks_gpu", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="run the full offline plan")
    placing = commands.add_parser("place", help="place pods on the example cluster")
    placing.add_argument("--strategy", choices=["binpack", "spread"], default="binpack")
    placing.add_argument("--pods", type=Path, default=FIXTURES / "pods.json")
    placing.add_argument("--nodes", type=Path, default=FIXTURES / "cluster.json")
    able = commands.add_parser("capabilities", help="compare node and device management")
    able.add_argument("--kubernetes", default="1.36")
    linting = commands.add_parser("lint", help="check a JSON manifest, exit 1 on findings")
    linting.add_argument("file", type=Path)
    for name, text in {
        "manifest": "print the vLLM Deployment as JSON",
        "provision": "choose nodes for the generated Deployment",
    }.items():
        making = commands.add_parser(name, help=text)
        making.add_argument("--compute", choices=["auto", "karpenter"], default="auto")
        making.add_argument("--devices", choices=["plugin", "dra"], default="plugin")
        making.add_argument("--kubernetes", default="1.36")
        making.add_argument("--replicas", type=int, default=2)
        making.add_argument("--weights-gib", type=float, default=16)
        making.add_argument("--cache-gib", type=float, default=14)
        making.add_argument("--gpus", type=int, default=1, help="GPUs per replica")
        making.add_argument("--max-gpus", type=int, default=8, help="NodePool limit")
    args = parser.parse_args(argv)

    try:
        if args.command == "demo":
            demo()
        elif args.command == "place":
            show_placement(load_pods(args.pods), load_nodes(args.nodes), args.strategy)
        elif args.command == "capabilities":
            show_capabilities(args.kubernetes)
        elif args.command == "lint":
            return 1 if show_findings(json.loads(args.file.read_text())) else 0
        else:
            if min(args.replicas, args.gpus) < 1:
                raise ValueError("replicas and gpus must be at least 1")
            if not is_supported(load_matrix(), args.compute, args.devices, args.kubernetes):
                raise ValueError(
                    f"{args.compute} + {args.devices} is not supported on Kubernetes "
                    f"{args.kubernetes} according to fixtures/capabilities.json"
                )
            types = load_instance_types()
            model = Model(weights_gib=args.weights_gib, cache_gib=args.cache_gib, gpus=args.gpus)
            bundle = build(
                model,
                smallest_gpu(model, types),
                compute=args.compute,
                devices=args.devices,
                replicas=args.replicas,
            )
            if args.command == "manifest":
                print(json.dumps(bundle, indent=2))
            else:
                options = {"compute": args.compute, "devices": args.devices}
                show_plan(provision(pods_from(bundle), types, max_gpus=args.max_gpus, **options))
    except (OSError, ValueError) as exc:  # pydantic and JSON errors are both ValueErrors
        print(f"Cannot plan this: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
