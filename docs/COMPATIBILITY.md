# Tested configurations

Evidence through 2026-10-05. These are observations from particular revisions
and environments, not a support guarantee. CI containers do not establish desktop
installation support. See the [validation guide](VALIDATION.md) to reproduce
checks and the [development log](project/DEVELOPMENT_LOG.md) for later changes.

| Environment | Observation |
| --- | --- |
| NixOS / Hyprland 0.56.2, labwc 0.20.2 / wlroots 0.20.2 | Headless keyboard, mouse, screenshots, concurrent sessions, CLI lifecycle and stdio MCP transport passed locally |
| Same host, visible nested labwc | Round trips pass when the host keyboard is idle. Host keyboard input reaches the nested session whenever its window has host focus; three 2026-10-04 runs received an extra character decoded with the host keymap |
| Ubuntu 24.04 GitHub Actions runner, distribution runtime packages | Headless CLI tests passed in run 37159062985; real stdio MCP/image integration passed in run 37159264698 |
| Ubuntu 24.04 CI (labwc 0.7.1, foot 1.16.2, Xwayland 23.2.6, xterm 390, zenity 4.0.1, wayvnc 0.7.2) | Full headless suite including Xwayland and GTK dialogs, plus stress cycles. One intermittent focus-test failure in 7 runs (issue #17) |
| Ubuntu 24.04 desktop (GNOME Shell 46 on Wayland, QEMU/KVM VM, 2026-10-06; labwc 0.7.1, wlroots 0.17.1, wayvnc 0.7.2, TigerVNC 1.13.1, Xwayland 23.2.6) | Documented apt install; headless typing; visible mode as a nested window on the GNOME desktop (typing received exactly, closing ends the session); `view` and `take`/`release`; full suite with visible tests 116 OK, 9 skipped for applications not installed. Ubuntu's snap Firefox opened no window in a private session (not supported). `view` needs an X11 `DISPLAY` (Xwayland) |
| 0.2.0 from PyPI in clean QEMU/KVM cloud images without a desktop, 2026-12-23: Ubuntu 24.04.5 (labwc 0.7.1), Fedora 44 (labwc 0.9.6) and 45 (labwc 0.20.2), both with SELinux enforcing, and Arch (wlroots 0.20.3) | README steps, `doctor --smoke`, quick start, a terminal task through the CLI, a terminal and Firefox 162 through MCP, `claude mcp list`, uninstall. On Fedora 44 no session starts without Xwayland. `view`, `take`, visible mode and X11 applications were not tried |
| Fedora 44 container in CI (labwc 0.9.6, foot 1.27.0, Xwayland 24.1.13, xterm 411, zenity 4.2.2, wayvnc 0.9.1) | Full headless suite and stress cycles passed (run 37164358545) |
| Arch Linux container in CI (labwc 0.20.2, foot 1.28.0, Xwayland 24.1.13, xterm 411, zenity 4.2.2, wayvnc 0.10.2) | Full headless suite and stress cycles passed (run 37164358545) |
| NixOS, Claude Code 2.1.288 (claude-opus-5-5) over project `.mcp.json` | End-to-end Chromium task (read code from screenshot, type, drag, submit): 5/5 verified by harness; host active window and cursor unchanged in 4/4 recorded runs |
| NixOS / Hyprland, wayvnc 0.10.1 + TigerVNC 1.16.2 | Unix VNC handshake, ignored observer input, viewer disconnect survival and graphical observer window passed locally |
| NixOS / Chromium 153.0.8010.52, native Wayland, disposable profile | Local HTML form task passed with Unicode text, submitted-title verification, changed screenshot and no owned processes remaining; with `--password-store=basic` after the private-bus fix (3/3 runs, 23 owned processes including crashpad, portals and mako) |
| NixOS / Chromium 159.0.8154, file upload dialog, 2026-12-22 (#256) | With `xdg-desktop-portal` and its GTK backend: Return accepts a typed path. Without a portal (Chromium's own GTK 3 or GTK 4 dialog): Return is usually ignored, a pointer click on Open works. Plain GTK 3 dialogs and Firefox accept Return without a portal |
| NixOS, pointer fixture in foot and Chromium DOM pointer events | Absolute clicks repeat on the same cell; drag delivers press, held-button motion and release (pointer test 10/10 idle, 10/10 with 12 busy processes); Chromium drag 3/3 at the exact requested 427 px distance |
| NixOS, persistent virtual keyboard into foot | Typing immediately after the window becomes active, 300+ distinct CJK characters (keymap reset), repeats, Ctrl modifier and invalid-key rejection: 10/10 idle, 10/10 with 12 busy processes; no wtype installed |
| NixOS, Xwayland 24.1.13 + xterm 411 | X11 terminal receives `x11 café λ` and a mouse click: 10/10 idle, 10/10 with 12 busy processes |
| NixOS, zenity 4.2.2 (GTK) and kdialog 26.08.1 (Qt 6), each on native Wayland and X11 | Entry dialogs receive Unicode text and Return; exact stdout checked: 5/5 idle, 5/5 loaded |
| NixOS, Mousepad 0.7.0, native Wayland with `--disable-server` and session-private HOME/D-Bus | Open, edit, save and Save As with spaces/Unicode in paths; two simultaneous sessions retain distinct Unicode copy/paste contents: 5/5 repetitions of both tasks |
| NixOS, LibreOffice 26.8.0.3 with native Wayland/GTK3 and explicit per-session UserInstallation | Writer saves exact Unicode paragraphs to ODT; Calc saves SUM(B2:B3) with result 20 and preserved inputs to ODS. Both tasks pass locally, including 3/3 each with four busy CPU processes |
| Ubuntu 24.04 LibreOffice 24.2.7, Fedora 44 LibreOffice 26.2.6.3, Arch LibreOffice 26.8.0 (native Wayland/GTK3) | Writer and Calc saved-file verification passed in run 37206326007 after explicit Calc Name Box cell selection; rapid arrow targeting had failed on Fedora |
| NixOS, wlr-randr 0.5.0 on headless output | Mode change to 1024×768 updates coordinate bounds; scale 2 is rejected |
| NixOS, supervisor crash | SIGKILL of the worker: guardian stopped all processes including a token-less daemon, removed the runtime and marked the session failed. SIGKILL of worker and guardian: `destroy` recovered by token |
| NixOS, terminal fixture plus daemonizing child, repeated lifecycle | Final code: 20/20 create/type/destroy cycles with 12 busy CPU processes on 12 cores; 40/40 earlier branch cycles (20 idle, 20 loaded). No token, daemon or runtime leftovers |

Stock wlroots 0.20.2 and Fedora wlroots 0.19.3 have a reproduced intermittent X11 mapping failure
(Arch CI 37211305391 and Fedora CI 37214999497). A project-local wlroots repair passed 150 loaded
Xterm sessions on NixOS, including one buffer-before-association recovery.
Repaired Arch CI 37214448862 passed its full 33-test suite, 100 loaded Xterm
repetitions and lifecycle stress. Ubuntu/Fedora passed with stock packages in
the same run, but Fedora subsequently failed mapping on repetition five in
37214999497. Both private repair versions passed CI 37215643286: full suites, 100 loaded
Xterm repetitions each on Fedora and Arch, and lifecycle stress. Earlier
stock 0.19.3/0.20.2 passes do not establish reliable mapping. See [runtime repair](../runtime/README.md) and
the development log. Native Wayland comparison tasks remain independently valid.

The fixture is a native Wayland foot 1.28.0 terminal on the initial machine.
Headless rendering uses pixman, one output and scale 1. Tested text includes ASCII,
`café`, Greek lambda and 300 CJK ideographs. Typed text uses a generated per-character
keymap, so it is layout-independent; key chords use keysym names. Input methods (IME),
dead keys and applications that interpret physical layouts are not covered. On a Hyprland host,
shortcuts are placed for its configured layout (checked against nested Hyprland 0.57.1 on
Dvorak). A compositor nested in a private session is not detected and receives US positions.

The Mousepad file-dialog test waits 200 ms after requesting the location field
and 300 ms after typing a path, because GTK creates and validates these widgets
asynchronously. These fixture delays are not a readiness guarantee for arbitrary
applications or load. Window activation and successful input delivery alone do
not establish widget readiness. Clipboard coverage is application-to-application
within each session; clipboard APIs, images and retention after owner exit remain
untested.

Ubuntu CI skips visible testing because the runner has no physical Wayland host;
the GNOME VM check above ran it.
Do not infer general support for browsers beyond the one tested fixture, GTK/Qt
applications beyond simple dialogs, X11 applications beyond xterm and the dialogs,
or processes started by host services outside the session tree. Mousepad and
LibreOffice coverage is limited to the tasks recorded above. General applications
need explicit profile separation and task-specific outcome checks.
