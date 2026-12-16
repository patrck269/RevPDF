"""Application entry: single instance, crash recovery, main window."""
from __future__ import annotations

import argparse
import getpass
import json
import msvcrt
import os
import shutil
import sys
from pathlib import Path

SERVER_PREFIX = "RevPDF-"


def server_name() -> str:
    return SERVER_PREFIX + getpass.getuser()


def _parse(argv: list[str]):
    p = argparse.ArgumentParser(prog="RevPDF", add_help=True)
    p.add_argument("--selftest", metavar="REPORT_JSON")
    p.add_argument("files", nargs="*")
    args, _unknown = p.parse_known_args(argv)
    return args


def _send_to_running(paths: list[str]) -> bool:
    from PySide6.QtNetwork import QLocalSocket

    sock = QLocalSocket()
    sock.connectToServer(server_name())
    if not sock.waitForConnected(500):
        return False
    try:
        import ctypes

        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # ASFW_ANY: let the running instance come forward
    except Exception:
        pass
    sock.write(json.dumps(paths).encode("utf-8"))
    sock.flush()
    sock.waitForBytesWritten(2000)
    sock.disconnectFromServer()
    return True


def _lock_free(d: Path) -> bool:
    lock = d / "lock"
    if not lock.exists():
        return True
    try:
        fd = os.open(str(lock), os.O_RDWR)
    except OSError:
        return False
    try:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    except OSError:
        os.close(fd)
        return False
    os.lseek(fd, 0, os.SEEK_SET)
    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    os.close(fd)
    return True


def orphaned_sessions() -> list[tuple[Path, dict | None]]:
    """Session dirs not held by a running RevPDF, with their meta (None when unreadable)."""
    from revpdf.paths import sessions_dir

    out = []
    for d in sorted(sessions_dir().iterdir()):
        if not d.is_dir() or not _lock_free(d):
            continue
        try:
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = None
        out.append((d, meta))
    return out


def recover_sessions(win) -> None:
    from PySide6.QtWidgets import QMessageBox

    from revpdf.core.session import DocumentSession

    for d, meta in orphaned_sessions():
        if meta is None or not (d / "work.pdf").exists() or meta.get("pos") == meta.get("saved_pos"):
            shutil.rmtree(d, ignore_errors=True)
            continue
        ans = QMessageBox.question(
            win, "RevPDF", f"RevPDF closed unexpectedly. Recover unsaved changes to {meta.get('title')}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes)
        if ans == QMessageBox.StandardButton.Yes:
            try:
                s = DocumentSession.recover(str(d), win.password_prompt(meta.get("title") or "document"))
            except Exception as e:
                win.warn(f"Could not recover {meta.get('title')}: {e}")
                shutil.rmtree(d, ignore_errors=True)
                continue
            win.add_session(s)
        else:
            shutil.rmtree(d, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    args = _parse(argv)
    if args.selftest:
        from revpdf import selftest

        return selftest.run(args.selftest)

    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtNetwork import QLocalServer
    from PySide6.QtWidgets import QApplication

    from revpdf.paths import resource_path

    app = QApplication.instance() or QApplication([sys.argv[0]])
    app.setOrganizationName("RevPDF")
    app.setApplicationName("RevPDF")
    ico = resource_path("app.ico")
    if os.path.exists(ico):
        app.setWindowIcon(QIcon(ico))
    paths = [os.path.abspath(p) for p in args.files]
    if _send_to_running(paths):
        return 0
    QLocalServer.removeServer(server_name())
    server = QLocalServer(app)
    server.listen(server_name())

    from revpdf.ui.main_window import MainWindow

    win = MainWindow()
    win.show()

    def on_connection():
        while server.hasPendingConnections():
            sock = server.nextPendingConnection()
            buf = bytearray()

            def read(sock=sock, buf=buf):
                buf.extend(bytes(sock.readAll()))

            def done(sock=sock, buf=buf):
                buf.extend(bytes(sock.readAll()))
                try:
                    incoming = json.loads(buf.decode("utf-8") or "[]")
                except ValueError:
                    incoming = []
                for p in incoming:
                    win.open_path(p)
                if win.isMinimized():
                    win.showNormal()
                win.raise_()
                win.activateWindow()
                sock.deleteLater()

            sock.readyRead.connect(read)
            sock.disconnected.connect(done)

    server.newConnection.connect(on_connection)

    def startup():
        recover_sessions(win)
        for p in paths:
            win.open_path(p)

    QTimer.singleShot(0, startup)
    return app.exec()
