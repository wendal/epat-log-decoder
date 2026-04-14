"""EPAT GUI automation for converting rawlog.bin to ULF.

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
    """Automate EPAT GUI to import rawlog.bin and produce ULF files."""

    STARTUP_TIMEOUT = 30
    DIALOG_TIMEOUT = 15
    IMPORT_TIMEOUT = 60

    def __init__(self, epat_dir: str, reuse: bool = False):
        self._epat_dir = Path(epat_dir)
        self._exe = self._epat_dir / "EPAT.exe"
        self._uni_data = self._epat_dir / "Bin" / "uni_data"
        self._reuse = reuse
        self._process: subprocess.Popen | None = None
        self._hwnd: int = 0

        if not self._exe.exists():
            raise EpatError(f"EPAT.exe not found at {self._exe}")

    def start_or_attach(self) -> None:
        """Start a new EPAT process or attach to an existing one."""
        if self._reuse:
            self._hwnd = self._find_epat_window()
            if self._hwnd:
                logger.info("Attached to existing EPAT (hwnd=0x%X)", self._hwnd)
                return
            logger.warning("No running EPAT found, starting new instance")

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
                return
            if self._process.poll() is not None:
                raise EpatError(
                    f"EPAT exited immediately with code {self._process.returncode}"
                )
            time.sleep(0.5)

        raise EpatError(f"EPAT window not found after {self.STARTUP_TIMEOUT}s")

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
            # Verify it belongs to EPAT process
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if self._process and pid != self._process.pid:
                if not self._reuse:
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

        # No dialog found — might already be dismissed (reuse mode)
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
