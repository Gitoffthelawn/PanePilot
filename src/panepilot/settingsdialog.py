"""Fenster „Einstellungen“ (F-840 ff.) und Bearbeitungsfenster für Sprachen (F-865, F-866)."""

from __future__ import annotations

import os
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QMenu,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import colprofiles
from .dialogs import confirm, free_window, show_error
from .filemodel import COLUMN_COUNT, COLUMN_KEYS, COL_SIZE, MENU_ORDER
from .i18n import (
    BASE_LANGUAGE,
    SYSTEM,
    languages,
    read_language,
    save_user_language,
    t,
)
from .util import SIZE_UNITS, format_size

_PLACEHOLDER = re.compile(r"\{(\w*)\}")


def size_unit_label(unit: str) -> str:
    return t("settings.size_auto") if unit == "auto" else (t("settings.size_bytes") if unit == "B" else unit)


class SectionPage(QWidget):
    """Reiter im Stil der Firefox-Einstellungen (v0.9.10).

    Links die Bereiche des Reiters, rechts eine durchgehende Seite mit Rollbalken. Jeder Bereich
    steht in einem eigenen Rahmen. Ein Klick links springt zum Bereich, beim Rollen wird links der
    sichtbare Bereich hervorgehoben.
    """

    def __init__(self, parent) -> None:
        super().__init__(parent)
        from PySide6.QtWidgets import QFrame, QScrollArea

        self.nav = QListWidget(self)
        self.nav.setMaximumWidth(190)
        self.nav.setMinimumWidth(130)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.body = QWidget(self.scroll)
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(4, 0, 8, 0)
        self.body_layout.setSpacing(14)
        self.body_layout.addStretch(1)
        self.scroll.setWidget(self.body)
        self.groups: list = []
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.addWidget(self.nav)
        layout.addWidget(self.scroll, 1)
        self.nav.currentRowChanged.connect(self.jump_to)
        self.scroll.verticalScrollBar().valueChanged.connect(self._follow_scroll)
        self._jumping = False

    def add_section(self, title: str, content: QWidget):
        from PySide6.QtWidgets import QGroupBox

        group = QGroupBox(title, self.body)
        font = group.font()
        font.setBold(True)
        group.setFont(font)
        content.setFont(self.font())  # Inhalt wieder in normaler Schrift
        inner = QVBoxLayout(group)
        inner.addWidget(content)
        self.body_layout.insertWidget(self.body_layout.count() - 1, group)
        self.groups.append(group)
        self.nav.addItem(title)
        if self.nav.count() == 1:
            self.nav.blockSignals(True)
            self.nav.setCurrentRow(0)
            self.nav.blockSignals(False)
        return group

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._pad_bottom()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._pad_bottom()

    def _pad_bottom(self) -> None:
        """Platz unter dem letzten Bereich, damit auch er ganz nach oben gerollt werden kann."""
        if len(self.groups) < 2:
            return
        free = self.scroll.viewport().height() - self.groups[-1].sizeHint().height() - 8
        self.body_layout.setContentsMargins(4, 0, 8, max(free, 0))

    def jump_to(self, row: int) -> None:
        if not 0 <= row < len(self.groups) or self._jumping:
            return
        self._jumping = True
        bar = self.scroll.verticalScrollBar()
        bar.setValue(min(self.groups[row].y() - 2, bar.maximum()))
        self._jumping = False

    def _follow_scroll(self, value: int) -> None:
        if self._jumping or not self.groups:
            return
        bar = self.scroll.verticalScrollBar()
        row = 0
        if bar.maximum() > 0 and value >= bar.maximum():
            row = len(self.groups) - 1
        else:
            for i, g in enumerate(self.groups):
                if g.y() <= value + 20:
                    row = i
        self.nav.blockSignals(True)
        self.nav.setCurrentRow(row)
        self.nav.blockSignals(False)


TERMINAL_LABELS = {"auto": "settings.terminal_auto", "gnome-terminal": "settings.terminal_gnome_terminal",
                   "konsole": "settings.terminal_konsole", "wt": "settings.terminal_wt",
                   "powershell": "settings.terminal_powershell", "cmd": "settings.terminal_cmd",
                   "custom": "settings.terminal_custom"}  # v3.0 (L-4024)

# Schalter im Bereich „Darstellung“ – dieselben Aktionen wie im Menü „Ansicht“ (v0.9.10)
DISPLAY_TOGGLES = ("toggle_buttonbar", "toggle_fkeybar", "toggle_toolbar", "toggle_hidden", "toggle_single")


class SettingsDialog(QDialog):
    def __init__(self, window) -> None:
        super().__init__(window)
        free_window(self)
        self.window = window
        self.setWindowTitle(t("settings.title"))
        self.setMinimumWidth(820)
        self._restore_size()  # v2.1.2: Größe wird gemerkt, Standard 990 × 640
        self.tabs = QTabWidget(self)
        self.pages: dict[str, SectionPage] = {}
        # Reiter „Allgemein“: Sprache, Sicherung, Darstellung
        page = self._page("general", t("settings.tab_general"))
        page.add_section(t("settings.sec_language"), self._language_section())
        page.add_section(t("settings.sec_backup"), self._backup_tab())
        page.add_section(t("settings.sec_display"), self._display_section())
        page.add_section(t("settings.sec_appearance"), self._appearance_section())  # v3.2 (L-4200)
        page.add_section(t("settings.sec_updates"), self._updates_section())
        page.add_section(t("settings.sec_servers"), self._servers_section())
        page.add_section(t("settings.sec_terminal"), self._terminal_section())  # v3.0 (L-4024)
        # Reiter „Dateiansicht“: Größeneinheit, Spalten
        page = self._page("view", t("settings.tab_view"))
        page.add_section(t("settings.sec_size"), self._size_section())
        page.add_section(t("settings.sec_lists"), self._lists_section())  # v3.2 (L-4220)
        page.add_section(t("settings.sec_fav_sort"), self._fav_sort_section())  # v3.2 (L-4233)
        page.add_section(t("settings.sec_columns"), self._columns_tab())
        page.add_section(t("settings.sec_tabs"), self._tabs_section())  # v2.1
        page.add_section(t("settings.sec_archives"), self._archives_section())  # v2.2
        import sys as _sys

        if _sys.platform.startswith("win"):  # v3.0 (L-4022)
            page.add_section(t("settings.sec_system_files"), self._system_files_section())
        page.add_section(t("settings.sec_network"), self._network_section())  # v3.4.2: auch unter Linux
        # Reiter „Meta-Wizard“: ReplayGain
        page = self._page("meta", t("settings.tab_meta"))
        page.add_section(t("settings.sec_replaygain"), self._replaygain_section())
        page.add_section(t("settings.sec_online"), self._online_section())
        page.add_section(t("settings.sec_subs"), self._subs_section())  # v1.14, L-1400
        # Reiter „Zusatzprogramme“ (v3.1, L-4111)
        page = self._page("tools", t("settings.tab_tools"))
        page.add_section(t("settings.sec_tools"), self._tools_section())
        box = QDialogButtonBox(self)
        box.addButton(t("button.ok"), QDialogButtonBox.ButtonRole.AcceptRole).setDefault(True)
        box.addButton(t("button.cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(box)
        from PySide6.QtGui import QKeySequence, QShortcut

        QShortcut(QKeySequence("F1"), self, lambda: self.window.do_help("settings", parent=self))

    DEFAULT_SIZE = (990, 640)

    def _restore_size(self) -> None:
        size = self.window.settings.get("settings_size")
        w, h = self.DEFAULT_SIZE
        if isinstance(size, list) and len(size) == 2 and all(isinstance(v, int) and v > 0 for v in size):
            w, h = size
        screen = self.window.screen() if self.window is not None else None
        if screen is not None:
            avail = screen.availableGeometry()
            w, h = min(w, avail.width()), min(h, avail.height())
        self.resize(w, h)

    def done(self, result: int) -> None:
        if not (self.isMaximized() or self.isFullScreen()):
            self.window.settings.set("settings_size", [self.width(), self.height()])
        super().done(result)

    def _page(self, key: str, title: str) -> SectionPage:
        page = SectionPage(self.tabs)
        self.pages[key] = page
        self.tabs.addTab(page, title)
        return page

    @staticmethod
    def _hint(text: str, parent: QWidget) -> QLabel:
        label = QLabel(text, parent)
        label.setWordWrap(True)
        label.setEnabled(False)
        return label

    # --- Zusatzprogramme (v3.1, L-4111) -------------------------------------------------------------------
    TOOL_PURPOSE = {"ffmpeg": "settings.tools_ffmpeg", "exiftool": "settings.tools_exiftool",
                    "mkvtoolnix": "settings.tools_mkvtoolnix", "7zip": "settings.tools_7zip"}

    def _tools_section(self) -> QWidget:
        from PySide6.QtWidgets import QGridLayout, QLineEdit, QPushButton

        from . import tools

        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._hint(t("settings.tools_hint"), w))
        own = self.window.settings.get("tool_paths") or {}
        self.tool_edits: dict[str, QLineEdit] = {}
        self.tool_status: dict[str, QLabel] = {}
        for group, names, url in tools.GROUPS:
            head = QLabel(f"<b>{t('settings.tools_name_' + group)}</b> – {t(self.TOOL_PURPOSE[group])} "
                          f"<a href=\"{url}\">{t('settings.tools_download')}</a>", w)
            head.setWordWrap(True)
            head.setOpenExternalLinks(True)
            lay.addWidget(head)
            grid = QGridLayout()
            grid.setColumnStretch(2, 1)
            for row, name in enumerate(names):
                grid.addWidget(QLabel(name, w), row, 0)
                status = QLabel(w)
                self.tool_status[name] = status
                grid.addWidget(status, row, 1)
                edit = QLineEdit(own.get(name, "") if isinstance(own, dict) else "", w)
                edit.setPlaceholderText(t("settings.tools_own_path"))
                edit.textChanged.connect(lambda _t, n=name: self._update_tool_status(n))
                self.tool_edits[name] = edit
                grid.addWidget(edit, row, 2)
                btn = QPushButton(t("settings.tools_browse"), w)
                btn.clicked.connect(lambda _c=False, n=name: self._browse_tool(n))
                grid.addWidget(btn, row, 3)
            lay.addLayout(grid)
        for name in self.tool_edits:
            self._update_tool_status(name)
        return w

    def _update_tool_status(self, name: str) -> None:
        from . import tools

        own = self.tool_edits[name].text().strip()
        if own:
            found = own if os.path.isfile(own) else None
        else:
            saved = dict(tools._overrides)
            tools._overrides.pop(name, None)
            try:
                found = tools.find(name)
            finally:
                tools._overrides.clear()
                tools._overrides.update(saved)
        label = self.tool_status[name]
        label.setText(t("settings.tools_found") if found else t("settings.tools_missing"))
        label.setToolTip(found or "")
        label.setStyleSheet("" if found else "color: #D00000;")

    def _browse_tool(self, name: str) -> None:
        from PySide6.QtWidgets import QFileDialog

        import sys as _sys

        filt = t("settings.tools_programs") + (" (*.exe)" if _sys.platform.startswith("win") else " (*)")
        path, _ = QFileDialog.getOpenFileName(self, t("settings.tools_browse_title", name=name),
                                              self.tool_edits[name].text().strip() or os.path.expanduser("~"), filt)
        if path:
            self.tool_edits[name].setText(os.path.normpath(path))

    # --- Reiter (v2.1, L-3101) --------------------------------------------------------------
    def _tabs_section(self) -> QWidget:
        from PySide6.QtWidgets import QCheckBox

        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        self.tabs_always = QCheckBox(t("settings.tabs_always"), w)
        self.tabs_always.setChecked(bool(self.window.settings.get("tabs_always")))
        lay.addWidget(self.tabs_always)
        lay.addWidget(self._hint(t("settings.tabs_hint"), w))
        return w

    # --- Terminal (v3.0, L-4024) ----------------------------------------------------------------------
    def _terminal_section(self) -> QWidget:
        from PySide6.QtWidgets import QButtonGroup, QLineEdit, QRadioButton

        from . import util

        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        current = self.window.settings.get("terminal") or "auto"
        choices = util.terminal_choices()
        if current not in choices:
            current = "auto"
        group = QButtonGroup(w)
        self.terminal_choice: dict[str, QRadioButton] = {}
        for key in choices:
            label = TERMINAL_LABELS.get(key, "settings.terminal_custom")
            if key == "auto" and choices == util.TERMINAL_CHOICES_WINDOWS:
                label = "settings.terminal_auto_win"
            b = QRadioButton(t(label), w)
            b.setChecked(key == current)
            group.addButton(b)
            lay.addWidget(b)
            self.terminal_choice[key] = b
        self.terminal_custom = QLineEdit(self.window.settings.get("terminal_custom") or "", w)
        self.terminal_custom.setPlaceholderText(t("settings.terminal_custom_placeholder"))
        self.terminal_custom.setEnabled(current == "custom")
        self.terminal_choice["custom"].toggled.connect(self.terminal_custom.setEnabled)
        lay.addWidget(self.terminal_custom)
        lay.addWidget(self._hint(t("settings.terminal_hint"), w))
        return w

    def _system_files_section(self) -> QWidget:
        from PySide6.QtWidgets import QCheckBox

        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        self.show_protected = QCheckBox(t("settings.show_protected"), w)
        self.show_protected.setChecked(bool(self.window.settings.get("show_protected_system")))
        lay.addWidget(self.show_protected)
        lay.addWidget(self._hint(t("settings.show_protected_hint"), w))
        return w

    def _network_section(self) -> QWidget:
        from PySide6.QtWidgets import QCheckBox

        import sys as _sys

        from . import netcheck

        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        if _sys.platform.startswith("win"):
            self.net_browse = QCheckBox(t("settings.net_browse"), w)  # v3.0.1 (L-4053)
            self.net_browse.setChecked(bool(self.window.settings.get("net_browse")))
            lay.addWidget(self.net_browse)
            lay.addWidget(self._hint(t("settings.net_browse_hint"), w))
        # v3.4.2 (L-4472): Wartezeit für nicht erreichbare Netzwerkpfade
        self.net_timeout = QSpinBox(w)
        self.net_timeout.setRange(netcheck.MIN_TIMEOUT, netcheck.MAX_TIMEOUT)
        self.net_timeout.setSuffix(" " + t("settings.seconds"))
        try:
            value = int(self.window.settings.get("net_timeout") or netcheck.DEFAULT_TIMEOUT)
        except (TypeError, ValueError):
            value = netcheck.DEFAULT_TIMEOUT
        self.net_timeout.setValue(value)
        row = QHBoxLayout()
        row.addWidget(QLabel(t("settings.net_timeout"), w))
        row.addWidget(self.net_timeout)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(self._hint(t("settings.net_timeout_hint"), w))
        return w

    # --- Archive (v2.2, L-3206) ------------------------------------------------------------------------
    def _archives_section(self) -> QWidget:
        from PySide6.QtWidgets import QCheckBox

        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        # v2.3: ein Häkchen statt zwei Auswahlknöpfen; die Wahl aus 2.2 bleibt (gleicher Schlüssel)
        self.archive_app = QCheckBox(t("settings.archive_open_app"), w)
        self.archive_app.setChecked(self.window.settings.get("archive_open") == "app")
        lay.addWidget(self.archive_app)
        lay.addWidget(self._hint(t("settings.archive_hint"), w))
        return w

    # --- Updates (v1.2) -----------------------------------------------------------------
    def _updates_section(self) -> QWidget:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        from PySide6.QtWidgets import QButtonGroup, QRadioButton

        from . import installkind, updatecheck

        # v2.3: wie oft suchen – Nie / Einmal am Tag / Bei jedem Start
        lay.addWidget(QLabel(t("settings.update_mode"), w))
        self.update_mode: dict[str, QRadioButton] = {}
        group = QButtonGroup(w)
        current = updatecheck.check_mode(self.window.settings)
        for key in (updatecheck.NEVER, updatecheck.DAILY, updatecheck.START):
            b = QRadioButton(t(f"settings.update_mode_{key}"), w)
            b.setChecked(key == current)
            group.addButton(b)
            lay.addWidget(b)
            self.update_mode[key] = b
        lay.addWidget(self._hint(t("settings.update_hint"), w))
        # v2.3: alte AppImage-Datei nach einem Update (Pakete ersetzen sich selbst)
        self.old_box = QWidget(w)
        ob = QVBoxLayout(self.old_box)
        ob.setContentsMargins(0, 8, 0, 0)
        ob.addWidget(QLabel(t("settings.update_old"), self.old_box))
        self.update_old: dict[str, QRadioButton] = {}
        group2 = QButtonGroup(self.old_box)
        policy = self.window.settings.get("update_old_policy")
        policy = policy if policy in ("ask", "trash", "keep") else "ask"
        for key in ("ask", "trash", "keep"):
            b = QRadioButton(t(f"settings.update_old_{key}"), self.old_box)
            b.setChecked(key == policy)
            group2.addButton(b)
            ob.addWidget(b)
            self.update_old[key] = b
        lay.addWidget(self.old_box)
        self.old_box.setHidden(installkind.package_format() is not None)
        return w

    # --- Server (v1.3) -------------------------------------------------------------------
    def _servers_section(self) -> QWidget:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        self.btn_filezilla = QPushButton(t("settings.import_filezilla"), w)
        self.btn_filezilla.clicked.connect(lambda: self.window.import_filezilla(parent=self))
        row = QHBoxLayout()
        row.addWidget(self.btn_filezilla)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(self._hint(t("settings.import_filezilla_hint"), w))
        return w

    # --- Sprache -----------------------------------------------------------------------
    def _language_section(self) -> QWidget:
        w = QWidget(self)
        self.lang_box = QComboBox(w)
        self._fill_languages(self.window.settings.get("language") or SYSTEM)
        self.btn_lang_edit = QPushButton(t("settings.lang_edit"), w)
        self.btn_lang_new = QPushButton(t("settings.lang_new"), w)
        self.btn_lang_export = QPushButton(t("settings.lang_export"), w)
        self.btn_lang_import = QPushButton(t("settings.lang_import"), w)
        self.btn_lang_reset = QPushButton(t("settings.lang_reset"), w)
        self.btn_lang_edit.clicked.connect(self._edit_language)
        self.btn_lang_new.clicked.connect(self._new_language)
        self.btn_lang_export.clicked.connect(self._export_language)
        self.btn_lang_import.clicked.connect(self._import_language)
        self.btn_lang_reset.clicked.connect(self._reset_language)
        row = QHBoxLayout()
        row.addWidget(QLabel(t("settings.language"), w))
        row.addWidget(self.lang_box, 1)
        buttons = QHBoxLayout()
        for b in (self.btn_lang_edit, self.btn_lang_new, self.btn_lang_export, self.btn_lang_import,
                  self.btn_lang_reset):
            buttons.addWidget(b)
        buttons.addStretch(1)
        layout = QVBoxLayout(w)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(row)
        layout.addLayout(buttons)
        layout.addWidget(self._hint(t("settings.lang_restart_hint"), w))
        self.lang_box.currentIndexChanged.connect(self._lang_changed)
        self._lang_changed()
        return w

    def _fill_languages(self, select: str) -> None:
        self.lang_box.blockSignals(True)
        self.lang_box.clear()
        self.lang_box.addItem(t("settings.lang_system"), SYSTEM)
        for code, info in sorted(languages().items(), key=lambda kv: kv[1].name.casefold()):
            self.lang_box.addItem(info.name + ("  ✎" if info.user else ""), code)
        self.lang_box.setCurrentIndex(max(self.lang_box.findData(select), 0))
        self.lang_box.blockSignals(False)

    def _lang_code(self) -> str | None:
        """Gewählte Sprache; bei „Systemvorgabe“ die Sprache, die tatsächlich verwendet wird."""
        from .i18n import resolve

        code = self.lang_box.currentData()
        if code in (None, SYSTEM):
            code = resolve(SYSTEM)
        return code if code in languages() else None

    def _lang_changed(self, *_args) -> None:
        code = self._lang_code()
        info = languages().get(code) if code else None
        for b in (self.btn_lang_edit, self.btn_lang_export):
            b.setEnabled(info is not None)
        if info is not None and info.own:
            self.btn_lang_reset.setText(t("settings.lang_delete"))
            self.btn_lang_reset.setEnabled(True)
        else:
            self.btn_lang_reset.setText(t("settings.lang_reset"))
            self.btn_lang_reset.setEnabled(bool(info and info.user))

    def _refresh_languages(self, select: str | None = None) -> None:
        self._fill_languages(select if select is not None else self.lang_box.currentData())
        self._lang_changed()

    def _edit_language(self) -> None:
        code = self._lang_code()
        if not code:
            return
        LanguageEditor(self, code).exec()
        self._refresh_languages()

    def _new_language(self) -> None:
        dlg = NewLanguageDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        code, name, fallback = dlg.values()
        save_user_language(code, name, fallback, {})
        self._refresh_languages(code)
        LanguageEditor(self, code).exec()
        self._refresh_languages(code)

    def _export_language(self) -> None:
        import datetime as _dt
        from pathlib import Path

        from .i18n import export_language, user_folder

        code = self._lang_code()
        if not code:
            return
        folder = user_folder()
        name = next_language_export_name(folder, code, _dt.date.today())
        path, _f = QFileDialog.getSaveFileName(self, t("settings.lang_export_title"), str(folder / name),
                                               t("settings.lang_files"))
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            export_language(code, Path(path))
        except OSError as exc:
            show_error(self, t("settings.lang_export_title"), t("lang.export_failed", reason=exc.strerror or str(exc)))
            return
        from .dialogs import show_info

        show_info(self, t("settings.lang_export_title"), t("lang.exported", name=languages()[code].name, path=path))

    def _import_language(self) -> None:
        from pathlib import Path

        from .dialogs import show_info
        from .i18n import read_import, user_folder

        path, _f = QFileDialog.getOpenFileName(self, t("settings.lang_import_title"), str(user_folder()),
                                               t("settings.lang_files"))
        if not path:
            return
        title = t("settings.lang_import_title")
        try:
            result = read_import(Path(path))
        except ValueError as exc:
            show_error(self, title, t("lang.import_failed", reason=str(exc)))
            return
        known = languages().get(result.code)
        if known is not None and not known.own:
            question = t("lang.import_confirm_bundled", name=known.name)
        elif known is not None:
            question = t("lang.import_confirm_own", name=known.name, code=known.code)
        else:
            question = None
        if question and not confirm(self, title, question, default_yes=False):
            return
        if known is not None and not known.own:
            save_user_language(result.code, known.name, known.fallback, result.strings)
            name = known.name
        else:
            save_user_language(result.code, result.name, result.fallback, result.strings)
            name = result.name
        text = t("lang.import_done", n=len(result.strings), name=name)
        if result.bad_placeholders:
            text += "\n\n" + t("lang.import_bad", n=len(result.bad_placeholders),
                                 keys=", ".join(result.bad_placeholders[:8]))
        if result.unknown:
            text += "\n\n" + t("lang.import_unknown", n=result.unknown)
        self._refresh_languages(result.code)
        show_info(self, title, text)

    def _reset_language(self) -> None:
        from .i18n import remove_user_language

        code = self._lang_code()
        info = languages().get(code) if code else None
        if info is None or not info.user:
            return
        if info.own:
            title, question = t("lang.delete_title"), t("lang.delete_confirm", name=info.name, code=code)
            yes = "button.delete"
        else:
            title, question = t("lang.reset_title"), t("lang.reset_confirm", name=info.name)
            yes = "settings.lang_reset"
        if not confirm(self, title, question, yes_key=yes, default_yes=False):
            return
        remove_user_language(code)
        self._refresh_languages(SYSTEM if info.own and self.lang_box.currentData() == code else None)

    # --- Darstellung --------------------------------------------------------------------
    def _display_section(self) -> QWidget:
        w = QWidget(self)
        layout = QVBoxLayout(w)
        layout.setContentsMargins(0, 0, 0, 0)
        self.display_boxes: dict[str, QCheckBox] = {}
        for aid in DISPLAY_TOGGLES:
            act = self.window.qactions.get(aid)
            box = QCheckBox(t(f"action.{aid}"), w)
            box.setChecked(bool(act and act.isChecked()))
            box.setEnabled(bool(act and act.isEnabled()))
            layout.addWidget(box)
            self.display_boxes[aid] = box
        layout.addWidget(self._hint(t("settings.display_hint"), w))
        # Skalierung (v1.1)
        from PySide6.QtWidgets import QSlider

        from .util import SCALE_STEPS

        self.scale_slider = QSlider(Qt.Orientation.Horizontal, w)
        self.scale_slider.setRange(0, len(SCALE_STEPS) - 1)
        self.scale_slider.setPageStep(1)
        self.scale_slider.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.scale_slider.setTickInterval(1)
        try:
            current = int(self.window.settings.get("ui_scale") or 100)
        except (TypeError, ValueError):
            current = 100
        self.scale_slider.setValue(SCALE_STEPS.index(current) if current in SCALE_STEPS else SCALE_STEPS.index(100))
        self.scale_label = QLabel(w)
        self.scale_label.setMinimumWidth(50)
        self.scale_slider.valueChanged.connect(lambda v: self.scale_label.setText(f"{SCALE_STEPS[v]} %"))
        self.scale_label.setText(f"{SCALE_STEPS[self.scale_slider.value()]} %")
        row = QHBoxLayout()
        row.addWidget(QLabel(t("settings.scale"), w))
        row.addWidget(self.scale_slider, 1)
        row.addWidget(self.scale_label)
        layout.addSpacing(8)
        layout.addLayout(row)
        layout.addWidget(self._hint(t("settings.scale_hint"), w))
        # Anwendungsmenü (v1.1)
        from . import desktopint

        self.menu_button = QPushButton(w)
        self.menu_status = QLabel(w)
        self.menu_status.setWordWrap(True)
        self.menu_button.clicked.connect(self._toggle_menu_entry)
        row = QHBoxLayout()
        row.addWidget(self.menu_button)
        row.addWidget(self.menu_status, 1)
        self._update_menu_entry()
        from . import installkind

        if installkind.package_format():  # v2.0 (L-3005): das Paket bringt den Menüeintrag mit
            self.menu_button.hide()
            self.menu_status.hide()
        else:
            layout.addSpacing(8)
            layout.addLayout(row)
        return w

    # --- Erscheinungsbild (v3.2, L-4200 ff.) -----------------------------------------------------------
    THEME_LABELS = {"system": "settings.theme_system", "light": "settings.theme_light", "dark": "settings.theme_dark"}
    FAV_SORT_LABELS = {"folders_first": "settings.fav_sort_folders", "links_first": "settings.fav_sort_links",
                       "mixed": "settings.fav_sort_mixed"}

    def _appearance_section(self) -> QWidget:
        from PySide6.QtGui import QFont
        from PySide6.QtWidgets import QFontComboBox, QRadioButton, QSpinBox

        from . import theme

        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        current = str(self.window.settings.get("theme") or "system")
        self.theme_choice: dict[str, QRadioButton] = {}
        row = QHBoxLayout()
        for key in theme.MODES:
            rb = QRadioButton(t(self.THEME_LABELS[key]), w)
            rb.setChecked(key == current)
            self.theme_choice[key] = rb
            row.addWidget(rb)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(self._hint(t("settings.theme_hint"), w))
        dfam, dsize = theme.default_font()
        family = str(self.window.settings.get("font_family") or "") or dfam
        size = float(self.window.settings.get("font_size") or 0) or dsize
        self.font_family = QFontComboBox(w)
        self.font_family.setCurrentFont(QFont(family))
        self.font_size = QSpinBox(w)
        self.font_size.setRange(7, 24)
        self.font_size.setSuffix(" pt")
        self.font_size.setValue(round(size))
        self._font_is_default = not (self.window.settings.get("font_family") or self.window.settings.get("font_size"))
        self.font_family.currentFontChanged.connect(lambda *_: setattr(self, "_font_is_default", False))
        self.font_size.valueChanged.connect(lambda *_: setattr(self, "_font_is_default", False))
        self.font_default = QPushButton(t("settings.font_default"), w)  # L-4211: Text, ohne Symbol
        self.font_default.clicked.connect(self._font_to_default)
        row = QHBoxLayout()
        row.addWidget(QLabel(t("settings.font"), w))
        row.addWidget(self.font_family, 1)
        row.addWidget(QLabel(t("settings.font_size"), w))
        row.addWidget(self.font_size)
        row.addWidget(self.font_default)
        lay.addSpacing(6)
        lay.addLayout(row)
        lay.addWidget(self._hint(t("settings.font_hint"), w))
        return w

    def _font_to_default(self) -> None:
        from PySide6.QtGui import QFont

        from . import theme

        dfam, dsize = theme.default_font()
        self.font_family.setCurrentFont(QFont(dfam))
        self.font_size.setValue(round(dsize))
        self._font_is_default = True

    def font_values(self) -> tuple[str, int]:
        """Gewählte Schrift; ('', 0), wenn sie dem Standard entspricht."""
        from . import theme

        if self._font_is_default:
            return "", 0
        dfam, dsize = theme.default_font()
        fam = self.font_family.currentFont().family()
        size = self.font_size.value()
        return ("" if fam == dfam else fam), (0 if size == round(dsize) else size)

    def _lists_section(self) -> QWidget:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        self.alt_rows = QCheckBox(t("settings.alt_rows"), w)
        self.alt_rows.setChecked(bool(self.window.settings.get("alt_rows")))
        self.grid_lines = QCheckBox(t("settings.grid_lines"), w)
        self.grid_lines.setChecked(bool(self.window.settings.get("grid_lines")))
        lay.addWidget(self.alt_rows)
        lay.addWidget(self.grid_lines)
        return w

    def _fav_sort_section(self) -> QWidget:
        from PySide6.QtWidgets import QRadioButton

        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        current = str(self.window.settings.get("fav_sort_order") or "folders_first")
        self.fav_sort_choice: dict[str, QRadioButton] = {}
        row = QHBoxLayout()
        for key, label in self.FAV_SORT_LABELS.items():
            rb = QRadioButton(t(label), w)
            rb.setChecked(key == current)
            self.fav_sort_choice[key] = rb
            row.addWidget(rb)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(self._hint(t("settings.fav_sort_hint"), w))
        return w

    def scale_value(self) -> int:
        from .util import SCALE_STEPS

        return SCALE_STEPS[self.scale_slider.value()]

    def _update_menu_entry(self) -> None:
        from . import desktopint

        integrated = desktopint.is_integrated()
        self.menu_button.setText(t("settings.menu_remove" if integrated else "settings.menu_add"))
        if not desktopint.appimage_path() and not integrated:
            self.menu_button.setEnabled(False)
            self.menu_status.setText(t("settings.menu_only_appimage"))
        else:
            self.menu_button.setEnabled(True)
            self.menu_status.setText(t("settings.menu_is_added" if integrated else "settings.menu_not_added"))

    def _toggle_menu_entry(self) -> None:
        from . import desktopint
        from .dialogs import show_info

        title = t("settings.menu_title")
        if desktopint.is_integrated():
            desktopint.remove()
            self._update_menu_entry()
            return
        try:
            desktopint.integrate()
        except OSError as exc:
            show_error(self, title, t("settings.menu_failed", reason=exc.strerror or str(exc)))
            return
        self._update_menu_entry()
        others = desktopint.other_launchers()
        text = t("settings.menu_done")
        if others:
            text += "\n\n" + t("settings.menu_others", files="\n".join(str(p) for p in others))
        show_info(self, title, text)

    # --- Größeneinheit / ReplayGain ------------------------------------------------------
    def _size_section(self) -> QWidget:
        w = QWidget(self)
        self.unit_box = QComboBox(w)
        for unit in SIZE_UNITS:
            self.unit_box.addItem(size_unit_label(unit), unit)
        self.unit_box.setCurrentIndex(max(self.unit_box.findData(self.window.settings.get("size_unit")), 0))
        form = QFormLayout(w)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow(t("settings.size_unit"), self.unit_box)
        return w

    # --- Online-Daten für Filme (v1.9, L-922) -------------------------------------------------
    def _online_section(self) -> QWidget:
        from PySide6.QtWidgets import QLineEdit

        from . import moviedb as md
        from . import servers as sv

        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(QLabel(t("settings.tmdb_key"), w))
        self.tmdb_key = QLineEdit(md.load_key(), w)
        self.tmdb_key.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        self.tmdb_key.setPlaceholderText(t("settings.tmdb_key_placeholder"))
        self.tmdb_key.setClearButtonEnabled(True)
        row.addWidget(self.tmdb_key, 1)
        self.btn_tmdb_check = QPushButton(t("settings.tmdb_check"), w)
        self.btn_tmdb_check.clicked.connect(self._check_tmdb)
        row.addWidget(self.btn_tmdb_check)
        lay.addLayout(row)
        lay.addWidget(self._hint(t("settings.tmdb_hint"), w))
        # v1.20 (L-2020): mit oder ohne Übersicht übernehmen
        from PySide6.QtWidgets import QButtonGroup, QRadioButton

        lay.addWidget(QLabel(t("settings.online_review_label"), w))
        self.online_review: dict[str, QRadioButton] = {}
        group = QButtonGroup(w)
        current = self.window.settings.get("online_review") or "review"
        for mode in ("review", "auto_empty", "auto_all"):
            b = QRadioButton(t(f"settings.online_{mode}"), w)
            group.addButton(b)
            b.setChecked(mode == current)
            lay.addWidget(b)
            self.online_review[mode] = b
        if not any(b.isChecked() for b in self.online_review.values()):
            self.online_review["review"].setChecked(True)
        lang = QLabel("ℹ " + t("settings.online_language", lang=md.language()), w)  # L-930: Info zur Sprache
        lang.setWordWrap(True)
        lay.addWidget(lang)
        if not sv.keyring_available():
            lay.addWidget(self._hint(t("settings.tmdb_no_keyring"), w))
        lay.addWidget(self._hint(t("online.tmdb_notice"), w))
        return w

    def _check_tmdb(self) -> None:
        from . import moviedb as md
        from . import netutil
        from .dialogs import show_error, show_info

        key = self.tmdb_key.text().strip()
        title = t("settings.tmdb_check")
        if not key:
            show_error(self, title, t("settings.tmdb_empty"))
            return
        _v, error = netutil.run_blocking(self, lambda: md.Tmdb(key).check() or True, t("online.checking"), title)
        if error:
            show_error(self, title, t("online.bad_key") if error == "401" else
                       t("online.no_connection", reason=error))
        elif _v:
            show_info(self, title, t("settings.tmdb_ok"))

    # --- Untertitel (OpenSubtitles) (v1.14, L-1400) -----------------------------------------
    def _subs_section(self) -> QWidget:
        from PySide6.QtWidgets import QButtonGroup, QLineEdit, QRadioButton

        from . import opensubs as os_
        from . import servers as sv

        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        self.os_key = QLineEdit(os_.load_secret(os_.KEY_KIND), w)
        self.os_key.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        self.os_key.setClearButtonEnabled(True)
        self.os_key.setPlaceholderText(t("settings.os_key_placeholder"))
        self.os_user = QLineEdit(self.window.settings.get("opensubs_user") or "", w)
        self.os_user.setPlaceholderText(t("settings.os_optional"))
        self.os_password = QLineEdit(os_.load_secret(os_.PASSWORD_KIND), w)
        self.os_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.os_password.setPlaceholderText(t("settings.os_optional"))
        self.os_langs = QLineEdit(self.window.settings.get("opensubs_languages") or os_.DEFAULT_LANGUAGES, w)
        self.os_langs.setToolTip(t("settings.os_languages_tip"))
        form.addRow(t("settings.os_key"), self.os_key)
        form.addRow(t("settings.os_user"), self.os_user)
        form.addRow(t("settings.os_password"), self.os_password)
        form.addRow(t("settings.os_languages"), self.os_langs)
        lay.addLayout(form)
        row = QHBoxLayout()
        self.btn_os_check = QPushButton(t("settings.tmdb_check"), w)
        self.btn_os_check.clicked.connect(self._check_opensubs)
        row.addWidget(self.btn_os_check)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(self._hint(t("settings.os_hint"), w))
        # v2.6, L-3610: heruntergeladene Untertitel nach dem Einbinden
        after = QWidget(w)
        al = QVBoxLayout(after)
        al.setContentsMargins(0, 8, 0, 0)
        al.addWidget(QLabel(t("settings.subs_after"), after))
        self.subs_after: dict[str, QRadioButton] = {}
        group = QButtonGroup(after)
        mode = self.window.settings.get("subs_after_embed")
        mode = mode if mode in ("keep", "trash", "delete") else "keep"
        for key in ("keep", "trash", "delete"):
            b = QRadioButton(t(f"settings.subs_after_{key}"), after)
            b.setChecked(key == mode)
            group.addButton(b)
            al.addWidget(b)
            self.subs_after[key] = b
        lay.addWidget(after)
        if not sv.keyring_available():
            lay.addWidget(self._hint(t("settings.tmdb_no_keyring"), w))
        return w

    def _check_opensubs(self) -> None:
        from . import netutil
        from . import opensubs as os_
        from .dialogs import show_error, show_info

        key = self.os_key.text().strip()
        title = t("settings.sec_subs")
        if not key:
            show_error(self, title, t("settings.tmdb_empty"))
            return
        user = self.os_user.text().strip()
        client = os_.Client(key, user, self.os_password.text() if user else "")
        value, error = netutil.run_blocking(self, lambda: (client.check(), True), t("online.checking"), title)
        if error:
            show_error(self, title, t("subs.bad_login") if error == "401" else
                       t("online.no_connection", reason=error))
        elif value:
            text = t("settings.os_ok")
            if value[0] is not None:
                text += " " + t("subs.remaining", n=value[0])
            elif not user:
                text += " " + t("subs.anonymous")
            show_info(self, title, text)

    def _replaygain_section(self) -> QWidget:
        from PySide6.QtWidgets import QDoubleSpinBox

        w = QWidget(self)
        self.rg_target = QDoubleSpinBox(w)
        self.rg_target.setRange(-30.0, -10.0)
        self.rg_target.setSingleStep(0.5)
        self.rg_target.setDecimals(1)
        self.rg_target.setSuffix(" LUFS")
        try:
            self.rg_target.setValue(float(self.window.settings.get("replaygain_target")))
        except (TypeError, ValueError):
            self.rg_target.setValue(-18.0)
        form = QFormLayout(w)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow(t("settings.rg_target"), self.rg_target)
        form.addRow("", self._hint(t("settings.rg_hint"), w))
        return w

    # --- Spalten -----------------------------------------------------------------------
    def _columns_tab(self) -> QWidget:
        w = QWidget(self)
        self.profile_list = QListWidget(w)
        self.profile_list.setMaximumWidth(200)
        self.btn_prof_new = QPushButton(t("settings.prof_new"), w)
        self.btn_prof_rename = QPushButton(t("settings.prof_rename"), w)
        self.btn_prof_delete = QPushButton(t("settings.prof_delete"), w)
        self.btn_prof_new.clicked.connect(self._prof_new)
        self.btn_prof_rename.clicked.connect(self._prof_rename)
        self.btn_prof_delete.clicked.connect(self._prof_delete)
        left = QVBoxLayout()
        left.addWidget(QLabel(t("settings.profiles"), w))
        left.addWidget(self.profile_list, 1)
        for b in (self.btn_prof_new, self.btn_prof_rename, self.btn_prof_delete):
            left.addWidget(b)

        self.col_table = QTableWidget(len(MENU_ORDER), 2, w)
        self.col_table.setHorizontalHeaderLabels([t("settings.col_visible"), t("settings.col_align")])
        self.col_table.verticalHeader().setVisible(False)
        self.col_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.col_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.col_table.horizontalHeader().resizeSection(1, 150)
        self._align_boxes: dict[int, QComboBox] = {}
        for row, col in enumerate(MENU_ORDER):
            item = QTableWidgetItem(t(COLUMN_KEYS[col]))
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            item.setData(Qt.ItemDataRole.UserRole, col)
            self.col_table.setItem(row, 0, item)
            box = QComboBox(self.col_table)
            for mode in colprofiles.ALIGNMENTS:
                box.addItem(t(f"colprof.align_{mode}"), mode)
            self.col_table.setCellWidget(row, 1, box)
            self._align_boxes[col] = box
        self.col_table.itemChanged.connect(self._name_columns_exclusive)

        self.side_boxes: dict[str, QComboBox] = {}
        sides = QFormLayout()
        stacked = bool(getattr(self.parent(), "stacked", False))  # v1.10: oben/unten statt links/rechts
        for side, key in (("left", "settings.prof_top" if stacked else "settings.prof_left"),
                          ("right", "settings.prof_bottom" if stacked else "settings.prof_right")):
            box = QComboBox(w)
            self.side_boxes[side] = box
            sides.addRow(t(key), box)
        hint = QLabel(t("settings.prof_hint"), w)
        hint.setWordWrap(True)
        hint.setEnabled(False)

        right = QVBoxLayout()
        right.addWidget(self.col_table, 1)
        heading = QLabel(t("settings.prof_default_heading"), w)
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        right.addWidget(heading)
        right.addLayout(sides)
        right.addWidget(hint)
        layout = QHBoxLayout(w)
        layout.setContentsMargins(0, 0, 0, 0)
        self.col_table.setMinimumHeight(330)
        layout.addLayout(left)
        layout.addLayout(right, 1)

        self._profiles: dict[str, dict] = {n: colprofiles.load(n) for n in colprofiles.names()}
        self._renamed: dict[str, str] = {}  # neu → ursprünglich
        self._deleted: set[str] = set()
        self._current_profile: str | None = None
        self.profile_list.currentTextChanged.connect(self._show_profile)
        self._refresh_profiles(select=self.window.active.column_profile)
        for side, box in self.side_boxes.items():
            box.setCurrentIndex(max(box.findText(self.window.sides[side].panel.column_profile), 0))
        return w

    def _refresh_profiles(self, select: str | None = None) -> None:
        self._store_current()
        names = sorted(self._profiles, key=str.casefold)
        self.profile_list.blockSignals(True)
        self.profile_list.clear()
        self.profile_list.addItems(names)
        self.profile_list.blockSignals(False)
        for side, box in self.side_boxes.items():
            current = box.currentText()
            box.clear()
            box.addItems(names)
            box.setCurrentIndex(max(box.findText(current), 0))
        rows = self.profile_list.findItems(select or "", Qt.MatchFlag.MatchExactly)
        self.profile_list.setCurrentRow(self.profile_list.row(rows[0]) if rows else 0)
        self._show_profile(self.profile_list.currentItem().text() if self.profile_list.currentItem() else "")
        self.btn_prof_delete.setEnabled(len(names) > 1)

    def _hidden_from_header(self, data: dict) -> set[int]:
        """Ausgeblendete Spalten aus dem gespeicherten Kopfzustand ermitteln."""
        from PySide6.QtCore import QByteArray
        from PySide6.QtGui import QStandardItemModel
        from PySide6.QtWidgets import QTreeView

        from .filemodel import DEFAULT_HIDDEN

        view = QTreeView()
        model = QStandardItemModel(0, COLUMN_COUNT, view)
        view.setModel(model)
        hdr = view.header()
        for c in DEFAULT_HIDDEN:
            hdr.setSectionHidden(c, True)
        if data.get("header"):
            hdr.restoreState(QByteArray.fromHex(data["header"].encode()))
        hidden = {c for c in range(COLUMN_COUNT) if hdr.isSectionHidden(c)}
        view.deleteLater()
        return hidden

    def _show_profile(self, name: str) -> None:
        self._store_current()
        self._current_profile = name or None
        data = self._profiles.get(name, {})
        hidden = data.get("_hidden")
        if hidden is None:
            hidden = self._hidden_from_header(data)
            data["_hidden"] = hidden
        align = data.get("align") or {}
        self.col_table.blockSignals(True)
        for row, col in enumerate(MENU_ORDER):
            self.col_table.item(row, 0).setCheckState(
                Qt.CheckState.Unchecked if col in hidden else Qt.CheckState.Checked)
            box = self._align_boxes[col]
            box.setCurrentIndex(box.findData(align.get(col, "right" if col == COL_SIZE else "left")))
        self.col_table.blockSignals(False)

    def _store_current(self) -> None:
        name = self._current_profile
        if not name or name not in self._profiles or not hasattr(self, "col_table"):
            return
        data = self._profiles[name]
        hidden = set()
        align = {}
        for row, col in enumerate(MENU_ORDER):
            if self.col_table.item(row, 0).checkState() != Qt.CheckState.Checked:
                hidden.add(col)
            mode = self._align_boxes[col].currentData()
            if mode != ("right" if col == COL_SIZE else "left"):
                align[col] = mode
        data["_hidden"] = hidden
        data["align"] = align

    def _name_columns_exclusive(self, item: QTableWidgetItem) -> None:
        """Genau eine Namensspalte (F-521) – wie im Spaltenmenü."""
        from .filemodel import NAME_COLUMNS

        col = item.data(Qt.ItemDataRole.UserRole)
        if col not in NAME_COLUMNS:
            return
        self.col_table.blockSignals(True)
        on = item.checkState() == Qt.CheckState.Checked
        for row, c in enumerate(MENU_ORDER):
            if c in NAME_COLUMNS and c != col:
                self.col_table.item(row, 0).setCheckState(Qt.CheckState.Unchecked if on else Qt.CheckState.Checked)
        self.col_table.blockSignals(False)

    def _ask_profile_name(self, title_key: str, default: str, ignore: str | None = None) -> str | None:
        from .dialogs import ask_text, show_error

        name = ask_text(self, t(title_key), t("colprof.name_prompt_plain"), default)
        if not name:
            return None
        name = name.strip()
        err = colprofiles.name_error(name, ignore)
        if err is None and any(n.casefold() == name.casefold() for n in self._profiles if n != ignore):
            err = "colprof.error_exists"
        if err:
            show_error(self, t(title_key), t(err, name=name))
            return None
        return name

    def _prof_new(self) -> None:
        name = self._ask_profile_name("colprof.new_title", t("colprof.new_default"))
        if name:
            self._store_current()
            base = self._profiles.get(self._current_profile or "", {})
            self._profiles[name] = {"header": base.get("header", ""), "columns": base.get("columns", COLUMN_COUNT),
                                    "align": dict(base.get("align") or {}), "_hidden": set(base.get("_hidden") or ())}
            self._refresh_profiles(select=name)

    def _prof_rename(self) -> None:
        old = self._current_profile
        if not old:
            return
        name = self._ask_profile_name("settings.prof_rename_title", old, ignore=old)
        if name and name != old:
            self._store_current()
            self._profiles[name] = self._profiles.pop(old)
            self._renamed[name] = self._renamed.pop(old, old)
            for box in self.side_boxes.values():
                if box.currentText() == old:
                    i = box.currentIndex()
                    box.setItemText(i, name)
            self._current_profile = name
            self._refresh_profiles(select=name)

    def _prof_delete(self) -> None:
        from .dialogs import confirm

        name = self._current_profile
        if not name or len(self._profiles) <= 1:
            return
        if not confirm(self, t("settings.prof_delete_title"), t("settings.prof_delete_confirm", name=name),
                       yes_key="button.delete"):
            return
        self._profiles.pop(name)
        self._deleted.add(self._renamed.pop(name, name))
        self._current_profile = None
        self._refresh_profiles()

    # --- Sicherung -----------------------------------------------------------------------
    def _backup_tab(self) -> QWidget:
        from .backup import backup_folder

        w = QWidget(self)
        self.backup_dir = QLineEdit(str(backup_folder(self.window.settings.get("backup_dir") or "")), w)
        self.backup_dir.editingFinished.connect(self._refresh_backups)
        browse = QPushButton(t("button.browse"), w)
        browse.clicked.connect(self._browse_backup)
        row = QHBoxLayout()
        row.addWidget(self.backup_dir, 1)
        row.addWidget(browse)
        self.backup_keep = QSpinBox(w)
        self.backup_keep.setRange(1, 999)
        self.backup_keep.setValue(int(self.window.settings.get("backup_keep") or 30))

        # Zustand der automatischen Sicherung und Liste der vorhandenen Sicherungen (v0.8.1)
        self.backup_status = QLabel(w)
        self.backup_status.setWordWrap(True)
        self.backup_error = QLabel(w)
        self.backup_error.setWordWrap(True)
        self.backup_error.setStyleSheet("color: #D32F2F;")
        self.backup_list = QTreeWidget(w)
        self.backup_list.setRootIsDecorated(False)
        self.backup_list.setAlternatingRowColors(True)
        self.backup_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.backup_list.setHeaderLabels([t("backup.col_name"), t("backup.col_date"), t("backup.col_kind"),
                                          t("backup.col_size")])
        # Alle Spalten frei in der Breite; passt es nicht, erscheint unten ein Rollbalken (v0.8.2)
        self.backup_list.header().setStretchLastSection(False)
        self.backup_list.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.backup_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._backup_cols_sized = False
        self.backup_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.backup_list.customContextMenuRequested.connect(self._backup_menu)
        self.backup_list.itemSelectionChanged.connect(self._backup_selection_changed)
        self.backup_list.itemDoubleClicked.connect(lambda *_: self._restore_selected())

        self.btn_backup_now = QPushButton(t("settings.backup_now"), w)
        self.btn_restore = QPushButton(t("settings.restore_selected"), w)
        self.btn_import = QPushButton(t("settings.backup_import"), w)
        self.btn_backup_delete = QPushButton(t("settings.backup_delete"), w)
        self.btn_backup_now.clicked.connect(self._backup_now)
        self.btn_restore.clicked.connect(self._restore_selected)
        self.btn_import.clicked.connect(self._import_backup)
        self.btn_backup_delete.clicked.connect(self._delete_selected_backups)
        buttons = QHBoxLayout()
        for b in (self.btn_backup_now, self.btn_restore, self.btn_import, self.btn_backup_delete):
            buttons.addWidget(b)
        buttons.addStretch(1)

        form = QFormLayout()
        form.addRow(t("settings.backup_dir"), row)
        form.addRow(t("settings.backup_keep"), self.backup_keep)
        hint = QLabel(t("settings.backup_hint"), w)
        hint.setWordWrap(True)
        hint.setEnabled(False)
        form.addRow("", hint)
        layout = QVBoxLayout(w)
        layout.setContentsMargins(0, 0, 0, 0)
        self.backup_list.setMinimumHeight(170)
        layout.addLayout(form)
        layout.addWidget(self.backup_status)
        layout.addWidget(self.backup_error)
        layout.addWidget(QLabel(t("settings.backup_list"), w))
        layout.addWidget(self.backup_list, 1)
        layout.addLayout(buttons)
        self._refresh_backups()
        return w

    def _current_backup_folder(self):
        from .backup import backup_folder

        return backup_folder(self.backup_dir.text().strip())

    def _refresh_backups(self, select: str | None = None) -> None:
        import datetime as _dt

        from .backup import list_backups

        infos = list_backups(self._current_backup_folder())
        self.backup_list.clear()
        for info in infos:
            when = _dt.datetime.fromtimestamp(info.mtime).strftime("%d.%m.%Y %H:%M")
            item = QTreeWidgetItem([info.name, when, t("backup.kind_auto" if info.auto else "backup.kind_manual"),
                                    format_size(info.size)])
            item.setData(0, Qt.ItemDataRole.UserRole, str(info.path))
            item.setTextAlignment(3, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.backup_list.addTopLevelItem(item)
            if select and info.name == select:
                item.setSelected(True)
                self.backup_list.setCurrentItem(item)
        if not self._backup_cols_sized and infos:
            # Startbreiten nach Inhalt, danach bleiben die Breiten so, wie du sie ziehst
            for col in range(self.backup_list.columnCount()):
                self.backup_list.resizeColumnToContents(col)
                self.backup_list.setColumnWidth(col, self.backup_list.columnWidth(col) + 16)
            self._backup_cols_sized = True
        last_auto = next((i for i in infos if i.auto), None)
        if last_auto:
            when = _dt.datetime.fromtimestamp(last_auto.mtime).strftime("%d.%m.%Y, %H:%M")
            self.backup_status.setText(t("backup.last_auto", when=when))
        else:
            self.backup_status.setText(t("backup.last_auto_none"))
        err = self.window.settings.get("backup_last_error") or {}
        if isinstance(err, dict) and err.get("date"):
            try:
                day = _dt.date.fromisoformat(str(err["date"])).strftime("%d.%m.%Y")
            except ValueError:
                day = str(err["date"])
            self.backup_error.setText(t("backup.last_error", date=day, reason=str(err.get("reason", ""))))
            self.backup_error.setVisible(True)
        else:
            self.backup_error.setText("")
            self.backup_error.setVisible(False)
        self._backup_selection_changed()

    def _selected_backups(self) -> list[str]:
        return [it.data(0, Qt.ItemDataRole.UserRole) for it in self.backup_list.selectedItems()]

    def _backup_selection_changed(self) -> None:
        n = len(self._selected_backups())
        self.btn_restore.setEnabled(n == 1)
        self.btn_backup_delete.setEnabled(n > 0)

    def _backup_menu(self, pos) -> None:
        if not self._selected_backups():
            return
        menu = QMenu(self)
        act_restore = menu.addAction(t("settings.restore_selected"))
        act_restore.setEnabled(len(self._selected_backups()) == 1)
        act_delete = menu.addAction(t("settings.backup_delete"))
        chosen = menu.exec(self.backup_list.viewport().mapToGlobal(pos))
        if chosen is act_restore:
            self._restore_selected()
        elif chosen is act_delete:
            self._delete_selected_backups()

    def _backup_now(self) -> None:
        self._apply_backup_settings()
        self.window.do_backup_now(parent=self)
        self._refresh_backups()

    def _restore_selected(self) -> None:
        paths = self._selected_backups()
        if len(paths) != 1:
            return
        self._apply_backup_settings()
        self.window.do_restore_backup(paths[0], parent=self)

    def _import_backup(self) -> None:
        import zipfile
        from pathlib import Path

        from .backup import import_backup

        path, _f = QFileDialog.getOpenFileName(self, t("settings.backup_import_title"), str(Path.home()),
                                               "PanePilot (*.zip)")
        if not path:
            return
        try:
            target = import_backup(Path(path), self._current_backup_folder())
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            show_error(self, t("settings.backup_import_title"), t("backup.import_failed", reason=str(exc)))
            return
        self._refresh_backups(select=target.name)

    def _delete_selected_backups(self) -> None:
        from pathlib import Path

        from .backup import delete_backups

        paths = self._selected_backups()
        if not paths:
            return
        text = (t("backup.delete_confirm_one", name=os.path.basename(paths[0])) if len(paths) == 1
                else t("backup.delete_confirm", n=len(paths)))
        if not confirm(self, t("settings.backup_delete_title"), text, yes_key="button.delete", default_yes=False):
            return
        errors = delete_backups([Path(p) for p in paths])
        if errors:
            show_error(self, t("settings.backup_delete_title"),
                       "\n".join(f"{p.name}: {reason}" for p, reason in errors))
        self._refresh_backups()

    def _browse_backup(self) -> None:
        path = QFileDialog.getExistingDirectory(self, t("settings.backup_dir"), self.backup_dir.text())
        if path:
            self.backup_dir.setText(path)
            self._refresh_backups()

    def _apply_backup_settings(self) -> None:
        from .backup import backup_folder

        text = self.backup_dir.text().strip()
        default = str(backup_folder(""))
        self.window.settings.set("backup_dir", "" if not text or text == default else text)
        self.window.settings.set("backup_keep", self.backup_keep.value())

    # --- Übernehmen ----------------------------------------------------------------------
    def accept(self) -> None:
        self._store_current()
        s = self.window.settings
        self._apply_backup_settings()
        s.set("size_unit", self.unit_box.currentData())
        s.set("replaygain_target", round(self.rg_target.value(), 1))
        from . import updatecheck

        updatecheck.set_check_mode(s, next(k for k, b in self.update_mode.items() if b.isChecked()))
        s.set("update_old_policy", next(k for k, b in self.update_old.items() if b.isChecked()))
        self.window.set_tabs_always(self.tabs_always.isChecked())  # v2.2: auch der Knopf „Reiter“
        s.set("terminal", next(k for k, b in self.terminal_choice.items() if b.isChecked()))  # v3.0
        s.set("terminal_custom", self.terminal_custom.text().strip())
        # v3.2 (L-4200 ff.): Erscheinungsbild, Schrift, Dateilisten, Favoriten sortieren
        fam, size = self.font_values()
        new_theme = next(k for k, b in self.theme_choice.items() if b.isChecked())
        look_changed = (new_theme, fam, size) != (s.get("theme"), s.get("font_family") or "", s.get("font_size") or 0)
        s.set("theme", new_theme)
        s.set("font_family", fam)
        s.set("font_size", size)
        s.set("alt_rows", self.alt_rows.isChecked())
        s.set("grid_lines", self.grid_lines.isChecked())
        s.set("fav_sort_order", next(k for k, b in self.fav_sort_choice.items() if b.isChecked()))
        self.window.apply_list_look()
        if look_changed:
            self.window.apply_appearance()  # v3.2.1: wirkt sofort, auch für die Symbole – ohne Neustart
        if hasattr(self, "show_protected"):
            on = self.show_protected.isChecked()
            if on != bool(s.get("show_protected_system")):
                s.set("show_protected_system", on)
                self.window.apply_protected_setting()
            if self.net_browse.isChecked() != bool(s.get("net_browse")):
                from . import netbrowse

                s.set("net_browse", self.net_browse.isChecked())
                netbrowse.instance().refresh()
        from . import netcheck

        s.set("net_timeout", self.net_timeout.value())  # v3.4.2 (L-4472)
        netcheck.set_timeout(self.net_timeout.value())
        from . import tools  # v3.1 (L-4111)

        own_tools = {n: e.text().strip() for n, e in self.tool_edits.items() if e.text().strip()}
        s.set("tool_paths", own_tools)
        tools.configure(own_tools)
        archive_open = "app" if self.archive_app.isChecked() else "panepilot"
        s.set("archive_open", archive_open)
        for side in self.window.sides.values():
            side.panel.open_archives_inside = archive_open != "app"
        from . import moviedb as md

        if self.tmdb_key.text().strip() != md.load_key():
            md.store_key(self.tmdb_key.text())
        s.set("online_review", next(m for m, b in self.online_review.items() if b.isChecked()))
        from . import opensubs as os_  # v1.14

        if self.os_key.text().strip() != os_.load_secret(os_.KEY_KIND):
            os_.store_secret(os_.KEY_KIND, self.os_key.text())
        if self.os_password.text() != os_.load_secret(os_.PASSWORD_KIND):
            os_.store_secret(os_.PASSWORD_KIND, self.os_password.text())
        s.set("opensubs_user", self.os_user.text().strip())
        s.set("subs_after_embed", next(k for k, b in self.subs_after.items() if b.isChecked()))
        s.set("opensubs_languages", ", ".join(os_.parse_languages(self.os_langs.text())) or os_.DEFAULT_LANGUAGES)
        # Spaltenprofile schreiben
        for name in self._deleted:
            try:
                colprofiles.delete(name)
            except OSError:
                pass
        for name, orig in self._renamed.items():
            if orig != name and orig not in self._deleted:
                try:
                    colprofiles.rename(orig, name)
                except OSError:
                    pass
        for name, data in self._profiles.items():
            out = {k: v for k, v in data.items() if not k.startswith("_")}
            out["header"] = _with_hidden(out.get("header", ""), data.get("_hidden"))
            out["columns"] = COLUMN_COUNT
            colprofiles.save(name, out)
        assign = {side: box.currentText() for side, box in self.side_boxes.items()}
        new_lang = self.lang_box.currentData()
        lang_changed = new_lang != (s.get("language") or "system")
        toggles = [aid for aid, box in self.display_boxes.items()
                   if box.isEnabled() and box.isChecked() != self.window.qactions[aid].isChecked()]
        try:
            old_scale = int(s.get("ui_scale") or 100)
        except (TypeError, ValueError):
            old_scale = 100
        scale_changed = self.scale_value() != old_scale
        s.set("ui_scale", self.scale_value())
        super().accept()
        for aid in toggles:
            self.window.trigger(aid)
        self.window.apply_settings(assign, new_lang)
        # Bei Sprachwechsel fragt schon apply_settings nach dem Neustart
        if scale_changed and not lang_changed and confirm(
                self.window, t("settings.scale_title"), t("settings.scale_restart"), yes_key="button.restart_now",
                no_key="donate.later"):
            self.window.restart()


def next_language_export_name(folder, code: str, day) -> str:
    """PanePilot_Sprache-<kürzel>_JJJJ-MM-TTa.json, bei Belegung b, c, …"""
    for i in range(26 * 27):
        suffix = chr(97 + i) if i < 26 else chr(96 + i // 26) + chr(97 + i % 26)
        name = f"PanePilot_Sprache-{code}_{day.isoformat()}{suffix}.json"
        if not os.path.exists(os.path.join(str(folder), name)):
            return name
    return f"PanePilot_Sprache-{code}_{day.isoformat()}.json"


def _with_hidden(header_hex: str, hidden) -> str:
    """Sichtbarkeit im gespeicherten Kopfzustand setzen, Reihenfolge/Breiten bleiben."""
    if hidden is None:
        return header_hex
    from PySide6.QtCore import QByteArray
    from PySide6.QtGui import QStandardItemModel
    from PySide6.QtWidgets import QTreeView

    view = QTreeView()
    model = QStandardItemModel(0, COLUMN_COUNT, view)
    view.setModel(model)
    hdr = view.header()
    if header_hex:
        hdr.restoreState(QByteArray.fromHex(header_hex.encode()))
    for c in range(COLUMN_COUNT):
        hdr.setSectionHidden(c, c in hidden)
    out = bytes(hdr.saveState().toHex()).decode()
    view.deleteLater()
    return out


# --- Sprachen --------------------------------------------------------------------------------
class NewLanguageDialog(QDialog):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        free_window(self)
        self.setWindowTitle(t("lang.new_title"))
        self.name = QLineEdit(self)
        self.name.setPlaceholderText("Säggssch")
        self.code = QLineEdit(self)
        self.code.setPlaceholderText("sxu")
        self.fallback = QComboBox(self)
        self.fallback.addItem(t("lang.fallback_de"), "de")
        self.fallback.addItem(t("lang.fallback_en"), "en")
        self.error = QLabel(self)
        self.error.setStyleSheet("color: #D32F2F;")
        form = QFormLayout()
        form.addRow(t("lang.name"), self.name)
        form.addRow(t("lang.code"), self.code)
        form.addRow(t("lang.fallback"), self.fallback)
        box = QDialogButtonBox(self)
        self.ok = box.addButton(t("button.ok"), QDialogButtonBox.ButtonRole.AcceptRole)
        box.addButton(t("button.cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        hint = QLabel(t("lang.new_hint"), self)
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addLayout(form)
        layout.addWidget(self.error)
        layout.addWidget(box)
        self.name.textChanged.connect(self._validate)
        self.code.textChanged.connect(self._validate)
        self._validate()

    def _validate(self, *_args) -> None:
        code = self.code.text().strip().lower()
        err = ""
        if code and not re.fullmatch(r"[a-z]{2,8}(_[a-z0-9]{2,8})?", code):
            err = t("lang.err_code")
        elif code in languages():
            err = t("lang.err_exists", code=code)
        self.error.setText(err)
        self.ok.setEnabled(bool(self.name.text().strip() and code and not err))

    def values(self) -> tuple[str, str, str]:
        return self.code.text().strip().lower(), self.name.text().strip(), self.fallback.currentData()


class LanguageEditor(QDialog):
    """Sprache bearbeiten (F-865, v0.9.10).

    Mitgelieferte Sprachen (auch Deutsch): Spalten „Original“ und „Dein Text“. Gespeichert werden nur
    die geänderten Texte, alle anderen bleiben beim Original.
    Selbst angelegte Sprachen: Spalten „Deutsch (Vorlage)“ und Übersetzung wie bisher.
    """

    COL_KEY, COL_BASE, COL_TEXT = range(3)

    def __init__(self, parent, code: str) -> None:
        super().__init__(parent)
        from .i18n import read_bundled

        free_window(self)
        info = languages()[code]
        self.code = code
        self.lang_name = info.name
        self.fallback = info.fallback or ("" if code == BASE_LANGUAGE else "en")
        self.bundled = not info.own
        self.setWindowTitle(t("lang.edit_title", name=info.name))
        self.resize(980, 640)
        german = read_bundled(BASE_LANGUAGE)
        self.german = german
        if self.bundled:
            self.template = read_bundled(code)
            current = read_language(code)
            headers = [t("lang.col_key"), t("lang.col_original"), t("lang.col_mine")]
        else:
            self.template = german
            current = read_language(code)
            headers = [t("lang.col_key"), t("lang.col_base"), t("lang.col_text", name=info.name)]
        keys = sorted(german)
        self.search = QLineEdit(self)
        self.search.setPlaceholderText(t("lang.search"))
        self.only_missing = QCheckBox(t("lang.only_changed" if self.bundled else "lang.only_missing"), self)
        self.counter = QLabel(self)
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.only_missing)
        top.addWidget(self.counter)
        self.table = QTableWidget(len(keys), 3, self)
        self.table.setHorizontalHeaderLabels(headers)
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(self.COL_KEY, QHeaderView.ResizeMode.Interactive)
        hh.resizeSection(self.COL_KEY, 220)
        hh.setSectionResizeMode(self.COL_BASE, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(self.COL_TEXT, QHeaderView.ResizeMode.Stretch)
        for row, key in enumerate(keys):
            k = QTableWidgetItem(key)
            k.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            b = QTableWidgetItem(self._original(key))
            b.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            v = QTableWidgetItem(current.get(key, ""))
            self.table.setItem(row, self.COL_KEY, k)
            self.table.setItem(row, self.COL_BASE, b)
            self.table.setItem(row, self.COL_TEXT, v)
        self.error = QLabel(self)
        self.error.setStyleSheet("color: #D32F2F;")
        self.error.setWordWrap(True)
        box = QDialogButtonBox(self)
        self.save_button = box.addButton(t("lang.save"), QDialogButtonBox.ButtonRole.AcceptRole)
        box.addButton(t("button.cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        hint = QLabel(t("lang.edit_hint_bundled" if self.bundled else "lang.edit_hint"), self)
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addLayout(top)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.error)
        layout.addWidget(box)
        self.table.itemChanged.connect(self._update)
        self.search.textChanged.connect(self._apply_view)
        self.only_missing.toggled.connect(self._apply_view)
        self._update()

    def _original(self, key: str) -> str:
        if self.bundled:
            return self.template.get(key) or self.german.get(key, "")
        return self.template.get(key, "")

    def _row_problem(self, row: int) -> str | None:
        base = self.table.item(row, self.COL_BASE).text()
        text = self.table.item(row, self.COL_TEXT).text()
        if not text:
            return None if self.bundled else "missing"
        if set(_PLACEHOLDER.findall(base)) != set(_PLACEHOLDER.findall(text)):
            return "placeholder"
        if self.bundled and text != base:
            return "changed"
        return None

    def _update(self, *_args) -> None:
        self.table.blockSignals(True)
        missing = bad = changed = 0
        bad_keys = []
        for row in range(self.table.rowCount()):
            problem = self._row_problem(row)
            item = self.table.item(row, self.COL_TEXT)
            if problem == "missing":
                missing += 1
                item.setBackground(QColor("#FFF3B0"))
                item.setForeground(QColor("#000000"))
                item.setToolTip(t("lang.tip_missing"))
            elif problem == "placeholder":
                bad += 1
                bad_keys.append(self.table.item(row, self.COL_KEY).text())
                item.setBackground(QColor("#F8C8C8"))
                item.setForeground(QColor("#000000"))
                item.setToolTip(t("lang.tip_placeholder"))
            elif problem == "changed":
                changed += 1
                item.setBackground(QColor("#CCE4FF"))
                item.setForeground(QColor("#000000"))
                item.setToolTip(t("lang.tip_changed", original=self.table.item(row, self.COL_BASE).text()))
            else:
                item.setData(Qt.ItemDataRole.BackgroundRole, None)
                item.setData(Qt.ItemDataRole.ForegroundRole, None)
                item.setToolTip("")
        self.table.blockSignals(False)
        if self.bundled:
            self.counter.setText(t("lang.counter_changed", changed=changed, total=self.table.rowCount()))
        else:
            self.counter.setText(t("lang.counter", missing=missing, total=self.table.rowCount()))
        self.error.setText(t("lang.err_placeholders", keys=", ".join(bad_keys[:5])) if bad else "")
        self.save_button.setEnabled(bad == 0)
        self._apply_view()

    def _apply_view(self, *_args) -> None:
        needle = self.search.text().strip().casefold()
        only = self.only_missing.isChecked()
        wanted = "changed" if self.bundled else "missing"
        for row in range(self.table.rowCount()):
            texts = " ".join(self.table.item(row, c).text() for c in range(3)).casefold()
            hide = (needle and needle not in texts) or (only and self._row_problem(row) != wanted)
            self.table.setRowHidden(row, bool(hide))

    def strings(self) -> dict[str, str]:
        return {self.table.item(r, self.COL_KEY).text(): self.table.item(r, self.COL_TEXT).text()
                for r in range(self.table.rowCount()) if self.table.item(r, self.COL_TEXT).text()}

    def accept(self) -> None:
        from .i18n import read_bundled, remove_user_language

        strings = self.strings()
        if self.bundled:
            original = read_bundled(self.code)
            if not any(v != original.get(k) for k, v in strings.items()):
                remove_user_language(self.code)  # nichts geändert → wieder ganz das Original
                super().accept()
                return
        save_user_language(self.code, self.lang_name, self.fallback, strings)
        super().accept()
