"""在课程的字符级 BIO 语料上训练并验证 BiLSTM-CRF。"""

import argparse
from pathlib import Path

import mindspore as ms
from mindspore import nn

from sequence_data import build_mappings, format_metrics, iter_batches, load_jsonl, write_results
from .model import BiLSTMCRF, post_decode


def as_tensor(values):
    return ms.Tensor(values, ms.int32)


def batch_tensors(batch, batch_size):
    # 补齐尾批的样本数，避免旧版 GPU LSTM 在批量维度变化时报错。
    valid_count = len(batch["lengths"])
    padding = batch_size - valid_count
    inputs, lengths, tags = (
        as_tensor(batch[key] + batch[key][-1:] * padding)
        for key in ("token_ids", "lengths", "tag_ids")
    )
    return inputs, lengths, tags, valid_count


def predict(model, samples, token_to_id, tag_to_id, batch_size):
    model.set_train(False)
    id_to_tag = {index: tag for tag, index in tag_to_id.items()}
    predictions = []
    for batch in iter_batches(samples, token_to_id, tag_to_id, batch_size=batch_size):
        inputs, lengths, _, _ = batch_tensors(batch, batch_size)
        score, history = model(inputs, lengths)
        # 仅对真实样本回溯，保持验证集的条数和顺序。
        paths = post_decode(score, history, batch["lengths"])
        predictions.extend([id_to_tag[index] for index in path] for path in paths)
    return predictions


def positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("请输入大于 0 的整数")
    return number


def main():
    parser = argparse.ArgumentParser(description="训练并验证 BiLSTM-CRF 实体识别模型")
    parser.add_argument("--device", choices=("CPU", "GPU", "Ascend"), default="CPU")
    parser.add_argument("--epochs", type=positive_int, default=1)
    parser.add_argument("--batch-size", type=positive_int, default=64)
    parser.add_argument("--quick", action="store_true", help="只用小批语料检查训练和验证")
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[1]
    train_samples, _ = load_jsonl(root / "data" / "train.json")
    dev_samples, _ = load_jsonl(root / "data" / "dev.json")
    token_to_id, tag_to_id = build_mappings(train_samples)
    output_dir = root / "outputs"
    epochs = args.epochs
    if args.quick:
        train_samples, dev_samples = train_samples[:64], dev_samples[:32]
        output_dir = output_dir / "quick"
        epochs = 1

    seed = 2026
    ms.set_context(mode=ms.PYNATIVE_MODE, device_target=args.device)
    ms.set_seed(seed)
    model = BiLSTMCRF(len(token_to_id), embedding_dim=64, hidden_dim=64, num_tags=len(tag_to_id))
    optimizer = nn.Adam(model.trainable_params(), learning_rate=1e-3)
    value_and_grad = ms.value_and_grad(model, None, optimizer.parameters)
    total_batches = (len(train_samples) + args.batch_size - 1) // args.batch_size
    print(f"训练 {len(train_samples):,} 句，验证 {len(dev_samples):,} 句，设备 {args.device}", flush=True)

    for epoch in range(1, epochs + 1):
        model.set_train(True)
        loss_total = 0.0
        batches = iter_batches(
            train_samples, token_to_id, tag_to_id, batch_size=args.batch_size,
            shuffle=True, seed=seed + epoch,
        )
        for step, batch in enumerate(batches, 1):
            inputs, lengths, tags, valid_count = batch_tensors(batch, args.batch_size)
            loss, gradients = value_and_grad(inputs, lengths, tags, valid_count)
            optimizer(gradients)
            loss_total += float(loss.asnumpy())
            if step == 1 or step % 25 == 0 or step == total_batches:
                progress = f"第 {epoch}/{epochs} 轮  批次 {step}/{total_batches}"
                print(f"{progress}  平均损失 {loss_total / step:.4f}", flush=True)

    predictions = predict(model, dev_samples, token_to_id, tag_to_id, args.batch_size)
    metrics = write_results(output_dir, "lstm", dev_samples, predictions, labels=list(tag_to_id))
    print(format_metrics(metrics))
    print(f"结果目录 {output_dir.relative_to(root)}")


if __name__ == "__main__":
    main()
