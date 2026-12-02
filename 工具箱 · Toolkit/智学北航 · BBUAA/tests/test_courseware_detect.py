"""courseware/detect.py 与 rules.json 的测试。"""

from __future__ import annotations

import importlib.util
import io
import sys
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
from PIL import Image, ImageDraw

TK_ROOT = Path(__file__).resolve().parent.parent


def _load(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, TK_ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # 注册后才能被 multiprocessing 按模块名 pickle
    spec.loader.exec_module(module)
    return module


detect = _load("cw_detect", "courseware/detect.py")


def jpeg(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=92)
    return buffer.getvalue()


def solid(color: tuple[int, int, int], size: tuple[int, int] = (640, 360)) -> bytes:
    return jpeg(Image.new("RGB", size, color))


def qr_page(side: int, size: tuple[int, int] = (640, 360)) -> bytes:
    image = Image.new("RGB", size, "white")
    qr = Image.fromarray(cv2.QRCodeEncoder_create().encode("check-in")).convert("RGB")
    nearest = getattr(Image, "Resampling", Image).NEAREST
    image.paste(qr.resize((side, side), nearest), (20, 20))
    return jpeg(image)


class RulesTests(unittest.TestCase):
    def test_rules_load_and_hash_is_stable(self) -> None:
        rules = detect.load_rules()
        self.assertEqual(rules["schema"], 1)
        self.assertEqual(detect.rules_sha256(), detect.rules_sha256())
        self.assertEqual(len(detect.rules_sha256()), 64)

    def test_thresholds_come_from_rules_not_code(self) -> None:
        """把规则里的阈值改掉，判定必须跟着变（说明阈值只在 rules.json 里）。"""
        rules = detect.load_rules()
        white = solid((255, 255, 255))
        self.assertEqual(detect.image_signals(white, rules), [])
        rules["image"]["black"].update({"mean_max": 256, "std_max": 1e9, "bright_ratio_max": 1.1})
        self.assertEqual(detect.image_signals(white, rules)[0]["name"], "black")

    def test_keywords_come_from_rules_not_code(self) -> None:
        rules = detect.load_rules()
        self.assertEqual(detect.text_signals("无关内容", rules), [])
        rules["text"]["no_signal_text"]["any"] = ["无关内容"]
        self.assertEqual(detect.text_signals("无关内容", rules)[0]["name"], "no_signal_text")


class ImageSignalTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = detect.load_rules()

    def test_black_frame_is_drop(self) -> None:
        result = detect.detect_page(solid((0, 0, 0)), "", self.rules)
        self.assertEqual(result["action"], "drop")
        self.assertIn("black", result["reasons"][0])

    def test_dark_theme_slide_is_not_black(self) -> None:
        # 深色背景动画课件：均值约 20，但有亮的方框和文字（2% 左右的亮像素）。
        image = Image.new("RGB", (640, 360), (18, 18, 20))
        draw = ImageDraw.Draw(image)
        draw.rectangle((200, 120, 440, 240), outline=(230, 200, 80), width=2)
        for y in range(150, 220, 14):
            draw.line((230, y, 410, y), fill=(220, 220, 220), width=2)
        buf = io.BytesIO()
        image.save(buf, "JPEG", quality=90)
        names = [s["name"] for s in detect.image_signals(buf.getvalue(), self.rules)]
        self.assertNotIn("black", names)

    def test_normal_slide_is_keep(self) -> None:
        image = Image.new("RGB", (640, 360), (250, 250, 250))
        for x in range(0, 640, 8):
            for y in range(0, 360, 8):
                image.putpixel((x, y), (20, 20, 20))
        self.assertEqual(detect.detect_page(jpeg(image), "", self.rules)["action"], "keep")

    def test_blue_desktop_edges_are_drop(self) -> None:
        image = Image.new("RGB", (640, 360), (250, 250, 250))
        for x in list(range(0, 40)) + list(range(600, 640)):
            for y in range(360):
                image.putpixel((x, y), (30, 90, 200))
        result = detect.detect_page(jpeg(image), "", self.rules)
        self.assertEqual(result["action"], "drop")
        self.assertTrue(any(reason.startswith("blue_edge") for reason in result["reasons"]))

    def test_large_qr_alone_is_review_and_with_signin_text_is_drop(self) -> None:
        """回归：正文页角上的课程群二维码不能直接删，必须有签到/名单文字佐证。"""
        large = detect.detect_page(qr_page(300), "", self.rules)
        self.assertEqual(large["action"], "review")
        self.assertTrue(any(reason.startswith("qr:") for reason in large["reasons"]))
        with_text = detect.detect_page(qr_page(300), "扫码签到 签到二维码", self.rules)
        self.assertEqual(with_text["action"], "drop")

    def test_small_qr_is_review(self) -> None:
        # 40px 的码在 640x360 的页面上只占 0.7%
        small = detect.detect_page(qr_page(40), "", self.rules)
        self.assertNotEqual(small["action"], "drop")

    def test_qr_area_is_measured_against_the_page(self) -> None:
        """2 倍放大变体解出的四边形要缩回页面坐标，面积不能被放大 4 倍。"""
        rules = detect.load_rules()
        image = Image.new("RGB", (640, 360), "white")
        qr = Image.fromarray(cv2.QRCodeEncoder_create().encode("check-in")).convert("RGB")
        image.paste(qr.resize((120, 120), getattr(Image, "Resampling", Image).NEAREST), (20, 20))
        area = detect._qr_area(
            __import__("numpy").asarray(image.convert("L")),
            {**rules["image"]["qr"], "binarize_below": 128},
        )
        self.assertLess(area, 0.06)

    def test_qr_detector_error_does_not_raise(self) -> None:
        with patch.object(
            cv2.QRCodeDetector, "detectAndDecode", side_effect=cv2.error("convhull.cpp:308"),
        ):
            signals = detect.image_signals(qr_page(300), self.rules)
        self.assertFalse(any(signal["name"] == "qr" for signal in signals))

    def test_top_bar_alone_is_evidence_only(self) -> None:
        """深蓝标题栏在课件里极常见，单独不能判定，只在同时命中桌面关键词时升级。"""
        image = Image.new("RGB", (640, 360), (250, 250, 250))
        for x in range(640):
            for y in range(30):
                image.putpixel((x, y), (20, 60, 120))
        data = jpeg(image)
        alone = detect.detect_page(data, "", self.rules)
        self.assertEqual(alone["action"], "keep")
        self.assertEqual(alone["reasons"], [])
        self.assertTrue(any(signal["name"] == "top_bar" for signal in alone["signals"]))
        with_text = detect.detect_page(data, "此电脑 回收站", self.rules)
        self.assertEqual(with_text["action"], "drop")

    def test_undecodable_image_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            detect.image_signals(b"not an image", self.rules)


class TextSignalTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = detect.load_rules()

    def _action(self, text: str) -> str:
        return detect.detect_page(solid((255, 255, 255)), text, self.rules)["action"]

    def test_signin_login_roster_desktop_are_drop(self) -> None:
        self.assertEqual(self._action("扫码签到 签到二维码"), "drop")
        self.assertEqual(self._action("统一身份认证"), "drop")
        self.assertEqual(self._action("工号 密码"), "drop")
        self.assertEqual(self._action("雨课堂 名单"), "drop")
        self.assertEqual(self._action("无视频信号"), "drop")
        self.assertEqual(self._action("此电脑 回收站"), "drop")

    def test_single_office_ribbon_word_is_not_drop(self) -> None:
        """回归：PowerPoint 功能区里的「剪贴板」不能单独判成桌面页。"""
        self.assertEqual(self._action("文件 开始 粘贴 剪贴板 插入 设计"), "keep")

    def test_single_strong_desktop_word_is_review(self) -> None:
        """回归：真实桌面页常常只命中一个词（OCR 把图标名识别花了），要留给人工复核。"""
        self.assertEqual(self._action("快速访问"), "review")
        self.assertEqual(self._action("此电脑"), "review")

    def test_rainclass_ribbon_word_is_not_roster(self) -> None:
        """回归：功能区里的「雨课堂」标签页 + 横幅里的「签到」不是名单页。"""
        self.assertEqual(self._action("审阅 视图 雨课堂 告诉我 登录 签到"), "keep")

    def test_chat_and_meeting_alone_are_review(self) -> None:
        self.assertEqual(self._action("聊天"), "review")
        self.assertEqual(self._action("腾讯会议"), "review")

    def test_chat_with_identity_is_drop(self) -> None:
        self.assertEqual(self._action("聊天 头像"), "drop")
        self.assertEqual(self._action("腾讯会议 成员"), "drop")

    def test_plain_text_is_keep(self) -> None:
        self.assertEqual(self._action("卷积神经网络 池化层"), "keep")


class StudentIdTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = detect.load_rules()

    def _signals(self, text: str):
        return detect.student_id_signals(text, self.rules)

    def test_single_number_without_context_is_review(self) -> None:
        signals = self._signals("精度统计 70000001 69 68 71 70 67 65")
        self.assertEqual(signals[0]["name"], "student_id_single")
        self.assertEqual(signals[0]["level"], "review")

    def test_two_numbers_without_context_is_review(self) -> None:
        signals = self._signals("70000001 70000002")
        self.assertEqual(signals[0]["level"], "review")

    def test_three_distinct_numbers_is_drop(self) -> None:
        signals = self._signals("70000001 70000002 70000003")
        self.assertEqual(signals[0]["name"], "student_id_multi")
        self.assertEqual(signals[0]["level"], "drop")

    def test_repeated_number_is_not_three_distinct(self) -> None:
        signals = self._signals("70000001 70000001 70000001")
        self.assertEqual(signals[0]["level"], "review")

    def test_two_name_pairs_are_drop(self) -> None:
        signals = self._signals("某甲 70000001 某乙 70000002")
        self.assertEqual(signals[0]["name"], "student_id_name")
        self.assertEqual(signals[0]["level"], "drop")

    def test_single_name_pair_is_review(self) -> None:
        """单个「中文词 + 数字」在数字表格里太常见，不能直接删。"""
        signals = self._signals("精度统计 70000001")
        self.assertEqual(signals[0]["level"], "review")

    def test_context_word_is_drop(self) -> None:
        for word in ("学号", "名单", "签到", "班级"):
            signals = self._signals(f"{word} 70000001")
            self.assertEqual(signals[0]["name"], "student_id_context", word)
            self.assertEqual(signals[0]["level"], "drop", word)

    def test_no_number_is_keep(self) -> None:
        self.assertEqual(self._signals("学号 名单 签到 班级"), [])

    def test_longer_digit_runs_are_ignored(self) -> None:
        self.assertEqual(self._signals("700000012 170000001"), [])

    def test_reasons_never_contain_the_number(self) -> None:
        text = "某甲 70000001 某乙 70000002 某丙 70000003"
        result = detect.detect_page(solid((255, 255, 255)), text, self.rules)
        self.assertEqual(result["action"], "drop")
        for reason in result["reasons"]:
            for number in ("70000001", "70000002", "70000003", "某甲", "某乙", "某丙"):
                self.assertNotIn(number, reason)


class NumberTableRegressionTests(unittest.TestCase):
    """回归：数字表格里的 8 位数字串不能被当成名单页删掉。"""

    def setUp(self) -> None:
        self.rules = detect.load_rules()

    def test_chart_number_is_review_not_drop(self) -> None:
        text = "分析精度统计图 0.1 70000001 69 68 71 70 67 65 63 62 76 75 74"
        result = detect.detect_page(solid((255, 255, 255)), text, self.rules)
        self.assertNotEqual(result["action"], "drop")
        self.assertEqual(result["action"], "review")

    def test_token_id_sequence_is_review_not_drop(self) -> None:
        text = "Input ids 整数序列 464, 402, 70000001, 543, 389, 2219, 16311"
        result = detect.detect_page(solid((255, 255, 255)), text, self.rules)
        self.assertNotEqual(result["action"], "drop")


if __name__ == "__main__":
    unittest.main()
