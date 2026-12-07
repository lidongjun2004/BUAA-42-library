"""改编自课程使用的 MindSpore 2.2 序列标注教程。"""

import mindspore as ms
from mindspore import nn, ops
from mindspore.common.initializer import Uniform, initializer


def sequence_mask(lengths, max_length):
    # 行是时间步，列是样本。只有真实字符位置为 True。
    positions = ops.arange(0, max_length, 1).astype(lengths.dtype)
    return positions.expand_dims(1) < lengths.expand_dims(0)


def compute_score(emissions, tags, lengths, mask, transitions, start, end):
    """计算每个样本的金标路径分数。emissions 的维度为 [时间, 批量, 标签]。"""
    time_steps, batch_size = tags.shape
    rows = ops.arange(0, batch_size, 1).astype(tags.dtype)
    first_tags = tags[0]
    score = start[first_tags] + emissions[0, rows, first_tags]

    for step in range(1, time_steps):
        previous, current = tags[step - 1], tags[step]
        step_score = transitions[previous, current] + emissions[step, rows, current]
        score = ops.where(mask[step], score + step_score, score)

    # 每条句子在各自的最后一个真实字符处结束。
    last_tags = tags[lengths - 1, rows]
    return score + end[last_tags]


def compute_normalizer(emissions, mask, transitions, start, end):
    """递推计算 log Σ exp(路径分数)，每句得到一个归一化项。"""
    score = start + emissions[0]

    for step in range(1, emissions.shape[0]):
        previous = score.expand_dims(2)  # [批量, 上一个标签, 1]
        current = emissions[step].expand_dims(1)  # [批量, 1, 当前标签]
        next_score = ops.logsumexp(previous + transitions + current, 1)
        score = ops.where(mask[step].expand_dims(1), next_score, score)

    # 各终点标签的路径先加结束分数，再一起归一化。
    return ops.logsumexp(score + end, 1)


def viterbi_decode(emissions, mask, transitions, start, end):
    """保留最高分和回溯索引，供预测时恢复最优 BIO 序列。"""
    score = start + emissions[0]
    history = []
    for step in range(1, emissions.shape[0]):
        candidates = score.expand_dims(2) + transitions + emissions[step].expand_dims(1)
        history.append(candidates.argmax(axis=1))
        next_score = candidates.max(axis=1)
        score = ops.where(mask[step].expand_dims(1), next_score, score)
    return score + end, history


def post_decode(final_score, history, lengths):
    """逐句从最高分终点回溯，输出每条句子的实际标签编号。"""
    last_tags = final_score.argmax(axis=1).asnumpy()
    backpointers = ops.stack(history).asnumpy() if history else None
    paths = []
    for row, length in enumerate(lengths):
        path = [int(last_tags[row])]
        for step in range(length - 2, -1, -1):
            path.append(int(backpointers[step, row, path[-1]]))
        paths.append(path[::-1])
    return paths


class CRF(nn.Cell):
    def __init__(self, num_tags):
        super().__init__()
        self.start = ms.Parameter(initializer(Uniform(0.1), (num_tags,)), name="start")
        self.end = ms.Parameter(initializer(Uniform(0.1), (num_tags,)), name="end")
        self.transitions = ms.Parameter(
            initializer(Uniform(0.1), (num_tags, num_tags)), name="transitions"
        )

    def construct(self, emissions, lengths, tags=None, valid_count=None):
        emissions = emissions.swapaxes(0, 1)  # 调整为 [时间, 批量, 标签]。
        mask = sequence_mask(lengths, emissions.shape[0])
        if tags is None:
            return viterbi_decode(emissions, mask, self.transitions, self.start, self.end)

        tags = tags.swapaxes(0, 1)
        gold_score = compute_score(emissions, tags, lengths, mask, self.transitions, self.start, self.end)
        normalizer = compute_normalizer(emissions, mask, self.transitions, self.start, self.end)
        losses = normalizer - gold_score
        return losses[:valid_count].mean()  # 只平均本批真实样本的损失。


class BiLSTMCRF(nn.Cell):
    def __init__(self, vocab_size, embedding_dim, hidden_dim, num_tags, padding_idx=0):
        super().__init__()
        self.embedding = nn.Embedding(vocab_size, embedding_dim, padding_idx=padding_idx)
        self.lstm = nn.LSTM(embedding_dim, hidden_dim // 2, bidirectional=True, batch_first=True)
        self.hidden_to_tag = nn.Dense(hidden_dim, num_tags, weight_init="he_uniform")
        self.crf = CRF(num_tags)

    def construct(self, inputs, lengths, tags=None, valid_count=None):
        embeddings = self.embedding(inputs)  # 字符编号查表得到向量。
        encoded, _ = self.lstm(embeddings, seq_length=lengths)  # 两个方向读取上下文。
        emissions = self.hidden_to_tag(encoded)  # 每个位置输出各标签的分数。
        return self.crf(emissions, lengths, tags, valid_count)
