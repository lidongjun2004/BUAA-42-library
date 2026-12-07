"""群体智能第三次作业 - 基于 Stable-Baselines3 (PPO/DQN) 的四旋翼自主穿墙洞训练脚本（macOS 原生版）"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Callable, List

import gymnasium as gym
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import torch
import yaml
from stable_baselines3 import DQN, PPO
from stable_baselines3.common.callbacks import BaseCallback, CallbackList, EvalCallback
from stable_baselines3.common.monitor import Monitor
from stable_baselines3.common.vec_env import DummyVecEnv, SubprocVecEnv, VecNormalize, VecTransposeImage

import scripts  # noqa: F401


def linear_schedule(initial_value: float, final_value: float = 8e-5) -> Callable[[float], float]:
    """线性学习率退火：progress_remaining 从 1.0 递减到 0.0。"""
    def func(progress_remaining: float) -> float:
        return final_value + progress_remaining * (initial_value - final_value)
    return func


class EpisodeMetricsCallback(BaseCallback):
    """记录训练期间每个回合的原始回报（来自 Monitor）与过洞成功率。"""

    def __init__(self, log_interval_steps: int = 15000, verbose: int = 1):
        super().__init__(verbose)
        self.log_interval_steps = log_interval_steps
        self.last_log_step = 0
        self.ep_steps: List[int] = []
        self.ep_rewards: List[float] = []
        self.ep_lengths: List[int] = []
        self.ep_passed: List[int] = []

    def _on_step(self) -> bool:
        infos = self.locals.get("infos", [])
        for info in infos:
            if "episode" in info:
                self.ep_steps.append(int(self.num_timesteps))
                self.ep_rewards.append(float(info["episode"]["r"]))
                self.ep_lengths.append(int(info["episode"]["l"]))
                self.ep_passed.append(1 if info.get("passed_hole", False) else 0)

        if self.verbose > 0 and (self.num_timesteps - self.last_log_step) >= self.log_interval_steps:
            self.last_log_step = int(self.num_timesteps)
            if len(self.ep_rewards) >= 10:
                recent_r = float(np.mean(self.ep_rewards[-150:]))
                recent_p = float(np.mean(self.ep_passed[-150:]) * 100.0)
                print(
                    f"[Step {self.num_timesteps:>7d}] Episodes: {len(self.ep_rewards):>5d} | "
                    f"Mean Reward (last 150): {recent_r:>6.2f} | "
                    f"Pass Rate (last 150): {recent_p:>5.1f}%",
                    flush=True,
                )
        return True


def make_env(env_id: str, env_config: dict, seed: int, domain_randomization: bool = True):
    def _init():
        import scripts  # noqa: F401
        env = gym.make(
            env_id,
            ip_address="127.0.0.1",
            image_shape=(50, 50, 3),
            env_config=env_config,
            domain_randomization=domain_randomization,
        )
        env = Monitor(env)
        env.reset(seed=seed)
        return env

    return _init


def plot_training_curve(
    ep_steps: List[int],
    ep_rewards: List[float],
    ep_passed: List[int],
    eval_npz_path: Path,
    out_png: Path,
    algo_name: str,
) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.8), dpi=150)

    steps = np.array(ep_steps, dtype=np.float64)
    rewards = np.array(ep_rewards, dtype=np.float64)
    passed = np.array(ep_passed, dtype=np.float64) * 100.0

    def moving_avg(arr: np.ndarray, w: int = 120) -> np.ndarray:
        if len(arr) < w:
            w = max(1, len(arr) // 3)
        kernel = np.ones(w) / w
        return np.convolve(arr, kernel, mode="valid")

    ax0 = axes[0]
    ax0.plot(steps, rewards, color="#9ec5fe", alpha=0.22, linewidth=0.7, label="Episode Reward")
    if len(rewards) >= 10:
        w = min(150, max(10, len(rewards) // 20))
        ma_r = moving_avg(rewards, w)
        ax0.plot(steps[w - 1 :], ma_r, color="#0d6efd", linewidth=2.1, label=f"Moving Avg ({w} eps)")
    if eval_npz_path.exists():
        ev = np.load(eval_npz_path)
        ev_steps = ev["timesteps"]
        ev_means = ev["results"].mean(axis=1)
        ax0.plot(ev_steps, ev_means, color="#d63384", marker="o", markersize=3.8, linewidth=1.7, label="Eval Mean Reward")
    ax0.set_title(f"{algo_name} Training & Eval Reward")
    ax0.set_xlabel("Timesteps")
    ax0.set_ylabel("Episode Reward")
    ax0.grid(True, linestyle="--", alpha=0.35)
    ax0.legend(loc="lower right")

    ax1 = axes[1]
    if len(passed) >= 10:
        w = min(150, max(10, len(passed) // 20))
        ma_p = moving_avg(passed, w)
        ax1.plot(steps[w - 1 :], ma_p, color="#198754", linewidth=2.2, label=f"Hole Pass Rate ({w}-ep MA)")
    ax1.set_title(f"{algo_name} Single-Hole Traversal Success Rate")
    ax1.set_xlabel("Timesteps")
    ax1.set_ylabel("Pass Rate (%)")
    ax1.set_ylim(-5, 105)
    ax1.grid(True, linestyle="--", alpha=0.35)
    ax1.legend(loc="lower right")

    plt.tight_layout()
    plt.savefig(out_png)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Train quadcopter hole-navigation agent with SB3")
    parser.add_argument("--algo", type=str, default="PPO", choices=["PPO", "DQN"])
    parser.add_argument("--timesteps", type=int, default=150000)
    parser.add_argument("--n-envs", type=int, default=6)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--device", type=str, default="auto", choices=["auto", "cpu", "mps", "cuda"])
    parser.add_argument("--lr", type=float, default=3e-4)
    parser.add_argument("--lr-end", type=float, default=8e-5)
    parser.add_argument("--out-dir", type=str, default="outputs")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    best_dir = out_dir / "best_model"
    best_dir.mkdir(parents=True, exist_ok=True)

    with open("scripts/config.yml", "r", encoding="utf-8") as f:
        env_config = yaml.safe_load(f)

    if args.device == "auto":
        device = "mps" if torch.backends.mps.is_available() else "cpu"
    else:
        device = args.device

    print(
        f"=== Starting {args.algo} training | timesteps={args.timesteps} | n_envs={args.n_envs} | device={device} ===",
        flush=True,
    )

    env_fns = [make_env("scripts:airsim-env-v0", env_config["TrainEnv"], args.seed + i, True) for i in range(args.n_envs)]
    if args.n_envs > 1:
        base_train_env = SubprocVecEnv(env_fns, start_method="spawn")
    else:
        base_train_env = DummyVecEnv(env_fns)
    train_env = VecTransposeImage(base_train_env)
    # 仅在训练期归一化奖励方差，防止早期 -100/+175 大尺度 Value Loss 冲垮共享 CNN 特征提取器；观测图像不做修改
    train_env = VecNormalize(train_env, norm_obs=False, norm_reward=True, clip_reward=10.0)

    eval_env = DummyVecEnv(
        [make_env("scripts:airsim-env-v0", env_config["TrainEnv"], args.seed + 1000, False)]
    )
    eval_env = VecTransposeImage(eval_env)
    eval_env = VecNormalize(eval_env, training=False, norm_obs=False, norm_reward=False)

    if args.algo == "PPO":
        hyperparams = {
            "algorithm": "PPO",
            "policy": "CnnPolicy (NatureCNN)",
            "learning_rate": f"linear({args.lr} -> {args.lr_end})",
            "n_steps": 256,
            "batch_size": 64,
            "n_epochs": 6,
            "gamma": 0.99,
            "gae_lambda": 0.95,
            "clip_range": 0.2,
            "ent_coef": 0.01,
            "vf_coef": 0.5,
            "max_grad_norm": 0.5,
            "reward_normalization": "VecNormalize(norm_obs=False, norm_reward=True, clip_reward=10.0)",
            "n_envs": args.n_envs,
            "total_timesteps": args.timesteps,
            "seed": args.seed,
            "device": device,
        }
        model = PPO(
            "CnnPolicy",
            train_env,
            learning_rate=linear_schedule(args.lr, args.lr_end),
            n_steps=256,
            batch_size=64,
            n_epochs=6,
            gamma=0.99,
            gae_lambda=0.95,
            clip_range=0.2,
            ent_coef=0.01,
            vf_coef=0.5,
            max_grad_norm=0.5,
            verbose=0,
            seed=args.seed,
            device=device,
        )
    else:
        hyperparams = {
            "algorithm": "DQN",
            "policy": "CnnPolicy (NatureCNN)",
            "learning_rate": 1e-4,
            "buffer_size": 50000,
            "learning_starts": 5000,
            "batch_size": 64,
            "gamma": 0.99,
            "train_freq": 4,
            "target_update_interval": 2000,
            "exploration_fraction": 0.25,
            "exploration_final_eps": 0.05,
            "n_envs": args.n_envs,
            "total_timesteps": args.timesteps,
            "seed": args.seed,
            "device": device,
        }
        model = DQN(
            "CnnPolicy",
            train_env,
            learning_rate=1e-4,
            buffer_size=50000,
            learning_starts=5000,
            batch_size=64,
            gamma=0.99,
            train_freq=4,
            target_update_interval=2000,
            exploration_fraction=0.25,
            exploration_final_eps=0.05,
            verbose=0,
            seed=args.seed,
            device=device,
        )

    eval_freq_per_env = max(1500, 10000 // args.n_envs)
    eval_callback = EvalCallback(
        eval_env,
        best_model_save_path=str(best_dir),
        log_path=str(out_dir),
        eval_freq=eval_freq_per_env,
        n_eval_episodes=27,
        deterministic=True,
        verbose=1,
    )
    metrics_callback = EpisodeMetricsCallback(log_interval_steps=15000, verbose=1)

    t0 = time.time()
    try:
        model.learn(
            total_timesteps=args.timesteps,
            callback=CallbackList([eval_callback, metrics_callback]),
            progress_bar=False,
        )
    finally:
        train_env.close()
        eval_env.close()
    elapsed_sec = time.time() - t0

    final_model_path = out_dir / f"{args.algo.lower()}_navigation_policy"
    model.save(str(final_model_path))

    plot_training_curve(
        metrics_callback.ep_steps,
        metrics_callback.ep_rewards,
        metrics_callback.ep_passed,
        out_dir / "evaluations.npz",
        out_dir / "training_curve.png",
        args.algo,
    )

    summary = {
        "hyperparams": hyperparams,
        "elapsed_seconds": round(elapsed_sec, 2),
        "total_episodes": len(metrics_callback.ep_rewards),
        "final_150ep_mean_reward": round(float(np.mean(metrics_callback.ep_rewards[-150:])), 3) if metrics_callback.ep_rewards else None,
        "final_150ep_pass_rate_pct": round(float(np.mean(metrics_callback.ep_passed[-150:]) * 100.0), 2) if metrics_callback.ep_passed else None,
        "best_eval_mean_reward": round(float(eval_callback.best_mean_reward), 3),
        "final_model_path": str(final_model_path) + ".zip",
        "best_model_path": str(best_dir / "best_model.zip"),
    }
    with open(out_dir / "train_summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    print("=== Training Finished ===", flush=True)
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
