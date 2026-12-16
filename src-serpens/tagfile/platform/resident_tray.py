"""Tagfile host adapters for Serpens 0.4.2's hide-only tray lifecycle.

Keep the framework's menu window, callbacks and shutdown. Remove these adapters
when the host supports registration independent of main-window visibility.
"""
import sys


def install_resident_tray():
    if sys.platform == "win32":
        from serpens.host import windows, win32, win32_tray as native

        if getattr(windows.Window, "_tagfile_resident", False):
            return

        class ResidentTray(native.TrayWindow):
            registered = False

            def _add_icon(self):
                if not self.registered:
                    self.registered = super()._add_icon()
                return self.registered

            def _remove_icon(self):
                # Serpens calls this on restore as well as shutdown.
                self.hidden = False

            def close(self):
                if self.registered:
                    native.notify_icon(native.NIM_DELETE, native.c.byref(self.icon))
                    self.registered = False
                super().close()

            def restore(self, *, focus=True):
                if win32.is_minimized(self.hwnd):
                    native.show_window(self.hwnd, 9)  # SW_RESTORE
                super().restore(focus=focus)

            def window_proc(self, hwnd, message, wparam, lparam, subclass, data):
                if message == self.taskbar_created:
                    self.registered = False
                    if not self.hidden:
                        self._add_icon()
                if message == native.TRAY_CALLBACK and self.registered and not self.hidden:
                    if (lparam >> 16) & 0xffff == native.ICON_ID:
                        event = lparam & 0xffff
                        if event in (native.NIN_SELECT, native.NIN_KEYSELECT):
                            self.restore()
                        elif event == native.WM_CONTEXTMENU:
                            self._show_menu(native.c.c_short(wparam).value, native.c.c_short(wparam >> 16).value)
                        return 0
                return super().window_proc(hwnd, message, wparam, lparam, subclass, data)

        class ResidentWindow(windows.Window):
            _tagfile_resident = True

            def __init__(self, app, label):
                super().__init__(app, label)
                if self.tray and app.config.package_id == "tagfile":
                    original = self.tray
                    original.close()
                    self.tray = ResidentTray(self.hwnd, original.icon.tip, original.icon.icon,
                                             original.menu, original.popup)
                    if self.tray.attached:
                        self.tray._add_icon()

            def restore_from_tray(self):
                if isinstance(self.tray, ResidentTray):
                    self.tray.restore()
                    self.sync_visibility()
                else:
                    super().restore_from_tray()

        windows.Window = ResidentWindow

    elif sys.platform == "linux":
        from serpens.host import linux

        if getattr(linux.Window, "_tagfile_resident", False):
            return

        class ResidentLinuxWindow(linux.Window):
            _tagfile_resident = True
            resident = False
            pending_hide = False

            def start(self):
                super().start()
                app = self.app
                self.resident = (app.visible and app.config.package_id == "tagfile"
                                 and self.label == app.config.windows[0] and app.config.minimize_to_tray)
                if self.resident:
                    self.register_icon()

            def register_icon(self):
                app = self.app
                config = app.config
                self.tray = linux.StatusNotifierItem(
                    app.Gio, app.GLib, config.package_id, self.widget.get_title(), config.linux_icon,
                    hide=self.on_registered, unavailable=self.tray_unavailable, restore=self.restore_from_tray,
                    popup=lambda: linux.show_tray_window(app), menu=linux.tray_menu(self),
                    timeout_ms=config.runtime.tray_registration_timeout_ms,
                )
                self.tray.start()

            def on_registered(self):
                if self.pending_hide:
                    self.widget.hide()
                    self.pending_hide = False

            def minimize_to_tray(self, *_):
                if not self.resident:
                    return super().minimize_to_tray()
                self.pending_hide = True
                if not self.tray:
                    self.register_icon()
                elif self.tray.active:
                    self.on_registered()

            def restore_from_tray(self):
                self.pending_hide = False
                super().restore_from_tray()

            def close_tray(self):
                if not self.resident or self.closed:
                    super().close_tray()

            def tray_unavailable(self, was_active):
                if not self.resident:
                    return super().tray_unavailable(was_active)
                self.tray = None
                if self.pending_hide:
                    self.widget.minimize()
                elif not self.widget.get_visible():
                    self.widget.present()
                self.pending_hide = False

        linux.Window = ResidentLinuxWindow
