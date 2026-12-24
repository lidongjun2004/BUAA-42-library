# Seq2Seq 德英翻译实验报告

- **课程**：自然语言处理（2026 秋）
- **实验**：实验四（基于 MindSpore 的 Seq2Seq + 加性注意力德英机器翻译）

## 一、实验结果

### 1.1 不同 Teacher Forcing 比例对比

| Teacher forcing 比例 | 验证损失 | 测试 BLEU-4 | 最佳验证轮次 |
| --- | --- | --- | --- |
| 0.5 | 2.7034 | 17.35 | 第 14 轮 |
| 1.0 | 2.5966 | 17.30 | 第 11 轮 |

### 1.2 测试句译文对照

选同一条测试句，抄录参考译文和两组模型译文：

| 内容 | 填写 |
| --- | --- |
| 测试结果行号和德语原句 | 第 64 行：Ein Mann sitzt auf einer Bank während er seinen Hund hält und aufs Wasser blickt. |
| 参考译文 | A man sits on a bench holding his dog and looking at the water. |
| 0.5 组译文 | `a man sits on a bench bench while looking out of the water .` |
| 1.0 组译文 | `a man sits on a bench while holding his dog .` |

## 二、思考题

### 思考题 1

**题目**：训练时比例 1.0 表示解码器每一步接收什么词？测试时它从哪里得到下一步输入？

**答**：训练时 teacher forcing 比例为 1.0，表示解码器在每一步都以概率 1 接收参考译文（目标句）中上一个位置的真实词作为输入：第 1 步输入句首符 `<bos>`，之后每步直接喂入 `target[:, position]`，即便模型上一步预测出错，下一步的输入也不会受影响。

测试时没有参考译文，模型改用贪心解码（`greedy_decode`）：第 1 步输入 `<bos>`，此后每一步都取上一步解码器输出 logits 中得分最高的词（`argmax`）作为本步预测结果，并直接作为下一步输入，直到生成句尾符 `<eos>` 或达到最大长度限制。由于训练时始终依赖真实词而测试时只能依赖自身预测词（存在曝光偏差），1.0 组虽然在按真实词计算的验证集上损失更低（2.5966 对比 2.7034），但在自由解码的测试集上 BLEU-4（17.30）反而略低于 0.5 组（17.35）。

### 思考题 2

**题目**：用上表指出一个漏译、错译、重复或提前停止的例子。写出具体词语，并说明这个错误怎样改变了句意。

**答**：以上表第 64 句为例，德语原句包含「抱着他的狗（seinen Hund hält）」和「看着水面（aufs Wasser blickt）」两个并列动作，两组译文均出现了明显错误：

1. **1.0 组译文** `a man sits on a bench while holding his dog .` 在译出 `his dog .` 后提前生成 `<eos>` 停止解码，完整漏译了后半句 `and looking at the water`，把原本「坐在长椅上边抱狗边看水」的场景缩减成只剩「坐在长椅上抱狗」，丢失了视线方向与水面环境信息。
2. **0.5 组译文** `a man sits on a bench bench while looking out of the water .` 同时出现重复、漏译和介词错译：名词 `bench` 连续重复两次（`bench bench`）；整段漏译了 `holding his dog`，导致画面里的狗完全消失；把 `looking at the water`（看着水面）错译成 `looking out of the water`（从水里向外看），使动作含义偏离原意，把坐在岸边长椅上的人误表达为身处水中向外望。

## 三、附录：实验配置与训练日志摘要

两轮对比实验共享以下训练与数据配置（来自 `outputs/tf_0.5/metrics.json` 与 `outputs/tf_1.0/metrics.json`）：

- **训练配置**：epochs = 20，seed = 2026，device = CPU，max_length = 28，batch_size = 64
- **数据规模**：训练集 3000 句对，验证集 300 句对，测试集 1000 句对
- **词表规模**：源语言（德语）1714，目标语言（英语）1728
- **模型维度**：`embedding_dim = 64`，`hidden_dim = 64`，`dropout = 0.1`

| Epoch | tf=0.5 训练损失 | tf=0.5 验证损失 | tf=1.0 训练损失 | tf=1.0 验证损失 |
| --- | --- | --- | --- | --- |
| 1 | 5.4230 | 4.5497 | 5.3462 | 4.3967 |
| 2 | 4.5726 | 4.0933 | 4.1045 | 3.7658 |
| 3 | 4.2788 | 3.7832 | 3.6399 | 3.5052 |
| 4 | 4.0419 | 3.6031 | 3.3689 | 3.3394 |
| 5 | 3.8416 | 3.4354 | 3.1245 | 3.1573 |
| 6 | 3.5746 | 3.2184 | 2.8438 | 2.9775 |
| 7 | 3.3112 | 3.0667 | 2.5517 | 2.8259 |
| 8 | 3.0805 | 2.9515 | 2.2906 | 2.7333 |
| 9 | 2.8651 | 2.8512 | 2.0537 | 2.6568 |
| 10 | 2.6621 | 2.8054 | 1.8317 | 2.6327 |
| 11 | 2.4947 | 2.7415 | 1.6406 | 2.5966 |
| 12 | 2.3381 | 2.7330 | 1.4746 | 2.6019 |
| 13 | 2.1819 | 2.7139 | 1.3347 | 2.6250 |
| 14 | 2.0436 | 2.7034 | 1.2047 | 2.6345 |
| 15 | 1.9453 | 2.7038 | 1.0880 | 2.6599 |
| 16 | 1.8307 | 2.7485 | 0.9971 | 2.6952 |
| 17 | 1.7065 | 2.7541 | 0.9200 | 2.7135 |
| 18 | 1.6358 | 2.7619 | 0.8371 | 2.7542 |
| 19 | 1.5366 | 2.7642 | 0.7755 | 2.7875 |
| 20 | 1.4525 | 2.7933 | 0.7157 | 2.8160 |

## 四、附录：核心模型实现（`model.py`）

```python
"""双向 GRU、加性注意力与单步 GRU 解码。"""

import mindspore as ms
import numpy as np
from mindspore import nn, ops


def bridge_state(states, projection):
    """把编码器的两个末状态变成解码器的初始状态。"""
    merged = ops.concat((states[0], states[1]), axis=1)
    return ops.tanh(projection(merged))


class Encoder(nn.Cell):
    def __init__(self, vocab_size, embedding_dim, hidden_dim, pad_id, dropout):
        super().__init__()
        self.embedding = nn.Embedding(vocab_size, embedding_dim, padding_idx=pad_id)
        self.dropout = nn.Dropout(p=dropout)
        self.gru = nn.GRU(embedding_dim, hidden_dim, bidirectional=True, batch_first=True)
        self.bridge = nn.Dense(hidden_dim * 2, hidden_dim)

    def construct(self, source, lengths):
        embedded = self.dropout(self.embedding(source))
        memory, states = self.gru(embedded, seq_length=lengths)
        return memory, bridge_state(states, self.bridge)


class Attention(nn.Cell):
    def __init__(self, hidden_dim):
        super().__init__()
        self.energy = nn.Dense(hidden_dim * 3, hidden_dim)
        self.score = nn.Dense(hidden_dim, 1, has_bias=False)

    def construct(self, hidden, memory, mask):
        repeated = ops.tile(hidden.expand_dims(1), (1, memory.shape[1], 1))
        energy = ops.tanh(self.energy(ops.concat((repeated, memory), axis=2)))
        scores = self.score(energy).squeeze(-1)
        scores = ops.where(mask, scores, ms.Tensor(-1e9, scores.dtype))
        return ops.softmax(scores, axis=1)


class Decoder(nn.Cell):
    def __init__(self, vocab_size, embedding_dim, hidden_dim, pad_id, dropout):
        super().__init__()
        self.embedding = nn.Embedding(vocab_size, embedding_dim, padding_idx=pad_id)
        self.dropout = nn.Dropout(p=dropout)
        self.attention = Attention(hidden_dim)
        self.gru = nn.GRUCell(hidden_dim * 2 + embedding_dim, hidden_dim)
        self.readout = nn.Dense(hidden_dim * 3 + embedding_dim, vocab_size)

    def construct(self, word, hidden, memory, mask):
        embedded = self.dropout(self.embedding(word))
        weights = self.attention(hidden, memory, mask)
        context = ops.bmm(weights.expand_dims(1), memory).squeeze(1)
        rnn_input = ops.concat((embedded, context), axis=1)
        hidden = self.gru(rnn_input, hidden)
        logits = self.readout(ops.concat((hidden, context, embedded), axis=1))
        return logits, hidden


def next_decoder_input(logits, gold, use_teacher):
    """每个样本按布尔开关选择真实词或模型刚预测的词。"""
    predicted = ops.argmax(logits, dim=1).astype(gold.dtype)
    return ops.where(use_teacher, gold, predicted)


class Seq2Seq(nn.Cell):
    def __init__(self, source_vocab, target_vocab, embedding_dim=64, hidden_dim=64, dropout=0.1):
        super().__init__()
        self.source_pad = source_vocab.pad_id
        self.target_pad = target_vocab.pad_id
        self.encoder = Encoder(len(source_vocab), embedding_dim, hidden_dim, self.source_pad, dropout)
        self.decoder = Decoder(len(target_vocab), embedding_dim, hidden_dim, target_vocab.pad_id, dropout)

    def construct(self, source, lengths, target, teacher):
        memory, hidden = self.encoder(source, lengths)
        mask = source != self.source_pad
        word = target[:, 0]
        outputs = []
        for position in range(1, target.shape[1]):
            logits, hidden = self.decoder(word, hidden, memory, mask)
            outputs.append(logits)
            if position + 1 < target.shape[1]:
                word = next_decoder_input(logits, target[:, position], teacher[:, position - 1])
        return ops.stack(outputs, axis=1)


def greedy_decode(decoder, hidden, memory, mask, bos_id, eos_id, limit, real_rows):
    """从 BOS 开始译，直到真实样本全部生成 EOS 或达到长度上限。"""
    word = ms.Tensor(np.full(mask.shape[0], bos_id), ms.int32)
    finished = np.arange(mask.shape[0]) >= real_rows
    outputs = []
    for _ in range(limit):
        logits, hidden = decoder(word, hidden, memory, mask)
        word = ops.argmax(logits, dim=1).astype(ms.int32)
        token_ids = word.asnumpy()
        outputs.append(token_ids)
        finished = finished | (token_ids == eos_id)
        if finished.all():
            break
    return np.stack(outputs, axis=1)[:real_rows]
```
