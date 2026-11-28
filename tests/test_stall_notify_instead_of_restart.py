"""卡死时"只通知不重启"的行为测试。

背景：PlayCover 下重启游戏要重新走登录流程，代价远大于普通模拟器。
新增配置 stall_notify_instead_of_restart，开启后卡死只弹通知、不重启游戏，
把决定权交还用户。
"""

import sys

import pytest

import tasks.base.retry as retry_module


class FakeCfg:
    def __init__(self, values):
        self._values = values

    def get_value(self, key, default=None):
        return self._values.get(key, default)


@pytest.fixture
def patched(monkeypatch):
    """替换 cfg、时间与重启动作，返回调用记录。"""
    calls = {"kill": 0, "restart": 0, "notify": [], "time": 1000.0}

    def install(notify_enabled):
        cfg = FakeCfg({"stall_notify_instead_of_restart": notify_enabled, "task_stall_timeout": 90})
        monkeypatch.setattr(retry_module, "cfg", cfg, raising=False)
        monkeypatch.setattr(retry_module, "kill_game", lambda: calls.__setitem__("kill", calls["kill"] + 1), raising=False)
        monkeypatch.setattr(
            retry_module, "restart_game", lambda: calls.__setitem__("restart", calls["restart"] + 1), raising=False
        )
        monkeypatch.setattr(retry_module, "sleep", lambda *a, **k: None, raising=False)
        monkeypatch.setattr(retry_module.time, "time", lambda: calls["time"], raising=False)
        # 重置节流时间戳，避免用例之间互相影响
        monkeypatch.setattr(retry_module, "_last_stall_notify_time", 0.0, raising=False)

        import module.system_actions as system_actions

        monkeypatch.setattr(
            system_actions,
            "notify_user",
            lambda title, msg: (calls["notify"].append((title, msg)), True)[1],
            raising=False,
        )
        return calls

    return install


def test_check_times_notifies_without_restart(patched):
    """开启开关后卡死只通知，不 kill/restart。"""
    calls = patched(True)

    result = retry_module.check_times(calls["time"] - 100, timeout=90, logs=False)

    assert result is True, "卡死时仍要中断当前流程"
    assert calls["kill"] == 0, "不应结束游戏进程"
    assert calls["restart"] == 0, "不应重启游戏"
    assert len(calls["notify"]) == 1, "应发送一条通知"
    assert "卡住" in calls["notify"][0][0]


def test_check_times_restarts_when_disabled(patched):
    """未开启开关时保持原有行为：结束进程并重启。"""
    calls = patched(False)

    result = retry_module.check_times(calls["time"] - 100, timeout=90, logs=False)

    assert result is True
    assert calls["kill"] == 1
    assert calls["restart"] == 1
    assert calls["notify"] == [], "未开启时不应发通知"


def test_notify_is_throttled(patched):
    """短时间内重复卡死不应反复弹通知。"""
    calls = patched(True)

    start = calls["time"] - 100
    retry_module.check_times(start, timeout=90, logs=False)
    # 同一时刻再检查一次：仍卡死，但通知应被节流
    retry_module.check_times(start, timeout=90, logs=False)

    assert len(calls["notify"]) == 1, "节流窗口内只应通知一次"


def test_notify_resumes_after_interval(patched, monkeypatch):
    """超过节流间隔后应再次通知。"""
    calls = patched(True)

    start = calls["time"] - 100
    retry_module.check_times(start, timeout=90, logs=False)
    calls["time"] += retry_module.STALL_NOTIFY_INTERVAL + 1
    retry_module.check_times(calls["time"] - 100, timeout=90, logs=False)

    assert len(calls["notify"]) == 2, "超过节流间隔后应再次通知"


def test_no_action_before_timeout(patched):
    """未超时时不应有任何动作。"""
    calls = patched(True)

    result = retry_module.check_times(calls["time"] - 10, timeout=90, logs=False)

    assert result is False
    assert calls["notify"] == []
    assert calls["kill"] == 0


def test_should_notify_instead_of_restart_defaults_false(patched):
    """配置缺失时应回退为 False（保持原有重启行为）。"""
    calls = patched(False)

    assert retry_module.should_notify_instead_of_restart() is False


@pytest.mark.skipif(sys.platform != "darwin", reason="osascript 仅在 macOS 可用")
def test_macos_notify_builds_valid_applescript():
    """macOS 通知脚本必须正确转义引号，避免 osascript 语法错误。"""
    import module.system_actions as system_actions

    quoted = system_actions._applescript_quote('包含"引号"和\\反斜杠')
    assert '\\"' in quoted, "双引号必须转义"
    assert "\\\\" in quoted, "反斜杠必须转义"
    assert quoted.startswith('"') and quoted.endswith('"')
