"""启动链路必须在 macOS 上可用（不依赖 Win32 扩展）。

线上问题：应用在 macOS 上直接启动失败，报
    ModuleNotFoundError: No module named 'win32gui'

原因：module/game_and_screen/game.py 裸导入 win32gui，而它位于启动链路上
（main → app.my_app → app.farming_interface → app.base_combination →
 module.update.check_update → utils.utils → module.automation → ... →
 module.game_and_screen）。只要这一处导入失败，整个应用就起不来。

修复：win32gui 改为可选导入；没有 Win32 接口时按进程名判断游戏是否存活，
并跳过仅 Windows 存在的 os.startfile。

同类问题第二次出现：tasks/tools/schemacraft.py 也裸导入了 win32gui（以及
win32con.WHEEL_DELTA），而它在 app.my_app → app.tools_interface →
tasks.tools 的导入链上，同样会让整个应用起不来。已改为可选导入。
新增工具时应留意：tasks/ 下的模块都在启动链路上，不能假设 pywin32 存在。
"""

import importlib
import sys

import pytest

# 启动链路中会触发模块加载的入口
STARTUP_CHAIN = [
    "module.game_and_screen.game",
    "module.game_and_screen",
    "module.automation",
    "app.base_combination",
    "app.tools_interface",
    "tasks.tools",
    "tasks.tools.schemacraft",
]


@pytest.mark.parametrize("module_name", STARTUP_CHAIN)
def test_startup_modules_import_without_win32(module_name):
    """这些模块必须能在没有 pywin32 的环境导入。"""
    module = importlib.import_module(module_name)
    assert module is not None


def test_game_module_tolerates_missing_win32gui():
    """win32gui 缺失时应降级为 None，而不是让导入崩溃。"""
    game_module = importlib.import_module("module.game_and_screen.game")
    # 非 Windows 上应为 None；Windows 上为真实模块。两者都不应抛异常。
    assert hasattr(game_module, "win32gui")


@pytest.mark.skipif(sys.platform == "win32", reason="仅在非 Windows 上校验降级行为")
def test_check_game_alive_falls_back_to_process_name():
    """没有窗口接口时，按进程名判断即可，不应抛异常。"""
    from module.logger import log

    game_module = importlib.import_module("module.game_and_screen.game")
    game = game_module.Game(logger=log)

    # 用一个必然不存在的进程名，确认走的是"进程名"分支而不是崩溃
    game.process_name = "__no_such_process_for_test__"
    assert game.check_game_alive() is False


@pytest.mark.skipif(sys.platform == "win32", reason="os.startfile 仅 Windows 存在")
def test_missing_startfile_does_not_crash_start_game():
    """start_game 在没有 os.startfile 的平台上不应抛异常。"""
    from unittest.mock import patch

    from module.logger import log

    game_module = importlib.import_module("module.game_and_screen.game")
    game = game_module.Game(logger=log)

    with patch.object(game, "check_game_alive", return_value=False), \
         patch.object(game_module, "sleep"), \
         patch.object(game_module.webbrowser, "open", return_value=True):
        assert game.start_game() is True


def test_schemacraft_logic_has_no_platform_dependency():
    """玩法逻辑层不应再直接接触 Win32 / 窗口句柄。

    平台相关的东西都收在 schemacraft_operator 里了，这样上游改动玩法逻辑
    时不会因为平台代码产生冲突。
    """
    module = importlib.import_module("tasks.tools.schemacraft")
    for forbidden in ("win32gui", "win32con", "WHEEL_DELTA", "BackgroundInput", "screen"):
        assert not hasattr(module, forbidden), (
            f"schemacraft 逻辑层不应再引用 {forbidden}，应留在 schemacraft_operator"
        )


@pytest.mark.skipif(sys.platform == "win32", reason="仅在非 Windows 上校验降级值")
def test_operator_wheel_step_fallback():
    """非 Windows 上滚轮格值回退到标准 120，保证参数计算不炸。"""
    module = importlib.import_module("tasks.tools.schemacraft_operator")
    assert module.wheel_step() == 120


def test_operator_factory_picks_simulator_when_configured(monkeypatch):
    """配置为模拟器时应选模拟器实现（PlayCover 走这条）。"""
    module = importlib.import_module("tasks.tools.schemacraft_operator")

    class _Cfg:
        simulator = True

    monkeypatch.setattr(module, "cfg", _Cfg(), raising=False)
    assert isinstance(module.create_operator(), module.SimulatorOperator)


def test_operator_factory_picks_desktop_by_default(monkeypatch):
    """未开模拟器时选桌面实现。"""
    module = importlib.import_module("tasks.tools.schemacraft_operator")

    class _Cfg:
        simulator = False

    monkeypatch.setattr(module, "cfg", _Cfg(), raising=False)
    assert isinstance(module.create_operator(), module.DesktopOperator)


def test_simulator_operator_does_not_need_window_handle():
    """模拟器实现不依赖窗口句柄——这是 PlayCover 能用的前提。"""
    module = importlib.import_module("tasks.tools.schemacraft_operator")
    assert module.SimulatorOperator.uses_window_handle is False
    assert module.DesktopOperator.uses_window_handle is True
