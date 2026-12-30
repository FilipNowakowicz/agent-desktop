# Changelog

Versions follow [semantic versioning](https://semver.org/). Before 1.0, a minor
version may change commands, tool arguments or replies.

## 0.2.4 - 2026-12-30

- **Changed:** `desktop_browser` reports a page's `alert`, `confirm`, `prompt` and "leave this
  page?" dialogs in `dialogs`. Firefox dismissed them silently before, so a click on "Delete"
  looked delivered and did nothing. `dialog="accept"` accepts them for one action.
- **Added:** `AGENT_DESKTOP_HOST_APPROVAL=client-takeover`, for a client whose own prompt
  says that allowing ends another agent's session: no notification follows then either.
- **Added:** events of a host session carry `client_pids`, `reason`, `expires_at`,
  `stop_command` and `continue_command`, so a desktop shell can show which chat has the
  screen. `host continue` keeps a click on such a shell's controls from pausing the agent.
- **Fixed:** a virtual machine in a viewer got typed shifted characters without their Shift
  (`:` as `;`), and shortcuts from a Hyprland host with another layout as other keys
  (`ctrl+c` as Tab on Dvorak). `type` now warns about characters a US keyboard lacks there.
- **Fixed:** `download` could return another file, also under the name in `to_file`, when an
  earlier download that had run out of time finished before the new one began. A file that a
  page makes itself (a blob) was compared with the page's length and could count as cut off.
- **Changed:** a `wait` or `expect` that can never work, such as `seconds` above 30, is
  refused before a run's first step, not when its turn comes.
- **Security:** `desktop_browser` replies showed some credentials that they hide elsewhere: in
  `NAME=value` text, in the path of a URL and in the `href` of `find` items.
- **Changed:** a `screenshot` step with a region waits only for that region to be still.
- **Fixed:** when two sessions were started on one profile at the same moment, the refused one
  was recorded as its last session. The in-use message then named it, and after a crash of the
  other one its applications could be left running on the profile.
- **Changed:** clearer refusals for an unknown window id, and for input sent without a token
  after the person used the computer.
- **Fixed:** on a host session, refused requests from a client that was not approved prolonged
  the controller lease of the one they named.
- **Fixed:** `desktop_browser` `select` reported an option that does not exist, and an element
  that is no `<select>`, as uncertain input. Both are now plain refusals: nothing changed.
- **Fixed:** `scripts/build_xwayland_runtime.sh` stopped at the checksum, because GitLab now packs
  the wlroots source differently. It downloads the published release file instead.

## 0.2.3 - 2026-12-23

- **Security:** a name that is no key, such as a password sent to `desktop_key` by mistake,
  was kept in the session's private trace, job records and errors until `prune`. It is no
  longer recorded or repeated, and a job (`operation start`) that names such a key in any
  step is refused before it runs. Traces written before stay as they are: run `prune`.
- **Security:** `import-cookies` between Firefox versions that store expiry differently
  (seconds or milliseconds) could write it 1000 times too large, so a 24-hour login would
  not expire on time. Import the site again to correct a profile.
- **Fixed:** a host session lasted longer than approved if the computer's clock was set
  back.
- **Fixed:** `download` reported a file that was cut off as complete when the server used
  HTTP/1.0. It now fails, or adds `completeness` to the receipt when the server gave no
  length.
- **Fixed:** on pages that scroll smoothly, a `desktop_browser` click right after typing
  could miss, with the reply saying it was delivered. It now waits until the element stays
  in place.
- **Fixed:** opening a profile while another session was still starting on it could stop
  that session. The later one is now refused, as when the profile is in use.
- **Fixed:** `wait` with `file="~/..."` never found the file in a session with a profile.
- **Fixed:** after a page failed to load, `desktop_browser` `start` and `wait` ran to their
  timeouts and `text` returned an empty string, without saying so. They and `find` now reply
  `load_failed` with Firefox's reason, and `open` fails with it instead of calling the
  delivery uncertain.
- **Documentation:** how to work with a virtual machine in a viewer.

## 0.2.2 - 2026-12-23

- **Fixed:** `to_file` could lose an existing file, or leave part of one, when the disk
  filled up during a `download` or a `send` with `overwrite`; a file that appeared
  meanwhile was replaced without `overwrite`. The old file now stays until the new one is
  complete.
- **Fixed:** `delete-profile`, `forget-site` and `import-cookies` left the applications of
  a crashed session running, and its Firefox could bring back a deleted profile or login.
  They now stop those applications first.
- **Fixed:** on a full disk, returning control to the agent ended the session, and a take
  could leave control with a person who had no viewer.
- **Fixed:** taking control waited for a running `download`, up to 10 minutes.
- **Fixed:** a request longer than the controller lease (60 s) let a second client take
  control before the first was done.

## 0.2.1 - 2026-12-23

- **Changed:** `desktop_status` without a session lists only the 10 newest sessions that
  have ended, with the number left out in `older_ended_sessions`. Sessions that have not
  ended are all listed, and `agent-desktop list` still shows every record.
- **Fixed:** on pages that scroll smoothly, `desktop_browser` refused to click or fill
  elements outside the visible part as `off-screen`.
- **Fixed:** a `desktop_browser` click or fill could press a dialog that opened just as the
  click was sent, for example its "Sign out" instead of the button below. Such a click
  is now stopped before the page receives it and refused with `covered:`.
- **Fixed:** `destroy` could fail with "Session unavailable" when the session's processes
  had just been killed and were still exiting. It now waits for them and cleans up.
- **Fixed:** Alt and a letter opened the File menu instead of the right one in GTK 3
  applications, if the pointer had not been moved in the session.
- **Added:** `desktop_windows` and `agent-desktop windows` list launched applications
  that have ended, with exit code, in `exited_applications`: failures always, normal
  ends for one minute.
- A failed `element` wait or `expect` says when the words are in an element's text or
  value instead of its name, or the reverse for `text`, and which argument to use.
- `desktop_browser` says when its Firefox has ended, with the exit code, instead of only
  that none is running.
- **Fixed:** when Firefox needed more than 30 s to start, the next `desktop_browser` action
  said that none was running, and another `start` launched a second one. Both now wait
  for the one that is starting.

## 0.2.0 - 2026-12-22

The first version on [PyPI](https://pypi.org/project/agent-desktop/). To move there from
an earlier install, run `uv tool install agent-desktop`; later, `uv tool upgrade
agent-desktop`. If you let agents ask for your own screen, read the changes to `host
start` and `host approve`.

- **Added:** `count: 2` on a click is a double click, in `desktop_click`, `click` steps
  in `desktop_actions` and `agent-desktop click --count 2`.
- **Added:** a `screenshot` step in `desktop_actions` and `agent-desktop actions`, up to
  4 per call, so one call can show the screens on the way and not only the last. They
  are returned in step order, also when a later step fails. Only the last screen has an
  observation token.
- **Security:** approval to use your own screen is now for one agent. Before, any
  other local client that asked, or that named the running session, could use it
  without a prompt. A second agent's request now has its own prompt, which says that
  allowing ends the running session; declining leaves it running. This does not stop
  programs that run as your user from approving requests themselves.
- **Changed:** `host start` and `host request` print `host_key`. Commands that use that
  session need it in `AGENT_DESKTOP_HOST_KEY`. An agent no longer picks up a session
  from `host start`: it asks, and you approve.
- **Changed:** `host approve` with no waiting request is refused instead of starting a
  session. `host status` shows the waiting request.
- A host session in the middle of a long request still counts as the running one.
  Before, a second could start beside it.
- An approval given at the moment the request was being written is no longer lost, and
  another client's request can no longer take its place at that moment.
- With `AGENT_DESKTOP_HOST_APPROVAL=client`, a request made while another client's
  session runs also shows the normal prompt.

## 0.1.2 - 2026-12-22

Security and reliability fixes. Update if you let agents ask for your own screen.

- **Security:** an agent could change the buttons and text of the notification that
  asks for your screen through its reason, for example so that "Decline" allowed the
  session. The reason is now shown as one line of plain, quoted text. Affects 0.1.0
  and 0.1.1 where `notify-send` shows the request.
- **Security:** a waiting request for your screen can no longer be replaced by a
  different one. `agent-desktop host approve` prints the reason and minutes it
  allowed, and `--minutes` now replaces the time the agent asked for.
- Long typing on your own screen stops when the session ends, its time runs out,
  another window takes the focus or you use the computer. The last needs
  ext-idle-notify version 2 in your compositor.
- `send` reports a value it could not write completely, and describes a value under
  16 bytes only by its size.
- The action trace no longer records page text from browser errors or characters
  typed with shift.
- Every level of the state directory is private to your user.
- `desktop_wait` names launched applications that have exited when no window matched.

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
