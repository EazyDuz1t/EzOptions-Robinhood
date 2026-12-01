"""Robinhood Trading MCP client: OAuth 2.1 (PKCE), sync bridge, read-only tool calls."""
import asyncio
import json
import os
import sys
import threading
import time
import webbrowser
from contextlib import AsyncExitStack
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

import httpx2
from mcp import ClientSession
from mcp.client.auth import AuthorizationCodeResult, OAuthClientProvider, TokenStorage
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken
from pydantic import AnyUrl

DEFAULT_URL = "https://agent.robinhood.com/mcp/trading"


class RobinhoodMCPError(Exception):
    """Any Robinhood MCP failure."""


class RobinhoodAuthRequired(RobinhoodMCPError):
    """Interactive Robinhood login is needed."""


# This app never touches order/trading tools.
READ_ONLY_TOOLS = frozenset({
    "get_option_chains", "get_option_instruments", "get_option_quotes",
    "get_equity_quotes", "get_equity_fundamentals", "get_equity_historicals",
    "get_indexes", "get_index_quotes", "get_index_historicals",
})


class FileTokenStorage(TokenStorage):
    """Persist OAuth tokens and dynamic client registration in a 0600 JSON file."""

    def __init__(self, path: str):
        self.path = path

    def _load(self) -> dict:
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, data: dict) -> None:
        os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.path)

    async def get_tokens(self):
        t = self._load().get("tokens")
        if not t:
            return None
        try:
            return OAuthToken.model_validate(t)
        except Exception:
            return None

    async def set_tokens(self, tokens) -> None:
        data = self._load()
        data["tokens"] = tokens.model_dump(mode="json")
        data["tokens_saved_at"] = time.time()
        self._save(data)

    async def get_client_info(self):
        c = self._load().get("client_info")
        if not c:
            return None
        try:
            return OAuthClientInformationFull.model_validate(c)
        except Exception:
            return None

    async def set_client_info(self, client_info) -> None:
        data = self._load()
        data["client_info"] = client_info.model_dump(mode="json")
        self._save(data)


class RobinhoodMCP:
    """Synchronous facade over the async MCP client session."""

    def __init__(self, url=None, token_file=None, oauth_port=None):
        self.url = url or os.getenv("RH_MCP_URL", DEFAULT_URL)
        self.token_file = os.path.expanduser(
            token_file or os.getenv("RH_TOKEN_FILE", "~/.ezoptions-robinhood/oauth.json"))
        self.oauth_port = int(oauth_port or os.getenv("RH_OAUTH_PORT", "8765"))
        self.interactive = True
        self._loop = None
        self._thread = None
        self._stack = None
        self._session = None
        self._reconnect_lock = threading.Lock()
        self._storage = FileTokenStorage(self.token_file)

    # ---- lifecycle -------------------------------------------------
    def _ensure_loop(self):
        if self._loop is None:
            self._loop = asyncio.new_event_loop()
            self._thread = threading.Thread(target=self._loop.run_forever, daemon=True, name="rh-mcp-loop")
            self._thread.start()

    def start(self, interactive: bool = True) -> None:
        self.interactive = interactive
        self._ensure_loop()
        fut = asyncio.run_coroutine_threadsafe(self._connect(), self._loop)
        fut.result(None if interactive else 60)

    async def _redirect_handler(self, auth_url: str) -> None:
        if not self.interactive:
            raise RobinhoodAuthRequired("Robinhood login required: run `python rh_mcp.py login`")
        print("Opening Robinhood login in your browser…")
        print(f"If it does not open, visit:\n{auth_url}")
        webbrowser.open(auth_url)

    async def _callback_handler(self) -> AuthorizationCodeResult:
        result, done = {}, threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                u = urlparse(self.path)
                if u.path != "/callback":
                    self.send_response(404)
                    self.end_headers()
                    return
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                result.update(q)
                body = ("<html><body><h3>Robinhood connected. You can close this tab and "
                        "return to EzOptions.</h3></body></html>" if "code" in q else
                        "<html><body><h3>Robinhood login failed. Return to the terminal.</h3></body></html>")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body.encode())
                done.set()

            def log_message(self, *a):
                pass

        try:
            server = HTTPServer(("127.0.0.1", self.oauth_port), Handler)
        except OSError:
            raise RobinhoodMCPError(f"OAuth callback port {self.oauth_port} is in use; set RH_OAUTH_PORT")
        server.timeout = 0.5

        def serve():
            end = time.time() + 300
            while not done.is_set() and time.time() < end:
                server.handle_request()

        t = threading.Thread(target=serve, daemon=True)
        t.start()

        if sys.stdin is not None and sys.stdin.isatty():
            # WSL/remote setups often can't reach the listener: accept the pasted redirect URL too.
            print("If the browser tab can't connect to localhost, paste the full callback URL here and press Enter:")

            def paste():
                try:
                    line = sys.stdin.readline().strip()
                except Exception:
                    return
                if "code=" in line and not done.is_set():
                    result.update({k: v[0] for k, v in parse_qs(urlparse(line).query).items()})
                    done.set()

            threading.Thread(target=paste, daemon=True).start()
        try:
            await asyncio.to_thread(t.join, 305)
        finally:
            server.server_close()
        if "code" not in result:
            raise RobinhoodAuthRequired(
                f"Robinhood login failed: {result.get('error', 'timeout')} {result.get('error_description', '')}".strip())
        return AuthorizationCodeResult(code=result["code"], state=result.get("state"), iss=result.get("iss"))

    async def _connect(self) -> None:
        await self._close_async()
        oauth = OAuthClientProvider(
            server_url=self.url,
            client_metadata=OAuthClientMetadata(
                client_name="EzOptions-Robinhood",
                redirect_uris=[AnyUrl(f"http://localhost:{self.oauth_port}/callback")],
                grant_types=["authorization_code", "refresh_token"],
                response_types=["code"],
                scope="internal",
            ),
            storage=self._storage,
            redirect_handler=self._redirect_handler,
            callback_handler=self._callback_handler,
        )
        stack = AsyncExitStack()
        try:
            hc = await stack.enter_async_context(
                httpx2.AsyncClient(auth=oauth, timeout=httpx2.Timeout(30.0, read=300.0)))
            read, write = await stack.enter_async_context(streamable_http_client(self.url, http_client=hc))
            session = await stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
        except BaseException:
            await stack.aclose()
            raise
        self._stack, self._session = stack, session

    async def _close_async(self) -> None:
        stack, self._stack, self._session = self._stack, None, None
        if stack is not None:
            try:
                await stack.aclose()
            except BaseException:
                pass

    def close(self) -> None:
        if self._loop is not None:
            try:
                asyncio.run_coroutine_threadsafe(self._close_async(), self._loop).result(10)
            except Exception:
                pass

    def logout(self) -> None:
        self.close()
        try:
            os.remove(self.token_file)
        except OSError:
            pass

    # ---- tool calls ------------------------------------------------
    async def _call_async(self, tool, args):
        if self._session is None:
            raise ConnectionError("not connected")
        return await self._session.call_tool(tool, args)

    @staticmethod
    def _parse(tool, result) -> dict:
        text = "".join(getattr(c, "text", "") for c in (result.content or []))
        if result.is_error:
            raise RobinhoodMCPError(f"{tool}: {text[:300]}")
        sc = getattr(result, "structured_content", None)
        if isinstance(sc, dict) and "data" in sc:
            return sc["data"]
        try:
            payload = json.loads(text, strict=False)
        except ValueError:
            raise RobinhoodMCPError(f"{tool}: unparseable response: {text[:200]}")
        if isinstance(payload, dict) and "data" in payload:
            return payload["data"]
        return payload

    def call(self, tool: str, args: dict, timeout: float = 30.0) -> dict:
        """Call a read-only tool; return its parsed ``data`` object."""
        if tool not in READ_ONLY_TOOLS:
            raise RobinhoodMCPError(f"Tool {tool} is not allowed (read-only app)")
        if self._loop is None:
            raise RobinhoodMCPError("Robinhood MCP not started")
        args = {k: v for k, v in args.items() if v is not None}
        for attempt in (0, 1):
            try:
                result = asyncio.run_coroutine_threadsafe(
                    self._call_async(tool, args), self._loop).result(timeout)
                return self._parse(tool, result)
            except RobinhoodMCPError:
                raise
            except Exception:
                if attempt:
                    raise
                self._reconnect()

    def _reconnect(self) -> None:
        broken = self._session
        with self._reconnect_lock:
            if self._session is not broken and self._session is not None:
                return  # another thread already reconnected
            self.interactive = False
            asyncio.run_coroutine_threadsafe(self._connect(), self._loop).result(60)

    # ---- status ----------------------------------------------------
    def token_status(self) -> dict:
        st = {"token_file": self.token_file, "token_exists": False,
              "access_expires_in_minutes": None, "access_valid": None,
              "has_refresh_token": False, "api_ok": None, "api_message": None, "error": None}
        try:
            with open(self.token_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            tok = data.get("tokens") or {}
            st["token_exists"] = bool(tok)
            st["has_refresh_token"] = bool(tok.get("refresh_token"))
            exp = tok.get("expires_in")
            saved = data.get("tokens_saved_at")
            if exp is not None and saved is not None:
                mins = (saved + float(exp) - time.time()) / 60.0
                st["access_expires_in_minutes"] = mins
                st["access_valid"] = mins > 0
        except FileNotFoundError:
            st["error"] = "No Robinhood token; run `python rh_mcp.py login`"
        except Exception as e:
            st["error"] = f"Token file unreadable: {e}"
        try:
            self.call("get_indexes", {"symbols": ["SPX"]}, timeout=15)
            st["api_ok"] = True
        except Exception as e:
            st["api_ok"] = False
            st["api_message"] = str(e)[:120]
        return st


def main() -> None:
    """CLI: ``python rh_mcp.py login|status|logout``."""
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    mcp = RobinhoodMCP()
    if cmd == "logout":
        mcp.logout()
        print("Logged out.")
    elif cmd == "login":
        mcp.start(interactive=True)
        data = mcp.call("get_indexes", {"symbols": ["SPX"]})
        idx = (data.get("indexes") or [{}])[0]
        print(f"Logged in. SPX index id: {idx.get('id')}")
        mcp.close()
    elif cmd == "status":
        try:
            mcp.start(interactive=False)
        except Exception as e:
            print(f"not connected: {e}")
        print(json.dumps(mcp.token_status(), indent=2))
        mcp.close()
    else:
        print("usage: python rh_mcp.py login|status|logout")


if __name__ == "__main__":
    main()
