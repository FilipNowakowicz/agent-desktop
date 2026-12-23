# Installing the desktop runtime

There are two supported ways: [Nix](#nixos-or-any-linux-with-nix), with `nix build` and
`--out-link ~/.local/share/agent-desktop/runtime`, or, on
[Ubuntu 24.04](#ubuntu-2404-lts), `runtime/install-ubuntu.sh`.

The Python package and the desktop runtime are installed separately. This page uses a
checkout of the repository. If you installed the package with `uv tool install` as in
the [README](../README.md#installation), skip the clone, use the README's runtime
commands, and run `agent-desktop` without `uv run`. The desktop
runtime is the compositor and session tools, and comes from one of the two supported paths
below. Fedora and Arch also run in CI (see `.github/workflows/checks.yml`), but they
are not supported installation targets yet; [their packages](#fedora-and-arch) are listed
below. CI runs them in containers without
SELinux. On Fedora with SELinux enforcing, the session starts Fedora's
`at-spi-bus-launcher` itself, because the policy refuses to let the session's
private bus start it. If accessibility still cannot start, the session runs
without it and `status` reports why as `accessibility_error`.

## Before you start

You need git, curl and [uv](https://docs.astral.sh/uv/). uv installs with
`curl -LsSf https://astral.sh/uv/install.sh | sh`; open a new login shell
afterwards (or `source ~/.local/bin/env`) so `uv` is on PATH. Then:

```sh
git clone https://github.com/FilipNowakowicz/agent-desktop.git
cd agent-desktop
uv sync --managed-python   # a uv-managed Python, not the system one
```

After installing, run `uv run agent-desktop doctor --smoke`. It checks the
tools, the runtime directory, accessibility and the wlroots version labwc loads,
then creates, captures and destroys one session.

## NixOS (or any Linux with Nix)

`runtime/nix/flake.nix` builds labwc 0.20.2 against wlroots 0.20.2 with the
X11 mapping repair (`runtime/patches/`), together with grim, dbus, Xwayland and
the optional viewer, clipboard, accessibility and terminal tools. nixpkgs is
pinned by `runtime/nix/flake.lock`. Nothing is installed into a profile and the
host is not changed:

```sh
nix build ./runtime/nix --out-link ~/.local/share/agent-desktop/runtime
uv run agent-desktop doctor --smoke
```

`doctor` should report `repaired runtime (... (nix))`. The link is also a
garbage-collection root. Remove it to stop using this runtime.

## Selecting a runtime

The CLI and the MCP server put a selected runtime's `bin/` first on `PATH` for
themselves and the sessions they create, so an MCP client needs no extra
configuration:

1. `AGENT_DESKTOP_RUNTIME=/prefix`, if set;
2. otherwise `$XDG_DATA_HOME/agent-desktop/runtime` (default
   `~/.local/share/agent-desktop/runtime`), if it has a `bin/` directory;
3. otherwise whatever is on `PATH` (the Ubuntu packages).

`doctor` reports the selection in its `runtime` check. Single tools can still be
overridden with `AGENT_DESKTOP_LABWC`, `AGENT_DESKTOP_GRIM` and similar variables.
The prebuilt repair from `scripts/build_xwayland_runtime.sh` can be selected the
same way: `AGENT_DESKTOP_RUNTIME=<output>/install`.

## Ubuntu 24.04 LTS

```sh
sh runtime/install-ubuntu.sh   # apt: labwc grim dbus-daemon xwayland + optional tools
uv run agent-desktop doctor --smoke
```

`doctor` should report every check `ok` (wlroots `0.17`). Stopped sessions,
including the one the smoke check creates, stay listed until `uv run
agent-desktop prune`.

Ubuntu 24.04 ships labwc 0.7.1 with wlroots 0.17. Its association code lacks
the same existing-buffer check, but CI has not observed the X11 mapping failure
there. CI runs 100 loaded Xwayland repetitions on stock Ubuntu packages, which
bounds the risk but does not prove it absent. If X11 windows fail to appear,
report it with the `doctor` output.

## Fedora and Arch

Not supported targets yet. On 2026-12-23 these packages were enough on clean Fedora 44,
Fedora 45 and Arch virtual machines, with SELinux enforcing on Fedora:

```sh
# Fedora
sudo dnf install labwc grim dbus-daemon xorg-x11-server-Xwayland \
  foot wayvnc tigervnc at-spi2-core
# Arch
sudo pacman -Syu --needed labwc grim dbus xorg-xwayland \
  foot wayvnc tigervnc at-spi2-core
```

Fedora 44's labwc 0.9.6 does not start without Xwayland, even if you use no X11
applications. On Fedora, `doctor` warns that X11 windows may stay unmapped with its
wlroots; native Wayland applications are not affected (see [the repair](README.md)).

## Firefox

`desktop_browser` needs a `firefox` on PATH; the runtime does not include one, and
everything else works without it. On Ubuntu, `apt install firefox` installs a launcher
for the Firefox snap, which opens no window in a private session. Use
[Mozilla's apt repository](https://support.mozilla.org/en-US/kb/install-firefox-linux)
instead:

```sh
sudo install -d -m 0755 /etc/apt/keyrings
curl -fsSL https://packages.mozilla.org/apt/repo-signing-key.gpg |
  sudo tee /etc/apt/keyrings/packages.mozilla.org.asc > /dev/null
echo "deb [signed-by=/etc/apt/keyrings/packages.mozilla.org.asc] https://packages.mozilla.org/apt mozilla main" |
  sudo tee /etc/apt/sources.list.d/mozilla.list
printf 'Package: *\nPin: origin packages.mozilla.org\nPin-Priority: 1000\n' |
  sudo tee /etc/apt/preferences.d/mozilla
sudo apt-get update && sudo apt-get install -y --allow-downgrades firefox
```

This replaces the launcher at `/usr/bin/firefox`. An installed Firefox snap and its
profile stay, but `firefox` then starts Mozilla's build, which has its own profile.

## What each tool is for

| Tool | Needed for |
| --- | --- |
| labwc, grim, dbus-daemon | Every session (required) |
| Xwayland | X11 applications; labwc 0.9 (Fedora 44) does not start without it |
| wayvnc + TigerVNC `vncviewer` | `view` (watch) and `take` (human takeover) |
| wl-clipboard | `wl-copy` and `wl-paste` in a session, and the tests; Agent Desktop itself does not use it |
| at-spi2-core | Semantic UI tools (`desktop_ui`, `desktop_ui_action`) |
| foot | A terminal for trying sessions by hand |

The full test suite also uses applications that are not part of the runtime.
Tests skip, with a reason, when one is missing. On Ubuntu: `sudo apt-get install
xterm zenity mousepad x11-utils wlr-randr` (and optionally Chromium, LibreOffice
Writer/Calc and kdialog). On Nix, the CI `nix` job shows the equivalent packages.
