"""加载训练好的 SB3 模型，在未见过的 TestEnv 连续穿墙洞走廊上评估统计并录制高清 3D 穿越视频。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import List, Tuple

import gymnasium as gym
import imageio
import numpy as np
import yaml
from stable_baselines3 import DQN, PPO
from stable_baselines3.common.monitor import Monitor
from stable_baselines3.common.vec_env import DummyVecEnv, VecTransposeImage

import scripts  # noqa: F401
from scripts.airsim_env import ACTION_NAMES, TestEnv


def evaluate_100_episodes(model, test_cfg: dict, n_episodes: int = 100, seed: int = 2026) -> dict:
    """参照原仓库 TestEnv 评估口径：统计 100 回合平均飞行距离、平均/最大穿洞数及通关率。"""
    def _make():
        e = gym.make("scripts:test-env-v0", env_config=test_cfg, random_init_yz=True)
        return Monitor(e)

    vec_env = VecTransposeImage(DummyVecEnv([_make]))
    vec_env.seed(seed)

    distances: List[float] = []
    holes: List[int] = []
    cleared: List[int] = []

    for ep in range(n_episodes):
        obs = vec_env.reset()
        done = False
        last_info = {}
        while not done:
            action, _ = model.predict(obs, deterministic=True)
            obs, _, dones, infos = vec_env.step(action)
            done = bool(dones[0])
            last_info = infos[0]
        distances.append(float(last_info.get("flight_distance", 0.0)))
        holes.append(int(last_info.get("holes_passed", 0)))
        cleared.append(1 if last_info.get("cleared_all", False) else 0)

    return {
        "n_episodes": n_episodes,
        "total_holes_in_corridor": len(test_cfg["sections"]),
        "corridor_length_m": float(test_cfg["sections"][-1]["offset"][0] + 4.0),
        "flight_distance_mean_m": round(float(np.mean(distances)), 2),
        "flight_distance_std_m": round(float(np.std(distances)), 2),
        "flight_distance_max_m": round(float(np.max(distances)), 2),
        "holes_reached_mean": round(float(np.mean(holes)), 2),
        "holes_reached_median": float(np.median(holes)),
        "holes_reached_max": int(np.max(holes)),
        "full_clear_rate_pct": round(float(np.mean(cleared) * 100.0), 1),
    }


def record_traversal_video(
    model,
    test_cfg: dict,
    out_mp4: Path,
    algo_name: str = "PPO",
    fps: int = 30,
    subframes_per_step: int = 6,
    width: int = 960,
    height: int = 540,
    seed: int = 0,
) -> dict:
    """在 TestEnv 上运行策略，将每步真实动作轨迹平滑插值渲染为 30fps H.264 高清 3D 穿越视频。"""
    raw_env = TestEnv(env_config=test_cfg, random_init_yz=False)
    obs, info = raw_env.reset(seed=seed)

    # 先收集完整回合的真实轨迹
    trajectory = []
    done = False
    step_idx = 0
    while not done:
        # VecTransposeImage 期待 (1, C, H, W)
        obs_chw = np.transpose(obs, (2, 0, 1))[None, ...]
        action, _ = model.predict(obs_chw, deterministic=True)
        act_int = int(action[0])
        p0 = tuple(raw_env.pos.tolist())
        vel = raw_env._action_to_vel(act_int)
        obs_next, reward, terminated, truncated, step_info = raw_env.step(act_int)
        p1 = tuple(raw_env.pos.tolist())
        trajectory.append(
            {
                "step": step_idx,
                "action": act_int,
                "p0": p0,
                "p1": p1,
                "vel": vel,
                "holes_passed": int(step_info["holes_passed"]),
                "collided": bool(step_info["collision"]),
                "cleared_all": bool(step_info["cleared_all"]),
            }
        )
        obs = obs_next
        step_idx += 1
        done = terminated or truncated

    total_holes = len(test_cfg["sections"])
    final_dist = float(raw_env.pos[0])
    final_holes = int(trajectory[-1]["holes_passed"]) if trajectory else 0

    writer = imageio.get_writer(
        str(out_mp4),
        fps=fps,
        codec="libx264",
        quality=None,
        ffmpeg_params=["-pix_fmt", "yuv420p", "-crf", "20", "-preset", "medium"],
    )

    frame_count = 0
    try:
        # 起始悬停 0.5 秒展示初始画面
        p_init = trajectory[0]["p0"]
        for k in range(fps // 2):
            anim_t = frame_count / fps
            cam_pos = (p_init[0] + 0.15, p_init[1], -p_init[2])
            fpv, _ = raw_env.sim.render_camera(cam_pos, width=50, height=50, fov_deg=120.0)
            frame = raw_env.sim.render_chase_view(
                drone_pos=p_init,
                vel=(0.0, 0.0, 0.0),
                fpv_obs=fpv,
                width=width,
                height=height,
                anim_t=anim_t,
                hud_lines=[
                    f"Algo: {algo_name} (CnnPolicy) | Unseen TestEnv",
                    f"Holes Passed: 0 / {total_holes} | Dist: 0.00 m",
                    "Status: Ready to launch",
                ],
            )
            writer.append_data(frame)
            frame_count += 1

        # 逐决策步做子帧插值渲染（保证动作真实且视频丝滑）
        for seg in trajectory:
            p0 = seg["p0"]
            p1 = seg["p1"]
            vel = seg["vel"]
            act_name = ACTION_NAMES[seg["action"]]
            for s in range(subframes_per_step):
                a = (s + 1) / subframes_per_step
                px = p0[0] + (p1[0] - p0[0]) * a
                py = p0[1] + (p1[1] - p0[1]) * a
                pz = p0[2] + (p1[2] - p0[2]) * a
                cur_holes = int(max(0.0, px - 0.1) // 4.0)
                anim_t = frame_count / fps

                cam_pos = (px + 0.15, py, -pz)
                fpv, _ = raw_env.sim.render_camera(cam_pos, width=50, height=50, fov_deg=120.0)
                frame = raw_env.sim.render_chase_view(
                    drone_pos=(px, py, pz),
                    vel=vel,
                    fpv_obs=fpv,
                    width=width,
                    height=height,
                    anim_t=anim_t,
                    hud_lines=[
                        f"Algo: {algo_name} (CnnPolicy) | Unseen TestEnv",
                        f"Holes Passed: {cur_holes} / {total_holes} | Dist: {px:5.2f} m",
                        f"Step {seg['step'] + 1:>3d} | Act: {act_name}",
                    ],
                )
                writer.append_data(frame)
                frame_count += 1

        # 结束定格 1.0 秒展示最终成绩
        last_seg = trajectory[-1]
        p_end = last_seg["p1"]
        status_txt = "Cleared All Holes!" if last_seg["cleared_all"] else ("Collision" if last_seg["collided"] else "Finished")
        for k in range(fps):
            anim_t = frame_count / fps
            cam_pos = (p_end[0] + 0.15, p_end[1], -p_end[2])
            fpv, _ = raw_env.sim.render_camera(cam_pos, width=50, height=50, fov_deg=120.0)
            frame = raw_env.sim.render_chase_view(
                drone_pos=p_end,
                vel=(0.0, 0.0, 0.0),
                fpv_obs=fpv,
                width=width,
                height=height,
                anim_t=anim_t,
                hud_lines=[
                    f"Algo: {algo_name} (CnnPolicy) | Unseen TestEnv",
                    f"Holes Passed: {final_holes} / {total_holes} | Dist: {final_dist:5.2f} m",
                    f"Result: {status_txt}",
                ],
            )
            writer.append_data(frame)
            frame_count += 1
    finally:
        writer.close()

    return {
        "video_path": str(out_mp4),
        "frames": frame_count,
        "fps": fps,
        "duration_sec": round(frame_count / fps, 2),
        "decision_steps": len(trajectory),
        "holes_passed": final_holes,
        "flight_distance_m": round(final_dist, 2),
        "cleared_all": bool(trajectory[-1]["cleared_all"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate trained policy and record 3D traversal video")
    parser.add_argument("--algo", type=str, default="PPO", choices=["PPO", "DQN"])
    parser.add_argument("--model", type=str, default="outputs/best_model/best_model.zip")
    parser.add_argument("--episodes", type=int, default=100)
    parser.add_argument("--video-out", type=str, default="outputs/traversal_demo.mp4")
    parser.add_argument("--eval-out", type=str, default="outputs/eval_summary.json")
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()

    with open("scripts/config.yml", "r", encoding="utf-8") as f:
        env_config = yaml.safe_load(f)

    algo_cls = PPO if args.algo == "PPO" else DQN
    model = algo_cls.load(args.model, device="cpu")

    print(f"=== Evaluating {args.model} over {args.episodes} episodes on unseen TestEnv ===", flush=True)
    eval_stats = evaluate_100_episodes(model, env_config["TestEnv"], n_episodes=args.episodes, seed=args.seed)
    print(json.dumps(eval_stats, ensure_ascii=False, indent=2), flush=True)

    print(f"=== Recording 3D traversal video -> {args.video_out} ===", flush=True)
    video_stats = record_traversal_video(
        model,
        env_config["TestEnv"],
        Path(args.video_out),
        algo_name=args.algo,
        fps=30,
        subframes_per_step=6,
        width=960,
        height=540,
        seed=0,
    )
    print(json.dumps(video_stats, ensure_ascii=False, indent=2), flush=True)

    result = {"eval_100ep": eval_stats, "demo_video": video_stats}
    Path(args.eval_out).parent.mkdir(parents=True, exist_ok=True)
    with open(args.eval_out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
