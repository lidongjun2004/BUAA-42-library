"""1:1 复刻 bilalkabas/PPO-based-Autonomous-Navigation-for-Quadcopters 的强化学习环境（macOS 原生版）"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import gymnasium as gym
import numpy as np

from .sim3d import CorridorSim3D


ACTION_NAMES = [
    "Left-Up (-y, -z)",
    "Up (0, -z)",
    "Right-Up (+y, -z)",
    "Left (-y, 0)",
    "Forward (0, 0)",
    "Right (+y, 0)",
    "Left-Down (-y, +z)",
    "Down (0, +z)",
    "Right-Down (+y, +z)",
]


class AirSimDroneEnv(gym.Env):
    """训练环境：每回合随机出生在 9 段走廊之一与随机 (y, z)，学习通过前置 50x50 RGB 图像穿越墙洞。"""

    metadata = {"render_modes": ["rgb_array"]}

    def __init__(
        self,
        ip_address: str = "127.0.0.1",
        image_shape: Tuple[int, int, int] = (50, 50, 3),
        env_config: Optional[Dict[str, Any]] = None,
        speed: float = 0.4,
        domain_randomization: bool = True,
    ):
        super().__init__()
        assert env_config is not None, "env_config is required"
        self.ip_address = ip_address
        self.image_shape = tuple(image_shape)
        self.env_config = env_config
        self.sections = env_config["sections"]
        self.speed = float(speed)
        self.domain_randomization = bool(domain_randomization)

        self.sim = CorridorSim3D(env_config)
        self.observation_space = gym.spaces.Box(
            low=0, high=255, shape=self.image_shape, dtype=np.uint8
        )
        self.action_space = gym.spaces.Discrete(9)

        self.random_start = True
        self.pos = np.zeros(3, dtype=np.float64)  # AirSim NED: (x, y, z), up = -z
        self.last_vel = (self.speed, 0.0, 0.0)
        self.collided = False
        self.agent_start_pos = 0.0
        self.target_pos = np.zeros(2, dtype=np.float64)
        self.target_pos_idx = 0
        self.target_dist_prev = 0.0
        self.last_obs = np.zeros(self.image_shape, dtype=np.uint8)
        self.step_count = 0
        self._ep_ch_gain = np.ones((1, 1, 3), dtype=np.float32)
        self._ep_ch_bias = np.zeros((1, 1, 3), dtype=np.float32)
        self._ep_ch_perm = np.array([0, 1, 2], dtype=np.int64)

    def _action_to_vel(self, select_action: int) -> Tuple[float, float, float]:
        s = self.speed
        mapping = [
            (-s, -s),
            (0.0, -s),
            (s, -s),
            (-s, 0.0),
            (0.0, 0.0),
            (s, 0.0),
            (-s, s),
            (0.0, s),
            (s, s),
        ]
        vy, vz = mapping[int(select_action)]
        return (s, vy, vz)

    def setup_flight(self) -> None:
        self.collided = False
        self.step_count = 0
        self.last_vel = (self.speed, 0.0, 0.0)

        if self.random_start:
            self.target_pos_idx = int(self.np_random.integers(0, len(self.sections)))
        else:
            self.target_pos_idx = 0

        section = self.sections[self.target_pos_idx]
        self.agent_start_pos = float(section["offset"][0])
        if self.domain_randomization and self.random_start:
            # 30% 保留 config.yml 原洞位，70% 在有效墙面区域内随机生成新洞位并随机换自然砖墙主题（含冷暖灰绿）
            if self.np_random.random() < 0.70:
                ty = float(self.np_random.uniform(-1.5, 1.5))
                th = float(self.np_random.uniform(-1.0, 1.0))
                theme_id = int(self.np_random.integers(0, 13))
            else:
                ty, th = float(section["target"][0]), float(section["target"][1])
                theme_id = int(section.get("theme", self.target_pos_idx % 9))
            self.sim.randomize_wall_hole(self.target_pos_idx, ty, th, theme_id)
            if self.target_pos_idx + 1 < len(self.sections):
                ny = float(self.np_random.uniform(-1.5, 1.5))
                nh = float(self.np_random.uniform(-1.0, 1.0))
                self.sim.randomize_wall_hole(self.target_pos_idx + 1, ny, nh, int(self.np_random.integers(0, 13)))
            self.target_pos = np.array([ty, th], dtype=np.float64)
        else:
            self.target_pos = np.array(section["target"], dtype=np.float64)

        # 严格对齐原仓库 [-1, 1] 初始采样范围（20% 拓展至 [-1.3, 1.3] 增强多洞衔接）
        if self.random_start and self.np_random.random() < 0.2:
            y_pos = float(self.np_random.uniform(-1.3, 1.3))
            z_pos = float(self.np_random.uniform(-1.0, 1.0))
        else:
            y_pos = float(self.np_random.uniform(-1.0, 1.0))
            z_pos = float(self.np_random.uniform(-1.0, 1.0))
        self.pos = np.array([self.agent_start_pos, y_pos, z_pos], dtype=np.float64)

        # 回合级轻度亮度/色温随机化（不破坏 RGB 通道语义）
        if self.domain_randomization and self.random_start:
            self._ep_ch_gain = self.np_random.uniform(0.82, 1.18, size=(1, 1, 3)).astype(np.float32)
            self._ep_ch_bias = self.np_random.uniform(-16.0, 16.0, size=(1, 1, 3)).astype(np.float32)
        else:
            self._ep_ch_gain = np.ones((1, 1, 3), dtype=np.float32)
            self._ep_ch_bias = np.zeros((1, 1, 3), dtype=np.float32)
        self.target_dist_prev = float(
            np.linalg.norm(np.array([y_pos, -z_pos], dtype=np.float64) - self.target_pos)
        )

    def reset(
        self, *, seed: Optional[int] = None, options: Optional[Dict[str, Any]] = None
    ) -> Tuple[np.ndarray, Dict[str, Any]]:
        super().reset(seed=seed)
        self.setup_flight()
        obs, info = self.get_obs()
        return obs, info

    def do_action(self, select_action: int) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
        vx, vy, vz = self._action_to_vel(select_action)
        self.last_vel = (vx, vy, vz)
        p0 = (float(self.pos[0]), float(self.pos[1]), float(self.pos[2]))
        # duration=1s，与原代码 moveByVelocityBodyFrameAsync(speed, vy, vz, duration=1) 一致
        p1 = (p0[0] + vx, p0[1] + vy, p0[2] + vz)
        collided, final_p = self.sim.check_segment_collision(p0, p1, substeps=10)
        self.collided = collided
        self.pos = np.array(final_p, dtype=np.float64)
        self.step_count += 1
        return p0, final_p

    def get_rgb_image(self) -> np.ndarray:
        h_img, w_img = self.image_shape[0], self.image_shape[1]
        # 前置相机安装在无人机前方 0.15m，FOV=120°（与 settings.json 一致）
        cam_pos = (float(self.pos[0]) + 0.15, float(self.pos[1]), float(-self.pos[2]))
        rgb, _ = self.sim.render_camera(
            cam_pos, width=w_img, height=h_img, fov_deg=120.0, pitch_deg=0.0, max_walls_ahead=3
        )
        if self.domain_randomization and self.random_start:
            rgb = np.clip(rgb.astype(np.float32) * self._ep_ch_gain + self._ep_ch_bias, 0, 255).astype(np.uint8)
        self.last_obs = rgb
        return rgb

    def get_obs(self) -> Tuple[np.ndarray, Dict[str, Any]]:
        obs = self.get_rgb_image()
        info = {
            "collision": bool(self.collided),
            "pos": self.pos.copy(),
            "section_idx": self.target_pos_idx,
            "traveled_x": float(abs(self.pos[0] - self.agent_start_pos)),
        }
        return obs, info

    def compute_reward(self) -> Tuple[float, bool, bool]:
        """与原仓库 scripts/airsim_env.py 的奖励函数与终止条件保持 1:1 一致。"""
        reward = 0.0
        terminated = False
        truncated = False

        x, y, z = float(self.pos[0]), float(self.pos[1]), float(self.pos[2])
        target_dist_curr = float(
            np.linalg.norm(np.array([y, -z], dtype=np.float64) - self.target_pos)
        )
        reward += (self.target_dist_prev - target_dist_curr) * 20.0
        self.target_dist_prev = target_dist_curr

        agent_traveled_x = abs(self.agent_start_pos - x)

        # 对准奖励
        if target_dist_curr < 0.30:
            reward += 12.0
            if agent_traveled_x > 2.9:
                reward += 7.0
        elif target_dist_curr < 0.45:
            reward += 7.0

        # 碰撞惩罚（保留前向距离差分信号，避免“速死比探索得分高”的局部最优）
        if self.collided:
            reward = -100.0
            terminated = True
        # 成功穿过墙洞
        elif agent_traveled_x > 3.7:
            reward += 30.0
            terminated = True
        # 墙洞离开 120° 前置摄像头视野
        elif (target_dist_curr - 0.3) > (3.7 - agent_traveled_x) * 1.732:
            reward = -100.0
            terminated = True

        if self.step_count >= 30 and not terminated:
            truncated = True

        return float(reward), terminated, truncated

    def step(self, action: int) -> Tuple[np.ndarray, float, bool, bool, Dict[str, Any]]:
        self.do_action(action)
        obs, info = self.get_obs()
        reward, terminated, truncated = self.compute_reward()
        info["passed_hole"] = bool((not self.collided) and (info["traveled_x"] > 3.7))
        return obs, reward, terminated, truncated, info

    def render(self) -> np.ndarray:
        return self.last_obs


class TestEnv(AirSimDroneEnv):
    """连续多洞测试环境：从 x=0 起点出发连续穿越整条测试走廊，统计飞行距离与连续穿洞数。"""

    def __init__(
        self,
        ip_address: str = "127.0.0.1",
        image_shape: Tuple[int, int, int] = (50, 50, 3),
        env_config: Optional[Dict[str, Any]] = None,
        speed: float = 0.4,
        random_init_yz: bool = False,
    ):
        self.eps_n = 0
        self.agent_traveled: List[float] = []
        self.random_init_yz = bool(random_init_yz)
        super().__init__(
            ip_address=ip_address,
            image_shape=image_shape,
            env_config=env_config,
            speed=speed,
            domain_randomization=False,
        )
        self.random_start = False
        self.max_x = float(self.sections[-1]["offset"][0]) + 4.0

    def setup_flight(self) -> None:
        super().setup_flight()
        self.eps_n += 1
        if self.random_init_yz:
            y_pos = float(self.np_random.uniform(-0.6, 0.6))
            z_pos = float(self.np_random.uniform(-0.6, 0.6))
        else:
            y_pos, z_pos = 0.0, 0.0
        self.pos = np.array([0.0, y_pos, z_pos], dtype=np.float64)

    def compute_reward(self) -> Tuple[float, bool, bool]:
        reward = 0.0
        terminated = False
        truncated = False
        x = float(self.pos[0])

        if self.collided:
            terminated = True
            self.agent_traveled.append(x)
        elif x >= self.max_x:
            terminated = True
            self.agent_traveled.append(self.max_x)
        elif self.step_count >= 160:
            truncated = True
            self.agent_traveled.append(x)

        return reward, terminated, truncated

    def step(self, action: int) -> Tuple[np.ndarray, float, bool, bool, Dict[str, Any]]:
        p0, p1 = self.do_action(action)
        obs, info = self.get_obs()
        reward, terminated, truncated = self.compute_reward()
        holes_passed = int(max(0.0, self.pos[0] - 0.1) // 4.0)
        info.update(
            {
                "p0": p0,
                "p1": p1,
                "holes_passed": holes_passed,
                "flight_distance": float(self.pos[0]),
                "cleared_all": bool((not self.collided) and (self.pos[0] >= self.max_x)),
            }
        )
        return obs, reward, terminated, truncated, info
