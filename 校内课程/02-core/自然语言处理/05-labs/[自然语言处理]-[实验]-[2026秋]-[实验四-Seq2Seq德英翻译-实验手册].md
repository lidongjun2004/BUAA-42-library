# 自然语言处理 实验四：Seq2Seq 德英翻译实验手册（2026 秋）

> 转录自 2026 秋《自然语言处理》实验四官方学生材料包 `Seq2Seq实验手册.docx`。

用德语图像描述生成英文译文：在 `model.py` 中补齐四处核心代码，再固定其他设置，比较 teacher forcing 比例 `0.5` 和 `1.0` 下的表现。

## 一、接入 ModelArts

在华为云 ModelArts 左侧打开 Notebook，启动课程实例并接入 JupyterLab。新建实例时选择课程指定的资源池、GPU 和配套 MindSpore 镜像，自动停止设为 4 小时。

将学生材料包上传到 `work` 目录，打开 Terminal 后解压并检查环境：

```bash
cd /home/ma-user/work
python -m zipfile -e lab_seq2seq_student.zip .
cd seq2seq_lab
python -c "import mindspore; print(mindspore.__version__)"
```

若使用 CPU 实例，将下文命令中的 `GPU` 改为 `CPU`。

## 二、补齐四处代码

| 位置 | 要补的操作 |
| --- | --- |
| `TODO 1` 编码器 | 拼接前向和后向 GRU 的最后状态，再投影成解码器的初始状态 |
| `TODO 2` 注意力 | 给德语各位置打分，屏蔽 `PAD` 位置，再对有效位置做 softmax |
| `TODO 3` 训练解码 | 按 teacher forcing 比例在参考词和模型预测词之间选下一步输入 |
| `TODO 4` 贪心解码 | 每步取分数最高的词作为输出和下一步输入，从 `BOS` 开始，生成 `EOS` 就结束该句 |

## 三、先自检再试跑

```bash
python check.py --device GPU
python train.py --device GPU --ratio 0.5 --quick
```

试跑用于检查训练和解码流程能否完整走通。也可以直接打开 `Seq2Seq.ipynb`，选择预装 MindSpore 的内核按单元格执行。

## 四、训练、读结果与提交

### 1. 运行两组实验

课堂使用 Multi30K 德英语料，默认训练、验证、测试分别为 3,000、300、1,000 对。两组实验使用同一数据和随机种子，均训练 20 轮：

```bash
python train.py --device GPU --ratio 0.5 --epochs 20
python train.py --device GPU --ratio 1.0 --epochs 20
```

| 设置 | 结果目录 |
| --- | --- |
| `teacher forcing 0.5` | `outputs/tf_0.5/` |
| `teacher forcing 1.0` | `outputs/tf_1.0/` |

### 2. 读取结果并对比样例

从每组 `metrics.json` 读取最低验证损失（`validation_loss`）和测试 BLEU-4（`bleu`）。查看两份 `translations.tsv`，选取同一行对照参考译文指出具体差异：

```bash
python show_case.py
```

要查看指定句子，可在命令末尾加 `--index 12`（将 `12` 替换为目标测试行号）。

### 3. 打包提交

将填好的实验报告放回 `seq2seq_lab` 目录，将命令中的学号与姓名替换为本人信息：

```bash
python make_submission.py --name 学号_姓名
```

下载并提交 `学号_姓名_Seq2Seq.zip`（包含修改后的 `model.py`、两组指标和译文以及实验报告）。下载完成后请停止 Notebook 实例。
