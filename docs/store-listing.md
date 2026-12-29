# Microsoft Store submission text

## Description

WSL Commander is a desktop app for managing the Windows Subsystem for Linux.

- See your distributions and their status, and open a terminal with one click
- Set the default distribution, stop, remove, export and import
- Install distributions from the online catalogue
- Create and manage WSL containers
- Share USB devices with WSL, including automatic re-attach
- Run from the notification area and start at login

Requirements: WSL 2 must be installed. Containers need WSL 2.9.3 or later. USB sharing
needs the free usbipd-win tool.

WSL Commander is an independent open source project and is not affiliated with or
endorsed by Microsoft. Source code: https://github.com/hpconcept/wsl-commander

## Short description

Manage WSL distributions, containers and USB devices from one window.

## Search terms

WSL, Linux, containers, USB, developer tools

## Privacy policy URL

https://github.com/hpconcept/wsl-commander/blob/master/docs/PRIVACY.md

## Why the app needs runFullTrust

WSL Commander is a packaged Win32 desktop app. It runs the Windows command-line tools
wsl.exe, wslc.exe and, if installed, usbipd.exe to manage distributions, containers and
USB devices. Binding a USB device asks for administrator approval through a normal
Windows UAC prompt.

## Notes for certification

1. On the test PC, run `wsl --install` in an administrator PowerShell and restart.
2. Start WSL Commander. Installed distributions appear on the first page.
3. The Install page lists the online catalogue (internet connection required).
4. Containers require WSL 2.9.3 or later (`wsl --update`).
5. USB sharing is optional and requires usbipd-win (`winget install usbipd`). Without it
   the rest of the app works normally.

No account or sign-in is needed.
