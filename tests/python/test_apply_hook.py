"""Хук темы (.msstyles) со стороны оболочки: когда он спрашивается и когда нет.

- `is_msstyles_item`: карточка ведёт прямо на .msstyles (расширение, регистр);
- `ApplyFlow.run` передаёт служебный флаг `is_msstyles` и в проверку совместимости,
  и в ядро (ветка тем применит стиль через хук, а не файл .theme);
- `ApplyDialog._ensure_theme_hook`: готовый хук — идём применять; установленный, но
  не загруженный — честная просьба перезагрузиться; не установленный — вопрос,
  установка только по «Да», без молчаливой установки и без имитации успеха.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from orchestrator.apply_flow import ApplyFlow
from packages.resolve import ResolvedPackage


class _Item:
    """Минимальный CatalogItem для is_msstyles_item."""

    def __init__(self, download_url: str) -> None:
        self.download_url = download_url
        self.category = "themes"
        self.title = "Стиль"
        self.os_target = "22H2"


def test_package_preview_text_lists_files_and_warnings(tmp_path: Path) -> None:
    from ui.apply_dialog import package_preview_text

    files = [tmp_path / "theme.theme", tmp_path / "nested" / "cursor.cur"]
    resolved = ResolvedPackage(
        category="themes",
        title="Тема",
        payload={"path": str(files[0])},
        files=files,
        warnings=["предупреждение"],
        source_dir=tmp_path,
    )
    text = package_preview_text(resolved)
    assert "theme.theme" in text
    assert "nested/cursor.cur" in text
    assert "предупреждение" in text
    assert "Применяемый файл: theme.theme" in text


def test_package_preview_text_decodes_sounds_and_cursors(tmp_path: Path) -> None:
    from ui.apply_dialog import package_preview_text

    wav = tmp_path / "notify.wav"
    cur = tmp_path / "arrow" / "normal.cur"
    sounds = ResolvedPackage(
        category="sounds",
        title="Звуки",
        payload={"name": "Звуки", "entries": [("notify", str(wav))]},
        files=[wav],
        source_dir=tmp_path,
    )
    sounds_text = package_preview_text(sounds, "wincustomize")
    assert "Системные события звуков: 1" in sounds_text
    assert "notify — notify.wav" in sounds_text
    assert "Источник: wincustomize" in sounds_text

    cursors = ResolvedPackage(
        category="cursors",
        title="Курсоры",
        payload={"name": "Курсоры", "entries": [("arrow", str(cur))]},
        files=[cur],
        source_dir=tmp_path,
    )
    cursors_text = package_preview_text(cursors)
    assert "Роли курсоров: 1" in cursors_text
    assert "arrow — arrow/normal.cur" in cursors_text
    assert "Системные события" not in cursors_text


def test_is_msstyles_item_matches_only_msstyles_urls() -> None:
    from ui.apply_dialog import is_msstyles_item

    assert is_msstyles_item(_Item("https://x/a.msstyles"))  # type: ignore[arg-type]
    assert not is_msstyles_item(_Item("https://x/A.MSSTYLES?dl=1"))  # type: ignore[arg-type]
    assert is_msstyles_item(_Item("https://x/a.MsStyles"))  # type: ignore[arg-type]
    assert not is_msstyles_item(_Item("https://x/a.theme"))  # type: ignore[arg-type]
    assert not is_msstyles_item(_Item("https://x/a.zip"))  # type: ignore[arg-type]
    assert not is_msstyles_item(_Item(""))  # type: ignore[arg-type]


class FakeKernel:
    def __init__(self) -> None:
        self.compat: list[tuple[str, bool]] = []
        self.applied: list[dict[str, Any]] = []

    def check_compatibility(self, os_target: str, is_msstyles: bool) -> tuple[str, str]:
        self.compat.append((os_target, is_msstyles))
        return ("allow", "")

    def apply(self, category: str, **payload: Any) -> dict[str, Any]:
        self.applied.append({"category": category, "payload": payload})
        return {"snapshot_id": "snap-1", "steps_done": ["файлы"], "auto_rolled_back": False}

    def restore_snapshot(self, snapshot_id: str) -> dict[str, Any]:
        return {"restored": 0, "failures": []}


def test_flow_passes_msstyles_flag_to_compat_and_kernel() -> None:
    k = FakeKernel()
    flow = ApplyFlow(
        category="themes",
        title="Стиль",
        os_target="22H2",
        payload={"path": r"C:\x\style.msstyles"},
        is_msstyles=True,
    )
    flow.run(k)
    assert k.compat == [("22H2", True)]
    assert k.applied[0]["payload"]["is_msstyles"] is True
    assert k.applied[0]["payload"]["path"].endswith(".msstyles")


def test_flow_without_msstyles_does_not_add_flag() -> None:
    k = FakeKernel()
    flow = ApplyFlow(
        category="themes", title="Тема", os_target="22H2", payload={"path": r"C:\x\a.theme"}
    )
    flow.run(k)
    assert k.compat == [("22H2", False)]
    assert "is_msstyles" not in k.applied[0]["payload"]


def test_apply_worker_reuses_preview_package(monkeypatch: pytest.MonkeyPatch) -> None:
    from ui import apply_dialog as mod

    resolved = ResolvedPackage(
        category="themes", title="Тема", payload={"path": r"C:\x\a.theme"}, source_dir=Path("C:/x")
    )
    calls: list[object] = []
    monkeypatch.setattr(mod, "resolve_item", lambda *_a, **_kw: calls.append("resolve"))
    def fake_run(self: Any, **_kw: Any) -> Any:
        calls.append(self.resolver())
        return object()

    monkeypatch.setattr(mod.ApplyFlow, "run", fake_run)
    worker = mod.ApplyWorker(_Item("https://x/a.theme"), True, resolved)  # type: ignore[arg-type]
    done: list[object] = []
    worker.done.connect(done.append)
    worker.run()
    assert calls == [resolved]
    assert len(done) == 1 and done[0] is not None


class _Label:
    def __init__(self) -> None:
        self.text = ""

    def setText(self, text: str) -> None:
        self.text = text


class _Btn:
    def __init__(self) -> None:
        self.enabled = True

    def setEnabled(self, value: bool) -> None:
        self.enabled = value


class _Bar:
    def __init__(self) -> None:
        self.value = 0

    def setValue(self, value: int) -> None:
        self.value = value


class FakeDialog:
    """Только то, что нужно `_ensure_theme_hook` и `_stop_with`."""

    def __init__(self) -> None:
        self._step_label = _Label()
        self._message = _Label()
        self._cancel_btn = _Btn()
        self._bar = _Bar()

    def _stop_with(self, title: str, message: str) -> None:
        from ui.apply_dialog import ApplyDialog

        ApplyDialog._stop_with(self, title, message)  # type: ignore[arg-type]


def _ensure(dialog: FakeDialog) -> bool:
    from ui.apply_dialog import ApplyDialog

    return ApplyDialog._ensure_theme_hook(dialog)  # type: ignore[arg-type]


@pytest.fixture
def hook_env(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Подменяет ядро и QMessageBox: без Qt-приложения и без реальной установки."""
    from ui import apply_dialog

    env: dict[str, Any] = {"status": None, "installs": [], "answer": None, "box_shown": []}

    def status() -> dict[str, Any]:
        if isinstance(env["status"], Exception):
            raise env["status"]
        return env["status"]

    def install(*, replace_foreign: bool = False) -> dict[str, Any]:
        env["installs"].append({"replace_foreign": replace_foreign})
        return {"snapshot_id": "snap-hook"}

    from PySide6.QtWidgets import QMessageBox as RealBox

    class Box:
        StandardButton = RealBox.StandardButton

        def __init__(self, *_a: Any, **_k: Any) -> None:
            self.text = ""
            env["box_shown"].append(self)

        def setWindowTitle(self, _t: str) -> None:
            pass

        def setText(self, t: str) -> None:
            self.text = t

        def setStandardButtons(self, *_a: Any) -> None:
            pass

        def exec(self) -> Any:
            return env["answer"]

    monkeypatch.setattr(apply_dialog.kernel, "get_theme_hook_status", status)
    monkeypatch.setattr(apply_dialog.kernel, "install_theme_hook", install)
    monkeypatch.setattr(apply_dialog, "QMessageBox", Box)
    return env


def test_ready_hook_proceeds_without_questions(hook_env: dict[str, Any]) -> None:
    dialog = FakeDialog()
    hook_env["status"] = {"ready": True, "loaded": True, "dll_installed": True, "ifeo_configured": True}
    assert _ensure(dialog) is True
    assert hook_env["box_shown"] == []
    assert hook_env["installs"] == []
    assert dialog._cancel_btn.enabled is True


def test_installed_but_not_loaded_asks_for_reboot(hook_env: dict[str, Any]) -> None:
    from assets import strings

    dialog = FakeDialog()
    hook_env["status"] = {
        "ready": False,
        "loaded": False,
        "dll_installed": True,
        "ifeo_configured": True,
        "foreign_verifiers": [],
    }
    assert _ensure(dialog) is False
    assert dialog._message.text == strings.HOOK_REBOOT_REQUIRED
    assert hook_env["box_shown"] == []
    assert hook_env["installs"] == []
    assert dialog._cancel_btn.enabled is False


def test_not_installed_asks_and_installs_only_on_yes(hook_env: dict[str, Any]) -> None:
    from PySide6.QtWidgets import QMessageBox

    from assets import strings

    hook_env["status"] = {
        "ready": False,
        "loaded": False,
        "dll_installed": False,
        "ifeo_configured": False,
        "foreign_verifiers": [],
    }
    hook_env["answer"] = QMessageBox.StandardButton.Yes

    dialog = FakeDialog()
    assert _ensure(dialog) is False  # после установки нужна перезагрузка
    assert hook_env["installs"] == [{"replace_foreign": False}]
    assert dialog._message.text == strings.HOOK_INSTALLED_REBOOT.format(snapshot="snap-hook")
    assert len(hook_env["box_shown"]) == 1


def test_not_installed_and_user_declines_changes_nothing(hook_env: dict[str, Any]) -> None:
    from PySide6.QtWidgets import QMessageBox

    from assets import strings

    hook_env["status"] = {
        "ready": False,
        "loaded": False,
        "dll_installed": False,
        "ifeo_configured": False,
        "foreign_verifiers": [],
    }
    hook_env["answer"] = QMessageBox.StandardButton.No

    dialog = FakeDialog()
    assert _ensure(dialog) is False
    assert hook_env["installs"] == []
    assert dialog._step_label.text == strings.APPLY_CANCELLED_BY_USER


def test_foreign_verifier_is_mentioned_and_replaced_only_on_yes(hook_env: dict[str, Any]) -> None:
    from PySide6.QtWidgets import QMessageBox

    from assets import strings

    hook_env["status"] = {
        "ready": False,
        "loaded": False,
        "dll_installed": False,
        "ifeo_configured": False,
        "foreign_verifiers": ["SecureUxTheme4.dll"],
    }
    hook_env["answer"] = QMessageBox.StandardButton.Yes

    dialog = FakeDialog()
    assert _ensure(dialog) is False
    assert hook_env["installs"] == [{"replace_foreign": True}]
    shown = hook_env["box_shown"][0]
    assert strings.HOOK_FOREIGN_NOTE.format(dlls="SecureUxTheme4.dll") in shown.text


def test_status_failure_is_reported_honestly(hook_env: dict[str, Any]) -> None:
    from assets import strings

    dialog = FakeDialog()
    hook_env["status"] = RuntimeError("ядро не отвечает")
    assert _ensure(dialog) is False
    assert dialog._message.text == strings.HOOK_STATUS_UNAVAILABLE.format(message="ядро не отвечает")
    assert hook_env["installs"] == []
