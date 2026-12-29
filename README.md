# WSL Commander

A modern Windows desktop application for managing your **Windows Subsystem for Linux (WSL)** distributions and **WSL Containers** — built with Python and PyQt6 Fluent Widgets.

---

## Features

- View all installed WSL distributions with live status and version info
- Launch a terminal for any distribution with a single click
- Set a distribution as the system default
- Stop a running distribution
- Remove a distribution
- Export a distribution to a `.tar` archive for backup or transfer
- Install new distributions from the official online catalogue
- Import a distribution from a `.tar` archive with a custom name and install location
- Share USB devices with WSL, including bind, unbind, attach, detach, and auto-attach workflows
- Keep auto-attach sessions alive over app restarts and reboots, with a **Keep after restart** option
- Auto-attach as a desired state: devices on the list are (re-)attached automatically whenever
  they appear, even if they were unplugged or unavailable when the entry was created
- System tray icon with a live auto-attach badge, quick start/stop controls, a recent-devices
  quick-attach submenu, **Close to tray**, and **Start at login**
- Settings page to pick which notifications you receive (started / stopped / errors /
  attached / detached)
- Browse USB devices in a sortable table with color-coded device states
- Manage **WSL containers** alongside distributions on a unified page, with an All / Distros / Containers filter, expandable container details, logs, and start/stop/remove actions *(requires WSL 2.9.3+)*
- Create WSL containers from a local image, a Docker Hub search result, or a manually entered image reference; Docker Hub browsing is optional.
- Use a modern Fluent Design UI with automatic light/dark theme support

## What's New in v1.3.3

- Microsoft Store packaging, and a [privacy policy](docs/PRIVACY.md).
- Fixed the window opening too small from the tray after starting at login.

## What's New in v1.3.2

- The app follows your Windows accent colour, and status text is easier to read.

## What's New in v1.3.1

- A new application icon and a new container icon.

## What's New in v1.3.0

- **Create WSL containers** from a local image, a Docker Hub search, or a typed image reference *(requires WSL 2.9.3+)*.
- **System tray icon** with a recent-devices menu, **Close to tray**, and **Start at login**.
- More reliable **USB auto-attach**, with a **Keep after restart** option.
- A new **Settings** page for behaviour and notification preferences.

For a release-by-release history, see [`CHANGELOG.md`](./CHANGELOG.md). The release notes for `v1.3.3` are available in [`docs/release-notes-v1.3.3.md`](./docs/release-notes-v1.3.3.md).

---

## Screenshots

### Installed Distributions
![Distros Page](docs/screenshots/distros_page.png)

### Create a Container
![Create Container Page](docs/screenshots/create_container_page.png)

### Install / Import a Distribution
![Install Page](docs/screenshots/install_page.png)

### USB Device Management
![USB Page](docs/screenshots/usb_page.png)

### Settings
![Settings Page](docs/screenshots/settings_page.png)

---

## Requirements

- Windows 10 or Windows 11 with WSL2 enabled
- [usbipd-win](https://github.com/dorssel/usbipd-win) *(optional — required for USB sharing functionality)*

### Enable WSL2 (if not already set up)

Open an elevated PowerShell and run:

```powershell
wsl --install
```

Restart your machine before launching WSL Commander.

### Enable WSL container support (optional)

Container management uses Microsoft's `wslc.exe` CLI for **Linux containers running on
WSL 2**, not Windows containers or containers managed by Docker Desktop. It requires
**WSL 2.9.3 or higher**. To update WSL, open PowerShell and run:

```powershell
wsl --update
```

Confirm your version with `wsl --version`. Check the CLI with `wslc version` (or
`C:\Program Files\WSL\wslc.exe version` if it is not on your PATH). WSL Commander
lists, creates and manages WSL containers. Create one in the Create Container page
using a local image, Docker Hub search, or a manually entered image reference.
Docker Hub search requires internet access, but local images and manual entry remain
available if search fails. A non-local image still needs registry access to pull.
Without `wslc.exe`, WSL
Commander still manages distributions normally — the container filter is hidden.
See [Microsoft's WSL container guide](https://learn.microsoft.com/en-us/windows/wsl/tutorials/wsl-containers)
for setup and usage.

### Install usbipd-win (for USB sharing)

USB device sharing requires [usbipd-win](https://github.com/dorssel/usbipd-win). Install it via `winget`:

```powershell
winget install usbipd
```

Or download the installer from the [usbipd-win releases page](https://github.com/dorssel/usbipd-win/releases).

> **Note:** Without `usbipd-win`, the USB page will still open but no devices will be listed and attach/detach actions will not be available.

> **Note:** Binding and unbinding USB devices may trigger a Windows UAC prompt if WSL Commander is not already running with administrator privileges.

---

## Auto-Attach, Tray & Startup

WSL Commander can keep USB devices auto-attached to WSL in the background:

- **Keep after restart** (USB page): saves the auto-attach rule. Quit leaves any existing
  USB attachment in place and stops new attempts. On restart, WSL Commander waits for
  the saved device identity to appear. Devices without a usable serial number
  are matched by model and USB location. Recreate older rules keyed by a bus ID or by
  vendor/product alone from the live USB page.
- **Auto-attach is a desired state**: once a device is on the auto-attach list, WSL Commander
  keeps trying to honour it. If the device is unplugged, not shared yet, or an attach attempt
  fails, the entry stays and the app automatically re-attaches as soon as the device shows up
  again (checked every few seconds, with a short backoff so a persistently failing device
  never rapid-fires). Only removing it from the list (or toggling auto-attach off) stops it.
  Auto-attach, Bind, and Unbind require an identity from `usbipd state`. A port-only
  listing still supports manual Attach. Detach also requires an identity if an
  auto-attach rule could reconnect the device.
  When multiple devices report the same identity, its existing rule is paused. Stop
  that rule and enable Auto-Attach again in the USB page to confirm a specific port.
- **System tray icon**: while any auto-attach session is active, the tray icon shows a green
  badge with the rule count. Right-click the icon to remove an auto-attach rule or open
  the app. Auto-attach events also arrive as native Windows notifications.
- **Recent devices submenu**: the tray menu lists the most recently *plugged-in* USB devices —
  any device, not just shared ones — each with a live indicator (● attached, ○ not attached)
  and the time it was last connected ("just now", "5 min ago", …), so you can tell which of
  several identically-named "USB Input Device" entries is the one you just plugged in. From
  there you can start **Auto attach** or **Keep after restart** for a device in one click, or
  stop it if it is already running. The USB page table shows the same
  **Last connected** column (a freshly plugged device is highlighted).
- **Attach / detach notifications**: a lightweight background watcher polls `usbipd state` and
  raises a Windows notification whenever a device becomes attached to (or detached from) WSL —
  including devices you attach by hand or that auto-attach re-connects on their own.
- **Settings page**: choose which notifications you want (auto-attach started / stopped,
  errors, device attached / detached), plus **Minimize to tray** and **Start at login**
  toggles.
- **Close to tray** (off by default): when enabled, closing the window minimizes to the
  notification area. Use the tray menu's **Quit** to exit. If a command such as an import
  or export is already running, a shutdown dialog shows what the app is waiting for.
- **Start at login**: the tray menu toggle registers WSL Commander in the per-user Windows
  Run key (`HKCU\...\CurrentVersion\Run`) and launches it minimized (`--tray`), so persisted
  auto-attach sessions come back after a reboot without any manual step.
- **Single instance**: launching the app again while it runs in the tray simply raises the
  existing window.

Settings (persisted auto-attach rules, tray and notification preferences) are
stored in `%APPDATA%\WSLCommander\settings.json`.

---

## Running the Application

### Option 1 — Pre-built Executable (no Python required)

1. Download the latest release from the [GitHub Releases](https://github.com/hpconcept/wsl-commander/releases) page.
2. Extract the zip archive.
3. Run `WSLCommander.exe` from the extracted folder.

> **Note:** The executable is self-contained. No Python or additional dependencies need to be installed.

### Option 2 — Run from Source

**Prerequisites:** Python 3.10 or higher.

#### 1. Clone the repository

```bash
git clone https://github.com/hpconcept/wsl-commander.git
cd wsl-commander
```

#### 2. Create a virtual environment (recommended)

```powershell
python -m venv .venv
.venv\Scripts\activate
```

#### 3. Install dependencies

```powershell
pip install -r requirements.txt
```

#### 4. Run

```powershell
python main.py
```

---

## Building the Executable

The repository includes a PyInstaller spec file for building the standalone executable yourself.

#### 1. Install dev dependencies

```powershell
pip install -r requirements-dev.txt
```

#### 2. Build

```powershell
pyinstaller WSLCommander.spec --noconfirm
```

The output will be placed in `dist\WSLCommander\WSLCommander.exe`.

#### 3. Build the Microsoft Store package (optional)

With the Windows SDK installed, package that output as an unsigned `.msix`:

```powershell
.\packaging\msix\build_msix.ps1 -Version 1.3.3
```

---

## Project Structure

```
wsl-commander/
├── app/
│   ├── main_window.py        # Main application window
│   ├── models/               # Data models (Distro, Container, UsbDevice)
│   ├── pages/                # UI pages (Distributions, USB, Install, Create Container, Settings)
│   ├── services/             # App-level services (auto-attach manager, tray icon)
│   ├── utils/                # Helpers (settings, startup, single instance, elevation, wslc locator)
│   └── workers/              # Background QThread workers (WSL, containers, Docker Hub, USB)
├── assets/
│   ├── distros/              # Distribution logo images
│   └── icon/                 # Application icon
├── docs/
│   └── screenshots/          # Application screenshots
├── main.py                   # Entry point
├── requirements.txt          # Runtime dependencies
├── requirements-dev.txt      # Dev/build dependencies (includes PyInstaller)
├── WSLCommander.spec         # PyInstaller build spec
├── CHANGELOG.md              # Version history and release notes
├── LICENSE                   # MIT License
└── README.md
```

---

## Dependencies

### Runtime

| Package | License | Purpose |
|---|---|---|
| `PyQt6>=6.6.0` | GPLv3 / Commercial | Qt6 Python bindings |
| `PyQt6-Fluent-Widgets[full]>=1.6.0` | GPLv3 (free tier) | Fluent Design UI component library |
| `winrt-*` (PyWinRT) | MIT | Start at login in the Microsoft Store build |

### Dev / Build

| Package | License | Purpose |
|---|---|---|
| `PyInstaller` | GPL + exception | Packaging into a standalone executable |

---

## License

The **source code** of WSL Commander is licensed under the **MIT License** — see the [LICENSE](LICENSE) file for details.

The **pre-built binary** bundles [PyQt6](https://www.riverbankcomputing.com/software/pyqt/) and
[PyQt6-Fluent-Widgets](https://github.com/zhiyiYo/PyQt-Fluent-Widgets), both of which are licensed
under **GPLv3**. As a result, redistribution of the compiled binary is subject to the terms of the
[GNU General Public License v3](https://www.gnu.org/licenses/gpl-3.0.html).

If you require a license that is compatible with proprietary use, a commercial license for PyQt6 is
available from [Riverbank Computing](https://www.riverbankcomputing.com/software/pyqt/) and a
commercial license for PyQt-Fluent-Widgets is available at
[qfluentwidgets.com](https://qfluentwidgets.com/pages/pro).
