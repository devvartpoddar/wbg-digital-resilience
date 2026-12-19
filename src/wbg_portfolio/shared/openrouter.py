"""OpenRouter and its key: the one place that holds a credential.

  openrouter.key()                  the key from $WBG_OPENROUTER_KEY or .secrets/ (mode 0600)
  openrouter.post(path, body, key)  one OpenRouter call, parsed JSON"""
import os, stat

from wbg_portfolio.shared import control_panel, http
from wbg_portfolio.shared.paths import main_checkout


KEY_VAR = "WBG_OPENROUTER_KEY"
KEY_FILE = os.path.join(".secrets", "wbg-openrouter-key")
BASE = control_panel.require("provider.base_url")


# OpenRouter's attribution headers: sent with requests to OpenRouter (post, embed), not to other hosts.
OPENROUTER_HEADERS = {"HTTP-Referer": http.PROJECT_URL, "X-Title": "WBG Portfolio Review"}


def key(required=False):
    """The credential from the environment, else from KEY_FILE in the main
    checkout, which must be readable by its owner alone. Never from an
    argument (visible in ps and in logs)."""
    k = os.environ.get(KEY_VAR, "").strip()
    path = os.path.join(main_checkout(), KEY_FILE)
    if not k and os.path.exists(path):
        if stat.S_IMODE(os.stat(path).st_mode) & 0o077:
            raise SystemExit(f"{path} is readable by others; chmod 600 it")
        with open(path, encoding="utf-8") as fh:
            k = fh.read().strip()
    if required and not k:
        raise SystemExit(f"no credential: set ${KEY_VAR} or write {path}")
    return k


def post(path, body, api_key, timeout, before_retry=None):
    """One OpenRouter POST, as parsed JSON, tried provider.tries times. before_retry: http.request's,
    where the caller holds a repeated try against the spend cap."""
    r = http.request("POST", BASE + path, json=body, timeout=timeout, tries=control_panel.require("provider.tries"),
                before_retry=before_retry,
                headers={**OPENROUTER_HEADERS, "Authorization": f"Bearer {api_key}",
                         "Content-Type": "application/json"})
    try:
        return r.json()
    except ValueError:
        raise http.Transport(f"response was not JSON: {r.text[:200]}")
