# How Agent Desktop is actually used

This is a list of real uses by the maintainer's own agents (Claude Code and Codex), not
planned features. Each use comes from a dated [field report](trials/), reconstructed
from transcripts. Nobody asked the agents to report, so the list shows what people delegate
in practice and how agents chose to do it. Benchmarks and scripted experiments are listed
in [BENCHMARK.md](BENCHMARK.md) instead.

The list is kept with the [usage review workflow](project/USAGE_REVIEW.md); each new
field report updates the table and the coverage below. Private details
(accounts, course names, file names, cookie values) are never recorded here.

## Use cases

| Use case | What agents do | Main tools | How well it works | Reports |
| --- | --- | --- | --- | --- |
| **Testing desktop software in throwaway desktops** | Run a bar, launcher, nested Hyprland or Quickshell build in a guarded private desktop, drive it, read its state, screenshot, destroy. Also used to compare themes and try terminal settings before enabling them | `create` (`guard_host`), `launch`, `screenshot`, `key`, `destroy` | Reliable. GPU sessions fail first on NixOS until Mesa is set up | [10-05](trials/2026-10-05-desktop-shell.md), [11-07](trials/2026-11-07-hyprland-overhaul.md), [11-08](trials/2026-11-08-gcp-tailscale-setup.md), [11-19](trials/2026-11-19-coursework-and-shell-tests.md), [12-17](trials/2026-12-17-mail-dashboards-and-consoles.md), [12-23](trials/2026-12-23-app-tests-and-account-pages.md) |
| **Web consoles with the person's logins, in the background** | Import the person's Firefox cookies into a named profile, then do account setup in cloud and VPN consoles (projects, billing alerts, auth keys, OAuth clients, DNS) without their screen | `import-cookies` (CLI), `desktop_browser`, `send` for secrets | Works; agents now run the import themselves when the person agrees. A lost BiDi connection leaves the browser unusable until the session is recreated, and forms inside iframes need coordinates. A login that asks for approval on the phone works: the agent waits for the page to move on | [11-08](trials/2026-11-08-gcp-tailscale-setup.md), [11-20](trials/2026-11-20-vpn-token-and-quota-check.md), [12-17](trials/2026-12-17-mail-dashboards-and-consoles.md), [12-23](trials/2026-12-23-app-tests-and-account-pages.md), [12-23 evening](trials/2026-12-23-virtual-machines-and-a-console-login.md) |
| **Collecting files from signed-in sites** | List a learning platform's courses through its API in the browser, download PDFs, captions and recordings, verify them and file them in a project | `desktop_browser` (`open`, `wait`, `send`), shell | Reliable for captions and API listings: `download` returns a receipt and `save` takes large text, so a lecture fetch takes 5 calls. Videos and long downloads use exported cookies, now an accepted route for long jobs | [11-12](trials/2026-11-12-canvas-materials-crawl.md), [11-19](trials/2026-11-19-coursework-and-shell-tests.md), [11-25](trials/2026-11-25-exchange-research-and-lecture-fetch.md), [12-17](trials/2026-12-17-mail-dashboards-and-consoles.md), [12-23](trials/2026-12-23-app-tests-and-account-pages.md) |
| **The person's own financial accounts** | Read account settings and fee plans at a betting exchange, switch a plan when asked, add free data to the account after checking the total, export cookies for a shell downloader | `import-cookies` (CLI), `desktop_browser` (`find`, `click`, `save`, `send`) | Works through imported logins. Login handoffs lost the login when control came back | [11-25](trials/2026-11-25-exchange-research-and-lecture-fetch.md) |
| **Reading public sources for research** | Subagents read regulator handbooks, fee pages, a public register and a long fund prospectus, save the text and cite it | `desktop_browser` (`open`, `save`, `wait`), shell `grep` | Works. Bot-check pages stop agents, and PDFs the browser displays can't be downloaded | [11-25](trials/2026-11-25-exchange-research-and-lecture-fetch.md), [12-23](trials/2026-12-23-app-tests-and-account-pages.md) |
| **Driving a native app on the person's own data** | Open the person's Anki profile in a private desktop, change settings, check decks, test card delivery, quit cleanly | `launch`, `click`, `scroll`, `key`, `screenshot` | Works by coordinates. The accessibility tools were not used | [11-19](trials/2026-11-19-coursework-and-shell-tests.md) |
| **Acting on the person's real screen** | With approval, install a userscript in their Firefox, demo a new shell live, check host-session features, fill in forms for a guided transfer whose last step the person does | `desktop_request_host`, `screenshot`, `click`, `type` | Works. Input pauses while the person types, and stale observations stop clicks after their own input. Their Firefox can't be driven through the DOM, so sign-ups and forms go by coordinates. A keyboard extension in that Firefox took the agent's find shortcut and typed letters as its commands | [10-09](trials/2026-10-09-host-browser-task.md), [11-07](trials/2026-11-07-hyprland-overhaul.md), [11-19](trials/2026-11-19-coursework-and-shell-tests.md), [12-17](trials/2026-12-17-mail-dashboards-and-consoles.md), [12-23](trials/2026-12-23-app-tests-and-account-pages.md), [12-23 evening](trials/2026-12-23-virtual-machines-and-a-console-login.md), [12-25](trials/2026-12-25-a-transfer-across-two-windows.md) |
| **Reviewing design mock-ups** | Open an HTML design study in a private Firefox, click through the options, screenshot each | `desktop_browser`, `screenshot` | Reliable, about a minute each | [11-07](trials/2026-11-07-hyprland-overhaul.md) |
| **Reading and filtering the person's own mail** | When a mail provider's connector is blocked, import the webmail login, search, save result lists in scrolled sections, and add or remove forwarding rules and filters | `import-cookies` (CLI), `desktop_browser` (`fill`, `save`), `desktop_actions` (`scroll`) | Works. Virtual lists need scroll-and-save rounds, and some dialogs fall back to coordinates | [12-17](trials/2026-12-17-mail-dashboards-and-consoles.md) |
| **Previewing a dashboard during design** | Open a local HTML dashboard in a private Firefox after each change, hover, drag and screenshot the parts the person asked about | `desktop_browser` (`start`, `open`), `desktop_actions` (`move`, `drag`, `screenshot=true`) | Reliable, 4 to 12 calls per round. A fresh session each round | [12-17](trials/2026-12-17-mail-dashboards-and-consoles.md), [12-23](trials/2026-12-23-app-tests-and-account-pages.md) |
| **Operating virtual machines through a viewer** | Open the consoles of local virtual machines in a private desktop, run commands and updates in them, then open one on the person's screen for their own step, or work across it and their browser there | `launch`, `desktop_actions` (`click`, `type`), `screenshot`, hypervisor CLI | Works, but slowly: the machine is one window, so no controls, no conditions to wait for, and window shortcuts reach the viewer. Agents move to the hypervisor's own keys and screenshots. Until 0.2.3 shifted characters, and shortcuts from a non-US host, arrived as other keys | [12-23 evening](trials/2026-12-23-virtual-machines-and-a-console-login.md), [12-25](trials/2026-12-25-a-transfer-across-two-windows.md) |
| **Checking a desktop application for a bug (structured trial)** | Start one version of an application, try the reported behaviour by keyboard or mouse, say whether it works | `launch`, `desktop_actions` with `screenshot` steps, `desktop_ui` | 6 of 6 verdicts right, 10 to 36 turns each. See [APP_TESTING.md](APP_TESTING.md) | [12-23](trials/2026-12-23-app-tests-and-account-pages.md) |
| **Office and research tasks (structured pilot)** | Research in a browser, a GUI setting verified on disk, data entry in LibreOffice Calc | all input tools | 37 of 40 sessions passed. Calc was the weak point | [pilot](trials/pilot.md) |

## Coverage

| Period | Report |
| --- | --- |
| 2026-10-05 to 10-06 | [Pilot diary](trials/pilot.md), [desktop shell trial](trials/2026-10-05-desktop-shell.md) |
| 2026-10-09 | [Host browser trial](trials/2026-10-09-host-browser-task.md) |
| 2026-11-06 to 11-07 | [Hyprland field report](trials/2026-11-07-hyprland-overhaul.md) |
| 2026-11-08 to 11-09 | [Cloud setup field report](trials/2026-11-08-gcp-tailscale-setup.md) |
| 2026-11-12 (Codex) | [Canvas collection report](trials/2026-11-12-canvas-materials-crawl.md) |
| 2026-11-10 to 11-18 | [Coursework and shell-testing report](trials/2026-11-19-coursework-and-shell-tests.md) |
| 2026-11-19 to 11-20 | [VPN token and quota check report](trials/2026-11-20-vpn-token-and-quota-check.md) |
| 2026-11-21 to 11-25 | [Exchange research and lecture fetch report](trials/2026-11-25-exchange-research-and-lecture-fetch.md) |
| 2026-11-25 to 12-17 | [Mail, dashboard previews and web consoles report](trials/2026-12-17-mail-dashboards-and-consoles.md) |
| 2026-12-17 to 12-23 | [App tests, account pages and public pages report](trials/2026-12-23-app-tests-and-account-pages.md) |
| 2026-12-23, 07:19 to 16:49 UTC | [Virtual machines and a console login report](trials/2026-12-23-virtual-machines-and-a-console-login.md) |
| 2026-12-23, 16:49 UTC to 12-25, 14:55 UTC | [A transfer across two windows report](trials/2026-12-25-a-transfer-across-two-windows.md) |

Reviewed through: **2026-12-25**, 14:55 UTC. The next review starts from this date and
skips the calls before that time.

Use between 10-10 and 11-05 was never reviewed, and its transcripts have expired.
