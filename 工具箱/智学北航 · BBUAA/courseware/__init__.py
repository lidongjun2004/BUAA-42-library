# -*- coding: utf-8 -*-
"""智学北航课堂回放课件工具：抓取 → 不可变原件库 → 无损 PDF 合成。

模块划分：
- client：classroom 接口封装（显式 cookie 路径；时间轴 ok / empty / failed 判定）
- store ：原件库读写（raw/<course_id>/<sub_id>/，页级 sha256，原子写入）
- fetch ：以「讲」为粒度的并发抓取与断点续抓
- pdf   ：JPEG 原字节直嵌 PDF（DCTDecode），逐页流式
- build ：raw + decisions + overrides → 成品 PDF 与页码映射

子模块按需导入，避免只用 store / pdf 时被迫加载 assemble。
"""

__version__ = "0.1.0"
