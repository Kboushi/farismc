"""FarisMC — 本地桌面音乐制作工具（旋律卷帘 + 合成器 + 步进鼓机 + 虚拟钢琴）。"""
from __future__ import annotations

import logging
import os
import sys

APP_NAME = "FarisMC"
VERSION = "0.6.0"

from . import extensions as _extensions  # noqa: E402,F401  导入即扫描并加载外接音色扩展


def _setup_logging() -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        log_dir = os.path.join(os.path.expanduser("~"), "Library", "Logs")
        os.makedirs(log_dir, exist_ok=True)
        handlers.append(logging.FileHandler(os.path.join(log_dir, "FarisMC.log"), encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )

    def _excepthook(exc_type, exc_value, exc_tb) -> None:
        logging.getLogger("farismc").error(
            "未捕获的异常", exc_info=(exc_type, exc_value, exc_tb)
        )
        sys.__excepthook__(exc_type, exc_value, exc_tb)

    sys.excepthook = _excepthook


def main() -> None:
    _setup_logging()
    from pathlib import Path

    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from .ui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    icon_path = Path(__file__).resolve().parent / "assets" / "icon.png"
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))
    window = MainWindow()
    window.show()
    if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
        window.open_project(sys.argv[1])
    code = app.exec()
    window.shutdown()
    sys.exit(code)
