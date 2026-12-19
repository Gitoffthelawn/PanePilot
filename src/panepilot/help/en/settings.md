# Settings

Open the settings via **File ▸ Settings ▸ Settings …** or the gear button. On the left are the sections of the tab; on the right you can scroll through all of them. The mouse wheel never changes anything by accident – anywhere in PanePilot: drop-down lists only react to the wheel while they are open, sliders and number fields only after you clicked them. With the pointer over a list or table (e.g. “Existing backups”), only that list scrolls, also at its end.

## General
- **Language**: the interface language, effective after a restart.
  - **Edit …** changes texts, also for German and the other bundled languages. Only your changes are saved.
  - **New language …** creates your own language.
  - **Export …** and **Import …** exchange language files.
  - **Reset to original** removes your changes to a bundled language; **Delete language** removes your own language.
- **Backup**: PanePilot backs up its settings at the first start of each day. Here you find the location, the number to keep and the list of backups with restore, import and delete.
- **Display**: button bar, function key bar, toolbar, hidden files, single-panel view.
  - **Scaling** from 50 to 200 %, e.g. for UHD screens; takes effect after a restart.
  - **Add to application menu** (only when running as an AppImage): creates a launcher with the program icon that you can also pin to the dock. If you later start another AppImage file (e.g. a newer version), the launcher is updated automatically.
- **Appearance**: **Like the system** (default – follows the light/dark setting of Windows or Linux), **Light** or **Dark**; the same on Linux and Windows, the selection uses the system's accent colour. In dark mode favorite colours that are too dark are shown lighter. Some icons adapt only after a restart; PanePilot offers it.
  - **Font** and **Size** for the whole interface, take effect immediately. **Default** resets both (Windows: Segoe UI 10 pt, Linux: system font).
- **Updates**: under **Check for updates automatically** choose **Never** (default), **Once a day** (at the first start of the day) or **At every start**; PanePilot then asks GitHub for a new version. You can check by hand at any time via **Help ▸ Check for updates …**. If there is a new version, you can download it, be reminded later or skip this version. When running as an AppImage, the new file is saved in the same folder as the running one; the old one is kept. PanePilot then asks whether to restart with the new version right away. The launcher in the application menu or taskbar points to the new file at once – even if you choose “Later”. What happens to the old AppImage file is set by **Old AppImage file after an update**: **Ask** (default – the new version asks once at its first start), **Always move to the trash** or **Always keep**. If PanePilot is installed as a package (.deb/.rpm), “Download” saves the new package in your Downloads folder and opens it with the software installer; the “Add to application menu” button is hidden there because the package brings its own menu entry.
- **FTP servers**: **Import from FileZilla …** takes over FileZilla’s server list, see [FTP servers](servers.md).
- **Terminal**: which program “Open terminal here” starts. Linux: **Automatic** (system default terminal), GNOME Terminal, Konsole or a **custom command**. Windows: **Automatic** (Windows Terminal, otherwise PowerShell), Windows Terminal, PowerShell, Command Prompt (cmd) or a custom command. In a custom command `{folder}` stands for the folder, e.g. `"C:\Program Files\Git\git-bash.exe" --cd={folder}`.

## File view
- **Size unit**: how file sizes are shown.
- **System files** (Windows only): **Show protected system files** – files with both “Hidden” and “System” attributes (e.g. `NTUSER.DAT`, `pagefile.sys`) appear only with this, and only while hidden files are shown.
- **Network**: **Search the network in the folder tree** (Windows only) – lists the computers found under “Network”; off: only the servers you added yourself. **Wait time for unreachable network paths** (default 3 seconds, 1–60) – how long PanePilot checks a share, a network drive or (Linux) a mounted network share (SMB/CIFS, NFS, SSHFS, Nautilus) before treating it as unreachable. At startup your home folder opens instead (the network path stays in the history, **Back** takes you there), otherwise the current folder stays; a note appears in the status bar.
- **File lists**: **Alternating row colours** (default off) and **Grid lines between columns** (vertical lines through the whole list, default on).
- **Sorting favorites**: order for “Sort by name” – **Folders first** (default), **Favorites first** or **Mixed**.
- **Columns**: column profiles with visible columns and alignment; the default profile for the left and the right panel.

## Meta wizard
- **ReplayGain**: target loudness (standard −18 LUFS).
- **Subtitles**: OpenSubtitles access and what happens to downloaded subtitles after embedding: leave them in the folder (default), move them to the trash or delete them permanently.

## Additional programs
- For ffmpeg/ffprobe, exiftool, MKVToolNix and 7-Zip: found or missing, your own path with **Browse …** and a link to the download page. Which program is needed for what: [Additional programs](tools.md).

## More customising directly in the window
- **Toolbar**: right-click ▸ “Customise toolbar”, including gaps and “right-aligned from here”.
- **Function keys**: right-click the function key bar to assign keys, in four layers (none, Shift, Ctrl, Alt).
- **Keyboard shortcuts**: see [Keyboard shortcuts](shortcuts.md).

All settings are stored in the folder `~/.config/PanePilot/`.
