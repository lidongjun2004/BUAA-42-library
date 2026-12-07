"""在去年最大匹配代码的函数接口上完成 TODO。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
dic = frozenset(
    x.strip() for x in (ROOT / "词典/pku_training_words.utf8")
    .read_text(encoding="utf-8").splitlines() if x.strip()
)
maxlen = max(map(len, dic))


def FMM(txt):
    """前向最大匹配。返回按原文顺序排列的词列表。"""
    result = []
    idx = 0
    n = len(txt)
    while idx < n:
        end = min(n, idx + maxlen)
        while end > idx + 1 and txt[idx:end] not in dic:
            end -= 1
        result.append(txt[idx:end])
        idx = end
    return result


def BMM(txt):
    """后向最大匹配。返回结果仍必须按原文顺序排列。"""
    result = []
    end = len(txt)
    while end > 0:
        start = max(0, end - maxlen)
        while start < end - 1 and txt[start:end] not in dic:
            start += 1
        result.append(txt[start:end])
        end = start
    result.reverse()
    return result


def BM(fmm, bmm):
    """双向消歧。fmm/bmm 均为正序词列表，沿用原稿打平规则。"""
    if len(fmm) != len(bmm):
        return fmm if len(fmm) < len(bmm) else bmm
    fmm_single = sum(1 for word in fmm if len(word) == 1)
    bmm_single = sum(1 for word in bmm if len(word) == 1)
    if fmm_single < bmm_single:
        return fmm
    return bmm
