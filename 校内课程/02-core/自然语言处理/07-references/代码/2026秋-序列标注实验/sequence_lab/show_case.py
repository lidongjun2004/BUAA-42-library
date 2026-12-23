import argparse
import json
from pathlib import Path


def read_predictions(filename):
    with (Path('outputs') / filename).open(encoding='utf-8') as source:
        return {row['index']: row for row in map(json.loads, source)}


def format_entities(entities):
    return '；'.join(
        f"{entity['text']}（{entity['type']}，{entity['start']}–{entity['end']}）"
        for entity in entities
    ) or '无'


def main():
    parser = argparse.ArgumentParser(description='查看同一条验证文本的实体识别结果')
    parser.add_argument('--index', type=int, help='验证集编号，从1开始')
    index = parser.parse_args().index
    try:
        hmm = read_predictions('hmm_predictions.jsonl')
        lstm = read_predictions('lstm_predictions.jsonl')
    except FileNotFoundError:
        parser.exit(1, '请先完成 HMM 验证和 LSTM-CRF 正式训练。\n')

    if not hmm or set(hmm) != set(lstm):
        parser.exit(1, '两份结果的验证样本编号不一致。\n')
    if index is None:
        index = next((i for i in hmm if hmm[i]['pred_entities'] != lstm[i]['pred_entities']), min(hmm))
    if index not in hmm:
        parser.error(f'找不到验证集编号 {index}')
    left, right = hmm[index], lstm[index]
    if left['text'] != right['text'] or left['gold_entities'] != right['gold_entities']:
        parser.exit(1, '该编号的文本或标准答案不一致，请重新运行两种模型。\n')
    print('编号', index)
    print('文本', left['text'])
    print('标准答案', format_entities(left['gold_entities']))
    print('HMM', format_entities(left['pred_entities']))
    print('LSTM-CRF', format_entities(right['pred_entities']))


if __name__ == '__main__':
    main()
