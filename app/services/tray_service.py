"""Notification-area (system tray) icon for WSL Commander.

The tray provides:

* A live badge on the app icon while any auto-attach session is active, plus
  a device-count tooltip — the "icon next to the clock" status indicator.
* A context menu to open the app, manage auto-attach rules, quick-attach to the most
  recently used devices, toggle close-to-tray and start-at-login, and quit.
* Native balloon notifications for auto-attach events *and* live
  attach/detach transitions reported by the :class:`DeviceWatcher`, which —
  unlike the in-window InfoBars — are visible when the window is hidden.
"""

import os
import sys
import time

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPen
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from app.services.auto_attach_manager import AutoAttachManager
from app.services.device_watcher import DeviceWatcher
from app.utils import startup
from app.utils.human_time import relative_time as _relative_time
from app.utils.settings import MAX_RECENT_DEVICES, settings_store


def _app_icon_path() -> str | None:
    """Locate the app icon (works from source and PyInstaller bundle)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        root = sys._MEIPASS
    else:
        # app/services/tray_service.py -> project root
        root = os.path.dirname(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        )
    for name in ("icon.ico", "icon.png"):
        candidate = os.path.join(root, "assets", "icon", name)
        if os.path.isfile(candidate):
            return candidate
    return None


def _make_badged_icon(base_path: str, count: int) -> QIcon:
    """Return the app icon with a green count badge when *count* > 0.

    Badged pixmaps are rendered at each standard tray size so the shell can
    pick a native one; scaling a single large pixmap down produces a faint
    translucent halo around the icon in the notification area.
    """
    if count <= 0:
        return QIcon(base_path)
    base = QIcon(base_path)
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64):
        pixmap = base.pixmap(size, size)
        if pixmap.isNull():
            continue
        pixmap = pixmap.copy()  # detach from the icon's internal cache
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        diameter = max(8, round(size * 0.42))
        x = y = size - diameter - max(1, size // 32)
        painter.setBrush(QColor("#107C10"))
        painter.setPen(QPen(QColor("#FFFFFF"), max(1.0, size / 32.0)))
        painter.drawEllipse(x, y, diameter, diameter)
        font = painter.font()
        font.setPixelSize(max(7, int(diameter * 0.68)))
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#FFFFFF"))
        text = "9+" if count > 9 else str(count)
        painter.drawText(
            x,
            y - max(1, size // 48),
            diameter,
            diameter,
            int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignHCenter),
            text,
        )
        painter.end()
        icon.addPixmap(pixmap)
    return icon if not icon.isNull() else QIcon(base_path)


class TrayService(QObject):
    """Owns the :class:`QSystemTrayIcon` and its menu."""

    openRequested = pyqtSignal()
    quitRequested = pyqtSignal()

    def __init__(
        self,
        manager: AutoAttachManager,
        watcher: DeviceWatcher,
        parent=None,
    ):
        super().__init__(parent)
        self._manager = manager
        self._watcher = watcher
        self._icon_path = _app_icon_path()
        self._tray = QSystemTrayIcon(self)
        self._menu = QMenu(parent)
        self._recent_menu = QMenu("Recent devices", self._menu)
        self._tray.setContextMenu(self._menu)
        # Rate limiting for identical balloons: (title, message) -> last shown.
        self._last_notified: dict[tuple[str, str], float] = {}

        self._tray.activated.connect(self._on_activated)
        self._menu.aboutToShow.connect(self._rebuild_menu)

        manager.entryChanged.connect(
            lambda _key: self._update_icon(len(manager.rule_keys()))
        )
        manager.started.connect(self._on_started)
        manager.stopped.connect(self._on_stopped)
        manager.error.connect(self._on_error)

        watcher.attached.connect(self._on_device_attached)
        watcher.detached.connect(self._on_device_detached)

        self._update_icon(len(manager.rule_keys()))
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._tray.show()

    # ── Public API ───────────────────────────────────────────────────────

    def hide(self) -> None:
        """Remove the icon from the notification area (on app quit)."""
        self._tray.hide()

    def is_available(self) -> bool:
        return self._tray.isVisible() and QSystemTrayIcon.isSystemTrayAvailable()

    def notify(
        self,
        title: str,
        message: str,
        kind: QSystemTrayIcon.MessageIcon = QSystemTrayIcon.MessageIcon.Information,
        ms: int = 4000,
        category: str | None = None,
        cooldown_s: float = 120.0,
        once_per_session: bool = False,
    ) -> None:
        """Show a balloon, unless *category* is a notification the user
        disabled in settings (``None`` = always show, e.g. app lifecycle).

        Identical notifications (same title and message) are rate-limited:
        repeats within *cooldown_s* are dropped so a flapping device or a
        retrying auto-attach worker cannot spam the notification area.
        With *once_per_session*, a given notification is shown at most once
        per app run.
        """
        if category is not None and not getattr(
            settings_store.data.notifications, category, True
        ):
            return
        key = (title, message)
        now = time.monotonic()
        last = self._last_notified.get(key)
        if last is not None and (once_per_session or now - last < cooldown_s):
            return
        self._last_notified[key] = now
        if self._tray.isVisible():
            self._tray.showMessage(title, message, kind, ms)

    # ── Icon / tooltip ───────────────────────────────────────────────────

    def _update_icon(self, count: int) -> None:
        if self._icon_path is None:
            icon = QApplication.windowIcon()
        else:
            icon = _make_badged_icon(self._icon_path, count)
        self._tray.setIcon(icon)
        if count > 0:
            plural = "rule" if count == 1 else "rules"
            self._tray.setToolTip(f"WSL Commander — {count} auto-attach {plural}")
        else:
            self._tray.setToolTip("WSL Commander")

    # ── Menu ─────────────────────────────────────────────────────────────

    def _rebuild_menu(self) -> None:
        self._menu.clear()
        self._recent_menu.clear()

        open_action = self._menu.addAction("Open WSL Commander")
        open_action.triggered.connect(self.openRequested.emit)
        self._menu.addSeparator()

        active = self._manager.rule_keys()

        if active:
            header = self._menu.addAction("Auto-attach rules")
            header.setEnabled(False)
            for key in active:
                entry = settings_store.data.entry(key)
                shown = entry.busid if entry else key
                label = f"Stop: {shown}"
                if entry and entry.description:
                    label = f"Stop: {shown} — {entry.description}"
                action = self._menu.addAction(label.replace("&", "&&"))
                action.triggered.connect(lambda _=False, k=key: self._manager.stop(k))

        if not active:
            empty = self._menu.addAction("No auto-attach rules")
            empty.setEnabled(False)
        self._menu.addSeparator()

        self._add_recent_devices_menu()

        close_action = self._menu.addAction("Close to tray")
        close_action.setCheckable(True)
        close_action.setChecked(settings_store.data.close_to_tray)
        close_action.toggled.connect(self._on_close_to_tray_toggled)

        login_action = self._menu.addAction("Start at login")
        login_action.setCheckable(True)
        login_action.setChecked(startup.is_registered())
        login_action.toggled.connect(self._on_start_at_login_toggled)

        self._menu.addSeparator()
        quit_action = self._menu.addAction("Quit")
        quit_action.triggered.connect(self.quitRequested.emit)

    def _add_recent_devices_menu(self) -> None:
        """Build the "Recent devices" submenu with per-device quick actions.

        Every USB device is tracked (not just shared ones), ordered by the
        last time it was plugged in — the timestamp next to each entry is
        what identifies *your* device among several with the same name.
        """
        recents = settings_store.data.recent_devices[:MAX_RECENT_DEVICES]
        if not recents:
            empty = self._menu.addAction("Recent devices (none yet)")
            empty.setEnabled(False)
            self._menu.addSeparator()
            return

        submenu = self._recent_menu
        for device in recents:
            key = device.key
            attached = self._watcher.is_device_attached(key)
            label = device.description or device.busid
            if len(label) > 22:
                label = label[:21].rstrip() + "…"
            marker = "● " if attached else "○ "
            when = _relative_time(device.last_seen)
            header_text = f"{marker}{label} ({device.busid})"
            if when:
                header_text += f" · {when}"

            header = submenu.addAction(header_text.replace("&", "&&"))
            header.setEnabled(False)

            if self._manager.has_rule(key):
                stop_action = submenu.addAction("Stop")
                stop_action.triggered.connect(
                    lambda _=False, k=key: self._manager.stop(k)
                )
            elif not device.hwid or device.hwid.startswith("vp:"):
                submenu.addAction(
                    "Auto-attach unavailable without verified identity"
                ).setEnabled(False)
            else:
                attach_action = submenu.addAction("Auto attach")
                attach_action.triggered.connect(
                    lambda _=False, d=device: self._start_recent(d, keep_alive=False)
                )

                keep_action = submenu.addAction("Keep after restart")
                keep_action.triggered.connect(
                    lambda _=False, d=device: self._start_recent(d, keep_alive=True)
                )
        self._menu.addMenu(submenu)
        self._menu.addSeparator()

    def _start_recent(self, device, keep_alive: bool) -> None:
        """Start auto-attach for a recent device remembered from the tray."""
        entry = settings_store.data.entry(device.key)
        self._manager.start(
            device.key,
            busid=device.busid,
            distro=entry.distro if entry else "",
            description=device.description,
            keep_alive=keep_alive,
        )

    # ── Slots ────────────────────────────────────────────────────────────

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.openRequested.emit()

    def _on_close_to_tray_toggled(self, checked: bool) -> None:
        if not settings_store.set_close_to_tray(checked):
            self._reset_action(settings_store.data.close_to_tray)
            self.notify(
                "Minimize to tray",
                "Could not save the tray preference.",
                QSystemTrayIcon.MessageIcon.Warning,
            )

    def _on_start_at_login_toggled(self, checked: bool) -> None:
        if not startup.login_preference.set_enabled(checked):
            self._reset_action(startup.is_registered())
            self.notify(
                "Start at login",
                "Could not modify the Windows Run registry key.",
                QSystemTrayIcon.MessageIcon.Warning,
            )

    def _reset_action(self, checked: bool) -> None:
        action = self.sender()
        if isinstance(action, QAction):
            blocked = action.blockSignals(True)
            action.setChecked(checked)
            action.blockSignals(blocked)

    def _on_started(self, busid: str) -> None:
        self.notify(
            "Auto-attach started",
            f"Auto-attach enabled for device {settings_store.data.display(busid)}.",
            QSystemTrayIcon.MessageIcon.Information,
            category="started",
            cooldown_s=0,
        )

    def _on_stopped(self, busid: str) -> None:
        self.notify(
            "Auto-attach stopped",
            f"Auto-attach stopped for device {settings_store.data.display(busid)}.",
            QSystemTrayIcon.MessageIcon.Information,
            category="stopped",
            cooldown_s=0,
        )

    def _on_device_attached(self, busid: str, description: str) -> None:
        name = description or busid
        self.notify(
            "Device attached",
            f"{name} ({settings_store.data.display(busid)}) is now attached to WSL.",
            QSystemTrayIcon.MessageIcon.Information,
            category="attached",
        )

    def _on_device_detached(self, busid: str, description: str) -> None:
        name = description or busid
        self.notify(
            "Device detached",
            f"{name} ({settings_store.data.display(busid)}) was detached from WSL.",
            QSystemTrayIcon.MessageIcon.Information,
            category="detached",
        )

    def _on_error(self, busid: str, message: str) -> None:
        # Key the cooldown on the device only: a retrying worker repeats
        # nearly the same error, and the exact text may vary per attempt.
        key = ("Auto-attach error", busid)
        now = time.monotonic()
        last = self._last_notified.get(key)
        if last is not None and now - last < 300:
            return
        self._last_notified[key] = now
        self.notify(
            "Auto-attach error",
            f"{settings_store.data.display(busid)}: {message}",
            QSystemTrayIcon.MessageIcon.Critical,
            ms=8000,
            category="error",
            cooldown_s=0,
        )
