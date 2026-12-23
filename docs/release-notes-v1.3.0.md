# WSL Commander v1.3.0

Release date: 2026-12-23

This release lets you **create WSL containers** from within WSL Commander, and adds a
**system tray icon**, more reliable **USB auto-attach**, and a **Settings** page.

---

## Highlights

- Create containers from a local image, a Docker Hub search, or a typed image reference
- Keep USB devices auto-attached in the background, across app restarts if you want
- Run WSL Commander from the notification area and start it at login
- Choose which notifications you receive on the new Settings page

## Changes

### Container creation

- Added a **Create Container** page, also reachable from the Distributions page.
- Choose a local image, search public Docker Hub repositories and tags, or type an image
  reference. Local images and manual entry remain available if Docker Hub search fails.
- Set an optional name, published ports, volumes, and environment variables.
- Start the container immediately, or create it stopped.

### USB auto-attach

- Auto-attach now keeps retrying until you remove the rule, including after a device is
  unplugged.
- Added **Keep after restart** to save a rule across app restarts.
- Devices are identified by hardware identity where available, not only by bus ID.
- Added a **Last connected** column to the USB page.

### Tray, startup and settings

- Added a system tray icon with an auto-attach badge and a recent-devices menu.
- Added **Close to tray** (off by default) and **Start at login**.
- Added notifications for auto-attach events and for devices attaching or detaching.
- Added a **Settings** page.
- Launching the app a second time now raises the running window.

## Upgrading

Recreate older auto-attach rules that were keyed by a bus ID or by vendor/product alone,
using the live USB page.

## Requirements

- Container features require **WSL 2.9.3 or higher** with `wslc.exe`. See the
  [README](../README.md#enable-wsl-container-support-optional).
- USB sharing requires [usbipd-win](https://github.com/dorssel/usbipd-win).

## Contributors

Thanks to [@DjordjeR](https://github.com/DjordjeR) for the tray and USB auto-attach work
(pull request #7).
