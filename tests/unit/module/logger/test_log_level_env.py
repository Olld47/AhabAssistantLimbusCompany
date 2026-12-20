"""AALC_LOG_LEVEL / AALC_LOG_FILE_LEVEL 环境变量必须生效。

这两个变量在合并 main 时曾丢失（Logger 里把 handler 级别硬编码成 DEBUG），
导致 `AALC_LOG_LEVEL=INFO uv run main.py` 无法给终端降噪。
这里直接在子进程里设环境变量、检查 handler 级别，避免 SingletonMeta 缓存干扰。
"""

import logging
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]

_PROBE = """
import logging, sys
sys.path.insert(0, sys.argv[1])
from module.logger.my_log import Logger
logger = Logger().get_logger()
for h in logger.handlers:
    print(f"{type(h).__name__}={h.level}")
"""


def _handler_levels(env: dict[str, str]) -> dict[str, int]:
    result = subprocess.run(
        [sys.executable, "-c", _PROBE, str(REPO_ROOT)],
        cwd=REPO_ROOT,
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        check=True,
    )
    levels = {}
    for line in result.stdout.strip().splitlines():
        if "=" in line:
            name, level_name = line.split("=", 1)
            levels[name] = int(level_name)
    return levels


def test_default_levels_are_debug():
    levels = _handler_levels({"AALC_LOG_LEVEL": "", "AALC_LOG_FILE_LEVEL": ""})
    assert levels.get("StreamHandler") == logging.DEBUG
    assert levels.get("SettingConcurrentRotatingFileHandler") == logging.DEBUG


def test_console_level_env_var():
    levels = _handler_levels({"AALC_LOG_LEVEL": "INFO", "AALC_LOG_FILE_LEVEL": ""})
    assert levels.get("StreamHandler") == logging.INFO
    # 文件日志保持 DEBUG，方便反馈问题时附完整日志
    assert levels.get("SettingConcurrentRotatingFileHandler") == logging.DEBUG


def test_file_level_env_var():
    levels = _handler_levels({"AALC_LOG_LEVEL": "", "AALC_LOG_FILE_LEVEL": "WARNING"})
    assert levels.get("StreamHandler") == logging.DEBUG
    assert levels.get("SettingConcurrentRotatingFileHandler") == logging.WARNING


def test_numeric_and_invalid_levels():
    numeric = _handler_levels({"AALC_LOG_LEVEL": "25", "AALC_LOG_FILE_LEVEL": ""})
    assert numeric.get("StreamHandler") == 25

    invalid = _handler_levels({"AALC_LOG_LEVEL": "NOPE", "AALC_LOG_FILE_LEVEL": ""})
    assert invalid.get("StreamHandler") == logging.DEBUG
