import os
import sys
from datetime import datetime, timezone

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rh_mcp import RobinhoodMCP, RobinhoodMCPError  # noqa: E402
from rh_market import RobinhoodMarketData, occ_symbol  # noqa: E402

D = "2026-12-01"


class FakeMCP:
    def __init__(self):
        self.calls = []

    def call(self, tool, args, timeout=30.0):
        self.calls.append((tool, args))
        if tool == "get_option_chains":
            return {"chains": [
                {"id": "c-pm", "symbol": "SPXW", "expiration_dates": [D], "settle_on_open": False},
                {"id": "c-am", "symbol": "SPX", "expiration_dates": [D], "settle_on_open": True}]}
        if tool == "get_option_instruments":
            cid, cur = args["chain_id"], args.get("cursor")
            if cid == "c-pm" and cur is None:
                return {"instruments": [{"id": "i1", "expiration_date": D, "strike_price": "7400.0000", "type": "call"}],
                        "next": "p2"}
            if cid == "c-pm":
                return {"instruments": [{"id": "i2", "expiration_date": D, "strike_price": "7400.0000", "type": "put"},
                                        {"id": "i3", "expiration_date": D, "strike_price": "7500.0000", "type": "call"}],
                        "next": None}
            return {"instruments": [{"id": "i4", "expiration_date": D, "strike_price": "7400.0000", "type": "call"}],
                    "next": None}
        if tool == "get_option_quotes":
            res = {"i1": 0.1549, "i2": None, "i4": 0.2}
            return {"results": [{"quote": {"instrument_id": k, "bid_price": "1.0", "ask_price": "1.2",
                                           "mark_price": "1.1", "adjusted_mark_price": "1.1",
                                           "implied_volatility": v, "open_interest": "5", "volume": "3"}}
                                for k, v in res.items() if k in args["instrument_ids"]]}
        if tool == "get_index_quotes":
            return {"quotes": [{"value": "7400.5"}]}
        if tool == "get_indexes":
            return {"indexes": [{"id": "idx1", "symbol": "SPX"}]}
        if tool == "get_index_historicals":
            if args["interval"] == "day":
                return {"results": [{"bars": [{"begins_at": "2026-11-30T05:00:00Z", "close_value": "7300.0"}]}]}
            return {"results": [{"bars": [{"begins_at": "2026-12-01T14:30:00Z", "high_value": "7410", "low_value": "7390"}]}]}
        if tool == "get_equity_quotes":
            return {"results": [{"quote": {"last_trade_price": "110", "previous_close": "100"}}]}
        if tool == "get_equity_fundamentals":
            return {"results": [{"high": "112", "low": "99"}]}
        if tool == "get_equity_historicals":
            return {"results": [{"bars": [
                {"begins_at": "2026-12-01T14:30:00Z", "open_price": "1", "high_price": "2", "low_price": "0.5",
                 "close_price": "1.5", "volume": 10},
                {"begins_at": "2026-12-01T14:31:00Z", "open_price": "1", "high_price": "1", "low_price": "1",
                 "close_price": "1", "volume": 0, "interpolated": True}]}]}
        raise AssertionError(tool)


def test_occ_symbol():
    s = occ_symbol("SPXW", D, "call", 7400.0)
    assert s == "SPXW  261201C07400000"
    assert s[:-15].strip() == "SPXW"


def test_option_chain():
    md = RobinhoodMarketData(FakeMCP())
    ch = md.option_chain("$SPX", D, D)
    assert ch["underlyingPrice"] == 7400.5
    calls = ch["callExpDateMap"]
    key = next(k for k in calls if k.startswith(D + ":"))
    cs = calls[key]["7400.0"]
    by_root = {c["symbol"][:6].strip(): c for c in cs}
    assert by_root["SPXW"]["volatility"] == pytest.approx(15.49)
    assert by_root["SPXW"]["settlementType"] == "P"
    assert by_root["SPX"]["settlementType"] == "A"
    assert by_root["SPX"]["inTheMoney"] is True
    put = ch["putExpDateMap"][key]["7400.0"][0]
    assert put["volatility"] == -999.0
    assert "7500.0" not in calls[key]  # no quote -> skipped


def test_equity_quote_and_history():
    md = RobinhoodMarketData(FakeMCP())
    q = md.quote("SPY")["quote"]
    assert q["netChange"] == 10 and q["netPercentChange"] == 10.0
    assert q["highPrice"] == 112 and q["lowPrice"] == 99
    h = md.price_history("SPY", "minute", datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert len(h) == 1
    assert h[0]["datetime"] == int(datetime(2026, 12, 1, 14, 30, tzinfo=timezone.utc).timestamp() * 1000)


def test_index_quote():
    md = RobinhoodMarketData(FakeMCP())
    q = md.quote("$SPX")["quote"]
    assert q["lastPrice"] == 7400.5 and q["netChange"] == pytest.approx(100.5)


def test_allowlist():
    with pytest.raises(RobinhoodMCPError):
        RobinhoodMCP().call("place_equity_order", {})


def test_parse_call_tool_result():
    from mcp.types import CallToolResult, TextContent
    ok = CallToolResult(content=[TextContent(type="text", text='{"data": {"x": "a\tb"}, "guide": "g"}')])
    assert RobinhoodMCP._parse("get_indexes", ok) == {"x": "a\tb"}
    bad = CallToolResult(content=[TextContent(type="text", text="rate limited")], is_error=True)
    with pytest.raises(RobinhoodMCPError, match="rate limited"):
        RobinhoodMCP._parse("get_indexes", bad)
