"""Dashboard-shaped market-data adapter built on the Robinhood MCP."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import pytz

from rh_mcp import RobinhoodMCP, RobinhoodMCPError

_ET = pytz.timezone("America/New_York")
_TTL = 3600.0


def rh_symbol(ticker: str) -> str:
    """'$SPX' -> 'SPX'; others unchanged."""
    return ticker[1:] if ticker.startswith("$") else ticker


def is_index(ticker: str) -> bool:
    """Dashboard convention: index tickers start with '$'."""
    return ticker.startswith("$")


def occ_symbol(root: str, expiry: str, kind: str, strike: float) -> str:
    """21-char OCC symbol; upstream option_root() is symbol[:-15].strip()."""
    return (f"{root:<6}{expiry[2:4]}{expiry[5:7]}{expiry[8:10]}"
            f"{'C' if kind == 'call' else 'P'}{round(strike * 1000):08d}")


def _bar(b, field):
    """Bar field: equities use <field>_price, indexes <field>_value."""
    v = b.get(f"{field}_price")
    return b.get(f"{field}_value") if v is None else v


def _f(v, default=None):
    try:
        return float(v) if v is not None else default
    except (TypeError, ValueError):
        return default


class RobinhoodMarketData:
    """Synchronous market-data adapter; symbols use dashboard form ($SPX, SPY)."""

    def __init__(self, mcp: RobinhoodMCP):
        self.mcp = mcp
        self._lock = threading.Lock()
        self._chains = {}
        self._instruments = {}
        self._index_ids = {}
        self._prev_close = {}

    # ---- helpers ---------------------------------------------------
    def _cached(self, store, key, ttl, fetch):
        with self._lock:
            hit = store.get(key)
        if hit and (ttl is None or time.time() - hit[1] < ttl):
            return hit[0]
        val = fetch()
        with self._lock:
            store[key] = (val, time.time())
        return val

    def _chain_list(self, ticker):
        def fetch():
            data = self.mcp.call("get_option_chains", {"underlying_symbol": rh_symbol(ticker)})
            return data.get("chains") or []
        chains = self._cached(self._chains, ticker, _TTL, fetch)
        if not chains:
            raise RobinhoodMCPError(f"Robinhood has no option chain for {ticker}")
        return chains

    def _instrument_list(self, chain_id, expiry):
        def fetch():
            out, cursor = [], None
            while True:
                data = self.mcp.call("get_option_instruments", {
                    "chain_id": chain_id, "expiration_dates": expiry, "cursor": cursor})
                out.extend(data.get("instruments") or [])
                cursor = data.get("next")
                if not cursor:
                    return out
        return self._cached(self._instruments, (chain_id, expiry), _TTL, fetch)

    def _index_id(self, symbol):
        def fetch():
            data = self.mcp.call("get_indexes", {"symbols": [symbol]})
            for ix in data.get("indexes") or []:
                if ix.get("symbol") == symbol:
                    return ix["id"]
            raise RobinhoodMCPError(f"Robinhood has no index {symbol}")
        return self._cached(self._index_ids, symbol, None, fetch)

    # ---- public API ------------------------------------------------
    def option_expirations(self, ticker: str) -> list:
        """Sorted union of expiration dates over all chains."""
        return sorted({d for c in self._chain_list(ticker) for d in c.get("expiration_dates") or []})

    def option_chain(self, ticker: str, from_date: str, to_date: str) -> dict:
        """Build a call/put expiry-map chain dict for expirations in [from_date, to_date]."""
        chains = self._chain_list(ticker)
        jobs = [(c, d) for c in chains for d in (c.get("expiration_dates") or [])
                if from_date <= d <= to_date]
        with ThreadPoolExecutor(max_workers=8) as pool:
            inst_lists = list(pool.map(lambda j: self._instrument_list(j[0]["id"], j[1]), jobs))
            insts = [(c, d, i) for (c, d), lst in zip(jobs, inst_lists) for i in lst]
            ids = [i["id"] for _, _, i in insts]
            batches = [ids[k:k + 100] for k in range(0, len(ids), 100)]
            quotes = {}
            for res in pool.map(
                    lambda b: self.mcp.call("get_option_quotes", {"instrument_ids": b}), batches):
                for r in res.get("results") or []:
                    q = r.get("quote") or r
                    if q.get("instrument_id"):
                        quotes[q["instrument_id"]] = q
            spot = self.quote(ticker)["quote"]["lastPrice"]

        today = datetime.now(_ET).date()
        out = {"symbol": ticker, "underlyingPrice": spot, "callExpDateMap": {}, "putExpDateMap": {}}
        for chain, expiry, inst in insts:
            q = quotes.get(inst["id"])
            if not q:
                continue
            kind = inst["type"]
            strike = float(inst["strike_price"])
            mark = _f(q.get("adjusted_mark_price")) or _f(q.get("mark_price")) or 0.0
            iv = _f(q.get("implied_volatility"))
            contract = {
                "symbol": occ_symbol(chain["symbol"], expiry, kind, strike),
                "strikePrice": strike,
                # Robinhood exposes no last-trade price; mark makes side inference neutral.
                "last": mark,
                "bid": _f(q.get("bid_price"), 0.0),
                "ask": _f(q.get("ask_price"), 0.0),
                "totalVolume": int(_f(q.get("volume"), 0) or 0),
                "openInterest": int(_f(q.get("open_interest"), 0) or 0),
                "volatility": iv * 100 if iv else -999.0,
                "inTheMoney": strike < spot if kind == "call" else strike > spot,
                "settlementType": "A" if chain.get("settle_on_open") else "P",
            }
            dte = (date.fromisoformat(expiry) - today).days
            mp = out["callExpDateMap"] if kind == "call" else out["putExpDateMap"]
            mp.setdefault(f"{expiry}:{dte}", {}).setdefault(f"{strike:.1f}", []).append(contract)
        return out

    def quote(self, ticker: str) -> dict:
        """Return {'symbol', 'quote': {lastPrice, netChange, netPercentChange, highPrice, lowPrice}}."""
        s = rh_symbol(ticker)
        if is_index(ticker):
            return {"symbol": ticker, "quote": self._index_quote(s)}
        qd = self.mcp.call("get_equity_quotes", {"symbols": [s]})
        rows = qd.get("results") or []
        if not rows:
            raise RobinhoodMCPError(f"No quote for {ticker}")
        q = rows[0].get("quote") or rows[0]
        bid, ask = _f(q.get("bid_price")), _f(q.get("ask_price"))
        last = _f(q.get("last_trade_price"))
        if last is None and bid and ask:
            last = (bid + ask) / 2
        if last is None:
            raise RobinhoodMCPError(f"No price for {ticker}")
        prev = _f(q.get("previous_close"), 0.0)
        out = {"lastPrice": last, "netChange": last - prev,
               "netPercentChange": round((last - prev) / prev * 100, 2) if prev else 0}
        try:
            fd = self.mcp.call("get_equity_fundamentals", {"symbols": [s]})
            fr = (fd.get("results") or [{}])[0]
            hi, lo = _f(fr.get("high")), _f(fr.get("low"))
            if hi is not None and lo is not None:
                out["highPrice"], out["lowPrice"] = hi, lo
        except Exception:
            pass
        return {"symbol": ticker, "quote": out}

    def _index_quote(self, s):
        qd = self.mcp.call("get_index_quotes", {"symbols": [s]})
        rows = qd.get("quotes") or []
        if not rows:
            raise RobinhoodMCPError(f"No quote for ${s}")
        last = _f(rows[0].get("value"))
        if last is None:
            raise RobinhoodMCPError(f"No value for ${s}")
        iid = self._index_id(s)
        now = datetime.now(timezone.utc)
        today = datetime.now(_ET).date()

        def fetch_prev():
            d = self.mcp.call("get_index_historicals", {
                "instrument_ids": [iid], "interval": "day",
                "start_time": (now - timedelta(days=10)).isoformat()})
            bars = ((d.get("results") or [{}])[0]).get("bars") or []
            closes = [b for b in bars if b.get("begins_at", "")[:10] < today.isoformat()
                      and not b.get("interpolated")]
            return _f(_bar(closes[-1], "close")) if closes else None
        prev = self._cached(self._prev_close, (s, today), None, fetch_prev)
        out = {"lastPrice": last}
        if prev:
            out["netChange"] = last - prev
            out["netPercentChange"] = round((last - prev) / prev * 100, 2)
        else:
            out["netChange"], out["netPercentChange"] = 0.0, 0
        try:
            open_et = _ET.localize(datetime.combine(today, datetime.min.time().replace(hour=9, minute=30)))
            d = self.mcp.call("get_index_historicals", {
                "instrument_ids": [iid], "interval": "5minute",
                "start_time": open_et.astimezone(timezone.utc).isoformat()})
            bars = [b for b in (((d.get("results") or [{}])[0]).get("bars") or [])
                    if not b.get("interpolated")]
            if bars:
                out["highPrice"] = max(max(_f(_bar(b, "high")) for b in bars), last)
                out["lowPrice"] = min(min(_f(_bar(b, "low")) for b in bars), last)
        except Exception:
            pass
        return out

    def price_history(self, ticker: str, interval: str, start: datetime, end: datetime = None) -> list:
        """OHLCV bars as [{datetime(ms), open, high, low, close, volume}]."""
        s = rh_symbol(ticker)
        st = start.isoformat()
        en = end.isoformat() if end else None
        if is_index(ticker):
            d = self.mcp.call("get_index_historicals", {
                "instrument_ids": [self._index_id(s)], "interval": interval,
                "start_time": st, "end_time": en}, timeout=60)
        else:
            d = self.mcp.call("get_equity_historicals", {
                "symbols": [s], "interval": interval, "start_time": st,
                "end_time": en, "bounds": "regular"}, timeout=60)
        bars = ((d.get("results") or [{}])[0]).get("bars") or []
        out = []
        for b in bars:
            if b.get("interpolated"):
                continue
            ts = datetime.fromisoformat(b["begins_at"].replace("Z", "+00:00"))
            out.append({"datetime": int(ts.timestamp() * 1000),
                        "open": float(_bar(b, "open")), "high": float(_bar(b, "high")),
                        "low": float(_bar(b, "low")), "close": float(_bar(b, "close")),
                        "volume": int(_f(b.get("volume"), 0) or 0)})
        return out
