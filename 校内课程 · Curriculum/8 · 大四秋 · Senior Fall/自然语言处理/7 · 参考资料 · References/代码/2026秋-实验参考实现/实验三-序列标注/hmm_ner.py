"""用字符级 HMM 训练、评估和预测命名实体。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Sequence

import numpy as np

from sequence_data import (
    SequenceSample,
    entities_with_text,
    format_metrics,
    load_jsonl,
    prediction_record,
    write_results,
)


ROOT = Path(__file__).resolve().parent
DEFAULT_MODEL = ROOT / "outputs" / "hmm_ner.npz"


def legal_transition(previous: str, current: str) -> bool:
    if current == "O" or current.startswith("B-"):
        return True
    entity_type = current[2:]
    return current.startswith("I-") and previous in {f"B-{entity_type}", f"I-{entity_type}"}


def log_normalize(counts: np.ndarray, axis: int | None = None) -> np.ndarray:
    totals = counts.sum(axis=axis, keepdims=True)
    probabilities = counts / totals
    with np.errstate(divide="ignore"):
        return np.log(probabilities)


def viterbi(log_pi: np.ndarray, log_a: np.ndarray, emission: np.ndarray) -> list[int]:
    """返回整句最优标签路径。emission[t, j] 是第 t 个字在标签 j 下的对数发射概率。"""
    if len(emission) == 0:
        return []
    score = log_pi + emission[0]
    backpointers: list[np.ndarray] = []
    for current_emission in emission[1:]:
        candidates = score[:, None] + log_a
        best_prev = np.argmax(candidates, axis=0)
        backpointers.append(best_prev)
        score = candidates[best_prev, np.arange(len(score))] + current_emission
    state = int(np.argmax(score))
    path = [state]
    for prev_states in reversed(backpointers):
        state = int(prev_states[state])
        path.append(state)
    path.reverse()
    return path


class HMMNER:
    def __init__(self, alpha: float = 1e-3):
        if not np.isfinite(alpha) or alpha <= 0:
            raise ValueError("alpha 必须是大于 0 的有限数值")
        self.alpha = alpha
        self.tags: list[str] = []
        self.chars: list[str] = []
        self.char_to_id: dict[str, int] = {}
        self.log_pi: np.ndarray | None = None
        self.log_a: np.ndarray | None = None
        self.log_b: np.ndarray | None = None

    def fit(self, samples: Sequence[SequenceSample]) -> HMMNER:
        entity_types = sorted({tag[2:] for sample in samples for tag in sample.tags if tag != "O"})
        self.tags = ["O"] + [tag for name in entity_types for tag in (f"B-{name}", f"I-{name}")]
        self.chars = ["<UNK>"] + sorted({char for sample in samples for char in sample.tokens})
        tag_to_id = {tag: index for index, tag in enumerate(self.tags)}
        self.char_to_id = {char: index for index, char in enumerate(self.chars)}
        tag_count, char_count = len(self.tags), len(self.chars)
        pi = np.full(tag_count, self.alpha, dtype=np.float64)
        a = np.full((tag_count, tag_count), self.alpha, dtype=np.float64)
        b = np.full((tag_count, char_count), self.alpha, dtype=np.float64)
        for sample in samples:
            if not sample.tokens:
                continue
            tag_ids = [tag_to_id[tag] for tag in sample.tags]
            pi[tag_ids[0]] += 1
            for index, (char, tag_id) in enumerate(zip(sample.tokens, tag_ids)):
                b[tag_id, self.char_to_id[char]] += 1
                if index:
                    a[tag_ids[index - 1], tag_id] += 1
        for current, tag in enumerate(self.tags):
            if tag.startswith("I-"):
                pi[current] = 0.0
        for previous, previous_tag in enumerate(self.tags):
            for current, current_tag in enumerate(self.tags):
                if not legal_transition(previous_tag, current_tag):
                    a[previous, current] = 0.0
        self.log_pi = log_normalize(pi)
        self.log_a = log_normalize(a, axis=1)
        self.log_b = log_normalize(b, axis=1)
        return self

    def decode(self, text: str | Sequence[str]) -> list[str]:
        if self.log_pi is None or self.log_a is None or self.log_b is None:
            raise RuntimeError("请先训练或加载 HMM")
        observation_ids = [self.char_to_id.get(char, 0) for char in text]
        emission = self.log_b[:, observation_ids].T
        path = viterbi(self.log_pi, self.log_a, emission)
        return [self.tags[index] for index in path]

    def save(self, path: Path) -> None:
        if self.log_pi is None or self.log_a is None or self.log_b is None:
            raise RuntimeError("请先训练或加载 HMM")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as handle:
            np.savez_compressed(
                handle,
                alpha=self.alpha,
                tags=self.tags,
                chars=self.chars,
                log_pi=self.log_pi,
                log_a=self.log_a,
                log_b=self.log_b,
            )

    @classmethod
    def load(cls, path: Path) -> HMMNER:
        with np.load(path, allow_pickle=False) as archive:
            model = cls(float(archive["alpha"]))
            model.tags = archive["tags"].astype(str).tolist()
            model.chars = archive["chars"].astype(str).tolist()
            model.char_to_id = {char: index for index, char in enumerate(model.chars)}
            model.log_pi = archive["log_pi"]
            model.log_a = archive["log_a"]
            model.log_b = archive["log_b"]
        return model


def check_viterbi(_args: argparse.Namespace) -> None:
    # 状态 0、1、2 对应 O、B、I。第 2 个位置只看发射分数会选 O。
    log_pi = np.array([0.0, -4.0, -np.inf])
    log_a = np.array([[0.0, 2.0, -np.inf], [-1.0, -2.0, 3.0], [0.0, -3.0, 1.0]])
    emission = np.array([[0.0, -3.0, 0.0], [1.0, 0.0, 0.0], [0.0, -2.0, 4.0]])
    # 上表是便于手算的累计分数算例。真实 HMM 会传入对数概率。
    path = viterbi(log_pi, log_a, emission)
    if path != [0, 1, 2]:
        raise SystemExit(f"Viterbi 路径应为 [0, 1, 2]，得到 {path}")
    single_path = viterbi(log_pi, log_a, np.array([[0.0, 5.0, 0.0]]))
    if single_path != [1]:
        raise SystemExit(f"单字路径应为 [1]，得到 {single_path}")
    print("HMM 自检通过：三字路径 O → B → I，单字路径 B。")


def train(args: argparse.Namespace) -> None:
    samples, stats = load_jsonl(args.data)
    model = HMMNER(alpha=args.alpha).fit(samples)
    model.save(args.model)
    print(f"训练完成：{stats.records:,} 条，{len(model.tags)} 个标签，alpha={model.alpha:g}")
    print(f"模型文件：{args.model}")


def evaluate_model(args: argparse.Namespace) -> None:
    model = HMMNER.load(args.model)
    samples, stats = load_jsonl(args.data)
    if args.index is not None and not 1 <= args.index <= len(samples):
        raise SystemExit(f"--index 须在 1 到 {len(samples)} 之间")
    predictions = [model.decode(sample.tokens) for sample in samples]
    metrics = write_results(args.output_dir, "hmm", samples, predictions, model.tags)
    print(f"验证集：{stats.records:,} 条")
    print(format_metrics(metrics))
    print(f"结果目录：{args.output_dir}")
    if args.index is not None:
        offset = args.index - 1
        row = prediction_record(args.index, samples[offset], predictions[offset])
        print(json.dumps(row, ensure_ascii=False, indent=2))


def predict(args: argparse.Namespace) -> None:
    model = HMMNER.load(args.model)
    tags = model.decode(args.text)
    print(json.dumps(entities_with_text(args.text, tags), ensure_ascii=False, indent=2))
    print(" ".join(f"{char}/{tag}" for char, tag in zip(args.text, tags)))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check_parser = commands.add_parser("check", help="检查 Viterbi 解码")
    check_parser.set_defaults(func=check_viterbi)
    train_parser = commands.add_parser("train", help="估计 HMM 参数")
    train_parser.add_argument("--data", type=Path, default=ROOT / "data" / "train.json")
    train_parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    train_parser.add_argument("--alpha", type=float, default=1e-3)
    train_parser.set_defaults(func=train)
    eval_parser = commands.add_parser("eval", help="验证并保存结果")
    eval_parser.add_argument("--data", type=Path, default=ROOT / "data" / "dev.json")
    eval_parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    eval_parser.add_argument("--output-dir", type=Path, default=ROOT / "outputs")
    eval_parser.add_argument("--index", type=int, help="附加显示验证集第 N 条样本")
    eval_parser.set_defaults(func=evaluate_model)
    predict_parser = commands.add_parser("predict", help="预测一条自选文本")
    predict_parser.add_argument("--text", required=True)
    predict_parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    predict_parser.set_defaults(func=predict)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    try:
        args.func(args)
    except NotImplementedError as error:
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    main()
