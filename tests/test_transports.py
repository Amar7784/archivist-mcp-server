"""The real transports: stdio as a subprocess (how Claude Desktop and Claude Code run it) and
streamable HTTP with a bearer token (how it runs in Docker)."""
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest
from mcp import Client, StdioServerParameters

from archivist.config import ROOT

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_stdio_subprocess(state_dir, mode):
    """'legacy' uses the initialize handshake that older clients (and most desktop apps today) send."""
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "archivist", "--role", "reader", "--state-dir", str(state_dir)],
        cwd=str(ROOT),
    )
    async with Client(params, mode=mode) as c:
        tools = {t.name for t in (await c.list_tools()).tools}
        r = await c.call_tool("search_documents", {"query": "How many API keys can a workspace create?"})
    assert tools == {"search_documents", "get_document", "list_documents", "list_review_queue"}
    assert r.structured_content["results"][0]["doc_id"] == "product/pulse-api-limits"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def http_server(state_dir):
    port = free_port()
    env = {**os.environ, "ARCHIVIST_HTTP_TOKEN": "test-token", "ARCHIVIST_STATE_DIR": str(state_dir)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "archivist", "--transport", "http", "--port", str(port)],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(f"{base}/health", timeout=1)
            break
        except OSError:
            time.sleep(0.1)
    else:
        proc.kill()
        pytest.fail(proc.stderr.read().decode())
    yield base
    proc.terminate()
    proc.wait(timeout=10)


def test_http_requires_the_token(http_server):
    with urllib.request.urlopen(f"{http_server}/health") as r:
        assert r.status == 200
    req = urllib.request.Request(f"{http_server}/mcp", data=b"{}", headers={"content-type": "application/json"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 401


async def test_http_client_with_token(http_server):
    import httpx2
    from mcp.client.streamable_http import streamable_http_client

    async with httpx2.AsyncClient(headers={"Authorization": "Bearer test-token"}) as http:
        async with Client(streamable_http_client(f"{http_server}/mcp", http_client=http)) as c:
            r = await c.call_tool("search_documents", {"query": "duplicate charge refund"})
    assert r.structured_content["results"][0]["doc_id"] == "support/refund-policy"
