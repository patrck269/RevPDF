import pytest
from PySide6.QtWidgets import QMessageBox


@pytest.fixture
def win(qtbot, monkeypatch):
    from revpdf.ui.main_window import MainWindow

    w = MainWindow()
    qtbot.addWidget(w)
    w.warnings = []
    monkeypatch.setattr(w, "warn", lambda text: w.warnings.append(text))
    monkeypatch.setattr(w, "info", lambda text: w.warnings.append(text))
    # pytest-qt closes widgets before fixture teardown: never block on the save prompt
    monkeypatch.setattr(w, "ask_save", lambda tab: QMessageBox.StandardButton.Discard)
    w.resize(1100, 850)
    w.show()
    qtbot.waitExposed(w)
    yield w
    monkeypatch.setattr(w, "ask_save", lambda tab: QMessageBox.StandardButton.Discard)
    w.close_all()


def settle(qtbot, view, ms: int = 30):
    """Let queued paints happen, then render every queued tile and repaint."""
    qtbot.wait(ms)
    view.viewport().repaint()
    view.drain_render_queue()
    view.viewport().repaint()
