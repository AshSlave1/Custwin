from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication

from core import updater


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_architecture_is_x64() -> None:
    from ui.update_dialog import _arch

    assert _arch() == "x64"


def test_check_worker_emits_release_and_errors(monkeypatch: pytest.MonkeyPatch, qapp: QApplication) -> None:
    from ui import update_dialog as mod

    release = updater.Release(tag="v1.0.0", version="1.0.0")
    monkeypatch.setattr(mod.updater, "check_latest", lambda *_: release)
    worker = mod.CheckWorker("repo", "token")
    results: list[Any] = []
    worker.finished.connect(results.append)
    worker.run()
    assert results == [release]

    monkeypatch.setattr(
        mod.updater,
        "check_latest",
        lambda *_: (_ for _ in ()).throw(updater.UpdateError("network down")),
    )
    worker = mod.CheckWorker("repo", "token")
    errors: list[str] = []
    worker.failed.connect(errors.append)
    worker.run()
    assert len(errors) == 1
    assert "network down" in errors[0]


def test_download_worker_forwards_progress_and_result(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    qapp: QApplication) -> None:
    from ui import update_dialog as mod

    asset = updater.Asset("Veneer-1.0.0-win-x64-setup.exe", "https://example.test/setup")
    dest = tmp_path / asset.name
    monkeypatch.setattr(mod.updater, "download", lambda _asset, _dest, progress: (progress(5, 10), dest)[1])
    worker = mod.DownloadWorker(asset, dest)
    results: list[Any] = []
    progress: list[tuple[int, int]] = []
    worker.finished.connect(results.append)
    worker.progress.connect(lambda done, total: progress.append((done, total)))
    worker.run()
    assert results == [dest]
    assert progress == [(5, 10)]


def test_dialog_check_result_and_error_transitions(qapp: QApplication) -> None:
    from assets import strings
    from ui import update_dialog as mod

    dialog = mod.UpdateDialog.__new__(mod.UpdateDialog)
    dialog._release = None
    dialog._installer = None
    dialog._stage = "check"
    dialog._message = __import__("PySide6.QtWidgets", fromlist=["QLabel"]).QLabel()
    dialog._notes = __import__("PySide6.QtWidgets", fromlist=["QLabel"]).QLabel()
    dialog._page_btn = __import__("PySide6.QtWidgets", fromlist=["QPushButton"]).QPushButton()
    dialog._install_btn = __import__("PySide6.QtWidgets", fromlist=["QPushButton"]).QPushButton()
    release = updater.Release(tag="v0.2.0", version="0.2.0")
    dialog._on_checked(release)
    assert dialog._message.text() == strings.UPDATE_UP_TO_DATE.format(version=strings.APP_VERSION)
    assert not dialog._install_btn.isVisible()

    dialog._stage = "download"
    dialog._bar = __import__("PySide6.QtWidgets", fromlist=["QProgressBar"]).QProgressBar()
    dialog._on_failed("network down")
    assert strings.UPDATE_DOWNLOAD_FAILED.split(":")[0] in dialog._message.text()
    assert dialog._install_btn.isEnabled()


def test_dialog_progress_and_finished_dispatch(qapp: QApplication) -> None:
    from ui import update_dialog as mod

    dialog = mod.UpdateDialog.__new__(mod.UpdateDialog)
    dialog._bar = __import__("PySide6.QtWidgets", fromlist=["QProgressBar"]).QProgressBar()
    dialog._on_progress(15, 10)
    assert dialog._bar.value() == 100
    calls: list[Any] = []
    dialog._on_checked = lambda release: calls.append(("release", release))
    dialog._on_downloaded = lambda path: calls.append(("path", path))
    release = updater.Release(tag="v1.0.0", version="1.0.0")
    path = Path("installer.exe")
    dialog._on_finished(release)
    dialog._on_finished(path)
    dialog._on_finished(object())
    assert calls == [("release", release), ("path", path)]


def test_dialog_refuses_close_while_worker_runs(qapp: QApplication) -> None:
    from ui import update_dialog as mod

    dialog = mod.UpdateDialog.__new__(mod.UpdateDialog)
    dialog._closing_after_install = False
    dialog._busy = lambda: True
    accepted: list[bool] = []
    rejected: list[bool] = []
    dialog.accept = lambda: accepted.append(True)
    dialog.reject = lambda: rejected.append(True)
    mod.UpdateDialog.accept(dialog)
    mod.UpdateDialog.reject(dialog)
    assert accepted == []
    assert rejected == []
