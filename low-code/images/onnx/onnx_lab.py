"""Supplied program for labs that run a real ONNX model. Learners change settings.json instead.

shrink            write out/small.onnx, a smaller copy of the full model
judge             sort the same messages with both models and write out/results.json
"""

import csv
import json
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
from onnxruntime.quantization import QuantType, quantize_dynamic
from tokenizers import Tokenizer

SETTINGS = json.loads(Path("settings.json").read_text())
MODELS = SETTINGS["models"]


def shrink() -> None:
    how = SETTINGS["shrink"]
    # The tool writes a helper file beside its input, and /models is read-only. So use a copy.
    with tempfile.TemporaryDirectory() as folder:
        quantize_dynamic(
            shutil.copy(MODELS["full"]["file"], folder),
            MODELS["small"]["file"],
            weight_type={"int8": QuantType.QInt8, "uint8": QuantType.QUInt8}[how["weights"]],
            per_channel=how["one_scale_per_channel"],
            op_types_to_quantize=how["parts"],
        )


def weights(path: str) -> dict[str, int]:
    """Bytes of the stored weights, by number format."""
    sizes: dict[str, int] = {}
    for tensor in onnx.load(path).graph.initializer:
        name = onnx.TensorProto.DataType.Name(tensor.data_type).lower()
        sizes[name] = sizes.get(name, 0) + onnx.numpy_helper.to_array(tensor).nbytes
    return dict(sorted(sizes.items()))


class Model:
    def __init__(self, name: str) -> None:
        self.settings = MODELS[name]
        options = ort.SessionOptions()
        options.intra_op_num_threads = self.settings["threads"]
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            self.settings["file"], options, providers=["CPUExecutionProvider"]
        )
        self.tokenizer = Tokenizer.from_file(SETTINGS["tokenizer"])
        self.tokenizer.no_padding()
        self.tokenizer.enable_truncation(self.settings["max_tokens"])
        self.tokens = 0

    def feed(self, text: str) -> dict[str, np.ndarray]:
        ids = np.array([self.tokenizer.encode(text).ids], dtype=np.int64)
        every = {"input_ids": ids, "attention_mask": np.ones_like(ids)}
        every["token_type_ids"] = np.zeros_like(ids)
        return {i.name: every[i.name] for i in self.session.get_inputs()}

    def embed(self, text: str) -> np.ndarray:
        """One vector of length 1 for a text: the average over its tokens."""
        feed = self.feed(text)
        self.tokens += feed["input_ids"].size
        vector = self.session.run(None, feed)[0][0].mean(axis=0)
        return vector / np.linalg.norm(vector)


def read(path: str) -> list[dict[str, str]]:
    with open(path, newline="") as handle:
        return list(csv.DictReader(handle))


def judge() -> None:
    examples, tests = read(SETTINGS["examples"]), read(SETTINGS["tests"])
    labels = sorted({row["label"] for row in examples})
    loaded = {name: Model(name) for name in ("full", "small")}
    report: dict[str, object] = {}
    answers: dict[str, list[str]] = {}
    vectors: dict[str, np.ndarray] = {}
    for name, model in loaded.items():
        known = np.array([model.embed(row["text"]) for row in examples])
        centres = np.array(
            [known[[r["label"] == x for r in examples]].mean(axis=0) for x in labels]
        )
        centres /= np.linalg.norm(centres, axis=1, keepdims=True)
        asked = np.array([model.embed(row["text"]) for row in tests])
        vectors[name] = asked
        answers[name] = [labels[i] for i in (asked @ centres.T).argmax(axis=1)]
        remembered = [labels[i] for i in (known @ centres.T).argmax(axis=1)]
        scores = {"the examples themselves": share(remembered, examples)}
        for group in dict.fromkeys(row["group"] for row in tests):
            chosen = [i for i, row in enumerate(tests) if row["group"] == group]
            scores[group] = share([answers[name][i] for i in chosen], [tests[i] for i in chosen])
        report[name] = {
            "file_bytes": Path(model.settings["file"]).stat().st_size,
            "weight_bytes": weights(model.settings["file"]),
            "threads": model.settings["threads"],
            "tokens_read": model.tokens,
            "percent_right": scores,
            "missed_dangers": sum(
                row["label"] == "danger" and answer != "danger"
                for row, answer in zip(tests, answers[name], strict=True)
            ),
        }
    for name, timing in measure(loaded, [row["text"] for row in tests]).items():
        report[name]["warm_ms_per_message"] = timing
    full, small = vectors["full"], vectors["small"]
    report["changed_answers"] = [
        {"text": row["text"], "right": row["label"], "full": a, "small": b}
        for row, a, b in zip(tests, answers["full"], answers["small"], strict=True)
        if a != b
    ]
    report["lowest_similarity"] = round(float((full * small).sum(axis=1).min()), 3)
    seen = {row["text"].strip().lower() for row in examples}
    report["tests_seen_before"] = sum(row["text"].strip().lower() in seen for row in tests)
    Path("out/results.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


def share(answers: list[str], rows: list[dict[str, str]]) -> float:
    right = sum(a == row["label"] for a, row in zip(answers, rows, strict=True))
    return round(100 * right / len(rows), 1)


def measure(models: dict[str, Model], texts: list[str]) -> dict[str, dict[str, float]]:
    """Time both models in turn, so that a busy moment on the computer hits both."""
    feeds = {name: [m.feed(t) for t in texts] for name, m in models.items()}
    rounds: dict[str, list[float]] = {name: [] for name in models}
    for number in range(SETTINGS["timing"]["warm_up_rounds"] + SETTINGS["timing"]["rounds"]):
        for name in list(models)[:: 1 if number % 2 else -1]:
            start = time.perf_counter()
            for feed in feeds[name]:
                models[name].session.run(None, feed)
            rounds[name].append((time.perf_counter() - start) * 1000 / len(texts))
    warm = {name: r[SETTINGS["timing"]["warm_up_rounds"] :] for name, r in rounds.items()}
    return {
        name: {
            "median": round(statistics.median(r), 2),
            "fastest": round(min(r), 2),
            "slowest": round(max(r), 2),
        }
        for name, r in warm.items()
    }


if __name__ == "__main__":
    {"shrink": shrink, "judge": judge}[sys.argv[1]]()
