"""图式构筑的操作层：把"平台怎么截图/怎么点击"从玩法逻辑里拆出来。

分层的理由
----------
`schemacraft.py` 里绝大部分是识别与决策逻辑（next_action / next_map_action /
choose_reward …），那部分和平台无关，也最容易和上游 main 冲突。真正跟平台
绑定的只有三类动作：截图、点击/拖拽/滚动、以及"游戏窗口还在不在前台"。

这一层只暴露 `SchemacraftOperator` 的少数方法，玩法逻辑不再出现 hwnd、
win32gui、BackgroundInput、GDI 这些概念。以后上游改动玩法逻辑时，
冲突面被限制在 schemacraft.py；平台相关的新需求（比如又接一个模拟器）
只动本文件。

两种实现的差别
--------------
桌面（Windows）：
  需要真实窗口句柄——截图走 GDI，点击走 BackgroundInput（后台消息，
  不抢焦点），窗口被遮挡时也要提示用户切前台。
  SCAN_MAP 这类"滚轮翻地图"的操作走前台 Input().mouse_scroll。

模拟器（PlayCover / MuMu 等）：
  没有桌面窗口，一切通过设备通道（MaaTools / ADB）。截图、点击、拖拽、
  滚动都由 input_handler 提供，且天然是后台的，不需要前台判断。
  PlayCover 的 mouse_scroll 直接滚动整屏，不需要先移动光标。
"""

from __future__ import annotations

from module.automation import auto
from module.config import cfg
from module.logger import log


class SchemacraftOperator:
    """图式构筑的平台操作接口。

    子类只需实现截图、点击、拖拽、滚动和"是否可操作"判断；
    玩法逻辑只依赖这里定义的几个方法。
    """

    #: 是否需要一个真实窗口句柄（决定要不要做前台/窗口尺寸检查）
    uses_window_handle = False

    def __init__(self) -> None:
        self.handle = None

    # ---- 生命周期 ----

    def prepare(self, status_cb) -> None:
        """建立连接，准备好截图与输入通道。

        status_cb: 接收一行中文状态文本的回调，用于把进度显示到界面上。
        """
        raise NotImplementedError

    def ready(self) -> bool:
        """当前是否允许发送操作（窗口在前台 / 设备在线）。"""
        return True

    def lost(self) -> bool:
        """连接是否已断开（窗口被关掉、设备掉线）。"""
        return False

    def pause_reason(self) -> str | None:
        """需要暂停的原因；None 表示可以继续。"""
        return None

    # ---- 帧与操作 ----

    def capture(self):
        """抓一帧彩色画面，失败返回 None。"""
        raise NotImplementedError

    def frame_size_ok(self, image) -> tuple[bool, str]:
        """检查画面尺寸是否可用；返回 (是否可用, 不可用原因)。"""
        width, height = image.size
        if abs(width * 9 - height * 16) > 16:
            return False, "请将游戏画面设为 16:9"
        return True, ""

    def click(self, x: int, y: int) -> None:
        raise NotImplementedError

    def drag(self, x: int, y: int, dx: int, dy: int, duration: float = 0.3) -> None:
        """从 (x, y) 开始拖动 (dx, dy)。"""
        raise NotImplementedError

    def scroll(self, x: int, y: int, direction: int) -> None:
        """在 (x, y) 处滚动；direction 为负表示向下。"""
        raise NotImplementedError

    def move(self, x: int, y: int) -> None:
        """把光标移到 (x, y)，不点击。

        桌面端点完要移开光标，避免悬停高亮影响下一帧模板匹配；
        模拟器没有真实光标，默认什么都不做。
        """
        return None

    def needs_blank_move(self) -> bool:
        """点击后是否需要把光标移到空白处。

        模拟器没有真实光标，恒为 False；桌面在后台点击且窗口非前台时
        也不应移动（会把光标挪到别的窗口，见上游 mouse_to_blank 的处理）。
        """
        return False

    def normalize(self, position, image) -> tuple[int, int]:
        """把 2560x1440 基准坐标换算成当前画面坐标。"""
        width, height = image.size
        return round(position[0] * width / 2560), round(position[1] * height / 1440)


class SimulatorOperator(SchemacraftOperator):
    """模拟器实现：PlayCover / MuMu / 其它 ADB 设备。

    没有桌面窗口概念，截图和输入都走 input_handler，天然后台。
    """

    uses_window_handle = False

    def prepare(self, status_cb) -> None:
        from tasks.base.script_task_scheme import init_game

        status_cb("正在连接模拟器")
        init_game()
        self.handle = auto.input_handler
        log.info("图式构筑：已连接模拟器，使用截图和触控")

    def capture(self):
        # interval=0：图式构筑自己控制节奏，不额外等截图间隔（沿用上游）
        return auto.take_screenshot(gray=False, interval=0)

    def click(self, x: int, y: int) -> None:
        auto.mouse_click(x, y)

    def drag(self, x: int, y: int, dx: int, dy: int, duration: float = 0.3) -> None:
        auto.mouse_drag(x, y, duration, 0, dy)

    def scroll(self, x: int, y: int, direction: int) -> None:
        # PlayCover 的 mouse_scroll 作用于整屏，坐标参数不参与；
        # 其它模拟器若需要坐标也由各自的实现内部处理。
        self.handle.mouse_scroll(direction)


class DesktopOperator(SchemacraftOperator):
    """桌面实现（Windows）：真实窗口 + GDI 截图 + 后台输入。"""

    uses_window_handle = True

    def prepare(self, status_cb) -> None:
        from module.game_and_screen import screen

        self.handle = screen.handle.init_handle(screen.title)
        if not self.handle:
            raise RuntimeError("请先打开 Windows 游戏客户端")
        # 后台点击模式不需要窗口在前台（沿用上游 require_foreground 的语义）
        self.require_foreground = not cfg.background_click or cfg.win_input_type == "foreground"
        if screen.handle.isMinimized:
            screen.handle.restore()
        if self.require_foreground and not screen.handle.isActive:
            try:
                screen.handle.setForeground()
            except Exception:
                # 拿不到前台权限（通常是 win32gui.error）。宽泛捕获：
                # 本模块要能在非 Windows 上导入，不能把 win32gui 当必存在。
                status_cb("请将游戏切到前台")
        auto.init_input()
        log.info(
            "图式构筑：已连接 Windows 客户端，输入=%s，后台截图=%s",
            type(auto.input_handler).__name__,
            bool(cfg.background_click),
        )

    def ready(self) -> bool:
        from module.game_and_screen import screen

        # 后台点击模式下只校验窗口句柄，不要求前台（沿用上游）
        if screen.handle.hwnd != self.handle:
            return False
        return not self.require_foreground or screen.handle.isActive

    def lost(self) -> bool:
        from module.game_and_screen import screen

        if screen.handle.hwnd != self.handle:
            return True
        win32gui = _win32gui()
        if win32gui is not None:
            try:
                return not win32gui.IsWindow(self.handle)
            except Exception:
                return True
        return False

    def capture(self):
        # auto.take_screenshot 内部按输入模块选择 GDI / 设备截图（沿用上游）
        return auto.take_screenshot(gray=False, interval=0)

    def needs_blank_move(self) -> bool:
        # 后台点击且窗口非前台时跳过，避免把光标挪到别的窗口
        if cfg.background_click and cfg.win_input_type != "foreground":
            return False
        from module.game_and_screen import screen

        return screen.handle.isActive

    def frame_size_ok(self, image) -> tuple[bool, str]:
        from module.game_and_screen import screen

        if image.size != (screen.handle.width(True), screen.handle.height(True)):
            return False, "请让游戏窗口完整显示在同一块屏幕上"
        return super().frame_size_ok(image)

    def click(self, x: int, y: int) -> None:
        auto.mouse_click(x, y)

    def drag(self, x: int, y: int, dx: int, dy: int, duration: float = 0.3) -> None:
        auto.mouse_drag(x, y, duration, 0, dy)

    def scroll(self, x: int, y: int, direction: int) -> None:
        from module.automation.input_handlers.input import Input

        foreground = Input()
        foreground.mouse_move(foreground.pos_offset(x, y))
        foreground.mouse_scroll(direction)

    def move(self, x: int, y: int) -> None:
        from module.automation.input_handlers.input import Input

        foreground = Input()
        foreground.mouse_move(foreground.pos_offset(x, y))


def _win32gui():
    """惰性取 win32gui；非 Windows 返回 None。"""
    global _CACHED_WIN32GUI
    try:
        return _CACHED_WIN32GUI
    except NameError:
        pass
    try:
        import win32gui as module  # noqa: PLC0415  Windows-only
    except ImportError:
        module = None
    globals()["_CACHED_WIN32GUI"] = module
    return module


def create_operator() -> SchemacraftOperator:
    """按当前配置选一个实现：走模拟器还是走桌面窗口。"""
    if cfg.simulator:
        return SimulatorOperator()
    return DesktopOperator()
