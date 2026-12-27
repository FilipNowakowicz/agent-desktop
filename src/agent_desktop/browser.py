"""Drive Firefox in a private session through WebDriver BiDi.

Firefox started with --remote-debugging-port exposes the W3C BiDi protocol on
localhost. Pages are read and changed through the DOM and trusted input events,
so no screenshot or coordinates are needed. The session worker owns the
connection, so leases and a person's control apply as for any input.
"""

import json
import re
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from websockets.sync.client import connect

from .secret_text import hide, hide_fields, hide_url, shorten

# Text found by `find` is bounded so a page cannot flood the reply. The page
# returns more (READ) than an item keeps, so a secret the cut would split is
# recognised whole before it is hidden.
MAX_ITEMS = 30
MAX_TEXT = 8000
READ = 400
CTRL = ""

# Frames searched in one tab, the tab's own document included. Ad-heavy pages
# can hold dozens; the ones past this are left out and the reply says so.
MAX_FRAMES = 20
TOP = "top"

# Where the documentation says how to install a Firefox that works.
FIREFOX_GUIDE = (
    "https://github.com/FilipNowakowicz/agent-desktop/blob/main/"
    "runtime/INSTALL.md#firefox"
)


def snap_launcher(executable):
    """Whether this `firefox` starts the snap, as Ubuntu's own package does.

    That package is a small script that runs /snap/bin/firefox. The snap opens
    no window in a private session (docs/COMPATIBILITY.md).
    """
    path = Path(executable)
    if path.is_relative_to("/snap"):
        return True
    try:
        with path.open("rb") as stream:
            start = stream.read(8192)
    except OSError:
        return False
    return start.startswith(b"#!") and b"/snap/bin/firefox" in start


# Runs in a document: each <iframe>/<frame> element, its window (which BiDi
# serialises as the frame's browsing context id) and whether it is shown.
FRAME_LIST = """() => [...document.querySelectorAll("iframe,frame")].map((f) => {
  const s = getComputedStyle(f);
  const r = f.getBoundingClientRect();
  return [f, f.contentWindow, r.width > 0 && r.height > 0 &&
    s.visibility !== "hidden" && s.display !== "none"];
})"""

# Runs in the page: elements matching a CSS selector or a visible text, label,
# placeholder or value. With pick, the one match itself (or null); otherwise
# up to MAX_ITEMS described as JSON, without password values. Browser.find
# then hides text, labels, values and links that look like credentials.
FIND = """
(selector, text, exact, pick, within) => {
  const visible = (e) => {
    const s = getComputedStyle(e);
    return e.getClientRects().length > 0 && s.visibility !== "hidden" &&
      s.display !== "none";
  };
  const fold = (v) => (v || "").replace(/\\s+/g, " ").trim();
  const label = (e) => {
    const parts = [e.getAttribute("aria-label"), e.getAttribute("placeholder"),
      e.getAttribute("title"), e.getAttribute("alt")];
    if (e.labels) for (const l of e.labels) parts.push(l.innerText);
    return fold(parts.filter(Boolean).join(" "));
  };
  const own = (e) => fold(e.innerText !== undefined ? e.innerText : e.textContent);
  let found;
  const wanted = fold(text);
  const matches = (e) => {
    const values = [own(e), label(e)];
    if (e.type === "submit" || e.type === "button") values.push(fold(e.value));
    return values.some((v) => exact ? v === wanted : v.includes(wanted));
  };
  if (selector) {
    found = [...document.querySelectorAll(selector)];
    // With text too, the selector's matches whose text or label holds it.
    if (text) found = found.filter(matches);
  } else {
    const candidates = document.querySelectorAll(
      "a,button,input,select,textarea,label,summary,option,[role],[onclick]," +
      "[contenteditable=''],[contenteditable=true],h1,h2,h3,h4,li,td,th,p,span,div");
    found = [...candidates].filter(matches);
    // The innermost elements: a button rather than every div around it.
    found = found.filter((e) => !found.some((o) => o !== e && e.contains(o)));
  }
  found = found.filter(visible);
  if (within) {
    // Containers (row, list item, form, dialog...) of the innermost visible
    // elements whose text includes `within`; targets must lie inside one.
    const w = fold(within);
    // Before a page has a body, nothing is inside a scope yet.
    const root = document.body || document.documentElement;
    let holders = (root ? [...root.querySelectorAll("*")] : []).filter(
      (e) => visible(e) && own(e).includes(w));
    holders = holders.filter((e) => !holders.some((o) => o !== e && e.contains(o)));
    const scopes = holders.map((e) => e.closest(
      "tr,li,form,fieldset,section,article,dialog,[role=row],[role=dialog]," +
      "[role=listitem],[role=group]") || e.parentElement);
    found = found.filter((e) => scopes.some((c) => c && c.contains(e)));
  }
  if (pick) return found.length === 1 ? found[0] : null;
  // A CSS selector that matches only this element now: its id if unique,
  // else a short child path from the nearest ancestor with a unique id.
  const unique = (q) => { try { return document.querySelectorAll(q).length === 1; }
    catch (_) { return false; } };
  const css = (e) => {
    const byId = (n) => n.id && unique("#" + CSS.escape(n.id)) ? "#" + CSS.escape(n.id) : null;
    if (byId(e)) return byId(e);
    const parts = [];
    let n = e;
    while (n && n.parentElement && n !== document.body && parts.length < 8) {
      const id = byId(n);
      if (id) { parts.unshift(id); break; }
      let part = n.tagName.toLowerCase();
      const same = [...n.parentElement.children].filter((c) => c.tagName === n.tagName);
      if (same.length > 1) part += ":nth-of-type(" + (same.indexOf(n) + 1) + ")";
      parts.unshift(part);
      n = n.parentElement;
    }
    if (n === document.body) parts.unshift("body");
    const q = parts.join(" > ");
    return q.length <= 300 && unique(q) ? q : null;
  };
  const describe = (e) => {
    const d = {tag: e.tagName.toLowerCase()};
    for (const k of ["id", "name", "type", "role", "href"]) {
      const v = e.getAttribute(k);
      if (v) d[k] = v.slice(0, k === "href" ? READ : 200);
    }
    const classes = [...e.classList].slice(0, 4).join(" ");
    if (classes) d.class = classes.slice(0, 120);
    const q = css(e); if (q) d.selector = q;
    const t = own(e); if (t) d.text = t.slice(0, READ);
    const l = label(e); if (l) d.label = l.slice(0, READ);
    if ("value" in e && e.type !== "password" && e.tagName !== "BUTTON")
      d.value = String(e.value).slice(0, READ);
    if (e.disabled) d.disabled = true;
    if (e.checked) d.checked = true;
    if (e.tagName === "SELECT")
      d.options = [...e.options].slice(0, 30).map((o) => fold(o.text));
    return d;
  };
  return JSON.stringify({count: found.length,
    items: found.slice(0, MAX_ITEMS).map(describe)});
}
""".replace("MAX_ITEMS", str(MAX_ITEMS)).replace("READ", str(READ))


# Bot-check interstitials ("Just a moment..." and similar). The detector is
# deliberately small and conservative; it only reports, it never tries to solve
# or bypass anything. A page is flagged when
#  - its title starts with CHALLENGE_TITLE, or
#  - it has a challenge-page element (an id Cloudflare's interstitial uses), or
#  - its whole visible text is short (CHALLENGE_SHORT characters or fewer) and
#    holds one of CHALLENGE_PHRASES.
# A long article that quotes "just a moment" is not flagged; a login form with a
# Turnstile widget is not either (the widget's iframe is not a marker).
CHALLENGE_TITLE = "just a moment"
CHALLENGE_PHRASES = (
    "performing security verification",
    "checking your browser before",
    "verify you are human",
    "verifying you are human",
)
CHALLENGE_IDS = (
    "challenge-form",
    "challenge-running",
    "challenge-stage",
    "cf-challenge-running",
)
CHALLENGE_SHORT = 800
CHALLENGE_HINT = (
    "This looks like a bot-check page. Wait a few seconds (wait with no "
    "arguments) for it to clear; if it persists, hand off with "
    "desktop_request_human (the person solves it) or use the person's own "
    "Firefox via desktop_request_host. Do not try to solve or bypass it."
)

# Runs in the page: what challenge_reason needs.
CHALLENGE_PROBE = """() => JSON.stringify({
  title: document.title,
  text: (document.body ? document.body.innerText : "").slice(0, 2000),
  ids: IDS.filter((i) => document.getElementById(i)),
})""".replace("IDS", json.dumps(list(CHALLENGE_IDS)))


def challenge_reason(title, text, ids):
    """Why the page looks like a bot-check interstitial, or None."""
    if (title or "").strip().lower().startswith(CHALLENGE_TITLE):
        return f"title {title.strip()!r}"
    if ids:
        return f"challenge element #{ids[0]}"
    folded = " ".join((text or "").split())
    if len(folded) <= CHALLENGE_SHORT:
        lowered = folded.lower()
        for phrase in CHALLENGE_PHRASES:
            if phrase in lowered:
                return f"text {phrase!r}"
    return None


class BrowserError(RuntimeError):
    pass


class PageNotLoaded(BrowserError):
    """A navigation ended on Firefox's own error page."""


class ClickStopped(BrowserError):
    """The click reached something else first, and the page never received it."""


class Interrupted(RuntimeError):
    """A command was sent, then its wait for a reply was given up."""


# What a click at the element's centre would hit, if not the element itself,
# as JSON {x, y, cover}: the point in this document's viewport, and cover null
# when the element, or a label for it or the control it labels, is on top.
# Otherwise cover describes what is (the dialog that holds what was hit, else
# the hit element) with its role, label and the start of its text, and another
# open dialog on the page (an overlay is often its backdrop). With fx and fy,
# e is the <iframe> holding the target and the point is (fx, fy) in its
# viewport: whatever in this document lies over the frame there covers it.
UNCOVERED = """(e, fx, fy) => {
  let x, y;
  if (fx === null) {
    e.scrollIntoView({block: "center", inline: "center", behavior: "instant"});
    const rect = [...e.getClientRects()].find((r) => r.width && r.height);
    if (!rect) return null;
    x = (Math.max(rect.left, 0) + Math.min(rect.right, innerWidth)) / 2;
    y = (Math.max(rect.top, 0) + Math.min(rect.bottom, innerHeight)) / 2;
  } else {
    // e is a frame element and (fx, fy) a point in the frame's viewport.
    const at = () => {
      const r = e.getBoundingClientRect(), s = getComputedStyle(e);
      x = r.left + e.clientLeft + parseFloat(s.paddingLeft) + fx;
      y = r.top + e.clientTop + parseFloat(s.paddingTop) + fy;
    };
    at();
    if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) {
      e.scrollIntoView({block: "center", inline: "center", behavior: "instant"});
      at();
    }
  }
  const point = (cover) => JSON.stringify({x, y, cover});
  const root = e.getRootNode();
  const hit = (root.elementFromPoint ? root : document).elementFromPoint(x, y);
  if (!hit || hit === e || e.contains(hit)) return point(null);
  // A label and the control it is for are one target: a styled span inside
  // the label over a hidden input, or an input stretched over its label.
  if (hit.closest("label")?.control === e || e.control === hit) return point(null);
  if (hit.shadowRoot && hit.contains(e)) return point(null);
  const DIALOG = "dialog,[role=dialog],[role=alertdialog],[aria-modal=true]";
  const describe = (n) => ({
    tag: n.tagName.toLowerCase(), id: n.id || null,
    role: n.getAttribute("role"),
    label: n.getAttribute("aria-label") || n.getAttribute("title"),
    class: [...n.classList].slice(0, 2).join(".") || null,
    text: (n.innerText || n.textContent || "").replace(/\\s+/g, " ").trim()
      .slice(0, READ),
  });
  const box = hit.closest(DIALOG) || hit;
  const cover = describe(box);
  if (box === hit) {
    const open = [...document.querySelectorAll(DIALOG)].find((d) =>
      d.getClientRects().length && getComputedStyle(d).visibility !== "hidden" &&
      !d.contains(e) && !d.contains(hit));
    if (open) cover.dialog = describe(open);
  }
  return point(cover);
}""".replace("READ", str(READ))


# Runs in the page: the element itself when its centre is in the viewport after
# scrolling, else its label (or aria-labelledby element) when that one is, else
# null. A visually hidden input sits far off-screen; its label takes the click.
# Scrolling is instant here and below: on a page with scroll-behavior: smooth it
# would still be under way when the position is read.
CLICK_POINT = """(e) => {
  const inside = (n) => {
    n.scrollIntoView({block: "center", inline: "center", behavior: "instant"});
    const r = n.getBoundingClientRect();
    const x = (r.left + r.right) / 2, y = (r.top + r.bottom) / 2;
    return x >= 0 && y >= 0 && x < innerWidth && y < innerHeight;
  };
  if (inside(e)) return e;
  const labels = [...(e.labels || [])];
  for (const id of (e.getAttribute("aria-labelledby") || "").split(/\\s+/)) {
    const l = id && document.getElementById(id);
    if (l) labels.push(l);
  }
  for (const l of labels) {
    if (l.getClientRects().length && inside(l)) return l;
  }
  e.scrollIntoView({block: "center", inline: "center", behavior: "instant"});
  return null;
}"""


# Bring e to the centre and wait until it stays there. After typing, a page with
# scroll-behavior: smooth scrolls back to the caret; that overrides one scroll from
# here, and the click then goes to a point the page no longer shows. An element that
# never rests (an animation) is clicked after the last frame. A hidden tab draws no
# frames and animates no scroll.
SCROLL_AND_HOLD = """async (e) => {
  let last = null, held = 0;
  for (let i = 0; i < 40 && held < 3; i++) {
    e.scrollIntoView({block: "center", inline: "center", behavior: "instant"});
    const r = e.getBoundingClientRect();
    const at = `${r.left},${r.top}`;
    held = at === last ? held + 1 : 0;
    last = at;
    if (document.hidden) return;
    await new Promise((done) => {
      requestAnimationFrame(done);
      setTimeout(done, 50);
    });
  }
}"""


# Watch the next click on e. A modal can open between UNCOVERED and the click. The
# first press decides: if it lands on something else (the same rules as UNCOVERED),
# the whole click is kept from the page. finish() ends the watch and says whether
# that happened; the timer ends it if finish() never comes.
WATCH_CLICK = """(e) => {
  const KEY = Symbol.for("agent-desktop.click");
  window[KEY]?.finish();
  const kinds = ["pointerdown", "mousedown", "pointerup", "mouseup", "click"];
  let stopped = null;
  const own = (path) => {
    const hit = path[0];
    return path.includes(e) || (e.control && path.includes(e.control))
      || hit.closest?.("label")?.control === e || (hit.shadowRoot && hit.contains(e));
  };
  const watch = (event) => {
    if (!event.isTrusted) return;
    if (stopped === null) stopped = !own(event.composedPath());
    if (stopped) { event.preventDefault(); event.stopImmediatePropagation(); }
  };
  const finish = () => {
    clearTimeout(timer);
    for (const kind of kinds) window.removeEventListener(kind, watch, true);
    delete window[KEY];
    return stopped === true;
  };
  const timer = setTimeout(finish, 5000);
  for (const kind of kinds) window.addEventListener(kind, watch, true);
  window[KEY] = {finish};
}"""
CLICK_STOPPED = "() => window[Symbol.for('agent-desktop.click')]?.finish() ?? false"


def cover_text(cover):
    """A cover for a covered: refusal, e.g. div[role=dialog] "Remind me later …".

    Its label and text pass through the same secret hiding as find items.
    """
    name = cover.get("tag") or "element"
    if cover.get("id"):
        name += "#" + cover["id"]
    elif cover.get("class"):
        name += "." + cover["class"]
    if cover.get("role"):
        name += f"[role={cover['role']}]"
    label = hide(cover.get("label") or "")[0]
    if label:
        name += f" ({json.dumps(shorten(label, 40), ensure_ascii=False)})"
    text = hide(cover.get("text") or "")[0]
    if text:
        name += " " + json.dumps(shorten(text, 40), ensure_ascii=False)
    return name


SETTLE_EVENTS = [
    "network.beforeRequestSent",
    "network.responseCompleted",
    "network.fetchError",
]
# Which download belongs to which navigation. Older versions of Firefox lack these.
DOWNLOAD_EVENTS = [
    "browsingContext.downloadWillBegin",
    "browsingContext.downloadEnd",
]
SANDBOX = "agent-desktop-settle"
LONG_REQUEST = 5
# Installs an observer on the first call in each document, then reports whether
# the document has loaded and how long its DOM has been unchanged. A change of
# only a style attribute does not count: scripts animate spinners and carousels
# through it every frame, and such a page would otherwise never settle.
DOM_QUIET = """() => {
  const now = performance.now();
  if (!window.__adQuiet) {
    window.__adQuiet = {since: now};
    new MutationObserver((records) => {
      if (records.some((r) => r.type !== "attributes" || r.attributeName !== "style"))
        window.__adQuiet.since = performance.now();
    }).observe(document, {subtree: true, childList: true, attributes: true,
      characterData: true});
  }
  // Firefox's own error page never gets past "interactive".
  const failed = /^about:(net|cert)error/.test(document.documentURI);
  return JSON.stringify({ready: failed || document.readyState === "complete",
    idle_ms: Math.round(now - window.__adQuiet.since)});
}"""


# alert(), confirm(), prompt() and "leave this page?". Firefox leaves them open for
# Browser.prompt_event to answer; it would otherwise dismiss them without a word.
PROMPT_EVENTS = [
    "browsingContext.userPromptOpened",
    "browsingContext.userPromptClosed",
]
PROMPTS_KEPT = {"alwaysMatch": {"unhandledPromptBehavior": {"default": "ignore"}}}
MAX_DIALOGS = 5  # reported in one reply; a page can open them in a loop

# Firefox allows one BiDi session. After a dropped connection it keeps the old
# one until it notices the socket closed, which a busy Firefox can take seconds to do.
SESSION_HELD = "Maximum number of active sessions"


class SessionHeld(BrowserError):
    """Firefox still holds an earlier BiDi session and refuses a new one."""


class Browser:
    """One BiDi session with a Firefox instance."""

    accept, prompt_text = False, None  # how the current action answers a dialog
    # Tabs whose dialogs are answered: all, or on the person's Firefox the
    # agent's own (a set) and the one it is acting in.
    own_tabs = acting = None
    left_open = ()  # tabs with a dialog that is the person's to answer

    def __init__(self, url, timeout=10, held_wait=10, own_tabs=None):
        self.own_tabs = own_tabs
        deadline = time.monotonic() + held_wait
        while True:
            # No keepalive pings: every command has its own timeout, and a
            # Firefox busy with a heavy page can miss a ping's 20 s deadline,
            # which would drop a connection that was still working.
            self.socket = connect(
                url.rstrip("/") + "/session",
                open_timeout=timeout,
                max_size=2**24,
                ping_interval=None,
            )
            self.next_id = 0
            # Requests in flight, {id: (context, started)}, and each context's
            # last network event, in wall-clock seconds from the events' timestamps.
            self.requests = {}
            self.network_at = {}
            # Completed navigation responses, by navigation and the last one of
            # each context, and downloads by navigation, for download.
            self.documents = {}
            self.downloads = {}
            self.dialogs = []  # answered and not yet reported
            self.dialogs_omitted = 0
            self.left_open = set()
            self.frame_tabs = {}  # frame context -> its tab
            try:
                self.command("session.new", {"capabilities": PROMPTS_KEPT})
                break
            except BrowserError as error:
                self.socket.close()
                if SESSION_HELD not in str(error):
                    raise
                if time.monotonic() >= deadline:
                    raise SessionHeld(
                        "Firefox still holds an earlier browser connection "
                        f'({error}). Call desktop_browser action "start" to '
                        "restart this session's Firefox (its open tabs close), or "
                        "destroy the session and create a new one"
                    ) from None
                time.sleep(0.5)
            except Exception:
                self.socket.close()
                raise
        # First, as the page that Firefox was started with may open a dialog now.
        # Not optional: an unanswered dialog blocks its tab.
        self.command("session.subscribe", {"events": PROMPT_EVENTS})
        try:
            # From the start, so a page's first requests are known to be open.
            self.command("session.subscribe", {"events": SETTLE_EVENTS})
        except BrowserError:
            pass  # without events, settling follows the DOM alone
        try:
            self.command("session.subscribe", {"events": DOWNLOAD_EVENTS})
            self.download_events = True
        except BrowserError:
            self.download_events = False
        if own_tabs is None:
            self.dismiss_open()
        self.context = None
        self.frame_names = {}

    def dismiss_open(self):
        """Dismiss what opened before this connection: no event tells of it."""
        tree = self.command("browsingContext.getTree", {"maxDepth": 0})["contexts"]
        for tab in tree:
            seen = len(self.dialogs)
            try:
                self.command(
                    "browsingContext.handleUserPrompt",
                    {"context": tab["context"], "accept": False},
                )
            except BrowserError:
                continue  # none is open, or its event came and answered it
            if len(self.dialogs) == seen:
                self.dialogs.append(
                    {
                        "type": "unknown",
                        "text": "unknown: opened before the browser connection",
                        "accepted": False,
                        "context": tab["context"],
                    }
                )

    def answer_with(self, accept, text=None):
        """Accept the dialogs this action opens (text answers a prompt). Any that
        was open already is dismissed first: it asked about something else."""
        if accept:
            self.command("session.status", {})
        self.accept, self.prompt_text = accept, text

    def prompt_event(self, message):
        """Answer a dialog as it opens, and keep what the reply says about it."""
        params = message.get("params", {})
        context, kind = params.get("context"), params.get("type")
        tab = self.frame_tabs.get(context, context)
        if message["method"] == PROMPT_EVENTS[1]:
            self.left_open.discard(tab)
            for dialog in reversed(self.dialogs):
                if dialog["context"] == context:
                    # The person, or a click by coordinates, may have been first.
                    dialog["accepted"] = params.get("accepted") is True
                    break
            return
        if not (self.own_tabs is None or tab in self.own_tabs or tab == self.acting):
            self.left_open.add(tab)
            return
        # Leaving a page was asked for; staying would block every way out of it.
        accept = self.accept or kind == "beforeunload"
        answer = {"context": context, "accept": accept}
        if accept and kind == "prompt":
            # Without a text Firefox would answer "", not what the page suggested.
            text = self.prompt_text
            answer["userText"] = (
                params.get("defaultValue", "") if text is None else text
            )
        self.next_id += 1
        # Its reply is skipped like any other that command() does not wait for.
        self.socket.send(
            json.dumps(
                {
                    "id": self.next_id,
                    "method": "browsingContext.handleUserPrompt",
                    "params": answer,
                }
            )
        )
        if len(self.dialogs) >= MAX_DIALOGS:
            self.dialogs_omitted += 1
            return
        text = shorten(hide(params.get("message") or "")[0], 200)
        self.dialogs.append(
            {"type": kind, "text": text, "accepted": accept, "context": context}
        )

    def take_dialogs(self):
        """What a reply says about the dialogs answered since the last one."""
        if not self.dialogs:
            return {}
        shown = {
            "dialogs": [
                {k: v for k, v in dialog.items() if k != "context"}
                for dialog in self.dialogs
            ]
        }
        if self.dialogs_omitted:
            shown["dialogs_omitted"] = self.dialogs_omitted
        self.dialogs, self.dialogs_omitted = [], 0
        return shown

    def network_event(self, message):
        params = message.get("params", {})
        context = params.get("context")
        request = params.get("request", {}).get("request")
        at = params.get("timestamp", time.time() * 1000) / 1000
        if message["method"] == "network.beforeRequestSent":
            if len(self.requests) < 10000:
                self.requests[request] = (context, at)
        else:
            self.requests.pop(request, None)
            if params.get("navigation") is not None and "response" in params:
                self.documents[context] = params["response"]
                self.documents[params["navigation"]] = params["response"]
        self.network_at[context] = max(self.network_at.get(context, 0), at)

    def download_event(self, message):
        params = message.get("params", {})
        navigation = params.get("navigation")
        key = navigation or params.get("url")  # a blob has no navigation
        began = message["method"] == DOWNLOAD_EVENTS[0]
        self.downloads[key] = {
            "status": params.get("status", "running"),
            "file": params.get("filepath"),
            "navigation": navigation,
            # None if it began before forget_downloads: an earlier request's.
            "context": params.get("context")
            if began
            else self.downloads.get(key, {}).get("context"),
        }

    def forget_downloads(self, context):
        """Before a new download in this tab: only what comes from here on
        matters to it."""
        tree = self.command("browsingContext.getTree", {"maxDepth": 0})["contexts"]
        self.other_tabs = {c["context"] for c in tree} - {context}
        self.documents.clear()
        self.downloads.clear()

    def download_of(self, navigation):
        """The download that a navigation became or, if it loaded a page, the
        first one begun since outside the other tabs: a script, a refresh or a
        frame of that page often starts it."""
        if navigation in self.downloads:
            return self.downloads[navigation]
        begun = [d for d in self.downloads.values() if d["context"] is not None]
        if not begun:
            return None
        tabs = {}
        queue = [
            (c, c["context"])
            for c in self.command("browsingContext.getTree", {})["contexts"]
        ]
        while queue:
            node, tab = queue.pop()
            tabs[node["context"]] = tab
            queue += [(child, tab) for child in node.get("children") or ()]
        for download in begun:
            where = download["context"]
            if tabs.get(where, where) not in self.other_tabs:
                return download
        return None

    def alive(self):
        try:
            self.command("session.status", {}, timeout=2)
            return True
        except Exception:
            return False

    def close(self):
        try:
            self.command("session.end", {}, timeout=2)
        except Exception:
            pass
        self.socket.close()

    def command(self, method, params, timeout=30, interrupt=None):
        """Send one BiDi command and wait for its reply.

        With `interrupt`, the wait checks it every 0.1 s and raises Interrupted
        when it returns true. The command has then been sent and may still run.
        Network and download events that arrive meanwhile are recorded and dialogs
        answered; other events are dropped.
        """
        target = params.get("context") or params.get("target", {}).get("context")
        deadline = time.monotonic() + timeout
        if getattr(self, "deadline", None) is not None:
            deadline = min(deadline, self.deadline)
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Browser operation deadline reached before {method}")
        self.next_id += 1
        ident = self.next_id
        self.socket.send(json.dumps({"id": ident, "method": method, "params": params}))
        while True:
            if self.left_open and self.frame_tabs.get(target, target) in self.left_open:
                raise BrowserError(
                    "A dialog is open in that tab, and it is the person's to "
                    "answer: the page does nothing until they do"
                )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Firefox did not answer {method}")
            if interrupt is not None:
                if interrupt():
                    raise Interrupted(method)
                try:
                    message = json.loads(self.socket.recv(timeout=min(0.1, remaining)))
                except TimeoutError:
                    continue
            else:
                message = json.loads(self.socket.recv(timeout=remaining))
            if message.get("id") != ident:
                if str(message.get("method", "")).startswith("network."):
                    self.network_event(message)
                elif message.get("method") in DOWNLOAD_EVENTS:
                    self.download_event(message)
                elif message.get("method") in PROMPT_EVENTS:
                    self.prompt_event(message)
                continue  # an event
            if message.get("type") == "error":
                raise BrowserError(
                    f"{message.get('error')}: {message.get('message', '')}".strip()
                )
            return message.get("result", {})

    def tabs(self):
        tree = self.command("browsingContext.getTree", {"maxDepth": 0})["contexts"]
        tabs = []
        for index, context in enumerate(tree):
            try:
                title = self.evaluate("document.title", context["context"])
            except BrowserError:
                title = None  # privileged pages (about:, extensions) refuse scripts
            tabs.append(
                {
                    "tab": index,
                    "context": context["context"],
                    "url": context["url"],
                    "title": title,
                }
            )
        return tree, tabs

    def target(self, tab=None, context=None):
        if tab is not None and context is not None:
            raise ValueError("Choose either tab or context, not both")
        tree = self.command("browsingContext.getTree", {"maxDepth": 0})["contexts"]
        contexts = {c["context"] for c in tree}
        if context is not None:
            if not isinstance(context, str) or context not in contexts:
                raise BrowserError(
                    "target_lost: requested browser context is unavailable"
                )
            self.context = context
        elif tab is not None:
            if type(tab) is not int or not 0 <= tab < len(tree):
                raise ValueError(f"tab must be 0 to {len(tree) - 1}")
            self.context = tree[tab]["context"]
        elif self.context is not None and self.context not in contexts:
            raise BrowserError(
                "target_lost: selected browser context disappeared; "
                "list tabs and explicitly choose a context or tab"
            )
        elif self.context is None:
            if not tree:
                raise BrowserError("Firefox has no open tab")
            self.context = tree[-1]["context"]
        return self.context

    def settle(self, context, quiet=0.5, limit=10.0, interrupt=None):
        """Wait until the page has loaded and neither its requests nor its DOM
        have changed for `quiet` seconds, at most `limit` seconds.

        With `interrupt`, the wait stops as soon as it returns true and the
        reply says interrupted; the caller decides what that means.

        Single-page apps finish `load` and then fetch and render their content,
        so a navigation that returned "complete" can still show "Loading".
        Requests are followed through BiDi network events (see network_event),
        the DOM through a MutationObserver in a sandbox the page cannot see. A
        request open longer than LONG_REQUEST (a long poll, a stream) is ignored.
        """
        started = time.monotonic()
        deadline = started + limit
        if getattr(self, "deadline", None) is not None:
            deadline = min(deadline, self.deadline - 1)
        settled = interrupted = False
        while True:
            if interrupt is not None and interrupt():
                interrupted = True
                break
            try:
                state = json.loads(
                    remote_value(
                        self.command(
                            "script.callFunction",
                            {
                                "functionDeclaration": DOM_QUIET,
                                "arguments": [],
                                "target": {"context": context, "sandbox": SANDBOX},
                                "awaitPromise": False,
                            },
                        )
                    )
                )
            except (BrowserError, TypeError, ValueError):
                state = {}  # mid-navigation: the document is being replaced
            now, wall = time.monotonic(), time.time()
            busy = any(
                c == context and wall - at < LONG_REQUEST
                for c, at in self.requests.values()
            )
            if (
                state.get("ready")
                and not busy
                and wall - self.network_at.get(context, 0) >= quiet
                and state.get("idle_ms", 0) >= quiet * 1000
            ):
                settled = True
                break
            if now >= deadline:
                break
            time.sleep(min(0.1, max(0.0, deadline - now)))
        result = {
            "settled": settled,
            "settle_ms": round((time.monotonic() - started) * 1000),
        }
        if interrupted:
            result["interrupted"] = True
        return result

    def evaluate(self, expression, context):
        result = self.command(
            "script.evaluate",
            {
                "expression": expression,
                "target": {"context": context},
                "awaitPromise": True,
            },
        )
        return remote_value(result)

    def call(self, function, arguments, context, ownership="none"):
        result = self.command(
            "script.callFunction",
            {
                "functionDeclaration": function,
                "arguments": [local_value(a) for a in arguments],
                "target": {"context": context},
                "awaitPromise": True,
                "resultOwnership": ownership,
            },
        )
        if result.get("type") == "exception":
            details = result.get("exceptionDetails", {})
            raise BrowserError(f"Page script failed: {details.get('text', details)}")
        return result["result"]

    def frame_name(self, context):
        """A short name for a child frame ("f1"), kept while the frame lives."""
        names = self.__dict__.setdefault("frame_names", {})
        if context not in names:
            names[context] = f"f{len(names) + 1}"
        return names[context]

    def frame_elements(self, context):
        """{child context: (frame element, shown)} for the frames of a document."""
        found = {}
        listed = self.call(FRAME_LIST, [], context)
        for entry in listed.get("value", []):
            node, window, shown = entry.get("value", [{}, {}, {}])
            child = window.get("value", {}).get("context")
            if child:
                found[child] = ({"sharedId": node.get("sharedId")}, remote_value(shown))
        return found

    def frames(self, context):
        """The tab's document and its shown frames, depth first, at most
        MAX_FRAMES: dicts with context, name ("top" or "f1"...), url (without
        query or fragment, which can carry a token) and parent. A frame whose
        element is hidden (display none, zero size) is left out with its own
        frames; so is one a document's script cannot list (it counts as shown).
        """
        tree = self.command("browsingContext.getTree", {"root": context})["contexts"]
        found, dropped = [], 0

        def walk(node, parent):
            nonlocal dropped
            if len(found) >= MAX_FRAMES:
                dropped += 1
                return
            here = node["context"]
            if parent is not None:
                self.frame_tabs[here] = context
            found.append(
                {
                    "context": here,
                    "name": TOP if parent is None else self.frame_name(here),
                    "url": re.sub(r"[?#].*", "", node.get("url") or ""),
                    "parent": parent,
                }
            )
            children = node.get("children") or []
            if not children:
                return
            try:
                shown = self.frame_elements(here)
            except BrowserError:
                shown = {}
            for child in children:
                if shown.get(child["context"], (None, True))[1] is not False:
                    walk(child, here)

        for node in tree:
            walk(node, None)
        self.frames_dropped = dropped
        return found

    def pick_frames(self, context, frame=None):
        """The frames to search: all, or the one named by frame ("top", a
        name from find such as "f1", or its browsing context id)."""
        if frame is not None and not isinstance(frame, str):
            raise ValueError('frame must be "top" or a frame name from find')
        frames = self.frames(context)
        if frame is None:
            return frames
        chosen = [f for f in frames if frame in (f["name"], f["context"])]
        if not chosen:
            listed = ", ".join(f"{f['name']} ({f['url']})" for f in frames[1:])
            raise BrowserError(
                f"No frame {frame!r} is shown in this tab; "
                + (f"its frames are {listed}" if listed else "it has no frames")
            )
        return chosen

    def search(self, context, selector, text, exact, within, frame):
        """find over the tab's frames: (reply, [(frame, count)] with matches)."""
        if not (selector or text):
            raise ValueError("Give a CSS selector or a text")
        frames = self.pick_frames(context, frame)
        count, items, hits, unread = 0, [], [], 0
        for place in frames:
            try:
                value = self.call(
                    FIND, [selector, text, exact, False, within], place["context"]
                )
                got = json.loads(remote_value(value))
            except BrowserError:
                # A frame mid-navigation; the tab's own page or a chosen frame
                # reports its error (an invalid selector) as before.
                if place["name"] == TOP or frame is not None:
                    raise
                unread += 1
                continue
            if got["count"]:
                hits.append((place, got["count"]))
            count += got["count"]
            for item in got["items"]:
                if place["name"] != TOP:
                    item["frame"] = place["name"]
                    item["frame_url"] = place["url"]
                items.append(item)
        items = items[:MAX_ITEMS]
        for item in items:
            hide_fields(item, ("text", "label"), 120)
            hide_fields(item, ("value",), 200)
            hide_fields(item, ("options",))
            hide_fields(item, ("href",), 200, hide_url)
        found = {"count": count, "items": items}
        if unread:
            found["frames_unread"] = unread
        if getattr(self, "frames_dropped", 0) and frame is None:
            found["frames_not_searched"] = self.frames_dropped
        return found, hits

    def find(
        self, context, selector=None, text=None, exact=False, within=None, frame=None
    ):
        """Visible matches in the tab's document and its shown frames (or the
        one frame named). An item from a frame says which: frame and frame_url."""
        return self.search(context, selector, text, exact, within, frame)[0]

    def read_text(self, context, selector=None, frame=None):
        """The visible text of the tab's page, or of the first element that
        matches selector, searching the page and then its shown frames in
        order (or only the frame named). The whole page's text lists each
        frame's text after the page's own, under frames, within MAX_TEXT."""
        script = (
            "(s) => (s ? document.querySelector(s) : document.body)?.innerText ?? null"
        )
        places = self.pick_frames(context, frame)
        if selector or frame is not None:
            for place in places:
                try:
                    text = remote_value(self.call(script, [selector], place["context"]))
                except BrowserError:
                    if place["name"] == TOP or frame is not None:
                        raise
                    continue
                if isinstance(text, str):
                    found = {
                        "text": text[:MAX_TEXT],
                        "truncated": len(text) > MAX_TEXT,
                    }
                    if place["name"] != TOP:
                        found["frame"] = place["name"]
                        found["frame_url"] = place["url"]
                    return found
            raise ValueError("No element matches that selector")
        text = remote_value(self.call(script, [None], context)) or ""
        found = {"text": text[:MAX_TEXT], "truncated": len(text) > MAX_TEXT}
        left = MAX_TEXT - len(found["text"])
        inner = []
        for place in places[1:]:
            try:
                part = remote_value(self.call(script, [None], place["context"]))
            except BrowserError:
                continue
            part = (part or "").strip()
            if not part:
                continue
            if left <= 0:
                found["truncated"] = True
                break
            inner.append(
                {"frame": place["name"], "frame_url": place["url"], "text": part[:left]}
            )
            if len(part) > left:
                found["truncated"] = True
            left -= len(part[:left])
        if inner:
            found["frames"] = inner
        return found

    def challenge(self, context):
        """{"challenge": True, "challenge_hint": ...} on a bot-check page, else {}.

        Best effort: a page that is navigating or not scriptable reports {}.
        """
        try:
            probe = json.loads(remote_value(self.call(CHALLENGE_PROBE, [], context)))
            reason = challenge_reason(probe["title"], probe["text"], probe["ids"])
        except Exception:
            return {}
        if not reason:
            return {}
        return {"challenge": True, "challenge_hint": CHALLENGE_HINT}

    def error_page(self, context):
        """(failure, document start) of the tab's page.

        failure is None unless Firefox shows its own error page instead of the
        site's: then it is that page's code and message. The start time tells
        two documents apart. Best effort: (None, None) when the page can't be
        read, and a page whose scripts hang costs 2 seconds, not the action.
        """
        try:
            uri, start = json.loads(
                remote_value(
                    self.command(
                        "script.callFunction",
                        {
                            "functionDeclaration": "() => JSON.stringify("
                            "[document.documentURI, performance.timeOrigin])",
                            "arguments": [],
                            "target": {"context": context, "sandbox": SANDBOX},
                            "awaitPromise": False,
                        },
                        timeout=2,
                    )
                )
            )
        except Exception:
            return None, None
        if not uri.startswith(("about:neterror", "about:certerror")):
            return None, start
        query = parse_qs(urlsplit(uri).query)
        parts = [query.get(key, [""])[0].strip() for key in ("e", "d")]
        return ": ".join(p for p in parts if p) or "unknown error", start

    def notes(self, context):
        """What a reply should say about the page itself: a bot check, or that
        it did not load ({"load_failed": why})."""
        failure = self.error_page(context)[0]
        if failure:
            return {"load_failed": failure}
        return self.challenge(context)

    def navigate(self, context, url, interrupt=None):
        """Load a url; PageNotLoaded if Firefox shows its error page for it."""
        before = self.error_page(context)[1]
        try:
            self.command(
                "browsingContext.navigate",
                {"context": context, "url": url, "wait": "complete"},
                timeout=60,
                interrupt=interrupt,
            )
        except BrowserError:
            failure, start = self.error_page(context)
            # An error page that was there before says nothing about this url.
            if failure and start != before:
                raise PageNotLoaded(
                    f"The page did not load: {failure} (tab context {context} "
                    "shows Firefox's error page)"
                ) from None
            raise

    def title_matches(self, context, text, exact=False):
        """Whether the document title holds the text (find matches only the body)."""
        title = remote_value(self.call("() => document.title", [], context)) or ""
        title = " ".join(title.split())
        wanted = " ".join((text or "").split())
        return bool(wanted) and (title == wanted if exact else wanted in title)

    def element(
        self, context, selector=None, text=None, exact=False, within=None, frame=None
    ):
        """(reference, item, frame context) for the one visible match.

        Calls that use the reference must target the frame context: a node
        belongs to its own document.
        """
        found, hits = self.search(context, selector, text, exact, within, frame)
        if found["count"] != 1:
            described = (
                f"{selector!r} with text {text!r}"
                if selector and text
                else repr(selector or text)
            )
            if not found["count"]:
                raise BrowserError(f"No visible element matches {described}")
            sample = "; ".join(json.dumps(i) for i in found["items"][:4])
            places = ""
            if len(hits) > 1:
                places = (
                    "; they are in frames "
                    + ", ".join(place["name"] for place, _ in hits)
                    + " (give frame to pick one)"
                )
            raise BrowserError(
                f"{found['count']} elements match {described} ({sample}){places}; "
                "use a more specific selector, exact text or within (text of the "
                "row, item or form that holds it)"
            )
        where = hits[0][0]["context"]
        node = self.call(FIND, [selector, text, exact, True, within], where)
        if node.get("type") != "node":
            raise BrowserError("The element changed while it was looked up")
        return {"sharedId": node["sharedId"]}, found["items"][0], where

    def click_point(self, context, element):
        """(element, via_label): what a click should land on. A visually hidden
        control far off-screen is clicked through its label; without one on
        screen, nothing is sent."""
        node = self.call(CLICK_POINT, [element], context)
        if node.get("type") != "node":
            raise BrowserError(
                "off-screen: the element stays outside the page after scrolling "
                "(a visually hidden control) and has no visible label; nothing was "
                "sent. Click the visible control that stands for it, e.g. by its text"
            )
        if node.get("sharedId") == element.get("sharedId"):
            return element, False
        return {"sharedId": node["sharedId"]}, True

    def uncovered(self, context, element, tab=None):
        """Refuse, before any input, when something else would take the click.

        A pointer click lands on whatever is on top at the element's centre;
        a modal or overlay there would receive it instead of the element. For
        an element in a frame (context, inside the tab `tab`), each document
        that holds the frame is checked too: a dialog over the frame covers it.
        """
        point = remote_value(self.call(UNCOVERED, [element, None, None], context))
        parents = {}
        if tab is not None and tab != context:
            parents = {f["context"]: f["parent"] for f in self.frames(tab)}
        while point:
            point = json.loads(point)
            cover = point.get("cover")
            if cover:
                under = cover_text(cover)
                if cover.get("dialog"):
                    under += f"; a dialog is open: {cover_text(cover['dialog'])}"
                raise BrowserError(
                    f"covered: the element is under {under}; nothing was sent. "
                    "Dismiss or handle what covers it, then try again"
                )
            parent = parents.get(context)
            if parent is None:
                return
            holder = self.frame_elements(parent).get(context)
            if holder is None:
                return  # its element is out of reach (in a shadow root)
            point = remote_value(
                self.call(UNCOVERED, [holder[0], point["x"], point["y"]], parent)
            )
            context = parent

    def click(self, context, element):
        self.call(SCROLL_AND_HOLD, [element], context)
        self.call(WATCH_CLICK, [element], context)
        self.command(
            "input.performActions",
            {
                "context": context,
                "actions": [
                    {
                        "type": "pointer",
                        "id": "mouse",
                        "parameters": {"pointerType": "mouse"},
                        "actions": [
                            {
                                "type": "pointerMove",
                                "x": 0,
                                "y": 0,
                                "origin": {"type": "element", "element": element},
                            },
                            {"type": "pointerDown", "button": 0},
                            {"type": "pointerUp", "button": 0},
                        ],
                    }
                ],
            },
        )
        try:
            stopped = remote_value(self.call(CLICK_STOPPED, [], context))
        except (BrowserError, TimeoutError):
            return  # the click left the document, and the watch went with it
        if stopped is not True:
            return
        what = "covered: something else was where the click landed"
        try:
            self.uncovered(context, element)
        except BrowserError as error:
            what = str(error).split("; nothing was sent")[0]
        raise ClickStopped(
            f"{what}; it opened just as the click was sent, and the click was "
            "stopped before the page received it. Dismiss or handle what covers "
            "it, then try again"
        )

    def keys(self, context, text, select_all=False):
        actions = []
        if select_all:
            actions += [
                {"type": "keyDown", "value": CTRL},
                {"type": "keyDown", "value": "a"},
                {"type": "keyUp", "value": "a"},
                {"type": "keyUp", "value": CTRL},
                {"type": "keyDown", "value": ""},  # Backspace
                {"type": "keyUp", "value": ""},
            ]
        for character in text:
            actions += [
                {"type": "keyDown", "value": character},
                {"type": "keyUp", "value": character},
            ]
        if actions:
            self.command(
                "input.performActions",
                {
                    "context": context,
                    "actions": [{"type": "key", "id": "keyboard", "actions": actions}],
                },
                timeout=30 + len(text) * 0.05,
            )


def local_value(value):
    if isinstance(value, dict) and "sharedId" in value:
        return value
    if value is None:
        return {"type": "null"}
    if isinstance(value, bool):
        return {"type": "boolean", "value": value}
    if isinstance(value, (int, float)):
        return {"type": "number", "value": value}
    return {"type": "string", "value": str(value)}


def remote_value(result):
    value = result.get("result", result)
    if value.get("type") in ("string", "number", "boolean"):
        return value["value"]
    if value.get("type") in ("null", "undefined"):
        return None
    return value
