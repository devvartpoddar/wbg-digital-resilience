"""One HTTP request, tried again on the status codes that pass (a busy or briefly failing server)
and refused loudly on the ones that will not.

  http.request(method, url, ..)   one request with retry on transient status codes
  http.get(url, timeout=..)       a World Bank GET: fetch retry policy, redirects followed over https"""
import random, time, urllib.parse

import requests

from wbg_portfolio.shared import control_panel


# The project's address, sent with every request so a host can see who is asking.
PROJECT_URL = "https://github.com/devvartpoddar/wbg-portfolio"
HEADERS = {"User-Agent": "wbg_portfolio (research)"}


RETRY = frozenset({408, 409, 425, 429, 500, 502, 503, 504, 520, 522, 524, 529})


# What fetching from the World Bank interfaces adds: a throttled interface answers 403, and any
# 5xx is tried again; a PDF host is slow, so one more try.
FETCH_RETRY = frozenset({403, 408, 429} | set(range(500, 600)))
FETCH_TRIES = int(control_panel.require("fetch.tries"))
FETCH_HEADERS = {"User-Agent": f"wbg_portfolio/0.1 (research; +{PROJECT_URL})"}


# The longest a server's Retry-After is obeyed.
RETRY_AFTER_CAP_SECONDS = int(control_panel.require("http.retry_after_cap_seconds"))


class Transport(RuntimeError):
    """A failure retrying may cure (throttling, a provider hiccup)."""


class Refused(RuntimeError):
    """A failure retrying cannot cure (bad key, bad model, bad payload).

    status is the HTTP status; items says what the refused request was about (set by the asker that
    knows: a request about one item only). A refusal may be skipped as "this item" only when it
    is about one item, is not a key or payment failure, and the run has had an answer from the same
    model (so the key and the model work); otherwise it stops the run (fatal)."""

    def __init__(self, message, status=None, items=()):
        super().__init__(message)
        self.status, self.items = status, list(items)

    @property
    def hard(self):
        """True when it cannot be about one item: a bad key, no credit, or a status we do not know."""
        return self.status is None or self.status in FATAL_STATUS

    @property
    def fatal(self):
        """True when the run must stop at once: hard, or not known to be about one item."""
        return self.hard or not self.items


FATAL_STATUS = frozenset({401, 402})


def request(method, url, *, timeout, tries, retry=RETRY, headers=None, before_retry=None, **kw):
    """One request, retried with backoff and jitter on connection errors and
    the status codes in `retry` (Retry-After honoured). Any other 4xx is
    Refused at once; the response is returned otherwise. before_retry is called before every try
    after the first: a paid request whose reply was lost may have been charged, so its caller holds
    the next try against the spend cap there (and may stop the request by raising)."""
    if tries < 1:
        raise SystemExit(f"http: {method} {url} was given tries={tries}; a request needs at least one try "
                         f"(the control panel's fetch.tries and provider.tries)")
    last = None
    for attempt in range(tries):
        if attempt and before_retry:
            before_retry()
        try:
            r = requests.request(method, url, timeout=timeout, headers={**HEADERS, **(headers or {})},
                                 **kw)
        except requests.RequestException as exc:
            last = Transport(f"{type(exc).__name__}: {str(exc)[:300]}")
        else:
            if r.status_code in retry:
                last = Transport(f"HTTP {r.status_code}: {r.text[:200]}")
                wait = r.headers.get("Retry-After")
                if wait and wait.isdigit() and attempt < tries - 1:
                    time.sleep(min(int(wait), RETRY_AFTER_CAP_SECONDS))
                    continue
            elif 400 <= r.status_code < 500:
                raise Refused(f"HTTP {r.status_code} from {url}: {r.text[:500]}", status=r.status_code)
            elif r.status_code >= 500:     # a server error outside `retry`: not tried again, but a failed request like the others
                raise Transport(f"HTTP {r.status_code} from {url}: {r.text[:200]}")
            else:
                return r
        if attempt < tries - 1:
            time.sleep(2 ** attempt + random.random())      # doubling backoff with jitter: the rule, not a setting
    raise last


REDIRECTS = (301, 302, 303, 307, 308)
MAX_REDIRECTS = 5


def get(url, *, timeout, tries=FETCH_TRIES):
    """GET through request() with the fetch retry policy, following redirects here so an http://
    Location is upgraded to https: the proxy refuses plain http and answers
    with a 403 page that would be stored as the document."""
    for _ in range(MAX_REDIRECTS):
        r = request("GET", url, timeout=timeout, tries=tries, retry=FETCH_RETRY,
                        headers=FETCH_HEADERS, allow_redirects=False)
        if r.status_code not in REDIRECTS:
            return r
        url = urllib.parse.urljoin(url, r.headers.get("location", ""))
        if url.startswith("http://"):
            url = "https://" + url[len("http://"):]
    raise Transport(f"too many redirects from {url}")
