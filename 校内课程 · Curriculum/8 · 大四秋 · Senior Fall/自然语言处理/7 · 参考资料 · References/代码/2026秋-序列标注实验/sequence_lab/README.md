# HMM 与 LSTM-CRF 序列标注实验

打开《序列标注实验手册.docx》，按顺序补代码、检查、训练和提交。以下命令在 `sequence_lab` 根目录运行。也可打开 `SequenceLabeling.ipynb`，逐个运行单元格。

| 文件 | 要做什么 |
| --- | --- |
| `hmm_ner.py` | 补 Viterbi 的逐字更新和回溯（TODO 1、2） |
| `lstm/model.py` | 补 CRF 的金标路径得分和归一化递推（TODO 3、4） |
| `实验报告.docx` | 填两组实体级指标和一个预测实例，回答两道题 |

```bash
python hmm_ner.py check
python hmm_ner.py train
python hmm_ner.py eval
python -m lstm.check --device GPU
python -m lstm.train --device GPU --epochs 3
python show_case.py
```

GPU 训练使用预装 MindSpore 的课程镜像。CPU 实例把检查和训练命令的 `GPU` 改为 `CPU`。训练命令末尾加 `--quick` 可检查流程，单独写入 `outputs/quick`。

两种模型都用 `data/train.json` 的 10,748 条文本训练，用 `data/dev.json` 的 1,343 条文本验证。每条记录的实体按类型和字符区间标注，下标从 0 开始，包含区间两端。若实体重叠，预处理优先保留较长的实体。数据来自课程现有命名实体识别实验，供本课程使用。

填写报告后，将 `实验报告.docx` 放在 `sequence_lab` 根目录。把命令中的学号和姓名换成自己的，运行 `python make_submission.py --name 学号_姓名`，下载生成的 ZIP。
