# Changelog

Versions follow [semantic versioning](https://semver.org/). Before 1.0, a minor
version may change commands, tool arguments or replies.

## 0.1.1 - 2026-12-22

Fixes from testing 0.1.0 as a first-time user.

- `desktop_ui` reads only the state of hidden elements, so large applications such
  as LibreOffice are listed about three times faster and their dialogs no longer
  fall past the time limit on a slow machine (#258).
- `desktop_request_host` and `agent-desktop host request` refuse at once when there is
  no Wayland desktop, instead of waiting for an answer nobody can give. Without
  `notify-send`, the `pending` reply says to answer with `agent-desktop host approve`.
- `view` and `take` check for a display first and say where to run the command.
- `agent-desktop --version` prints the installed version, and `doctor` reports it.
- When the desktop runtime is missing, `doctor` gives one hint that links to its
  installation page.
- `doctor` warns when Firefox is missing or is Ubuntu's snap, which does not work in a
  private session. Errors about a missing runtime, Firefox or session say what to do.
- A Firefox that never started is reported as an error, not as input that may have run.
- `install-ubuntu.sh` works as root without `sudo`.

## 0.1.0 - 2026-12-21

First tagged release. Experimental, Linux only.

- Private headless desktops (labwc) that an agent drives over MCP or the CLI:
  launch, windows, screenshots, keyboard, pointer, waits and guarded step sequences.
- Accessibility (AT-SPI) inspection and actions.
- A Firefox bridge that finds, clicks, fills and reads page elements, including
  inside iframes.
- Watching a session, taking it over for a login, and profiles that keep logins.
- Host sessions on your own screen, only after you approve each one.
  `agent-desktop firefox-bridge` lets you opt in to page access in your own Firefox.

Known limits:

- Sessions run as your user with your files and network. They are not a sandbox.
- Supported installations are Nix and Ubuntu 24.04. Fedora and Arch run in CI only.
- Stock wlroots 0.19.3 and 0.20.2 sometimes fail to map X11 windows. The Nix runtime
  carries the repair, and wlroots 0.20.3 has the fix.
- An application that describes nothing over accessibility needs screenshots and
  coordinates.
