# WSL Commander privacy policy

Last updated: 2026-12-23

WSL Commander is a free, open source desktop app. The developer does not collect,
receive or sell any personal data. The app has no accounts, telemetry, analytics or
advertising.

## Data kept on your PC

To remember your preferences, the app saves a settings file on your computer. It holds
your tray and notification choices, USB auto-attach rules and recently connected USB
devices, including their names and hardware identifiers (which can include serial
numbers). It is not sent anywhere by the app.

## Network connections

- **Docker Hub (optional):** when you search for images or view tags on the Create
  Container page, your search term or repository name is sent to `hub.docker.com`.
  Docker receives it along with your IP address, under
  [Docker's privacy policy](https://www.docker.com/legal/docker-privacy-policy/).
- **Windows tools:** installing distributions and downloading container images is done
  by `wsl.exe` and `wslc.exe`, which connect to Microsoft, distribution providers or
  container registries under their own terms.

## Removing your data

The settings are in `%APPDATA%\WSLCommander` (the Microsoft Store version may keep them
in its app data folder, which Windows removes on uninstall).

## Contact

Please open an issue at https://github.com/hpconcept/wsl-commander/issues.
