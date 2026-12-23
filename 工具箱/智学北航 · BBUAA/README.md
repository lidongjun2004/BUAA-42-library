# 智学北航课件工具 · BBUAA

## 来源

- 上游项目：[aleafofwutong/BBUAA](https://github.com/aleafofwutong/BBUAA)，作者 aleafofwutong（部分提交署名 firmiana）。本目录复制自上游提交 `9244444`（2026-09-20）。
- 上游仓库没有许可证文件，代码版权归原作者。上游自带的说明见 [README.upstream.md](README.upstream.md)。
- `assemble/`、`tests/test_favorites.py`、`tests/test_ppt_filter.py`、`start.py`、`setup.sh`、`start_bbuaa.sh`、`requirement.txt`、`.gitignore` 来自上游；`courseware/` 和 `tests/test_courseware_*.py` 是本资料库为整理课件新写的。

## 相对上游的改动

- `assemble/ppt_filter.py`：二维码检测抛出 OpenCV 异常时按「没有二维码」处理，单帧比较出错时保留该帧，不再让整讲失败；每帧的二维码只检测一次。`tests/test_ppt_filter.py` 补了对应的回归测试。
- 新增 `courseware/`：抓取、判定、合成三步，见下文。

## courseware：整理课堂回放课件

1. 抓取原件 `courseware.fetch`：以「讲」为单位并发下载 PPT 时间轴截图，服务器返回的 JPEG 原字节写入原件库 `<root>/raw/<course_id>/<sub_id>/`，附带 manifest 和每页的 sha256。已有的原件不会被覆盖。网络或接口出错的讲记为 failed，再次运行时只补抓缺的页；接口正常但没有截图的讲记为 empty。
2. 逐页判定 `courseware.decide`：相邻相似页去重，再检测黑屏、电脑桌面、签到二维码、登录框、聊天和会议窗口、学生名单和学号，每页给出 keep、drop 或 review，写入 `<root>/decisions/`，并为 drop 和 review 页生成复核拼图。所有阈值和关键词只写在 `courseware/rules.json` 里。学号样式的数字只出现 1–2 个、同页又没有名单类字样时判 review，交给人工。
3. 合成成品 `courseware.build`：按判定结果和人工覆盖文件 `<root>/overrides.json` 把保留页写成 PDF，同时输出原件页号到成品页号的映射。JPEG 原字节直接嵌入，不重新压缩。还有未处理的 review 页时报错并列出页号（可用 `--review-as keep|drop` 统一处理）；成品超过 100 MiB 时报错。

在本目录下运行：

```bash
python -m assemble.sso_login -o assemble/cookies.json
python -m courseware.fetch --cookies assemble/cookies.json --root /tmp/bbuaa --course-id 138926 --lectures 11
python -m courseware.decide --root /tmp/bbuaa --course 138926
python -m courseware.build --root /tmp/bbuaa --course-id 138926 --sub-id <sub_id> --out out.pdf
```

## 注意

- `assemble/cookies.json` 是登录凭证，已被 `.gitignore` 排除，不要提交。
- OCR 用 macOS Vision：`courseware/ocr/ocrtool.swift` 第一次运行时用 swiftc 编译到 `~/.cache/bbuaa-ocr/`，只能在 macOS 上用。`decide` 加 `--ocr` 才会对缺少文字缓存的页跑 OCR。
- 测试：`python -m unittest tests.test_ppt_filter tests.test_courseware_store tests.test_courseware_pdf tests.test_courseware_build tests.test_courseware_fetch tests.test_courseware_detect tests.test_courseware_decide`。
