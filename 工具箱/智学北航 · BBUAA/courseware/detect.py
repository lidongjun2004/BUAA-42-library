"""课件逐页检测：把黑屏、桌面、二维码、文本类信号合并成一套检测器。

阈值与关键词全部来自同目录的 rules.json，本文件不内置任何判据常量。
每个检测器返回信号（name / level / score），由 page_action 汇总成 keep/review/drop。

单独使用（不依赖 courseware/__init__.py）：

    import importlib.util, pathlib
    spec = importlib.util.spec_from_file_location("cw_detect", pathlib.Path("courseware/detect.py"))
    detect = importlib.util.module_from_spec(spec); spec.loader.exec_module(detect)
    rules = detect.load_rules()
    result = detect.detect_page(jpeg_bytes, ocr_text, rules)
"""

from __future__ import annotations

import hashlib
import io
import json
import re
from pathlib import Path
from typing import Any

RULES_PATH = Path(__file__).with_name("rules.json")

__all__ = [
    "RULES_PATH",
    "load_rules",
    "rules_sha256",
    "image_signals",
    "text_signals",
    "student_id_signals",
    "detect_page",
    "page_action",
]


def load_rules(path: str | Path | None = None) -> dict[str, Any]:
    """读取 rules.json。"""
    return json.loads(Path(path or RULES_PATH).read_text(encoding="utf-8"))


def rules_sha256(path: str | Path | None = None) -> str:
    """rules.json 的 sha256，写进 decisions 里用来锁定判定依据。"""
    return hashlib.sha256(Path(path or RULES_PATH).read_bytes()).hexdigest()


def _signal(name: str, level: str, score: float | int | None = None) -> dict[str, Any]:
    return {"name": name, "level": level, "score": score}


# ---------- 图像类 ----------


def _dense_region(gray: Any, spec: dict[str, Any]) -> bool:
    """页面上是否存在高跳变密度区域（模块很小的密集二维码特征）。"""
    import cv2
    import numpy as np

    box = spec["dense_box"]
    bw = gray < spec["binarize_below"]
    transitions = np.zeros(gray.shape, np.uint8)
    transitions[:, :-1] |= bw[:, :-1] != bw[:, 1:]
    transitions[:-1, :] |= bw[:-1, :] != bw[1:, :]
    density = cv2.boxFilter(transitions.astype(np.float32), -1, (box, box))
    return float((density > spec["dense_density"]).mean()) >= spec["dense_min_frac"]


def _qr_area(gray: Any, spec: dict[str, Any]) -> float:
    """多尺度二维码检测，返回二维码占整页面积的最大比例。

    只认能解出内容的二维码（detectAndDecode）：只做定位的 detect() 在纯文字页上
    会返回垃圾四边形，实测 330 页里 51 页误报。检测异常按无二维码处理。
    """
    import cv2

    detector = cv2.QRCodeDetector()
    height, width = gray.shape
    page_area = float(height * width)

    def scan(images: list[Any]) -> float:
        """在一组变体上找二维码，返回占整页面积的最大比例（坐标先缩回页面空间）。"""
        best = 0.0
        for image in images:
            try:
                text, points, _straight = detector.detectAndDecode(image)
            except Exception:  # 含 cv2.error：单帧检测失败不抛
                continue
            if not text or points is None:
                continue
            scale_x = width / image.shape[1]
            scale_y = height / image.shape[0]
            for corner in points:
                x1, y1 = corner.min(axis=0)
                x2, y2 = corner.max(axis=0)
                box_w = (x2 - x1) * scale_x
                box_h = (y2 - y1) * scale_y
                if box_h <= 0 or not (spec["aspect_min"] <= box_w / box_h <= spec["aspect_max"]):
                    continue
                best = max(best, float(box_w * box_h) / page_area)
        return best

    def tiles() -> list[Any]:
        rows, cols, overlap = spec["tile_rows"], spec["tile_cols"], spec["tile_overlap"]
        found = []
        for row in range(rows):
            for col in range(cols):
                y0 = max(0, int(height * row / rows * overlap))
                y1 = min(height, int(height * (row + 1) / rows * (2 - overlap)))
                x0 = max(0, int(width * col / cols * overlap))
                x1 = min(width, int(width * (col + 1) / cols * (2 - overlap)))
                tile = gray[y0:y1, x0:x1]
                if tile.shape[0] >= spec["tile_min_px"] and tile.shape[1] >= spec["tile_min_px"]:
                    found.append(tile)
        return found

    def upscaled(images: list[Any]) -> list[Any]:
        scale = spec["upscale"]
        return [cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC) for image in images]

    # 按层来：整图解出就停。分块变体在裁剪图上解出的四边形会偏大（实测 165px 对真值 99px），
    # 只在整图没结果时用，避免把面积算大而误判成大二维码。
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    best = scan([gray, binary])
    if best == 0.0 and _dense_region(gray, spec):
        best = scan(upscaled([gray]))
    if best == 0.0:
        best = scan(tiles())
    if best == 0.0 and _dense_region(gray, spec):
        best = scan(upscaled(tiles()))
    return best


def _qr_density_boxes(gray: Any, spec: dict[str, Any]) -> list[tuple[int, int, int, int]]:
    """提出二维码形状候选方框：高跳变密度 + 近似方形 + 黑白各半 + 中线跳变。

    只提候选，不下结论：密集插图页同样满足这些形状条件，必须由调用方解码验证。
    """
    import cv2
    import numpy as np

    height, width = gray.shape
    box = spec["box"]
    bw = gray < spec["binarize_below"]
    transitions = np.zeros(gray.shape, np.uint8)
    transitions[:, :-1] |= bw[:, :-1] != bw[:, 1:]
    transitions[:-1, :] |= bw[:-1, :] != bw[1:, :]
    density = cv2.boxFilter(transitions.astype(np.float32), -1, (box, box))
    mask = (density > spec["density"]).astype(np.uint8)
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask, 8)
    boxes: list[tuple[int, int, int, int]] = []
    for index in range(1, count):
        x, y, w, h, _area = stats[index]
        if w < spec["min_side_px"] or h < spec["min_side_px"]:
            continue
        aspect = w / float(h)
        frac = (w * h) / float(width * height)
        if not (spec["aspect_min"] <= aspect <= spec["aspect_max"]):
            continue
        if not (spec["area_frac_min"] <= frac <= spec["area_frac_max"]):
            continue
        black_frac = float(bw[y:y + h, x:x + w].mean())
        if not (spec["black_frac_min"] <= black_frac <= spec["black_frac_max"]):
            continue
        middle_row = bw[y + h // 2, x:x + w]
        middle_col = bw[y:y + h, x + w // 2]
        for line in (middle_row, middle_col):
            if int(np.abs(np.diff(line.astype(np.int8))).sum()) < spec["min_transitions"]:
                break
        else:
            boxes.append((int(x), int(y), int(w), int(h)))
    return boxes


def _qr_from_boxes(gray: Any, density_spec: dict[str, Any]) -> float:
    """对形状候选逐个解码验证，返回解出内容的候选占整页面积的最大比例。"""
    import cv2

    height, width = gray.shape
    page_area = float(height * width)
    detector = cv2.QRCodeDetector()
    margin = density_spec["verify_margin"]
    scale = density_spec["verify_upscale"]
    best = 0.0
    for x, y, w, h in _qr_density_boxes(gray, density_spec):
        pad_x, pad_y = int(w * margin), int(h * margin)
        crop = gray[
            max(0, y - pad_y):min(height, y + h + pad_y),
            max(0, x - pad_x):min(width, x + w + pad_x),
        ]
        if crop.size == 0:
            continue
        try:
            text, points, _straight = detector.detectAndDecode(
                cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC),
            )
        except Exception:
            continue
        if text and points is not None:
            best = max(best, float(w * h) / page_area)
    return best


def image_signals(data: bytes, rules: dict[str, Any]) -> list[dict[str, Any]]:
    """图像类检测器：黑屏、桌面蓝边、顶部色条、二维码。解码失败抛 ValueError。"""
    import numpy as np
    from PIL import Image

    spec = rules["image"]
    try:
        with Image.open(io.BytesIO(data)) as image:
            gray = np.asarray(image.convert("L"))
            rgb = np.asarray(image.convert("RGB"))
    except Exception as exc:
        raise ValueError(f"图片解码失败：{exc}") from exc

    signals: list[dict[str, Any]] = []

    black = spec["black"]
    # 真黑屏几乎是纯色：深色背景的动画课件也很暗，但有亮的文字和线条、灰度起伏大，不能只看暗像素比例。
    mean = float(gray.mean())
    std = float(gray.std())
    bright_ratio = float((gray > black["bright_value"]).mean())
    if mean < black["mean_max"] and std < black["std_max"] and bright_ratio < black["bright_ratio_max"]:
        signals.append(_signal("black", black["level"], round(mean, 2)))

    height, width, _ = rgb.shape
    edge = spec["blue_edge"]
    strip = max(edge["strip_min_px"], int(width * edge["strip_frac"]))
    edge_scores = []
    for band in (rgb[:, :strip, :], rgb[:, -strip:, :]):
        values = band.astype(int)
        red, green, blue = values[..., 0], values[..., 1], values[..., 2]
        mask = (
            (blue > edge["blue_min"])
            & (blue - red > edge["blue_minus_red_min"])
            & (blue - green > edge["blue_minus_green_min"])
        )
        edge_scores.append(float(mask.mean()))
    edge_score = min(edge_scores)
    if edge_score >= edge["score_min"]:
        signals.append(_signal("blue_edge", edge["level"], round(edge_score, 3)))

    bar = spec["top_bar"]
    band = rgb[: max(bar["band_min_px"], int(height * bar["band_frac"])), :, :].astype(int)
    red, green, blue = band[..., 0], band[..., 1], band[..., 2]
    deep = (
        (blue > bar["blue_min"])
        & (blue < bar["blue_max"])
        & (blue - red > bar["blue_minus_red_min"])
        & (blue - green > bar["blue_minus_green_min"])
    )
    bar_score = float(deep.mean())
    if bar_score >= bar["score_min"]:
        signals.append(_signal("top_bar", bar["level"], round(bar_score, 3)))

    qr = dict(spec["qr"])
    qr["binarize_below"] = spec["qr_density"]["binarize_below"]
    area = _qr_area(gray, qr)
    if area == 0.0:
        area = _qr_from_boxes(gray, spec["qr_density"])
    if area >= qr["drop_area"]:
        signals.append(_signal("qr", qr["level_large"], round(area, 4)))
    elif area >= qr["review_area"]:
        signals.append(_signal("qr_small", qr["level"], round(area, 4)))

    return signals


# ---------- 文本类 ----------


def _text_rule_hit(text: str, spec: dict[str, Any]) -> bool:
    if not all(keyword in text for keyword in spec.get("all", [])):
        return False
    any_keywords = spec.get("any", [])
    groups = spec.get("all_groups", [])
    if not any_keywords and not groups:
        return True
    # min_distinct：要求命中多个不同的词，避免 Office 功能区里的单个词造成误判。
    matched = [keyword for keyword in any_keywords if keyword in text]
    if len(matched) >= spec.get("min_distinct", 1):
        return True
    return any(all(keyword in text for keyword in group) for group in groups)


def text_signals(text: str, rules: dict[str, Any]) -> list[dict[str, Any]]:
    """文本类检测器：桌面、签到、登录、名单页、聊天窗口、会议成员列表。"""
    if not text:
        return []
    signals: list[dict[str, Any]] = []
    for name, spec in rules["text"].items():
        if not _text_rule_hit(text, spec):
            continue
        level = spec["level"]
        upgrade = spec.get("upgrade_with_any")
        if upgrade and any(keyword in text for keyword in upgrade):
            level = spec["level_with"]
        signals.append(_signal(name, level))
    return signals


def student_id_signals(text: str, rules: dict[str, Any]) -> list[dict[str, Any]]:
    """学号规则：带上下文才 drop，只命中 1-2 个且无上下文判 review。

    返回的信号只带命中个数，不带具体学号或姓名。
    """
    if not text:
        return []
    spec = rules["student_id"]
    ids = set(re.findall(spec["pattern"], text))
    if len(ids) < spec["review_min_distinct"]:
        return []
    if any(keyword in text for keyword in spec["context"]):
        return [_signal("student_id_context", spec["level_drop"], len(ids))]
    # 姓名列表特征要至少两对「中文姓名 + 学号」：单个「词 + 数字」在数字表格里太常见。
    if len(re.findall(spec["name_pattern"], text)) >= spec["name_min_matches"]:
        return [_signal("student_id_name", spec["level_drop"], len(ids))]
    if len(ids) >= spec["drop_min_distinct"]:
        return [_signal("student_id_multi", spec["level_drop"], len(ids))]
    return [_signal("student_id_single", spec["level_review"], len(ids))]


# ---------- 汇总 ----------


def _reason(signal: dict[str, Any]) -> str:
    score = signal.get("score")
    if score is None:
        return signal["name"]
    if isinstance(score, int):
        return f"{signal['name']}:{score}"
    return f"{signal['name']}:{score:g}"


def page_action(signals: list[dict[str, Any]], rules: dict[str, Any]) -> tuple[str, list[str]]:
    """信号 -> (action, reasons)。action 只有 keep/review/drop。"""
    policy = rules["policy"]
    order = policy["levels"]
    level = max((order.index(signal["level"]) for signal in signals), default=0)
    # keep 级的信号只是佐证，不写进 reasons。
    actionable = [signal for signal in signals if order.index(signal["level"]) > 0]
    reasons = sorted(
        (_reason(signal) for signal in actionable),
        key=lambda reason: (-level, reason),
    )[: policy["max_reasons"]]
    return order[level], reasons


def detect_page(data: bytes, text: str, rules: dict[str, Any]) -> dict[str, Any]:
    """对一页同时跑图像与文本检测器，返回 {action, reasons, signals}。"""
    signals = image_signals(data, rules) + text_signals(text, rules) + student_id_signals(text, rules)
    names = {signal["name"] for signal in signals}
    for signal in signals:
        spec = rules["image"].get(signal["name"])
        if not spec:
            continue
        partners = spec.get("upgrade_with_signals")
        if partners is None and spec.get("upgrade_with_signal"):
            partners = [spec["upgrade_with_signal"]]
        if partners and any(partner in names for partner in partners):
            signal["level"] = spec["level_with"]
    action, reasons = page_action(signals, rules)
    return {"action": action, "reasons": reasons, "signals": signals}
