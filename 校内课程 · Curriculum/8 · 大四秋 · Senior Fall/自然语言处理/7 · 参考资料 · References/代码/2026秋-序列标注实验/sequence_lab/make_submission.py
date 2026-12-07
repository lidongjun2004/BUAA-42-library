import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


SUBMISSION_FILES = (
    'hmm_ner.py',
    'lstm/model.py',
    'outputs/hmm_metrics.json',
    'outputs/lstm_metrics.json',
    'outputs/hmm_predictions.jsonl',
    'outputs/lstm_predictions.jsonl',
    '实验报告.docx',
)


def main():
    parser = argparse.ArgumentParser(description='生成序列标注实验作业压缩包')
    parser.add_argument('--name', required=True, help='学号_姓名')
    name = parser.parse_args().name.strip()
    if not name or any(char in name for char in '/\\:*?"<>|'):
        parser.error('请按 学号_姓名 填写文件名')

    missing = [filename for filename in SUBMISSION_FILES if not Path(filename).is_file()]
    if missing:
        parser.exit(1, '缺少下列文件：\n' + '\n'.join(missing) + '\n')
    for filename in SUBMISSION_FILES[:2]:
        if 'raise NotImplementedError' in Path(filename).read_text(encoding='utf-8'):
            parser.exit(1, f'请先完成 {filename} 中的 TODO。\n')

    destination = Path(f'{name}_序列标注.zip')
    temporary = destination.with_suffix('.zip.tmp')
    try:
        with ZipFile(temporary, 'w', compression=ZIP_DEFLATED) as archive:
            for filename in SUBMISSION_FILES:
                archive.write(filename, arcname=filename)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    print(destination.name)


if __name__ == '__main__':
    main()
