"""最少词数的最短路径分词，保留去年函数名。"""
from 最大匹配 import dic, maxlen


def shortestPath(text):
    """每个合法词的代价为 1，单字也允许作为回退边。"""
    n = len(text)
    f = [n + 1] * (n + 1)
    previous = [-1] * (n + 1)
    f[0] = 0
    for i in range(n):
        for j in range(i + 1, min(n, i + maxlen) + 1):
            if j - i > 1 and text[i:j] not in dic:
                continue
            cost = f[i] + 1
            if cost < f[j]:
                f[j] = cost
                previous[j] = i
    result = []
    pos = n
    while pos > 0:
        prev = previous[pos]
        result.append(text[prev:pos])
        pos = prev
    result.reverse()
    return result
