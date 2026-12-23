"""macOS 原生 3D 穿墙洞走廊解析光追仿真器（1:1 复刻 AirSim UE4 走廊几何与 50x50 RGB 相机）"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np


# 13 套走廊配色主题：前 9 套对应 TrainEnv 9 段，后 4 套对应 TestEnv（与训练集视觉分布不同，用于检验泛化）
THEMES = [
    # (front_wall_rgb, side_wall_rgb, mortar_rgb, inner_rim_rgb, floor_light, floor_dark)
    ((166, 134, 114), (150, 146, 140), (195, 188, 178), (112, 92, 74), (218, 218, 214), (168, 170, 172)),
    ((154, 116, 98),  (138, 132, 128), (186, 176, 166), (98, 78, 66),  (212, 212, 208), (158, 162, 166)),
    ((142, 138, 126), (162, 142, 124), (190, 184, 176), (104, 96, 84), (222, 218, 212), (164, 166, 168)),
    ((168, 122, 108), (144, 148, 152), (194, 186, 180), (110, 82, 72), (215, 218, 220), (156, 162, 168)),
    ((136, 146, 152), (154, 144, 132), (188, 190, 192), (88, 94, 100), (220, 220, 218), (166, 168, 170)),
    ((172, 144, 116), (146, 138, 130), (200, 192, 180), (116, 96, 76), (216, 214, 208), (162, 160, 158)),
    ((150, 136, 124), (138, 142, 146), (186, 182, 176), (96, 86, 78),  (214, 216, 218), (160, 164, 168)),
    ((162, 128, 120), (152, 148, 140), (192, 184, 178), (106, 86, 80), (218, 216, 214), (164, 164, 162)),
    ((148, 140, 128), (146, 136, 126), (192, 188, 182), (102, 92, 82), (220, 220, 216), (166, 168, 170)),
    # TestEnv 未见过配色（冷灰蓝砖、暖陶土砖、青石板、米白石墙）
    ((132, 144, 158), (148, 152, 156), (186, 192, 198), (86, 94, 106), (216, 220, 224), (152, 160, 168)),
    ((176, 126, 104), (158, 142, 128), (202, 188, 176), (118, 84, 68), (222, 216, 208), (166, 160, 152)),
    ((140, 152, 140), (144, 148, 142), (188, 194, 188), (92, 102, 92), (216, 220, 214), (158, 164, 156)),
    ((174, 164, 144), (156, 150, 140), (206, 200, 190), (116, 108, 92),(224, 222, 216), (170, 168, 162)),
]


class CorridorSim3D:
    """带圆形墙洞的多段 3D 砖墙走廊仿真与渲染器（坐标系对齐 AirSim NED，内部以 h=-z 朝上计算）。"""

    def __init__(self, env_config: Dict):
        self.sections: List[Dict] = env_config["sections"]
        self.wall_thickness: float = float(env_config.get("wall_thickness", 0.30))
        self.wall_local_x: float = float(env_config.get("wall_local_x", 3.70))
        self.hole_radius: float = float(env_config.get("hole_radius", 0.72))
        self.drone_radius: float = float(env_config.get("drone_radius", 0.28))
        self.half_w: float = float(env_config.get("corridor_half_width", 2.50))
        self.half_h: float = float(env_config.get("corridor_half_height", 2.00))

        self.walls = []
        for idx, sec in enumerate(self.sections):
            offset_x = float(sec["offset"][0])
            x_center = offset_x + self.wall_local_x
            x_front = x_center - self.wall_thickness * 0.5
            x_back = x_center + self.wall_thickness * 0.5
            ty, th = float(sec["target"][0]), float(sec["target"][1])
            theme_id = int(sec.get("theme", idx % 9)) % len(THEMES)
            self.walls.append(
                {
                    "idx": idx,
                    "offset": offset_x,
                    "x_center": x_center,
                    "x_front": x_front,
                    "x_back": x_back,
                    "ty": ty,
                    "th": th,
                    "theme": theme_id,
                }
            )

        self.x_end: float = self.walls[-1]["offset"] + 8.0
        self._ray_cache: Dict[Tuple[int, int, float, float], Tuple[np.ndarray, np.ndarray, np.ndarray]] = {}

        # 预构建主题颜色查找表 (N_themes, 3)
        self._front_rgb = np.array([t[0] for t in THEMES], dtype=np.float32)
        self._side_rgb = np.array([t[1] for t in THEMES], dtype=np.float32)
        self._mortar_rgb = np.array([t[2] for t in THEMES], dtype=np.float32)
        self._rim_rgb = np.array([t[3] for t in THEMES], dtype=np.float32)
        self._floor_l_rgb = np.array([t[4] for t in THEMES], dtype=np.float32)
        self._floor_d_rgb = np.array([t[5] for t in THEMES], dtype=np.float32)
        self._section_themes = np.array([w["theme"] for w in self.walls], dtype=np.int32)

    def randomize_wall_hole(self, wall_idx: int, ty: float, th: float, theme_id: Optional[int] = None) -> None:
        """训练阶段动态随机化指定墙体的洞口坐标与自然砖墙配色，防止 CNN 过拟合固定 9 个洞位。"""
        w = self.walls[wall_idx]
        w["ty"] = float(ty)
        w["th"] = float(th)
        if theme_id is not None:
            t_id = int(theme_id) % len(THEMES)
            w["theme"] = t_id
            self._section_themes[wall_idx] = t_id

    def _get_rays(
        self, width: int, height: int, fov_deg: float, pitch_deg: float = 0.0
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        key = (width, height, round(fov_deg, 2), round(pitch_deg, 2))
        if key in self._ray_cache:
            return self._ray_cache[key]

        tan_half_x = math.tan(math.radians(fov_deg) * 0.5)
        tan_half_y = tan_half_x * (height / width)

        u = (np.arange(width, dtype=np.float32) + 0.5) / width
        v = (np.arange(height, dtype=np.float32) + 0.5) / height
        ndc_x = (2.0 * u - 1.0) * tan_half_x  # (W,) -> +y (right)
        ndc_y = (1.0 - 2.0 * v) * tan_half_y  # (H,) -> +h (up)
        gx, gy = np.meshgrid(ndc_x, ndc_y)    # (H, W)

        p = math.radians(pitch_deg)
        cp, sp = math.cos(p), math.sin(p)
        # fwd = (cp, 0, sp), right = (0, 1, 0), up = (-sp, 0, cp)
        dx = cp - sp * gy
        dy = gx
        dh = sp + cp * gy
        inv_norm = 1.0 / np.sqrt(dx * dx + dy * dy + dh * dh)
        rays = (
            (dx * inv_norm).astype(np.float32),
            (dy * inv_norm).astype(np.float32),
            (dh * inv_norm).astype(np.float32),
        )
        self._ray_cache[key] = rays
        return rays

    def check_collision(self, x: float, y: float, z_ned: float) -> bool:
        """检查无人机球体是否与走廊墙壁、地板、天花板或墙体实体发生碰撞。"""
        h = -z_ned
        r = self.drone_radius
        if abs(y) + r >= self.half_w or abs(h) + r >= self.half_h:
            return True

        safe_r = self.hole_radius - r
        for w in self.walls:
            if (x + r) >= w["x_front"] and (x - r) <= w["x_back"]:
                dist = math.hypot(y - w["ty"], h - w["th"])
                if dist >= safe_r:
                    return True
        return False

    def check_segment_collision(
        self,
        p0: Tuple[float, float, float],
        p1: Tuple[float, float, float],
        substeps: int = 8,
    ) -> Tuple[bool, Tuple[float, float, float]]:
        """沿位移路径做连续子步碰撞检测，防止高速步进穿墙，并返回碰撞前最后有效位置。"""
        last_ok = p0
        for i in range(1, substeps + 1):
            a = i / substeps
            pos = (
                p0[0] + (p1[0] - p0[0]) * a,
                p0[1] + (p1[1] - p0[1]) * a,
                p0[2] + (p1[2] - p0[2]) * a,
            )
            if self.check_collision(*pos):
                return True, pos
            last_ok = pos
        return False, last_ok

    def render_camera(
        self,
        cam_pos: Tuple[float, float, float],
        width: int = 50,
        height: int = 50,
        fov_deg: float = 120.0,
        pitch_deg: float = 0.0,
        max_walls_ahead: int = 3,
    ) -> Tuple[np.ndarray, np.ndarray]:
        """解析光追渲染 RGB 图像及深度图 (H, W, 3) uint8, (H, W) float32。cam_pos=(cx, cy, ch) 其中 ch=-z。"""
        cx, cy, ch = float(cam_pos[0]), float(cam_pos[1]), float(cam_pos[2])
        dx, dy, dh = self._get_rays(width, height, fov_deg, pitch_deg)

        inf = np.float32(1e6)
        # 1. 与走廊四壁及远端墙求交
        t_left = np.where(dy < -1e-6, (-self.half_w - cy) / np.where(dy < -1e-6, dy, -1.0), inf)
        t_right = np.where(dy > 1e-6, (self.half_w - cy) / np.where(dy > 1e-6, dy, 1.0), inf)
        t_floor = np.where(dh < -1e-6, (-self.half_h - ch) / np.where(dh < -1e-6, dh, -1.0), inf)
        t_ceil = np.where(dh > 1e-6, (self.half_h - ch) / np.where(dh > 1e-6, dh, 1.0), inf)
        t_end = np.where(dx > 1e-6, (self.x_end - cx) / np.where(dx > 1e-6, dx, 1.0), inf)

        t_best = t_left.copy()
        hit_type = np.zeros_like(t_best, dtype=np.int8)  # 0:L, 1:R, 2:Floor, 3:Ceil, 4:End, 5:WallFront, 6:HoleRim

        for code, t_cand in ((1, t_right), (2, t_floor), (3, t_ceil), (4, t_end)):
            m = (t_cand > 1e-4) & (t_cand < t_best)
            t_best = np.where(m, t_cand, t_best)
            hit_type = np.where(m, code, hit_type)

        hit_wall_idx = np.full(t_best.shape, -1, dtype=np.int16)

        # 2. 按距离由近到远检测前方墙体（含圆洞与洞口 3D 厚度内壁）
        r_hole = self.hole_radius
        r_hole2 = r_hole * r_hole
        walls_checked = 0
        safe_dx = np.where(dx > 1e-6, dx, 1.0)
        a_cyl = dy * dy + dh * dh
        safe_a = np.where(a_cyl > 1e-8, a_cyl, 1.0)

        for w in self.walls:
            if w["x_back"] <= cx + 1e-3:
                continue
            walls_checked += 1
            if walls_checked > max_walls_ahead:
                break

            xf, xb = w["x_front"], w["x_back"]
            ty, th = w["ty"], w["th"]

            if cx <= xf:
                t_f = np.where(dx > 1e-6, (xf - cx) / safe_dx, inf)
                in_range = (t_f > 1e-4) & (t_f < t_best)
                if not np.any(in_range):
                    continue
                yf = cy + t_f * dy
                hf = ch + t_f * dh
                dist2 = (yf - ty) ** 2 + (hf - th) ** 2

                # 命中墙前表面（圆洞外）
                hit_front = in_range & (dist2 >= r_hole2)
                if np.any(hit_front):
                    t_best = np.where(hit_front, t_f, t_best)
                    hit_type = np.where(hit_front, 5, hit_type)
                    hit_wall_idx = np.where(hit_front, w["idx"], hit_wall_idx)

                # 钻进圆洞的光线检查圆柱内壁
                in_hole = in_range & (dist2 < r_hole2) & (a_cyl > 1e-8)
                if np.any(in_hole):
                    oy = cy - ty
                    oh = ch - th
                    b = 2.0 * (oy * dy + oh * dh)
                    c = oy * oy + oh * oh - r_hole2
                    disc = np.maximum(b * b - 4.0 * a_cyl * c, 0.0)
                    t_cyl = (-b + np.sqrt(disc)) / (2.0 * safe_a)
                    x_cyl = cx + t_cyl * dx
                    hit_rim = in_hole & (t_cyl > t_f) & (t_cyl < t_best) & (x_cyl >= xf) & (x_cyl <= xb)
                    if np.any(hit_rim):
                        t_best = np.where(hit_rim, t_cyl, t_best)
                        hit_type = np.where(hit_rim, 6, hit_type)
                        hit_wall_idx = np.where(hit_rim, w["idx"], hit_wall_idx)
            else:
                # 相机本身正处于墙体厚度区间内，检测洞口内壁
                oy = cy - ty
                oh = ch - th
                b = 2.0 * (oy * dy + oh * dh)
                c = oy * oy + oh * oh - r_hole2
                disc = b * b - 4.0 * a_cyl * c
                valid = (a_cyl > 1e-8) & (disc >= 0.0)
                t_cyl = np.where(valid, (-b + np.sqrt(np.maximum(disc, 0.0))) / (2.0 * safe_a), inf)
                x_cyl = cx + t_cyl * dx
                hit_rim = valid & (t_cyl > 1e-4) & (t_cyl < t_best) & (x_cyl >= cx) & (x_cyl <= xb)
                if np.any(hit_rim):
                    t_best = np.where(hit_rim, t_cyl, t_best)
                    hit_type = np.where(hit_rim, 6, hit_type)
                    hit_wall_idx = np.where(hit_rim, w["idx"], hit_wall_idx)

        # 3. 着色与程序化纹理
        px = cx + t_best * dx
        py = cy + t_best * dy
        ph = ch + t_best * dh

        sec_idx = np.clip(np.floor((px + 0.15) / 4.0).astype(np.int32), 0, len(self.walls) - 1)
        sec_idx = np.where(hit_wall_idx >= 0, hit_wall_idx, sec_idx)
        theme_map = self._section_themes[sec_idx]

        img = np.zeros((height, width, 3), dtype=np.float32)

        # 3a. 侧墙 (0, 1)：错缝灰砖纹理
        m_side = (hit_type == 0) | (hit_type == 1)
        if np.any(m_side):
            u_b = px * 2.0
            v_b = (ph + 4.0) * 4.0
            row = np.floor(v_b).astype(np.int32)
            u_shift = u_b + (row & 1) * 0.5
            col = np.floor(u_shift).astype(np.int32)
            fu = u_shift - col
            fv = v_b - row
            mortar = (fu < 0.06) | (fv < 0.10)
            var = (((row * 73856093) ^ (col * 19349663)) % 11 - 5) * 2.8
            base = self._side_rgb[theme_map] + var[..., None]
            col_side = np.where(mortar[..., None], self._mortar_rgb[theme_map] * 0.92, base)
            # 侧墙微弱纵深光照
            shade = np.where(hit_type == 0, 0.96, 0.90)[..., None]
            img = np.where(m_side[..., None], col_side * shade, img)

        # 3b. 棋盘格地板 (2)
        m_floor = hit_type == 2
        if np.any(m_floor):
            tx = px * 2.0
            ty_g = (py + 10.0) * 2.0
            ix = np.floor(tx).astype(np.int32)
            iy = np.floor(ty_g).astype(np.int32)
            checker = ((ix + iy) & 1) == 0
            grout = ((tx - ix) < 0.04) | ((ty_g - iy) < 0.04)
            tile_col = np.where(checker[..., None], self._floor_l_rgb[theme_map], self._floor_d_rgb[theme_map])
            tile_col = np.where(grout[..., None], tile_col * 0.80, tile_col)
            img = np.where(m_floor[..., None], tile_col, img)

        # 3c. 天花板 (3)：浅灰水泥 + 走廊中心柔和顶灯带
        m_ceil = hit_type == 3
        if np.any(m_ceil):
            lamp = (np.abs(py) < 0.42) & ((np.mod(px, 2.0) > 0.55) & (np.mod(px, 2.0) < 1.45))
            ceil_col = np.where(lamp[..., None], np.array([236.0, 234.0, 224.0], dtype=np.float32), np.array([154.0, 152, 148.0], dtype=np.float32))
            img = np.where(m_ceil[..., None], ceil_col, img)

        # 3d. 远端封堵墙 (4)
        m_end = hit_type == 4
        if np.any(m_end):
            img = np.where(m_end[..., None], np.array([128.0, 132.0, 136.0], dtype=np.float32), img)

        # 3e. 砖墙前表面 (5)：错缝砖块 + 洞口外圈清晰立体描边
        m_front = hit_type == 5
        if np.any(m_front):
            u_b = (py + 10.0) * 2.0
            v_b = (ph + 10.0) * 4.0
            row = np.floor(v_b).astype(np.int32)
            u_shift = u_b + (row & 1) * 0.5
            col = np.floor(u_shift).astype(np.int32)
            fu = u_shift - col
            fv = v_b - row
            mortar = (fu < 0.065) | (fv < 0.11)
            var = (((row * 73856093) ^ (col * 19349663)) % 13 - 6) * 3.2
            base = self._front_rgb[theme_map] + var[..., None]
            wall_col = np.where(mortar[..., None], self._mortar_rgb[theme_map], base)

            # 洞口边缘环境光遮蔽与轻微倒角暗环（提高洞口辨识度）
            w_idx_safe = np.clip(hit_wall_idx, 0, len(self.walls) - 1)
            wall_ty = np.array([w["ty"] for w in self.walls], dtype=np.float32)[w_idx_safe]
            wall_th = np.array([w["th"] for w in self.walls], dtype=np.float32)[w_idx_safe]
            d_hole = np.sqrt((py - wall_ty) ** 2 + (ph - wall_th) ** 2)
            bevel = np.clip((d_hole - r_hole) / 0.12, 0.0, 1.0)
            edge_ao = 0.62 + 0.38 * bevel
            img = np.where(m_front[..., None], wall_col * edge_ao[..., None], img)

        # 3f. 墙洞圆柱厚度内壁 (6)：立体法线明暗
        m_rim = hit_type == 6
        if np.any(m_rim):
            w_idx_safe = np.clip(hit_wall_idx, 0, len(self.walls) - 1)
            wall_ty = np.array([w["ty"] for w in self.walls], dtype=np.float32)[w_idx_safe]
            wall_th = np.array([w["th"] for w in self.walls], dtype=np.float32)[w_idx_safe]
            nh = -(ph - wall_th) / max(r_hole, 1e-4)  # 指向洞心法线向上的分量
            shade = 0.74 + 0.24 * np.clip(nh, -1.0, 1.0)
            rim_col = self._rim_rgb[theme_map] * shade[..., None]
            img = np.where(m_rim[..., None], rim_col, img)

        # 4. 墙角环境光遮蔽 + 距离纵深衰减（远段走廊略暗，突出穿洞纵深感）
        corner_y = np.clip((self.half_w - np.abs(py)) / 0.45, 0.0, 1.0)
        corner_h = np.clip((self.half_h - np.abs(ph)) / 0.45, 0.0, 1.0)
        corner_ao = 0.80 + 0.20 * np.minimum(corner_y + corner_h, 1.0)
        img *= corner_ao[..., None]

        fog = np.exp(-0.055 * np.clip(t_best, 0.0, 30.0))[..., None]
        fog_color = np.array([48.0, 50.0, 54.0], dtype=np.float32)
        img = img * (0.28 + 0.72 * fog) + fog_color * (0.14 * (1.0 - fog))

        return np.clip(img, 0, 255).astype(np.uint8), t_best

    def render_chase_view(
        self,
        drone_pos: Tuple[float, float, float],
        vel: Tuple[float, float, float],
        fpv_obs: np.ndarray,
        width: int = 960,
        height: int = 540,
        anim_t: float = 0.0,
        hud_lines: Optional[List[str]] = None,
    ) -> np.ndarray:
        """渲染高清第三人称追尾视角（含 3D 四旋翼无人机 + 右下角 50x50 紫框第一人称画中画）。"""
        dx_p, dy_p, dz_ned = drone_pos
        dh_p = -dz_ned

        # 弹簧臂相机位置：位于无人机后方 1.25m、略微偏上 0.28m，避免穿墙被挡住
        cam_x = dx_p - 1.25
        cam_y = np.clip(dy_p * 0.85, -self.half_w + 0.35, self.half_w - 0.35)
        cam_h = np.clip(dh_p + 0.28, -self.half_h + 0.35, self.half_h - 0.35)

        # 若相机和无人机之间刚好隔着一堵刚穿过的墙，让相机自然对齐洞口中心透视穿洞，防止被墙面遮挡
        for w in self.walls:
            if cam_x <= w["x_back"] and dx_p >= w["x_front"]:
                # 检查相机到无人机连线在墙面处的交点是否在洞内
                if abs(dx_p - cam_x) > 1e-4:
                    alpha = (w["x_center"] - cam_x) / (dx_p - cam_x)
                    y_cross = cam_y + alpha * (dy_p - cam_y)
                    h_cross = cam_h + alpha * (dh_p - cam_h)
                    if math.hypot(y_cross - w["ty"], h_cross - w["th"]) > self.hole_radius * 0.75:
                        cam_y = 0.65 * w["ty"] + 0.35 * dy_p
                        cam_h = 0.65 * w["th"] + 0.35 * (dh_p + 0.15)
                break

        fov_deg = 92.0
        pitch_deg = -7.0
        frame, depth_buf = self.render_camera(
            (cam_x, cam_y, cam_h),
            width=width,
            height=height,
            fov_deg=fov_deg,
            pitch_deg=pitch_deg,
            max_walls_ahead=4,
        )

        # 绘制 3D 四旋翼无人机（投影 + 深度遮挡判断）
        self._draw_quadcopter(
            frame,
            depth_buf,
            cam_pos=(cam_x, cam_y, cam_h),
            fov_deg=fov_deg,
            pitch_deg=pitch_deg,
            drone_pos=(dx_p, dy_p, dh_p),
            vel=vel,
            anim_t=anim_t,
        )

        # 右下角叠加 50x50 紫框前置摄像头小窗（致敬 AirSim 默认窗口）
        pip_size = int(min(width, height) * 0.31)
        pip = cv2.resize(fpv_obs, (pip_size, pip_size), interpolation=cv2.INTER_NEAREST)
        margin = 16
        x0 = width - pip_size - margin
        y0 = height - pip_size - margin
        frame[y0 : y0 + pip_size, x0 : x0 + pip_size] = pip
        cv2.rectangle(frame, (x0 - 2, y0 - 2), (x0 + pip_size + 2, y0 + pip_size + 2), (128, 86, 224), 3)
        cv2.putText(
            frame,
            "FPV 50x50 RGB",
            (x0 + 6, y0 - 7),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.48,
            (235, 228, 255),
            1,
            cv2.LINE_AA,
        )

        # 左上角半透明 HUD
        if hud_lines:
            box_h = 18 + 24 * len(hud_lines)
            box_w = 340
            overlay = frame.copy()
            cv2.rectangle(overlay, (14, 14), (14 + box_w, 14 + box_h), (20, 22, 28), -1)
            cv2.addWeighted(overlay, 0.58, frame, 0.42, 0, frame)
            cv2.rectangle(frame, (14, 14), (14 + box_w, 14 + box_h), (90, 96, 112), 1)
            for idx, line in enumerate(hud_lines):
                cv2.putText(
                    frame,
                    line,
                    (26, 38 + idx * 24),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.56,
                    (240, 244, 248),
                    1,
                    cv2.LINE_AA,
                )

        return frame

    def _project_point(
        self,
        pt: Tuple[float, float, float],
        cam_pos: Tuple[float, float, float],
        width: int,
        height: int,
        fov_deg: float,
        pitch_deg: float,
    ) -> Optional[Tuple[int, int, float]]:
        rx = pt[0] - cam_pos[0]
        ry = pt[1] - cam_pos[1]
        rh = pt[2] - cam_pos[2]

        p = math.radians(pitch_deg)
        cp, sp = math.cos(p), math.sin(p)
        # 相机坐标: z_cam = dot(r, fwd), x_cam = dot(r, right), y_cam = dot(r, up)
        z_cam = rx * cp + rh * sp
        if z_cam <= 0.12:
            return None
        x_cam = ry
        y_cam = -rx * sp + rh * cp

        tan_x = math.tan(math.radians(fov_deg) * 0.5)
        tan_y = tan_x * (height / width)
        u = int((0.5 + 0.5 * (x_cam / (z_cam * tan_x))) * width)
        v = int((0.5 - 0.5 * (y_cam / (z_cam * tan_y))) * height)
        return u, v, z_cam

    def _draw_quadcopter(
        self,
        frame: np.ndarray,
        depth_buf: np.ndarray,
        cam_pos: Tuple[float, float, float],
        fov_deg: float,
        pitch_deg: float,
        drone_pos: Tuple[float, float, float],
        vel: Tuple[float, float, float],
        anim_t: float,
    ) -> None:
        h_img, w_img = frame.shape[:2]
        dx_p, dy_p, dh_p = drone_pos
        vx, vy, vz_ned = vel

        # 轻微姿态倾斜（前进微前倾，侧飞微滚转）
        tilt_pitch = -0.14 * np.clip(vx / 0.4, -1.0, 1.0)
        tilt_roll = 0.22 * np.clip(vy / 0.4, -1.0, 1.0)
        cp, sp = math.cos(tilt_pitch), math.sin(tilt_pitch)
        cr, sr = math.cos(tilt_roll), math.sin(tilt_roll)

        def local_to_world(lx: float, ly: float, lh: float) -> Tuple[float, float, float]:
            # 先 roll (绕 x 轴)，再 pitch (绕 y 轴)
            y1 = ly * cr - lh * sr
            h1 = ly * sr + lh * cr
            x2 = lx * cp + h1 * sp
            h2 = -lx * sp + h1 * cp
            return (dx_p + x2, dy_p + y1, dh_p + h2)

        def proj(pt_w: Tuple[float, float, float]) -> Optional[Tuple[int, int, float]]:
            return self._project_point(pt_w, cam_pos, w_img, h_img, fov_deg, pitch_deg)

        # 1. 地板柔和投影阴影
        sh = proj((dx_p, dy_p, -self.half_h + 0.02))
        if sh is not None and 0 <= sh[0] < w_img and 0 <= sh[1] < h_img:
            if sh[2] < depth_buf[sh[1], sh[0]] + 0.15:
                scale = max(6, int(110 / max(sh[2], 0.6)))
                overlay = frame.copy()
                cv2.ellipse(overlay, (sh[0], sh[1]), (scale, max(3, int(scale * 0.35))), 0, 0, 360, (45, 45, 48), -1)
                cv2.addWeighted(overlay, 0.35, frame, 0.65, 0, frame)

        # 2. 4 个涵道保护环 + 旋翼，按深度从远到近画
        arm = 0.175
        ring_r = 0.115
        rotor_offsets = [
            (arm, -arm, 0.015),   # 前左
            (arm, arm, 0.015),    # 前右
            (-arm, -arm, 0.015),  # 后左
            (-arm, arm, 0.015),   # 后右
        ]
        items = []
        for idx, (rx, ry, rh) in enumerate(rotor_offsets):
            wc = local_to_world(rx, ry, rh)
            pc = proj(wc)
            if pc is not None:
                items.append((pc[2], idx, rx, ry, rh, pc))
        items.sort(key=lambda it: it[0], reverse=True)

        center_p = proj(local_to_world(0.0, 0.0, 0.0))
        if center_p is None:
            return

        # 画远侧两个保护环，再画中心机身，再画近侧两个保护环
        def draw_rotor(rx: float, ry: float, rh: float, idx: int) -> None:
            p_hub = proj(local_to_world(rx, ry, rh))
            if p_hub is None:
                return
            # 机臂
            cv2.line(frame, (center_p[0], center_p[1]), (p_hub[0], p_hub[1]), (42, 42, 46), 4, cv2.LINE_AA)
            # 涵道外环（上下两圈呈现厚度）
            pts_bot, pts_top = [], []
            for k in range(20):
                ang = 2.0 * math.pi * k / 20.0
                cx_r = rx + ring_r * math.cos(ang)
                cy_r = ry + ring_r * math.sin(ang)
                pb = proj(local_to_world(cx_r, cy_r, rh - 0.025))
                pt = proj(local_to_world(cx_r, cy_r, rh + 0.022))
                if pb is not None and pt is not None:
                    pts_bot.append((pb[0], pb[1]))
                    pts_top.append((pt[0], pt[1]))
            if len(pts_bot) >= 10 and len(pts_bot) == len(pts_top):
                # 画涵道护圈侧壁四边形，呈现立体厚度
                n_seg = len(pts_bot)
                for s_i in range(n_seg):
                    s_j = (s_i + 1) % n_seg
                    quad = np.array([pts_bot[s_i], pts_bot[s_j], pts_top[s_j], pts_top[s_i]], dtype=np.int32)
                    cv2.fillConvexPoly(frame, quad, (30, 32, 36), cv2.LINE_AA)
                arr_b = np.array(pts_bot, dtype=np.int32)
                arr_t = np.array(pts_top, dtype=np.int32)
                cv2.polylines(frame, [arr_b], True, (18, 20, 24), 2, cv2.LINE_AA)
                cv2.polylines(frame, [arr_t], True, (68, 70, 78), 2, cv2.LINE_AA)

            # 旋转红白双叶螺旋桨
            spin = anim_t * 28.0 * (1 if idx % 2 == 0 else -1) + idx * 1.1
            for blade in (spin, spin + math.pi * 0.5):
                b1 = proj(local_to_world(rx + 0.095 * math.cos(blade), ry + 0.095 * math.sin(blade), rh + 0.012))
                b2 = proj(local_to_world(rx - 0.095 * math.cos(blade), ry - 0.095 * math.sin(blade), rh + 0.012))
                if b1 is not None and b2 is not None:
                    cv2.line(frame, (b1[0], b1[1]), (b2[0], b2[1]), (214, 52, 46), 2, cv2.LINE_AA)
            cv2.circle(frame, (p_hub[0], p_hub[1]), 4, (220, 48, 42), -1, cv2.LINE_AA)

        for it in items[:2]:
            draw_rotor(it[2], it[3], it[4], it[1])

        # 中心机身壳体（黑底红盖）
        body_pts = []
        for lx, ly, lh in [
            (0.11, -0.06, -0.02),
            (0.11, 0.06, -0.02),
            (-0.11, 0.07, -0.02),
            (-0.11, -0.07, -0.02),
        ]:
            pb = proj(local_to_world(lx, ly, lh))
            if pb is not None:
                body_pts.append((pb[0], pb[1]))
        if len(body_pts) == 4:
            cv2.fillConvexPoly(frame, np.array(body_pts, dtype=np.int32), (28, 30, 36), cv2.LINE_AA)
        top_pts = []
        for lx, ly, lh in [
            (0.08, -0.045, 0.032),
            (0.08, 0.045, 0.032),
            (-0.08, 0.055, 0.032),
            (-0.08, -0.055, 0.032),
        ]:
            pt = proj(local_to_world(lx, ly, lh))
            if pt is not None:
                top_pts.append((pt[0], pt[1]))
        if len(top_pts) == 4:
            cv2.fillConvexPoly(frame, np.array(top_pts, dtype=np.int32), (186, 44, 40), cv2.LINE_AA)
            cv2.polylines(frame, [np.array(top_pts, dtype=np.int32)], True, (34, 34, 38), 2, cv2.LINE_AA)

        # 尾灯（红）
        for ly in (-0.045, 0.045):
            tl = proj(local_to_world(-0.105, ly, 0.008))
            if tl is not None:
                cv2.circle(frame, (tl[0], tl[1]), 3, (255, 72, 62), -1, cv2.LINE_AA)

        for it in items[2:]:
            draw_rotor(it[2], it[3], it[4], it[1])
