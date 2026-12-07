from gymnasium.envs.registration import register
from .airsim_env import AirSimDroneEnv, TestEnv

register(
    id="airsim-env-v0",
    entry_point="scripts:AirSimDroneEnv",
)

register(
    id="test-env-v0",
    entry_point="scripts:TestEnv",
)
