"""The spend ledger: the one place that counts money.

  spend.Spend(conn, stage, label_set, model)   records calls and cost in the store, enforces --max-spend
  spend.call_cost(usage, ...)     what one call cost, from the provider's usage
  spend.tokens(chars)             the tokens a text is counted as (four characters a token)

Every call that costs money goes through a Spend: it refuses to start with no
cap set (require_window: a dry run asks nothing and makes none), checks the cap
before a step and before each request, and adds what each call paid. Its ledger row is written at the first call
and brought up to date (and committed) at every call, so a kill loses at most
the call in flight from the ledger, as from the answers, and a restarted run's
cap sees what the killed one spent. The cap is $WBG_SPEND_CAP_USD less what the
ledger records since $WBG_SPEND_SINCE (both set by ./wbg_portfolio run
--max-spend, the window kept across restarts by open_window)."""
import datetime, json, os, threading, time

from wbg_portfolio.shared import control_panel
from wbg_portfolio.shared.dates import utc_stamp


class CapReached(SystemExit):
    """--max-spend would be passed; what was asked so far is stored."""


CHARS_PER_TOKEN = 4            # the definition of an estimate's token (a rule of thumb), not a setting


def tokens(chars):
    """The tokens `chars` characters are counted as in every estimate."""
    return chars / CHARS_PER_TOKEN


def call_cost(usage, price_in, price_out=0.0, upper_bound=0.0):
    """US$ one call cost, so the ledger never records less than was charged: usage.cost when above
    zero; else what the provider behind the key charged (cost_details.upstream_inference_cost: a call
    paid through the owner's own provider key reports cost 0); else its token counts at the step's
    prices (US$ per million tokens); else `upper_bound`, the step's estimate of the call."""
    usage = usage or {}
    for reported in (usage.get("cost"), (usage.get("cost_details") or {}).get("upstream_inference_cost")):
        try:
            if reported is not None and float(reported) > 0:
                return float(reported)
        except (TypeError, ValueError):
            pass
    t_in = usage.get("prompt_tokens") if price_out else usage.get("prompt_tokens") or usage.get("total_tokens")
    t_out = usage.get("completion_tokens") if price_out else 0
    if not isinstance(t_in, (int, float)) or not isinstance(t_out, (int, float)) or t_in + t_out <= 0:
        return upper_bound
    return (t_in * price_in + t_out * price_out) / 1e6


def cap_left(conn):
    """US$ this process may still spend, or None with no cap."""
    cap = os.environ.get("WBG_SPEND_CAP_USD")
    if not cap:
        return None
    since = os.environ.get("WBG_SPEND_SINCE") or "1970-01-01"      # no window start: count the whole ledger, the stricter reading
    from wbg_portfolio.shared import db
    spent = db.one(conn, f"SELECT coalesce(sum(cost_usd), 0) FROM {db.STORE}.spend WHERE at >= %s",
                   (since,))[0]
    return float(cap) - float(spent)


def require_window(what):
    """Nothing is paid for without a cap: with no window open (./wbg_portfolio run, try and check
    grade open one, from --max-spend) a paid step refuses to start, whoever calls it."""
    if not os.environ.get("WBG_SPEND_CAP_USD"):
        raise SystemExit(f"{what}: no spend cap is set, and this would pay for a model; run it through "
                         f"./wbg_portfolio run (or try, check grade) with --max-spend <US$>")


MEASURED_MIN_CALLS = int(control_panel.require("spend.measured_min_calls"))


def measured_cost(conn, stage, model):
    """(US$ a request, basis): the ledger's average cost per request of this step with this model, else of
    the model over every step, once it holds MEASURED_MIN_CALLS paid requests (rows recorded at
    US$0 are left out: calls paid through the owner's own provider key were once recorded so); (None, "upper bound")
    with neither. What a step's estimate rests on is logged with it."""
    from wbg_portfolio.shared import db
    if not db.exists(conn, f"{db.STORE}.spend"):
        return None, "upper bound (no measured cost yet)"
    for cond, args, what in (("stage = %s AND model = %s", (stage, model), f"step {stage}"),
                             ("model = %s", (model,), f"model {model}")):
        n, cost = db.one(conn, f"SELECT coalesce(sum(calls), 0), coalesce(sum(cost_usd), 0) "
                               f"FROM {db.STORE}.spend WHERE {cond} AND cost_usd > 0", args)
        conn.commit()
        if n >= MEASURED_MIN_CALLS and cost > 0:
            return float(cost) / n, f"measured: US${float(cost) / n:.6f} a request over {int(n):,} paid requests of {what}"
    return None, "upper bound (no measured cost yet)"


class Spend:
    """The ledger of one step: with Spend(conn, stage, label_set, model) as s:
    s.check(estimate); then per request s.hold(its estimate) before it is sent and
    s.add(cost, release=that estimate) once it is paid. `lock` is the lock the step's
    workers hold while they write to the same connection: the ledger is written
    under it, so it never lands inside a worker's transaction. With no cap set it refuses to
    start (require_window), so no paid path can run uncapped."""

    def __init__(self, conn, stage, label_set, model, lock=None):
        require_window(stage)
        self.conn, self.stage, self.label_set, self.model = conn, stage, label_set, model
        self.lock = lock or threading.Lock()
        self.calls, self.cost, self.held, self.t0, self.at = 0, 0.0, 0.0, time.time(), None

    def check(self, estimate, basis=""):
        with self.lock:
            left = cap_left(self.conn)
        if left is not None and estimate > left:
            raise CapReached(f"{self.stage}: --max-spend would be passed (about US${estimate:.3f} "
                             f"to ask{', ' + basis if basis else ''}; US${max(left, 0):.3f} left); nothing asked")

    def hold(self, estimate):
        """Before each request: CapReached when what is spent, what the requests in flight may cost and
        this one's estimate would pass the cap; else the estimate is held until add(release=...)."""
        with self.lock:
            left = cap_left(self.conn)
            if left is not None and self.held + estimate > left:
                raise CapReached(f"{self.stage}: --max-spend reached before a request (US${max(left or 0, 0):.4f} "
                                 f"left, US${self.held:.4f} in flight); the answers so far are stored")
            self.held += estimate

    def release(self, estimate):
        """A request that was held for ended without a charge."""
        with self.lock:
            self.held = max(self.held - estimate, 0.0)

    def _write(self):
        from wbg_portfolio.shared import db
        values = (self.calls, round(self.cost, 6), round(time.time() - self.t0, 1))
        if self.at is None:
            self.at = datetime.datetime.now(datetime.timezone.utc)
            db.execute(self.conn, f"INSERT INTO {db.STORE}.spend (at, stage, label_set, model, calls, "
                       f"cost_usd, seconds) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                       (self.at, self.stage, self.label_set, self.model, *values))
        else:
            db.execute(self.conn, f"UPDATE {db.STORE}.spend SET calls = %s, cost_usd = %s, seconds = %s "
                       f"WHERE at = %s AND stage IS NOT DISTINCT FROM %s AND label_set IS NOT DISTINCT FROM %s "
                       f"AND model IS NOT DISTINCT FROM %s",
                       (*values, self.at, self.stage, self.label_set, self.model))
        self.conn.commit()

    def add(self, cost, calls=1, check=True, release=0.0):
        """What one call (or `calls` calls) paid: into the ledger at once, with the estimate held for it
        released in the same step; CapReached when the cap is passed (check=False records it only: a
        request that was in flight when the cap was reached)."""
        with self.lock:
            self.calls += calls
            self.cost += cost
            self.held = max(self.held - release, 0.0)
            self._write()
            left = cap_left(self.conn)
        if check and left is not None and left < 0:
            raise CapReached(f"{self.stage}: --max-spend reached after {self.calls:,} calls; "
                             f"the answers so far are stored")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.calls:
            with self.lock:
                self._write()               # the step's last seconds
        return False


# ----------------------------------------------------------- the cap's window
#
# --max-spend caps a run as a whole. A run that stops before it ends (a kill, a
# failed request, the cap) and is started again with the same command keeps the
# window it opened, so what the earlier attempts spent counts against the same
# cap; the window closes when that command ends without error.

def _windows_path(data):
    from wbg_portfolio.shared.paths import where
    return where(data, "reports", "spend_windows.json")


def _windows(data):
    """The open windows; none when the file is missing. A file that cannot be read is an error: read
    as empty, a restarted run would forget what the interrupted attempt spent."""
    path = _windows_path(data)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            windows = json.load(fh)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"spend: {path} cannot be read ({exc}); it holds when each unfinished run's "
                         f"cap was opened. Mend it, or delete it to count every cap from now") from None
    if not isinstance(windows, dict):
        raise SystemExit(f"spend: {path} is not an object of windows; mend it, or delete it to count "
                         f"every cap from now")
    return windows


def open_window(data, command, cap):
    """Set the cap for this process (and the stages it starts) and return a line saying so.
    `command` names the run (its stages and selection, not the cap): the same command
    started again before it ended keeps its window."""
    from wbg_portfolio.shared import files
    from wbg_portfolio.shared import db
    key = json.dumps({"store": db.STORE, **command}, sort_keys=True)
    windows = _windows(data)
    since = windows.get(key)
    if not since:
        since = utc_stamp()
        windows[key] = since
        files.write_atomic(_windows_path(data), json.dumps(windows, indent=1, sort_keys=True))
        note = ""
    else:
        note = " (the same command started then and did not end; what it spent counts)"
    os.environ["WBG_SPEND_CAP_USD"] = f"{cap:.4f}"
    os.environ["WBG_SPEND_SINCE"] = since
    return f"spend cap US${cap:.2f}, counted from {since}{note}"


def require_max_spend(max_spend, what, expect="what you expect it to cost"):
    """A command that can pay a model needs --max-spend; what names the command in the refusal."""
    if max_spend is None:
        raise SystemExit(f"{what}; give --max-spend <US$> ({expect}), or --dry-run for the estimate")


def open_paid_window(data, command, max_spend, what, expect="what you expect it to cost"):
    """The one rule for a command that can pay a model: it needs --max-spend, which opens the
    spend window (closed by close_window when the command finishes)."""
    require_max_spend(max_spend, what, expect)
    print(open_window(data, command, max_spend), flush=True)


def close_window(data, command):
    """The command ended without error: its window closes."""
    from wbg_portfolio.shared import files
    from wbg_portfolio.shared import db
    key = json.dumps({"store": db.STORE, **command}, sort_keys=True)
    windows = _windows(data)
    if windows.pop(key, None):
        files.write_atomic(_windows_path(data), json.dumps(windows, indent=1, sort_keys=True))
