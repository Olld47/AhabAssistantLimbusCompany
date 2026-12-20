import logging
import os
import sys
from copy import deepcopy
from pathlib import Path
from typing import Callable

import colorlog
from concurrent_log_handler import ConcurrentRotatingFileHandler
from ruamel.yaml import YAML

from module import CONFIG_PATH, VERSION_PATH
from utils.singletonmeta import SingletonMeta


class TranslationFormatter(colorlog.ColoredFormatter):
    """自定义日志格式化器，支持注入消息翻译回调并输出相对路径"""

    project_root = Path(sys._MEIPASS) if hasattr(sys, "_MEIPASS") else Path.cwd()

    def __init__(self, *args, translator: Callable[[str], str] | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self._translator = translator

    def format(self, record):
        if self._translator is not None:
            record.msg = self._translator(str(record.msg))
        try:
            record.pathname = os.path.relpath(record.pathname, self.project_root)
        except ValueError:
            pass

        return super().format(record)


class SettingConcurrentRotatingFileHandler(ConcurrentRotatingFileHandler):
    """自动输出设置文件内容在日志开头"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.version = "未知"
        self.config = {}

    def __read_config(self):
        yaml = YAML()
        with open(VERSION_PATH, "r", encoding="utf-8") as f:
            version = f.read().strip()
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            config_data: dict = yaml.load(f)
            if config_data is None:
                raise ValueError("配置文件内容为空或格式错误")
            config = config_data

        self.version = version
        self.config = config

    def do_open(self, mode: str | None = None):
        stream = super().do_open(mode)
        if stream is None:
            return stream
        if stream.tell() == 0:
            try:
                self.__read_config()
                msg = f"""新文件创建, 当前配置文件内容如下:
AALC 版本: {self.version}, 配置文件版本: {self.config.get("config_version", "未知")}
游戏分辨率: {self.config.get("set_win_size")}, 截图间隔: {self.config.get("screenshot_interval")}, 鼠标间隔 {self.config.get("mouse_action_interval")}
详细内容: {self.config}"""
            except Exception as e:
                msg = f"新文件创建, 但读取配置文件内容时发生错误: {e}"
            stream.write(msg + "\n")
        return stream


_LOG_LEVEL_ENV = "AALC_LOG_LEVEL"
"""控制台日志级别（DEBUG/INFO/WARNING/ERROR/CRITICAL 或数字），默认 DEBUG。"""

_LOG_FILE_LEVEL_ENV = "AALC_LOG_FILE_LEVEL"
"""logs/debugLog.log 的日志级别，默认 DEBUG（反馈问题时的完整日志来源）。"""


def _log_level_from_env(name: str, default: int) -> tuple[int, str | None]:
    """读环境变量里的日志级别。

    返回 ``(级别, 出错提示)``：未设置时用默认值且无提示，取值非法时回退默认值并把提示交给
    调用方（handler 挂好后再用 logger 输出，避免在日志系统就绪前直接 print）。
    """
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default, None
    if raw.isdigit():
        return int(raw), None
    level = logging.getLevelName(raw.upper())
    if isinstance(level, int):
        return level, None
    return default, f"环境变量 {name}={raw!r} 不是合法日志级别，改用 {logging.getLevelName(default)}"


class Logger(metaclass=SingletonMeta):
    def __init__(self, translator: Callable[[str], str] | None = None):
        self.logger = logging.getLogger("AALC")
        self.logger.propagate = False  # 避免泄露到其他logger导致重复记录
        self._translator = translator

        # 环境变量控制日志级别（进程启动前设置；未设置保持原来的全量 DEBUG）
        console_level, console_level_error = _log_level_from_env(_LOG_LEVEL_ENV, logging.DEBUG)
        file_level, file_level_error = _log_level_from_env(_LOG_FILE_LEVEL_ENV, logging.DEBUG)

        # 移除其它第三方库给root logger添加的StreamHandler，避免重复输出
        _root_logger = logging.getLogger()
        _root_handlers = _root_logger.handlers
        for handler in _root_handlers:
            if isinstance(handler, logging.StreamHandler):
                _root_logger.removeHandler(handler)

        if not self.logger.handlers:
            # 控制台输出
            console_handler = logging.StreamHandler()
            console_formatter = TranslationFormatter(
                "%(log_color)s[%(levelname)s] %(asctime)s [AALC] %(pathname)s:%(lineno)d: %(message)s",
                log_colors={
                    "DEBUG": "cyan",
                    "INFO": "green",
                    "WARNING": "yellow",
                    "ERROR": "red",
                    "CRITICAL": "red,bg_white",
                },
                translator=translator,
            )
            console_handler.setFormatter(console_formatter)
            console_handler.setLevel(console_level)

            # 创建日志目录
            os.makedirs("./logs", exist_ok=True)

            # debug日志文件，按文件大小切割
            debug_file_handler = SettingConcurrentRotatingFileHandler(
                "./logs/debugLog.log",
                maxBytes=5 * 1024 * 1024,  # 每份 5 MB
                backupCount=10,  # 最多保留 10 份
                encoding="utf-8",
            )
            file_formatter = deepcopy(console_formatter)
            file_formatter.no_color = True  # 输出到文件时不要加颜色符号
            debug_file_handler.setFormatter(file_formatter)
            debug_file_handler.setLevel(file_level)

            # UI 面板由 app/common/log_dispatcher.py 单独挂到 INFO，这里放行到最低处理器级别
            self.logger.setLevel(min(console_level, file_level, logging.INFO))
            self.logger.addHandler(console_handler)
            self.logger.addHandler(debug_file_handler)

            for message in (console_level_error, file_level_error):
                if message:
                    self.logger.warning(message)

    def get_logger(self) -> logging.Logger:
        return self.logger
