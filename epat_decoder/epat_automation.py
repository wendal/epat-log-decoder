"""EPAT GUI automation for converting rawlog.bin to CSV/ULF/SigLog/PCAP.

Automates EPAT's built-in menus and WM_COMMAND messages to export:
  - CSV via right-click menu on UniLogViewer
  - SigLog text via SigLog menu "Save As Text" (WM_COMMAND 32009)
  - PCAP via SigLog menu "Export As pcap file" (WM_COMMAND 32008)

Windows-only. Requires pywin32 and pyautogui.
"""

import logging
import subprocess
import time
from pathlib import Path

import ctypes
import ctypes.wintypes
import win32con
import win32gui
import win32process

import pyautogui

pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0.1

logger = logging.getLogger(__name__)

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32


class EpatError(Exception):
    """Raised when EPAT automation fails."""


class EpatController:
    """Automate EPAT GUI to import rawlog.bin and export CSV/SigLog/PCAP."""

    STARTUP_TIMEOUT = 30
    DIALOG_TIMEOUT = 30
    IMPORT_TIMEOUT = 60

    # WM_COMMAND IDs discovered from EPAT.exe / SigLogger.dll menu resources
    CMD_VIEW_UNILOG = 33029      # View → Unilog toggle (EPAT.exe menu 128)
    CMD_VIEW_SIGLOG = 33030      # View → Siglog toggle (EPAT.exe menu 128)
    CMD_SIGLOG_SAVE_TEXT = 32009  # SigLog → Save As Text (SigLogger.dll menu 128)
    CMD_SIGLOG_EXPORT_PCAP = 32008  # SigLog → Export As pcap file (SigLogger.dll)
    # UniLog context menu commands (discovered from CMFCPopupMenu toolbar at runtime)
    CMD_SAVE_ALL_CSV = 31018     # Save All As CSV
    CMD_SAVE_ALL_TEXT = 31017    # Save All As Text
    WM_COMMAND = 0x0111

    def __init__(self, epat_dir: str):
        self._epat_dir = Path(epat_dir)
        self._exe = self._epat_dir / "EPAT.exe"
        self._config_xml = self._epat_dir / "config" / "EPAT.xml"
        self._uni_data = self._epat_dir / "uni_data"
        self._process: subprocess.Popen | None = None
        self._hwnd: int = 0

        if not self._exe.exists():
            raise EpatError(f"EPAT.exe not found at {self._exe}")

    def set_comdb(self, comdb_path: str) -> None:
        """Update EPAT's database (comdb.txt) path in config.

        Modifies Bin/config/EPAT.xml so EPAT loads the correct comdb.txt.
        Must be called before start_or_attach() for new instances, or will
        require a restart for running instances.

        Args:
            comdb_path: Absolute path to the comdb.txt for this firmware.
        """
        comdb_path = str(Path(comdb_path).resolve())
        if not Path(comdb_path).exists():
            raise EpatError(f"comdb.txt not found: {comdb_path}")

        if not self._config_xml.exists():
            raise EpatError(f"EPAT config not found: {self._config_xml}")

        import xml.etree.ElementTree as ET

        tree = ET.parse(self._config_xml)
        root = tree.getroot()

        # Update <CheckVersion><Last_Path_Dev0><Path>
        check_ver = root.find("CheckVersion")
        if check_ver is None:
            check_ver = ET.SubElement(root, "CheckVersion")

        last_path = check_ver.find("Last_Path_Dev0")
        if last_path is None:
            last_path = ET.SubElement(check_ver, "Last_Path_Dev0")

        path_elem = last_path.find("Path")
        if path_elem is None:
            path_elem = ET.SubElement(last_path, "Path")

        old_path = path_elem.text or "(none)"
        path_elem.text = comdb_path

        tree.write(str(self._config_xml), encoding="unicode", xml_declaration=False)
        logger.info("Updated comdb path: %s -> %s", old_path, comdb_path)

    def start_or_attach(self) -> None:
        """Start a fresh EPAT process."""
        self._start_epat()

    def import_file(self, bin_path: str) -> str:
        """Import a rawlog.bin file and return the path to the generated ULF.

        Args:
            bin_path: Absolute path to the rawlog.bin file.

        Returns:
            Absolute path to the generated .ulf file.

        Raises:
            EpatError: If import fails or times out.
        """
        bin_path = str(Path(bin_path).resolve())

        # Snapshot existing ULF files before import
        pre_files = self._snapshot_uni_data()

        # Handle Data Source dialog if present
        self._handle_data_source_dialog()

        # Handle Import file dialog
        self._handle_import_dialog(bin_path)

        # Wait for new ULF file to appear
        ulf_path = self._wait_for_ulf(pre_files)
        return ulf_path

    def save_csv_via_menu(self, output_path: str) -> str:
        """Export log data to CSV using WM_COMMAND to trigger Save All As CSV.

        Sends WM_COMMAND with CMD_SAVE_ALL_CSV (31018) directly to EPAT,
        then handles the Select Columns and File Save dialogs.

        Args:
            output_path: Absolute path for the output CSV file.

        Returns:
            Absolute path to the saved CSV file.

        Raises:
            EpatError: If any dialog is not found or save fails.
        """
        output_path = str(Path(output_path).resolve())

        # Ensure parent directory exists
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)

        self._force_foreground(self._hwnd)
        time.sleep(0.5)

        # Dismiss any lingering dialogs from prior operations
        self._dismiss_stale_dialogs()

        # Activate UniLog tab so CSV command targets the correct view
        win32gui.PostMessage(self._hwnd, self.WM_COMMAND, self.CMD_VIEW_UNILOG, 0)
        time.sleep(1)

        # Verify UniLogViewer has data
        listview = self._find_listview()
        if not listview:
            raise EpatError("UniLogViewer SysListView32 not found")

        item_count = user32.SendMessageW(listview, 0x1004, 0, 0)  # LVM_GETITEMCOUNT
        if item_count <= 0:
            raise EpatError("UniLogViewer has no items — data not loaded")
        logger.info("ListView has %d items", item_count)

        # Trigger Save All As CSV via WM_COMMAND (no right-click needed)
        win32gui.PostMessage(self._hwnd, self.WM_COMMAND, self.CMD_SAVE_ALL_CSV, 0)
        logger.info("Sent WM_COMMAND CMD_SAVE_ALL_CSV (%d)", self.CMD_SAVE_ALL_CSV)
        time.sleep(1)

        # EPAT may present dialogs in either order:
        #   First run:  Select Columns → File Save
        #   Cached:     File Save → Select Columns
        # Handle whichever appears first, then the other.
        first_dlg = self._wait_for_any_dialog(
            ["Select Columns", "Save As CSV", "Save"]
        )

        if "Select Columns" in first_dlg:
            self._handle_select_columns_dialog()
            self._handle_file_save_dialog(output_path)
        else:
            self._handle_file_save_dialog(output_path)
            self._handle_select_columns_dialog()

        # Verify output file exists
        deadline = time.time() + 10
        while time.time() < deadline:
            if Path(output_path).exists() and Path(output_path).stat().st_size > 0:
                size = Path(output_path).stat().st_size
                logger.info("CSV saved: %s (%d bytes)", output_path, size)
                return output_path
            time.sleep(0.5)

        raise EpatError(f"CSV file not created at {output_path}")

    def convert_to_csv(
        self, bin_path: str, output_path: str, comdb_path: str | None = None
    ) -> str:
        """Full pipeline: import rawlog.bin → export CSV via EPAT.

        Args:
            bin_path: Path to rawlog.bin file.
            output_path: Path for the output CSV file.
            comdb_path: Path to comdb.txt for this firmware. If provided,
                updates EPAT's database before import.

        Returns:
            Path to the saved CSV file.
        """
        if comdb_path:
            self.set_comdb(comdb_path)
        self.start_or_attach()
        self.import_file(bin_path)
        time.sleep(2)  # Let UniLogViewer fully populate
        return self.save_csv_via_menu(output_path)

    def open_siglog_tab(self) -> None:
        """Open the SigLog viewer tab via View → Siglog WM_COMMAND toggle.

        Sends WM_COMMAND 33030 to the EPAT main window. Waits until the
        SigLogger child window appears.
        """
        # Check if already open
        if self._find_child_by_text("SigLogger"):
            logger.info("SigLog tab already open")
            return

        self._force_foreground(self._hwnd)
        time.sleep(0.3)

        win32gui.SendMessage(self._hwnd, self.WM_COMMAND, self.CMD_VIEW_SIGLOG, 0)
        logger.info("Sent WM_COMMAND %d (View → Siglog)", self.CMD_VIEW_SIGLOG)

        deadline = time.time() + 10
        while time.time() < deadline:
            if self._find_child_by_text("SigLogger"):
                logger.info("SigLog tab opened successfully")
                time.sleep(1)
                return
            time.sleep(0.5)

        raise EpatError("SigLog tab did not open after WM_COMMAND")

    def save_siglog_text(self, output_path: str) -> str:
        """Export SigLog data as text via SigLog → Save As Text.

        Sends WM_COMMAND 32009 to the SigLogger MDI child window.

        Args:
            output_path: Absolute path for the output .txt file.

        Returns:
            Absolute path to the saved text file.
        """
        output_path = str(Path(output_path).resolve())
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)

        self.open_siglog_tab()
        self._force_foreground(self._hwnd)
        time.sleep(0.5)

        # Activate SigLog view via WM_COMMAND (more reliable than clicking)
        win32gui.PostMessage(self._hwnd, self.WM_COMMAND, self.CMD_VIEW_SIGLOG, 0)
        time.sleep(1)

        # Find the SigLogger MDI child to send plugin-specific commands
        siglog_hwnd = self._find_child_by_text("SigLogger")
        target = siglog_hwnd if siglog_hwnd else self._hwnd
        logger.info(
            "Sending Save As Text to %s (0x%X)",
            "SigLogger child" if siglog_hwnd else "main window",
            target,
        )

        win32gui.PostMessage(target, self.WM_COMMAND, self.CMD_SIGLOG_SAVE_TEXT, 0)
        logger.info("Sent WM_COMMAND %d (Save As Text)", self.CMD_SIGLOG_SAVE_TEXT)

        self._handle_file_save_dialog(output_path, title_patterns=["另存为", "Save"])

        # Verify output file
        deadline = time.time() + 10
        while time.time() < deadline:
            if Path(output_path).exists() and Path(output_path).stat().st_size > 0:
                size = Path(output_path).stat().st_size
                logger.info("SigLog text saved: %s (%d bytes)", output_path, size)
                return output_path
            time.sleep(0.5)

        # File may be empty if no siglog data exists — still return path
        if Path(output_path).exists():
            logger.warning("SigLog text file is empty (no siglog data?)")
            return output_path
        raise EpatError(f"SigLog text file not created at {output_path}")

    def save_pcap(self, output_path: str) -> str | None:
        """Export SigLog data as PCAP via SigLog → Export As pcap file.

        Sends WM_COMMAND 32008 to the SigLogger MDI child window.

        SigLogger has a known quirk: it creates the output file, writes data,
        then deletes the file if it's empty (0 bytes = no SN Trace data).
        We pre-create the file with a deny-delete lock to prevent this, then
        check the file size to determine if any data was actually exported.

        Args:
            output_path: Absolute path for the output .pcap file.

        Returns:
            Absolute path to the saved PCAP file, or None if no SN Trace
            data was available for PCAP export.
        """
        import win32file

        output_path = str(Path(output_path).resolve())
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)

        self.open_siglog_tab()
        self._force_foreground(self._hwnd)
        time.sleep(0.5)

        # Activate SigLog view via WM_COMMAND
        win32gui.PostMessage(self._hwnd, self.WM_COMMAND, self.CMD_VIEW_SIGLOG, 0)
        time.sleep(1)

        # Pre-create the file with a deny-delete lock.
        # SigLogger creates the PCAP, then deletes it if empty (a bug).
        # Holding the file open with FILE_SHARE_READ | FILE_SHARE_WRITE
        # (but NOT FILE_SHARE_DELETE) prevents SigLogger from deleting it.
        file_handle = win32file.CreateFile(
            output_path,
            win32con.GENERIC_READ | win32con.GENERIC_WRITE,
            win32file.FILE_SHARE_READ | win32file.FILE_SHARE_WRITE,
            None,
            win32con.CREATE_ALWAYS,
            0,
            None,
        )
        logger.info("Pre-created PCAP file with deny-delete lock: %s", output_path)

        try:
            # Send to SigLogger MDI child if found
            siglog_hwnd = self._find_child_by_text("SigLogger")
            target = siglog_hwnd if siglog_hwnd else self._hwnd

            win32gui.PostMessage(
                target, self.WM_COMMAND, self.CMD_SIGLOG_EXPORT_PCAP, 0
            )
            logger.info(
                "Sent WM_COMMAND %d (Export As pcap) to 0x%X",
                self.CMD_SIGLOG_EXPORT_PCAP,
                target,
            )

            self._handle_file_save_dialog(
                output_path, title_patterns=["另存为", "Save"]
            )

            # Dismiss the "Export SN Trace to pcap file succeeded!" dialog
            self._dismiss_message_dialog("EPAT", timeout=10)

            # Check file size while we still hold the lock
            file_size = win32file.GetFileSize(file_handle)
            logger.info("PCAP file size after export: %d bytes", file_size)
        finally:
            win32file.CloseHandle(file_handle)

        if file_size > 0:
            logger.info("PCAP saved: %s (%d bytes)", output_path, file_size)
            return output_path

        # File is empty — no SN Trace data to export
        logger.warning(
            "PCAP export produced 0 bytes (no SN Trace data). Removing empty file."
        )
        try:
            Path(output_path).unlink(missing_ok=True)
        except OSError:
            pass
        return None

    def close(self) -> None:
        """Close EPAT process if we started it."""
        if self._process and self._process.poll() is None:
            logger.info("Closing EPAT process (pid=%d)", self._process.pid)
            self._process.terminate()
            try:
                self._process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._process.kill()
            self._process = None

    # --- Private methods ---

    def _start_epat(self) -> None:
        """Launch EPAT.exe -B and wait for the main window."""
        logger.info("Starting EPAT: %s -B", self._exe)
        self._process = subprocess.Popen(
            [str(self._exe), "-B"],
            cwd=str(self._epat_dir),
        )

        deadline = time.time() + self.STARTUP_TIMEOUT
        while time.time() < deadline:
            self._hwnd = self._find_epat_window()
            if self._hwnd:
                logger.info("EPAT window found (hwnd=0x%X)", self._hwnd)
                time.sleep(2)  # Let UI settle
                self._activate_views()
                return
            if self._process.poll() is not None:
                raise EpatError(
                    f"EPAT exited immediately with code {self._process.returncode}"
                )
            time.sleep(0.5)

        raise EpatError(f"EPAT window not found after {self.STARTUP_TIMEOUT}s")

    def _activate_views(self) -> None:
        """Activate UniLog and SigLog views before importing data.

        Opening the views first ensures that ListViews are visible and
        will auto-populate when data is imported. Without this, the MDI
        child windows may remain hidden/minimized.
        """
        win32gui.PostMessage(self._hwnd, self.WM_COMMAND, self.CMD_VIEW_UNILOG, 0)
        logger.info("Activated UniLog view")
        time.sleep(1)
        win32gui.PostMessage(self._hwnd, self.WM_COMMAND, self.CMD_VIEW_SIGLOG, 0)
        logger.info("Activated SigLog view")
        time.sleep(1)

    @staticmethod
    def _find_epat_window() -> int:
        """Find the EPAT main window handle."""
        result = 0

        def callback(hwnd, _):
            nonlocal result
            if win32gui.IsWindowVisible(hwnd):
                title = win32gui.GetWindowText(hwnd)
                cls = win32gui.GetClassName(hwnd)
                if "EPAT" in title and "Afx" in cls:
                    result = hwnd
                    return False  # Stop enumeration
            return True

        try:
            win32gui.EnumWindows(callback, None)
        except Exception:
            pass
        return result

    def _force_foreground(self, hwnd: int) -> None:
        """Bring a window to the foreground reliably."""
        user32.keybd_event(0x12, 0, 0, 0)  # Alt press
        user32.keybd_event(0x12, 0, 2, 0)  # Alt release
        time.sleep(0.1)

        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.3)

    def _find_dialog(self, title_part: str = None) -> int:
        """Find a visible dialog window (#32770), optionally matching title."""
        result = 0

        def callback(hwnd, _):
            nonlocal result
            if not win32gui.IsWindowVisible(hwnd):
                return True
            if win32gui.GetClassName(hwnd) != "#32770":
                return True
            if title_part and title_part not in win32gui.GetWindowText(hwnd):
                return True
            result = hwnd
            return False

        try:
            win32gui.EnumWindows(callback, None)
        except Exception:
            pass
        return result

    def _get_child_by_id(self, parent: int, ctrl_id: int) -> int:
        """Find a child control by its dialog control ID."""
        result = 0

        def callback(hwnd, _):
            nonlocal result
            if user32.GetDlgCtrlID(hwnd) == ctrl_id:
                result = hwnd
                return False
            return True

        try:
            win32gui.EnumChildWindows(parent, callback, None)
        except Exception:
            pass
        return result

    def _click_control(self, hwnd: int) -> None:
        """Click the center of a control."""
        rect = win32gui.GetWindowRect(hwnd)
        cx = (rect[0] + rect[2]) // 2
        cy = (rect[1] + rect[3]) // 2
        pyautogui.click(cx, cy)

    def _handle_data_source_dialog(self) -> None:
        """Handle the 'Select Data Source' dialog if present.

        Selects 'Select From Local Files' radio and clicks OK.
        """
        deadline = time.time() + self.DIALOG_TIMEOUT
        while time.time() < deadline:
            dlg = self._find_dialog("Select Data Source")
            if dlg:
                logger.info("Data Source dialog found (0x%X)", dlg)
                self._force_foreground(dlg)
                time.sleep(0.3)

                # Click "Select From Local Files" radio (id=1000)
                radio = self._get_child_by_id(dlg, 1000)
                if radio:
                    self._click_control(radio)
                    time.sleep(0.2)

                # Click OK (id=1)
                ok_btn = self._get_child_by_id(dlg, 1)
                if ok_btn:
                    self._click_control(ok_btn)
                    time.sleep(1)

                logger.info("Data Source dialog dismissed")
                return
            time.sleep(0.5)

        # No dialog found — may already be dismissed
        logger.info("No Data Source dialog found, continuing")

    def _handle_import_dialog(self, file_path: str) -> None:
        """Handle the Import file dialog — paste path and press Enter."""
        deadline = time.time() + self.DIALOG_TIMEOUT
        import_dlg = 0

        while time.time() < deadline:
            import_dlg = self._find_dialog("Import")
            if not import_dlg:
                import_dlg = self._find_dialog("导入")
            if import_dlg:
                break
            time.sleep(0.5)

        if not import_dlg:
            # Try Ctrl+O to trigger Import dialog
            logger.info("No Import dialog, trying Ctrl+O")
            self._force_foreground(self._hwnd)
            time.sleep(0.3)
            pyautogui.hotkey("ctrl", "o")
            time.sleep(2)

            import_dlg = self._find_dialog("Import")
            if not import_dlg:
                import_dlg = self._find_dialog("导入")

        if not import_dlg:
            raise EpatError("Import dialog not found")

        logger.info("Import dialog found (0x%X)", import_dlg)
        self._force_foreground(import_dlg)
        time.sleep(0.5)

        # Find filename edit control (id=1148 is standard file dialog edit)
        edit = self._get_child_by_id(import_dlg, 1148)
        if not edit:
            # Fallback: find any visible Edit control
            edits = []

            def find_edits(hwnd, _):
                if (
                    win32gui.GetClassName(hwnd) == "Edit"
                    and win32gui.IsWindowVisible(hwnd)
                ):
                    edits.append(hwnd)
                return True

            win32gui.EnumChildWindows(import_dlg, find_edits, None)
            if edits:
                edit = edits[0]

        if edit:
            self._click_control(edit)
            time.sleep(0.2)

        # Select all, paste path via clipboard
        pyautogui.hotkey("ctrl", "a")
        time.sleep(0.1)
        subprocess.run(
            ["clip"],
            input=file_path.encode(),
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.3)

        # Press Enter to confirm
        pyautogui.press("enter")
        logger.info("Import path submitted: %s", file_path)
        time.sleep(3)  # Let EPAT process the import

    def _snapshot_uni_data(self) -> dict[str, float]:
        """Return {filename: mtime} for all .ulf files in uni_data."""
        self._uni_data.mkdir(parents=True, exist_ok=True)
        return {
            f.name: f.stat().st_mtime
            for f in self._uni_data.glob("*.ulf")
        }

    def _wait_for_ulf(self, pre_snapshot: dict[str, float]) -> str:
        """Wait for a new .ulf file to appear in uni_data.

        Returns the absolute path to the new file.
        Raises EpatError if no new file appears within timeout.
        """
        deadline = time.time() + self.IMPORT_TIMEOUT

        while time.time() < deadline:
            if self._process and self._process.poll() is not None:
                raise EpatError(
                    f"EPAT process exited with code {self._process.returncode}"
                )

            current = {
                f.name: f.stat().st_mtime
                for f in self._uni_data.glob("*.ulf")
            }

            new_files = []
            for name, mtime in current.items():
                if name not in pre_snapshot or mtime > pre_snapshot[name]:
                    new_files.append((name, mtime))

            if new_files:
                time.sleep(2)
                candidate = max(new_files, key=lambda x: x[1])[0]
                path = self._uni_data / candidate
                size1 = path.stat().st_size
                time.sleep(1)
                size2 = path.stat().st_size
                if size1 == size2 and size1 > 0:
                    logger.info("New ULF file: %s (%d bytes)", path, size2)
                    return str(path)

            time.sleep(1)

        raise EpatError(
            f"No new ULF file appeared in {self._uni_data} "
            f"after {self.IMPORT_TIMEOUT}s"
        )

    def _find_listview(self) -> int:
        """Find the UniLog SysListView32 control.

        When multiple ListViews exist (UniLog + SigLog views both open),
        returns the visible one with the most items (UniLog typically has
        hundreds/thousands of entries).
        """
        best_hwnd = 0
        best_count = -1

        def callback(hwnd, _):
            nonlocal best_hwnd, best_count
            if (
                win32gui.GetClassName(hwnd) == "SysListView32"
                and win32gui.IsWindowVisible(hwnd)
            ):
                count = user32.SendMessageW(hwnd, 0x1004, 0, 0)  # LVM_GETITEMCOUNT
                if count > best_count:
                    best_count = count
                    best_hwnd = hwnd
            return True

        try:
            win32gui.EnumChildWindows(self._hwnd, callback, None)
        except Exception:
            pass
        return best_hwnd

    def _find_child_by_text(self, text: str) -> int:
        """Find a visible child window whose title contains the given text."""
        result = 0

        def callback(hwnd, _):
            nonlocal result
            if win32gui.IsWindowVisible(hwnd) and text in win32gui.GetWindowText(hwnd):
                result = hwnd
                return False
            return True

        try:
            win32gui.EnumChildWindows(self._hwnd, callback, None)
        except Exception:
            pass
        return result

    def _activate_siglog_tab(self) -> None:
        """Click the SigLogger tab to make it the active MDI child."""
        siglog_frame = self._find_child_by_text("SigLogger")
        if siglog_frame:
            rect = win32gui.GetWindowRect(siglog_frame)
            cx = (rect[0] + rect[2]) // 2
            cy = rect[1] + 10  # Click near top of the frame
            pyautogui.click(cx, cy)
            time.sleep(0.5)
            logger.info("Activated SigLogger tab")

    def _dismiss_stale_dialogs(self) -> None:
        """Dismiss any leftover Select Columns or Save dialogs."""
        for title_part in ["Select Columns", "Save As CSV", "Save"]:
            dlg = self._find_dialog(title_part)
            if dlg:
                cancel = self._get_child_by_id(dlg, 2)  # IDCANCEL
                if cancel:
                    self._click_control(cancel)
                    logger.info("Dismissed stale dialog: %s", title_part)
                    time.sleep(0.3)

    def _wait_for_any_dialog(self, title_parts: list[str]) -> str:
        """Wait for any of the listed dialogs and return which was found."""
        deadline = time.time() + self.DIALOG_TIMEOUT
        while time.time() < deadline:
            for title_part in title_parts:
                dlg = self._find_dialog(title_part)
                if dlg:
                    logger.info("Found dialog: %s (0x%X)", title_part, dlg)
                    return title_part
            time.sleep(0.5)
        raise EpatError(
            f"No dialog found matching {title_parts} "
            f"within {self.DIALOG_TIMEOUT}s"
        )

    def _handle_select_columns_dialog(self) -> None:
        """Handle the 'Select Columns' dialog: check all columns, click Save."""
        deadline = time.time() + self.DIALOG_TIMEOUT

        select_dlg = 0
        while time.time() < deadline:
            select_dlg = self._find_dialog("Select Columns")
            if select_dlg:
                break
            time.sleep(0.5)

        if not select_dlg:
            logger.info("No Select Columns dialog — may have been skipped")
            return

        logger.info("Select Columns dialog found (0x%X)", select_dlg)
        time.sleep(0.3)

        # Click "Check All" button (id=311)
        check_all = self._get_child_by_id(select_dlg, 311)
        if check_all:
            user32.SendMessageW(check_all, win32con.BM_CLICK, 0, 0)
            logger.info("Clicked 'Check All'")
            time.sleep(0.3)

        # Leave Save Index at defaults — click Save (id=1)
        save_btn = self._get_child_by_id(select_dlg, 1)
        if save_btn:
            self._click_control(save_btn)
            logger.info("Clicked Save in Select Columns")
        time.sleep(1)

    def _handle_file_save_dialog(
        self, output_path: str, title_patterns: list[str] | None = None
    ) -> None:
        """Handle the File Save dialog: set filename and click Save.

        Uses Win32 API to set the filename directly (no pyautogui keyboard),
        making it reliable from background threads.

        Args:
            output_path: Full path for the saved file.
            title_patterns: Dialog title substrings to search for.
                Defaults to CSV-related titles.
        """
        if title_patterns is None:
            title_patterns = ["Save As CSV", "Save"]

        deadline = time.time() + self.DIALOG_TIMEOUT

        save_dlg = 0
        while time.time() < deadline:
            for tp in title_patterns:
                save_dlg = self._find_dialog(tp)
                if save_dlg:
                    break
            if save_dlg:
                break
            time.sleep(0.5)

        if not save_dlg:
            logger.warning("No File Save dialog found — checking for auto-save")
            return

        logger.info("File Save dialog found (0x%X)", save_dlg)
        time.sleep(0.5)

        # Set filename via Win32 API — find the Edit control and set text
        edit = self._find_filename_edit(save_dlg)
        if edit:
            user32.SendMessageW(
                edit, 0x000C, 0, ctypes.c_wchar_p(output_path)  # WM_SETTEXT
            )
            logger.info("Set filename: %s", output_path)
        else:
            logger.warning("Filename Edit not found, trying pyautogui fallback")
            self._force_foreground(save_dlg)
            time.sleep(0.3)
            pyautogui.hotkey("alt", "n")
            time.sleep(0.3)
            pyautogui.hotkey("ctrl", "a")
            time.sleep(0.1)
            subprocess.run(
                ["clip"],
                input=output_path.encode(),
                check=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            pyautogui.hotkey("ctrl", "v")
        time.sleep(0.5)

        # Click Save button (IDOK = 1)
        save_btn = self._get_child_by_id(save_dlg, 1)
        if save_btn:
            self._click_control(save_btn)
            logger.info("Clicked Save in file dialog")
        time.sleep(1)

        # Handle possible "Confirm Save As" overwrite dialog
        for title in ["Confirm", "确认"]:
            confirm = self._find_dialog(title)
            if confirm:
                yes_btn = self._get_child_by_id(confirm, 6)  # IDYES = 6
                if yes_btn:
                    self._click_control(yes_btn)
                    logger.info("Confirmed overwrite")
                time.sleep(0.5)
                break

    def _dismiss_message_dialog(
        self, title: str, timeout: int = 10
    ) -> None:
        """Dismiss a message box dialog (e.g. success/error confirmation).

        Clicks OK (IDOK=1) or any button on dialogs with the given title.
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            dlg = self._find_dialog(title)
            if dlg:
                ok_btn = self._get_child_by_id(dlg, 1)  # IDOK
                if ok_btn:
                    user32.SendMessageW(ok_btn, 0x00F5, 0, 0)  # BM_CLICK
                    logger.info("Dismissed '%s' dialog", title)
                return
            time.sleep(0.5)

    def _find_filename_edit(self, dialog: int) -> int:
        """Find the filename edit control in a standard file dialog.

        The edit is inside: ComboBoxEx32 → ComboBox → Edit.
        """
        result = 0

        def callback(hwnd, _):
            nonlocal result
            if win32gui.GetClassName(hwnd) == "Edit":
                parent = win32gui.GetParent(hwnd)
                if "ComboBox" in win32gui.GetClassName(parent):
                    result = hwnd
                    return False
            return True

        try:
            win32gui.EnumChildWindows(dialog, callback, None)
        except Exception:
            pass
        return result
