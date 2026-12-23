"""用两条短序列检查 CRF 得分、归一化和回溯。"""

import argparse
from itertools import product

import mindspore as ms
import numpy as np

from .model import compute_normalizer, compute_score, post_decode, sequence_mask, viterbi_decode


def path_score(path, emissions, transitions, start, end):
    score = start[path[0]] + end[path[-1]]
    score += sum(emissions[step, tag] for step, tag in enumerate(path))
    score += sum(transitions[left, right] for left, right in zip(path, path[1:]))
    return score


def main():
    parser = argparse.ArgumentParser(description="检查 CRF 两处填空")
    parser.add_argument("--device", choices=("CPU", "GPU", "Ascend"), default="CPU")
    args = parser.parse_args()
    ms.set_context(mode=ms.PYNATIVE_MODE, device_target=args.device)

    emissions = np.array(
        [
            [[0.5, -0.2], [0.45, 0.15]],
            [[-0.2, 0.8], [-0.9, 0.1]],
            [[0.5, 0.2], [15.0, -15.0]],
        ],
        dtype=np.float32,
    )
    tags = np.array([[0, 1], [1, 0], [1, 0]], dtype=np.int32)
    lengths = [3, 2]
    transitions = np.array([[0.2, 0.1], [0.3, -0.1]], dtype=np.float32)
    start = np.array([0.1, -0.2], dtype=np.float32)
    end = np.array([0.0, 0.3], dtype=np.float32)
    expected_gold, expected_norm, expected_paths = [], [], []

    for row, length in enumerate(lengths):
        paths = list(product(range(start.size), repeat=length))
        scores = [path_score(path, emissions[:, row], transitions, start, end) for path in paths]
        expected_gold.append(path_score(tags[:length, row], emissions[:, row], transitions, start, end))
        expected_norm.append(np.logaddexp.reduce(scores))
        expected_paths.append(list(paths[np.argmax(scores)]))

    mask = sequence_mask(ms.Tensor(lengths, ms.int32), emissions.shape[0])
    emissions, transitions, start, end = map(ms.Tensor, (emissions, transitions, start, end))
    gold = compute_score(emissions, ms.Tensor(tags), ms.Tensor(lengths, ms.int32), mask, transitions, start, end)
    np.testing.assert_allclose(gold.asnumpy(), expected_gold, rtol=1e-5, atol=1e-6)
    print("TODO 3 通过：金标路径分数与直接相加一致。")
    norm = compute_normalizer(emissions, mask, transitions, start, end)
    np.testing.assert_allclose(norm.asnumpy(), expected_norm, rtol=1e-5, atol=1e-6)
    print("TODO 4 通过：归一化项与穷举结果一致。")
    score, history = viterbi_decode(emissions, mask, transitions, start, end)
    assert post_decode(score, history, lengths) == expected_paths, "Viterbi 回溯与穷举结果不同"
    print("Viterbi 通过：最优路径及长度正确。")


if __name__ == "__main__":
    main()
