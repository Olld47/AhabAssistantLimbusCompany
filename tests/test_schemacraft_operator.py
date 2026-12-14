"""图式构筑操作层的平台解耦测试。

分层的目标：玩法逻辑（schemacraft.py）不再出现 hwnd / win32gui /
BackgroundInput / GDI 这些平台概念，统一走 SchemacraftOperator。
这样后续合并上游 main 的图示构筑改动时，冲突面只落在玩法逻辑上；
平台相关需求只动 schemacraft_operator.py。

PlayCover 能用的关键是"不需要窗口句柄"：截图、点击、拖拽、滚动
全部走设备通道（MaaTools），天然是后台的。
"""

import importlib

import pytest
from PIL import Image

operator_module = importlib.import_module("tasks.tools.schemacraft_operator")


class _FakeDevice:
    """记录调用参数的假输入设备。"""

    is_pause = False

    def __init__(self):
        self.clicks = []
        self.drags = []
        self.scrolls = []

    def mouse_click(self, x, y, times=1, move_back=False):
        self.clicks.append((x, y))

    def mouse_drag(self, x, y, drag_time=0.2, dx=0, dy=0, move_back=True):
        self.drags.append((x, y, dx, dy))

    def mouse_scroll(self, direction=-3):
        self.scrolls.append(direction)


# ---------- 平台选择 ----------


def test_simulator_chosen_when_configured(monkeypatch):
    class _Cfg:
        simulator = True

    monkeypatch.setattr(operator_module, "cfg", _Cfg(), raising=False)
    assert isinstance(operator_module.create_operator(), operator_module.SimulatorOperator)


def test_desktop_chosen_by_default(monkeypatch):
    class _Cfg:
        simulator = False

    monkeypatch.setattr(operator_module, "cfg", _Cfg(), raising=False)
    assert isinstance(operator_module.create_operator(), operator_module.DesktopOperator)


# ---------- 模拟器实现（PlayCover 走这条）----------


def test_simulator_operator_needs_no_window_handle():
    """PlayCover 没有桌面窗口，必须不依赖句柄。"""
    assert operator_module.SimulatorOperator.uses_window_handle is False


def test_simulator_click_goes_through_auto(monkeypatch):
    """上游改成统一走 auto，auto 再按当前输入模块分发到设备通道。"""
    calls = []
    monkeypatch.setattr(operator_module.auto, "mouse_click", lambda x, y: calls.append(("click", x, y)))

    op = operator_module.SimulatorOperator()
    op.click(100, 200)

    assert calls == [("click", 100, 200)]


def test_simulator_drag_uses_vertical_offset(monkeypatch):
    """拖拽只传纵向位移，横向固定 0（翻地图用）。"""
    calls = []
    monkeypatch.setattr(
        operator_module.auto,
        "mouse_drag",
        lambda x, y, drag_time=0.2, dx=0, dy=0: calls.append((x, y, dx, dy)),
    )

    op = operator_module.SimulatorOperator()
    op.drag(500, 600, 0, -360, 0.3)

    assert calls == [(500, 600, 0, -360)]


def test_simulator_scroll_goes_through_device():
    device = _FakeDevice()
    op = operator_module.SimulatorOperator()
    op.handle = device

    op.scroll(800, 400, -600)

    assert device.scrolls == [-600]


def test_pause_is_checked_through_auto():
    """_play 用 auto.check_pause() 统一判断，operator 不再自带暂停判断。"""
    from tasks.tools import schemacraft

    assert hasattr(schemacraft.auto, "check_pause")


def test_simulator_never_reports_lost():
    """设备通道没有"窗口关闭"概念，不应误报。"""
    op = operator_module.SimulatorOperator()
    op.handle = _FakeDevice()

    assert op.lost() is False
    assert op.ready() is True


# ---------- 坐标换算与尺寸校验 ----------


@pytest.mark.parametrize(
    "size,expected",
    [
        ((1920, 1080), (960, 540)),
        ((2560, 1440), (1280, 720)),
        ((1280, 720), (640, 360)),
    ],
)
def test_normalize_scales_from_2560_baseline(size, expected):
    op = operator_module.SchemacraftOperator()
    image = Image.new("RGB", size)

    assert op.normalize((1280, 720), image) == expected


def test_frame_size_accepts_16_9():
    op = operator_module.SchemacraftOperator()
    ok, reason = op.frame_size_ok(Image.new("RGB", (1920, 1080)))
    assert ok is True
    assert reason == ""


def test_frame_size_rejects_non_16_9():
    op = operator_module.SchemacraftOperator()
    ok, reason = op.frame_size_ok(Image.new("RGB", (1024, 768)))
    assert ok is False
    assert "16:9" in reason


# ---------- 滚轮步长 ----------


