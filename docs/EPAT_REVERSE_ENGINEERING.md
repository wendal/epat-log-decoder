# EPAT Reverse Engineering Notes

Technical learnings from reverse-engineering the EigenComm EPAT diagnostic tool.

## EPAT Architecture

EPAT is an MFC (Microsoft Foundation Classes) MDI application built with Visual C++.

### Window Hierarchy

```
EPAT Main Window (Afx:* class, title contains "EPAT")
├── CMFCMenuBar (Afx:ToolBar, id=59398, text="菜单栏")
│   └── 4 buttons: Log / UniLog|SigLog / View / Help
├── Toolbar 1 (Afx:ToolBar, id=59392) — file operations
├── Toolbar 2 (Afx:ToolBar, id=59392) — playback controls
├── MDIClient (id=59648)
│   ├── UniLogViewer (AfxFrameOrView140u, id=65280)
│   │   ├── StatusBar
│   │   └── SysListView32 (id=10000) — log entries (paged, 1000/page)
│   └── SigLogger (AfxFrameOrView140u, id=65281) — when opened
│       └── SysListView32 (id=10001) — signal entries
├── Afx:TabWnd (MFC custom tab, NOT SysTabControl32)
└── Dockable Panes (hidden by default):
    ├── "EPAT" (id=439) — SysListView32
    ├── "Nvm List" (id=31058) — SysTreeView32
    ├── "Structure" (id=31057) — SysListView32
    └── "ASN1/NAS" (id=31053) — RICHEDIT50W (protocol messages)
```

### Plugin DLLs

EPAT loads functionality via DLLs in the `Bin/` directory:

| DLL | Purpose |
|-----|---------|
| `Logger.dll` | UniLog viewer (main log display) |
| `SigLogger.dll` | Signal log viewer (PS signaling, NAS/AS) |
| `GraphViewer.dll` | Graph plotting (RSRP, SNR, etc.) |
| `VocMedia.dll` | Audio playback |
| `Command.dll` | Command line interface |

### Menu System

EPAT uses **CMFCMenuBar** (MFC Feature Pack), NOT standard Win32 menus:
- `GetMenu()` returns 0 — no standard menu handle
- Menu popups use `CMFCPopupMenu`, not `#32770` class windows
- Cannot use `GetMenuItemCount`/`GetMenuString` APIs
- Menu items are discovered via PE resource parsing instead

### Key WM_COMMAND IDs

Discovered by parsing PE menu resources from `EPAT.exe` and `SigLogger.dll`:

**EPAT.exe Menu Resource 128:**

| Menu Item | Command ID | Hex |
|-----------|-----------|-----|
| Log → Open Log File | 33010 | 0x80F2 |
| Log → Save Log File | 33011 | 0x80F3 |
| Log → RamDump | 33021 | 0x80FD |
| Log → Exception Info | 33048 | 0x8118 |
| Log → Log Control | 33042 | 0x8112 |
| Log → Options | 33023 | 0x80FF |
| View → Unilog | 33029 | 0x8105 |
| View → Siglog | 33030 | 0x8106 |
| View → Audio | 33051 | 0x811B |
| View → Command | 33052 | 0x811C |
| View → Graph → RSRP&SNR | 33024 | 0x8100 |
| View → Graph → DATA THROUGHPUT | 33047 | 0x8117 |

**SigLogger.dll Menu Resource 128:**

| Menu Item | Command ID | Hex |
|-----------|-----------|-----|
| SigLog → Export As pcap file | 32008 | 0x7D08 |
| SigLog → Find | 32007 | 0x7D07 |
| SigLog → Start Record | 32002 | 0x7D02 |
| SigLog → Pause Record | 32003 | 0x7D03 |
| SigLog → Stop Record | 32004 | 0x7D04 |
| SigLog → Clear Viewer | 32006 | 0x7D06 |
| SigLog → Save As Text | 32009 | 0x7D09 |

**SigLogger.dll Right-click Menu (Resource 8007):**

| Menu Item | Command ID | Hex |
|-----------|-----------|-----|
| Show ASN1 Pane | 32012 | 0x7D0C |
| Copy | 32013 | 0x7D0D |
| Add to Favorite Signal | 32016 | 0x7D10 |

## Automation Techniques

### WM_COMMAND Approach (Recommended)

Send `WM_COMMAND` messages directly to the EPAT main window to trigger menu
actions without navigating the MFC menu UI:

```python
WM_COMMAND = 0x0111
# Open SigLog tab
win32gui.SendMessage(epat_hwnd, WM_COMMAND, 33030, 0)
# Trigger Save As Text (opens file dialog)
win32gui.PostMessage(epat_hwnd, WM_COMMAND, 32009, 0)
# Trigger Export As pcap (opens file dialog)
win32gui.PostMessage(epat_hwnd, WM_COMMAND, 32008, 0)
```

**Important**: Use `PostMessage` for commands that open modal dialogs
(save/export), and `SendMessage` for toggles (view switches).

### SigLog Tab Management

- **Open**: `WM_COMMAND 33030` (View → Siglog toggle)
- **Close**: `WM_CLOSE` to the SigLogger frame window
- **Detect**: Find child window with text "SigLogger"
- The tab changes the menu bar from "UniLog" to "SigLog"

### Right-Click Context Menu (UniLogViewer)

Navigate with keyboard Down arrows after right-clicking the SysListView32:

```
1. Go To ►
2. Find
3. Copy
4. Save All As Text
5. Save All As CSV          ← 5x Down + Enter
6. Save Page As Text
7. Show ASN1 Pane
...
```

### File Dialogs

Standard Windows file dialogs (`#32770` class). Handle with:
1. `Alt+N` to focus filename field
2. `Ctrl+A, Ctrl+V` to paste full path via clipboard
3. Click Save button (IDOK, ctrl id=1)
4. Handle overwrite confirm dialog (IDYES, ctrl id=6)

### MFC Menu Interaction Pitfalls

Things that **DON'T** work reliably:
- `pyautogui` keyboard accelerators (Alt+letter) — Chinese IME intercepts
- `F10` to activate menu bar — opens system menu instead
- Standard `GetMenu()` / `GetMenuItemCount()` — returns 0 for CMFCMenuBar
- `TB_GETBUTTON` on CMFCMenuBar toolbar — returns all zeros
- `Ctrl+F4` to close MDI child — doesn't work on EPAT's MDI

### Configuration

EPAT config lives in `Bin/config/EPAT.xml`. Key paths:

- `<CheckVersion><Last_Path_Dev0><Path>` — comdb.txt path
- Must be updated before starting EPAT for correct log decoding

### Socket API (Discovered but Not Used)

EPAT has a JSON socket API on port 10549 with commands like:
- `opensavecsv` — open log and save CSV
- `savesiglogtotxt` — save SigLog text
- `updatedb` — update database

**Limitation**: Socket API does not work with `-B` (background) flag.

## Binary Format Notes

### rawlog.bin

- Contains YR-compressed diagnostic log data
- Compression uses yrcompress/LZO1X algorithm
- Source `.a` library exists in SDK but no source code available
- EPAT decompresses this internally during import

### ULF Format

- EPAT's internal decoded log format
- Generated in `Bin/uni_data/` after importing rawlog.bin
- Binary format with 40-byte headers per record
- Can be parsed with comdb.txt for offline decoding

### comdb.txt

- Log message database, unique per firmware build
- Format: `0xHEX,owner_id,arg_count,"format_string" // MODULE_NAME`
- ~6700+ definitions per firmware
- Must match the firmware that produced the logs
