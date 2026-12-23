"""读取中文命名实体数据，构造批次并评价序列标注结果。

模块不依赖 MindSpore，因此可先独立检查数据与评价口径。JSONL 中的
``end`` 包含终点。单层 BIO 只保留一层实体，默认先保留较长区间，
同长区间依次按类型名、起点和终点排序。
"""

from __future__ import annotations

import argparse
import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Sequence


PAD_TOKEN = "<pad>"
UNK_TOKEN = "<unk>"


@dataclass(frozen=True)
class SequenceSample:
    text: str
    tokens: list[str]
    tags: list[str]


@dataclass(frozen=True)
class LoadStats:
    records: int
    entities_kept: int
    entities_skipped_overlap: int


def _record_spans(record: dict, text: str, source: str) -> list[tuple[int, int, str]]:
    spans: list[tuple[int, int, str]] = []
    for entity_type, surface_forms in record.get("label", {}).items():
        for surface, positions in surface_forms.items():
            for start, end in positions:
                if not (0 <= start <= end < len(text)):
                    raise ValueError(f"{source} 存在越界标注 {(start, end)}")
                if text[start : end + 1] != surface:
                    raise ValueError(f"{source} 标注文本与区间内容不一致 {(start, end)}")
                spans.append((start, end, entity_type))
    return spans


def _to_bio(
    text: str,
    spans: Sequence[tuple[int, int, str]],
    overlap: str,
) -> tuple[list[str], int, int]:
    if overlap not in {"longest", "error"}:
        raise ValueError("overlap 只能是 'longest' 或 'error'")

    tags = ["O"] * len(text)
    occupied = [False] * len(text)
    kept = skipped = 0
    ordered = sorted(spans, key=lambda item: (-(item[1] - item[0] + 1), item[2], item[0], item[1]))
    for start, end, entity_type in ordered:
        if any(occupied[start : end + 1]):
            if overlap == "error":
                raise ValueError(f"单层 BIO 无法表示重叠实体 {(start, end, entity_type)}")
            skipped += 1
            continue
        tags[start] = f"B-{entity_type}"
        for index in range(start + 1, end + 1):
            tags[index] = f"I-{entity_type}"
        for index in range(start, end + 1):
            occupied[index] = True
        kept += 1
    return tags, kept, skipped


def load_jsonl(path: str | Path, overlap: str = "longest") -> tuple[list[SequenceSample], LoadStats]:
    """读取含实体区间的 JSONL 文件，生成逐字 BIO 标签。"""
    path = Path(path)
    samples: list[SequenceSample] = []
    kept_total = skipped_total = 0
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            record = json.loads(line)
            text = record["text"]
            spans = _record_spans(record, text, f"{path}:{line_number}")
            tags, kept, skipped = _to_bio(text, spans, overlap)
            samples.append(SequenceSample(text=text, tokens=list(text), tags=tags))
            kept_total += kept
            skipped_total += skipped
    return samples, LoadStats(len(samples), kept_total, skipped_total)


def build_mappings(samples: Sequence[SequenceSample]) -> tuple[dict[str, int], dict[str, int]]:
    token_to_id = {PAD_TOKEN: 0, UNK_TOKEN: 1}
    for token in sorted({token for sample in samples for token in sample.tokens}):
        token_to_id[token] = len(token_to_id)

    entity_types = sorted(
        {tag[2:] for sample in samples for tag in sample.tags if tag.startswith(("B-", "I-"))}
    )
    ordered_tags = ["O"] + [tag for name in entity_types for tag in (f"B-{name}", f"I-{name}")]
    tag_to_id = {tag: index for index, tag in enumerate(ordered_tags)}
    return token_to_id, tag_to_id


def iter_batches(
    samples: Sequence[SequenceSample],
    token_to_id: dict[str, int],
    tag_to_id: dict[str, int],
    batch_size: int = 32,
    shuffle: bool = False,
    seed: int = 2026,
) -> Iterator[dict[str, object]]:
    """按批次返回 padding 后的 Python 列表，由 Notebook 转成 MindSpore Tensor。"""
    if batch_size <= 0:
        raise ValueError("batch_size 必须大于 0")
    order = list(range(len(samples)))
    if shuffle:
        random.Random(seed).shuffle(order)
    for start in range(0, len(order), batch_size):
        batch_indices = order[start : start + batch_size]
        if not batch_indices:
            continue
        batch = [samples[index] for index in batch_indices]
        max_length = max(len(sample.tokens) for sample in batch)
        token_ids: list[list[int]] = []
        tag_ids: list[list[int]] = []
        lengths: list[int] = []
        for sample in batch:
            lengths.append(len(sample.tokens))
            tokens = [token_to_id.get(token, token_to_id[UNK_TOKEN]) for token in sample.tokens]
            tags = [tag_to_id[tag] for tag in sample.tags]
            pad_count = max_length - len(tokens)
            token_ids.append(tokens + [token_to_id[PAD_TOKEN]] * pad_count)
            tag_ids.append(tags + [tag_to_id["O"]] * pad_count)
        yield {
            "token_ids": token_ids,
            "tag_ids": tag_ids,
            "lengths": lengths,
            "texts": [sample.text for sample in batch],
            "gold_tags": [sample.tags for sample in batch],
        }


def extract_entities(tags: Sequence[str]) -> set[tuple[str, int, int]]:
    """将 BIO 转换为 ``(类型, 起点, 包含终点)`` 集合。

    孤立 ``I-X`` 按新实体起点容错，与 HMM 基线的评价口径一致。
    """
    entities: set[tuple[str, int, int]] = set()
    start = -1
    entity_type = ""
    for index, tag in enumerate(list(tags) + ["O"]):
        if tag.startswith("B-"):
            if start >= 0:
                entities.add((entity_type, start, index - 1))
            entity_type, start = tag[2:], index
        elif tag.startswith("I-") and start >= 0 and tag[2:] == entity_type:
            continue
        else:
            if start >= 0:
                entities.add((entity_type, start, index - 1))
                start, entity_type = -1, ""
            if tag.startswith("I-"):
                entity_type, start = tag[2:], index
    return entities


def evaluate_sequences(
    gold_sequences: Iterable[Sequence[str]],
    pred_sequences: Iterable[Sequence[str]],
    labels: Sequence[str] | None = None,
) -> dict[str, object]:
    """同时计算 token 级 accuracy/macro-F1 与实体级 micro P/R/F1。"""
    gold_list = [list(seq) for seq in gold_sequences]
    pred_list = [list(seq) for seq in pred_sequences]
    if len(gold_list) != len(pred_list):
        raise ValueError("金标与预测的序列数不同")
    for index, (gold, pred) in enumerate(zip(gold_list, pred_list)):
        if len(gold) != len(pred):
            raise ValueError(f"第 {index} 条的 token 数不同：gold={len(gold)}, pred={len(pred)}")

    flat_gold = [tag for sequence in gold_list for tag in sequence]
    flat_pred = [tag for sequence in pred_list for tag in sequence]
    label_list = list(labels) if labels is not None else sorted(set(flat_gold) | set(flat_pred))
    per_label: dict[str, dict[str, float | int]] = {}
    f1_values: list[float] = []
    for label in label_list:
        tp = sum(g == label and p == label for g, p in zip(flat_gold, flat_pred))
        fp = sum(g != label and p == label for g, p in zip(flat_gold, flat_pred))
        fn = sum(g == label and p != label for g, p in zip(flat_gold, flat_pred))
        support = sum(g == label for g in flat_gold)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_label[label] = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "support": support,
        }
        f1_values.append(f1)

    token_total = len(flat_gold)
    token_accuracy = (
        sum(g == p for g, p in zip(flat_gold, flat_pred)) / token_total if token_total else 0.0
    )

    true_positive = predicted = expected = 0
    for gold, pred in zip(gold_list, pred_list):
        gold_entities = extract_entities(gold)
        pred_entities = extract_entities(pred)
        true_positive += len(gold_entities & pred_entities)
        predicted += len(pred_entities)
        expected += len(gold_entities)
    entity_precision = true_positive / predicted if predicted else 0.0
    entity_recall = true_positive / expected if expected else 0.0
    entity_f1 = (
        2 * entity_precision * entity_recall / (entity_precision + entity_recall)
        if entity_precision + entity_recall
        else 0.0
    )
    return {
        "token": {
            "accuracy": token_accuracy,
            "macro_f1": sum(f1_values) / len(f1_values) if f1_values else 0.0,
            "per_label": per_label,
            "count": token_total,
        },
        "entity": {
            "precision": entity_precision,
            "recall": entity_recall,
            "f1": entity_f1,
            "predicted": predicted,
            "expected": expected,
        },
    }


def format_metrics(metrics: dict[str, object]) -> str:
    token = metrics["token"]
    entity = metrics["entity"]
    return (
        f"token accuracy={token['accuracy']:.4f}, macro-F1={token['macro_f1']:.4f}; "
        f"entity micro P={entity['precision']:.4f}, R={entity['recall']:.4f}, "
        f"F1={entity['f1']:.4f}"
    )


def entities_with_text(text: str, tags: Sequence[str]) -> list[dict[str, object]]:
    """按起点排序，补回每个实体所对应的原文。"""
    entities = sorted(extract_entities(tags), key=lambda entity: entity[1])
    return [
        {"type": entity_type, "text": text[start : end + 1], "start": start, "end": end}
        for entity_type, start, end in entities
    ]


def prediction_record(index: int, sample: SequenceSample, pred: Sequence[str]) -> dict[str, object]:
    return {
        "index": index,
        "text": sample.text,
        "gold_tags": sample.tags,
        "pred_tags": list(pred),
        "gold_entities": entities_with_text(sample.text, sample.tags),
        "pred_entities": entities_with_text(sample.text, pred),
    }


def write_results(
    out_dir: str | Path, name: str, samples: Sequence[SequenceSample],
    predictions: Sequence[Sequence[str]], labels: Sequence[str] | None = None,
) -> dict[str, object]:
    """保存验证集指标和逐条预测，预测行号从 1 开始。"""
    metrics = evaluate_sequences((sample.tags for sample in samples), predictions, labels)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    metrics_path = out_dir / f"{name}_metrics.json"
    metrics_path.write_text(json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with (out_dir / f"{name}_predictions.jsonl").open("w", encoding="utf-8") as handle:
        for index, (sample, pred) in enumerate(zip(samples, predictions), 1):
            row = prediction_record(index, sample, pred)
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(description="检查 HMM JSONL 到全类型 BIO 的适配结果")
    parser.add_argument("jsonl", type=Path)
    parser.add_argument("--overlap", choices=("longest", "error"), default="longest")
    args = parser.parse_args()
    samples, stats = load_jsonl(args.jsonl, overlap=args.overlap)
    token_to_id, tag_to_id = build_mappings(samples)
    first_batch = next(iter_batches(samples, token_to_id, tag_to_id, batch_size=4), None)
    print(stats)
    print(f"token vocabulary={len(token_to_id):,}, labels={len(tag_to_id)}")
    print("标签：", ", ".join(tag_to_id))
    if first_batch:
        print("首批形状：", len(first_batch["token_ids"]), "x", len(first_batch["token_ids"][0]))


if __name__ == "__main__":
    main()
