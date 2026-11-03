"""Wind Turbine SCADA HMI — application entry point.

Starts the Qt UI. Modbus pollers and the heartbeat writer are attached in the
poller phase; there is no simulation mode and no fake-data fallback (SPEC §2).
Until the pollers are wired in, screens show no-data placeholders.
"""
import sys

from PySide6.QtWidgets import QApplication

from ui.main_window import MainWindow
from ui import style


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Wind Turbine SCADA HMI")
    app.setStyleSheet(style.APP_QSS)

    win = MainWindow()
    win.showMaximized()          # fill whatever screen it runs on
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
