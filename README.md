# Agent Desktop

Give your agent its own Linux desktop while you keep using your computer.

Agent Desktop runs persistent, separate graphical sessions controlled through a
CLI or a local MCP server. Agents can launch applications, inspect windows and
accessible UI elements, take screenshots, and send keyboard and pointer input.
You can watch a session or take control when a task needs human interaction.

**Experimental, Linux-first.** Headless sessions have been tested locally on
NixOS/Hyprland and in Ubuntu, Fedora and Arch CI environments. Those checks cover
specific tasks, not every application or desktop installation. See the
[compatibility matrix](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/COMPATIBILITY.md) for versions and known failures.

Applications run as your user with host filesystem and network access. Separate
display sockets, application profiles and input routing **do not provide a
security sandbox**. The optional host guard reduces accidental host changes.

## What it provides

- Persistent headless labwc sessions with private display sockets and D-Bus.
- Explicit session routing for window focus, screenshots, Unicode typing,
  key chords, clicks, dragging and scrolling.
- Screenshot observation tokens, waits and bounded action sequences to help
  detect changes before acting; verify outcomes after each action.
- Optional AT-SPI element inspection and semantic actions.
- A read-only observer, cooperative human takeover (with clipboard paste for
  passwords) and named login profiles that keep logins between sessions.
- Process supervision, cleanup, bounded screenshot retention and diagnostics.

The runtime uses existing Linux desktop infrastructure and works with existing
agents. It does not require a particular model or cloud service.

## Installation

Two parts are installed separately: the Python package, and the desktop runtime
(compositor and capture tools) that Python packages cannot supply.

You need `curl` and [uv](https://docs.astral.sh/uv/getting-started/installation/).
On a fresh Ubuntu, `sudo apt-get install curl` first. After installing uv, open
a new shell so that `~/.local/bin` is on your PATH.

**1. The package.** uv downloads a suitable Python (3.12 or newer) if you have none:

```sh
uv tool install agent-desktop
```

This puts `agent-desktop` and `agent-desktop-mcp` on your PATH. `uv tool upgrade
agent-desktop` installs a newer version.

**2. The runtime.** Two paths are supported and tested in CI; see
[runtime/INSTALL.md](https://github.com/FilipNowakowicz/agent-desktop/blob/main/runtime/INSTALL.md):

- **NixOS or any Linux with Nix.** This includes the X11 repair, and the CLI and MCP
  server use it automatically:

  ```sh
  nix build "github:FilipNowakowicz/agent-desktop/v0.2.0?dir=runtime/nix" \
    --out-link ~/.local/share/agent-desktop/runtime
  ```

  If Nix says that `nix-command` or `flakes` is disabled, add
  `--extra-experimental-features 'nix-command flakes'` after `nix`.

- **Ubuntu 24.04** (the script installs packages, with `sudo` unless you are root):

  ```sh
  curl -LO https://raw.githubusercontent.com/FilipNowakowicz/agent-desktop/v0.2.0/runtime/install-ubuntu.sh
  sh install-ubuntu.sh
  ```

Fedora and Arch are not supported targets yet, but their own packages work:

```sh
# Fedora
sudo dnf install labwc grim dbus-daemon xorg-x11-server-Xwayland \
  foot wayvnc tigervnc at-spi2-core
# Arch
sudo pacman -Syu --needed labwc grim dbus xorg-xwayland \
  foot wayvnc tigervnc at-spi2-core
```

**3. Firefox, for web pages** (optional). `desktop_browser` drives the Firefox on your
PATH, which the runtime does not include. Ubuntu's own `firefox` package is a snap and
does not work in a private session; install
[Mozilla's package](https://github.com/FilipNowakowicz/agent-desktop/blob/main/runtime/INSTALL.md#firefox) instead.
On Fedora and Arch, the distribution's `firefox` package works.

**4. Check it.** This creates, captures and destroys a test session, and names
anything missing from the runtime:

```sh
agent-desktop doctor --smoke
```

**5. Connect your agent.** For Claude Code:

```sh
claude mcp add --scope user agent-desktop -- agent-desktop-mcp
```

Then ask it, for example, to "open a terminal in a private desktop, run `uname -a`
and show me a screenshot".

Other MCP clients run `agent-desktop-mcp` over stdio; see
[integrations](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/INTEGRATIONS.md).

To work on the code instead, clone the repository, run
`uv sync --managed-python --locked`, and prefix commands with `uv run`.

On other distributions, install the same tools with the package manager. These are
names of tools; the packages are often called something else:

| Dependency | Purpose |
| --- | --- |
| `labwc`, `grim`, `dbus-daemon` | Required: compositor, screenshots, private session bus |
| `foot` | Terminal for the quick start and test fixtures |
| `Xwayland` | X11 application support. Optional, except that some versions of labwc (0.9 on Fedora 44) do not start without it |
| `wayvnc`, TigerVNC `vncviewer` | Optional observer and interactive takeover |
| `at-spi2-core` | Optional semantic UI access; coverage depends on the application |
| Firefox, not as a snap | Optional web page access with `desktop_browser` |

Package names and versions differ between distributions. Run
`agent-desktop doctor --smoke` before creating a session.

Stock wlroots 0.19.3 and 0.20.2 have a reproduced intermittent X11 mapping failure.
wlroots 0.20.3 has the fix. See the optional [project-local runtime repair](https://github.com/FilipNowakowicz/agent-desktop/blob/main/runtime/README.md) when using
those versions. A passing smoke check does not establish sustained reliability.

Runtime paths can be set with `--labwc`, `--grim` or corresponding
`AGENT_DESKTOP_*` environment variables. See the [user guide](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/USAGE.md).

## Quick start

`create` returns JSON containing a
session identifier; replace `SESSION` below with that value. Replace `WINDOW_ID`
with an identifier returned by `windows`.

```sh
agent-desktop create --guard-host
agent-desktop launch SESSION -- foot --config=/dev/null
agent-desktop windows SESSION
agent-desktop focus SESSION WINDOW_ID
agent-desktop screenshot SESSION
agent-desktop type SESSION 'hello café λ'
agent-desktop screenshot SESSION
agent-desktop destroy SESSION
```

Headless mode is the default and opens no host window. Sessions persist when a
CLI or MCP client exits; destroy them explicitly. The example types into the
terminal without pressing Return.

Applications get a private home directory, so `~` in that terminal is not your own
home, and `destroy` deletes it. Save files you want to keep under an absolute path, such
as `/home/you/report.txt`, or create the session with `--profile NAME`, which keeps its
home for later sessions.

For guarded input, pass the screenshot's
`observation` token with `--observation`; its limits are explained in the
[user guide](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/USAGE.md).

Watch an existing headless session with `agent-desktop view SESSION`.
Use `take SESSION` for an interactive handoff. `create --mode visible` instead
opens a nested Wayland window: while focused it also receives your physical
keyboard input, and closing it ends the session.

## Uninstall

Destroy running sessions first: they keep running without the package.

```sh
agent-desktop list
agent-desktop destroy SESSION                  # for each one that is "ready"
claude mcp remove --scope user agent-desktop   # if you added it to Claude Code
uv tool uninstall agent-desktop
```

Logs, screenshots and named profiles, with their saved logins, stay in
`~/.local/state/agent-desktop`; delete that directory to remove them. A Nix runtime is
the link `~/.local/share/agent-desktop/runtime`. Packages installed for the runtime stay
until you remove them with the package manager.

## Use it from an agent

Any client that supports local stdio MCP servers can use the desktop. Point
the client at the server:

```json
{
  "mcpServers": {
    "agent-desktop": {
      "command": "agent-desktop-mcp"
    }
  }
}
```

A client started from the desktop menu may not have `~/.local/bin` on its PATH. If it
cannot find the server, use the absolute path that `command -v agent-desktop-mcp` prints.

The server tells the agent the screenshot → act → verify loop and how to ask a
person for help (logins, 2FA, CAPTCHAs). This repository's `.mcp.json` already
declares the server for clients that read project configuration, such as Claude
Code. See [integrations](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/INTEGRATIONS.md).

## How it differs

- **Your machine, no VM or container.** Each session is a separate headless
  labwc compositor on the host. A session starts in well under a second, and
  applications use your installed software. Other tools run a desktop in Docker or a VM, which isolates better but
  costs setup and resources.
- **Your own desktop stays yours.** Agent input goes to the agent's session
  only, never to your physical screen, unless you approve a host session for a
  task; that access is explicit and expires.
- **Built-in handoff.** An agent can request a person; `take` opens the session
  in a viewer, with your keyboard layout, and closing it hands control back.

It is not a security boundary: applications run as your user (see above).

## Documentation

| Guide | Contents |
| --- | --- |
| [Architecture](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/ARCHITECTURE.md) | Components, how a request reaches a session, where state lives and what is experimental |
| [Desktop user guide](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/USAGE.md) | Input, coordinates, waits, UI access, profiles, handoff, cleanup and limits |
| [Integrations](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/INTEGRATIONS.md) | Local MCP configuration and the existing end-to-end client harness |
| [Test a desktop app](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/APP_TESTING.md) | Check one behaviour of an application with an agent, or with a script in CI |
| [Compatibility](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/COMPATIBILITY.md) | Tested environments, application coverage and known failures |
| [Validation](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/VALIDATION.md) | Checks, lifecycle experiments and application smoke tests |
| [Benchmarks](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/BENCHMARK.md) | Task definitions, recorded results and comparison limits |
| [Evaluation](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/EVALUATION.md) | How often an agent completed three workflows on v0.1.1, also when the application was killed |
| [Use cases](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/USE_CASES.md) | How agents actually use Agent Desktop, from dated field reports: shell testing, background web work with the person's logins, their own accounts, research reading, file collection, native apps, the real screen |
| [Contributing](https://github.com/FilipNowakowicz/agent-desktop/blob/main/CONTRIBUTING.md) / [security](https://github.com/FilipNowakowicz/agent-desktop/blob/main/SECURITY.md) | Development workflow, testing boundaries and reporting vulnerabilities |
| [Start here](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/project/START_HERE.md) | Contributor orientation and continuation workflow |
| [Project plan](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/project/PROJECT_PLAN.md) / [development log](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/project/DEVELOPMENT_LOG.md) | Direction, stage status and dated evidence |

The [research index](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/research/README.md), [research notes](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/project/RESEARCH_FINDINGS.md) and dated reviews are historical context. The project plan records the chosen direction.

## Project status

The daily-use alpha gates closed on 2026-10-08: two supported installations, a
20-task pilot at 20/20 on the fixed build, and a real login handoff that
persisted across sessions. Current benchmarks do not establish a general
reliability or performance advantage over other runtimes. The X11 mapping
failure is fixed by a local wlroots patch; the upstream proposal,
[wlroots!5477](https://gitlab.freedesktop.org/wlroots/wlroots/-/merge_requests/5477),
was closed unmerged, and wlroots 0.20.3 has an equivalent fix.

## Research

Two experimental features are off by default:

- **[Effect ledger](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/research/2026-10-08-effect-ledger.md)**
  (`AGENT_DESKTOP_EFFECTS=1`): each action reports which files, windows and
  processes it changed, including document cells. In an A/B test with Claude
  Code it cut input tokens by 25% with equal success.
- **[Effect atlas](https://github.com/FilipNowakowicz/agent-desktop/blob/main/docs/research/2026-10-09-effect-atlas.md)**
  (`AGENT_DESKTOP_ATLAS`): the runtime clicks each setting of an application in
  throwaway sessions and learns, without a model, which configuration key it
  changes, then verifies each result. Agents can apply a verified setting
  directly; three of four settings tasks went from 10–13 steps to 3–4. It also
  found a [Geany bug](https://github.com/geany/geany/issues/4677).

Both are research results on a few applications, not supported features yet.

## License

Licensed under the [MIT License](https://github.com/FilipNowakowicz/agent-desktop/blob/main/LICENSE).
