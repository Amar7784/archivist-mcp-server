"""Record a real session against the server over stdio, the way Claude Desktop or Claude Code runs it.

Two clients share one knowledge base: an AI agent (contributor) and a human reviewer (reviewer).
Writes docs/example-session.md and docs/session.json (used by render_screenshots.py).

    python scripts/demo_session.py
"""
import json
import sys
import tempfile
from pathlib import Path

import anyio
from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"


def server(role: str, actor: str, state_dir: str) -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "archivist", "--role", role, "--actor", actor, "--state-dir", state_dir],
        cwd=str(ROOT),
    )


class Recorder:
    def __init__(self) -> None:
        self.steps: list[dict] = []

    async def call(self, client: Client, who: str, tool: str, args: dict, keep=None) -> dict | None:
        r = await client.call_tool(tool, args)
        if r.is_error:
            out = {"error": r.content[0].text}
        else:
            out = r.structured_content
            if keep:
                out = keep(out)
        self.steps.append({"who": who, "kind": "tool", "name": tool, "args": args, "result": out, "is_error": r.is_error})
        return None if r.is_error else r.structured_content

    async def read(self, client: Client, who: str, uri: str, keep=None) -> object:
        text = (await client.read_resource(uri)).contents[0].text
        data = json.loads(text)
        self.steps.append({"who": who, "kind": "resource", "name": uri, "args": {}, "result": keep(data) if keep else data, "is_error": False})
        return data

    def note(self, who: str, text: str) -> None:
        self.steps.append({"who": who, "kind": "note", "name": text, "args": {}, "result": None, "is_error": False})


def results_only(out: dict) -> dict:
    keys = ("citation", "doc_id", "section", "snippet", "relevance", "flags")
    return {
        "found": out["found"],
        "results": [{k: r[k] for k in keys if r.get(k) or k in ("citation", "doc_id")} for r in out["results"]],
        "message": out["message"],
    }


def draft_brief(out: dict) -> dict:
    return {k: out[k] for k in ("draft_id", "title", "status", "author", "sources", "review_comment", "next_step") if out.get(k) is not None}


async def main() -> None:
    rec = Recorder()
    state = tempfile.mkdtemp(prefix="archivist-demo-")
    async with Client(server("contributor", "ai-agent", state)) as agent, Client(server("reviewer", "mei", state)) as mei:
        agent_tools = [t.name for t in (await agent.list_tools()).tools]
        mei_tools = [t.name for t in (await mei.list_tools()).tools]
        rec.steps.append({"who": "ai-agent", "kind": "list", "name": "tools/list", "args": {}, "result": agent_tools, "is_error": False})
        rec.steps.append({"who": "mei", "kind": "list", "name": "tools/list", "args": {}, "result": mei_tools, "is_error": False})

        await rec.call(agent, "ai-agent", "search_documents", {"query": "What is the hotel limit in London?", "top_k": 2}, results_only)
        await rec.call(agent, "ai-agent", "search_documents", {"query": "What is our parental leave policy?"}, results_only)
        await rec.call(agent, "ai-agent", "search_documents", {"query": "Cloudhost renewal price", "top_k": 3}, results_only)

        hits = await rec.call(agent, "ai-agent", "search_documents", {"query": "What is new in Pulse 3.2?", "top_k": 2}, results_only)
        sources = sorted({r["doc_id"] for r in hits["results"]})
        await rec.call(
            agent, "ai-agent", "create_draft",
            {"title": "Pulse 3.2 announcement", "body": "Pulse 3.2 is out. Cohort charts split by plan and channel, "
             "Slack alerts link to the chart that moved, and Scale gets a Snowflake connector.", "sources": ["handbook/hotel-perks"]},
        )
        draft = await rec.call(
            agent, "ai-agent", "create_draft",
            {"title": "Pulse 3.2 announcement", "body": "Pulse 3.2 is out. Cohort charts split by plan and channel, "
             "Slack alerts link to the chart that moved, and Scale gets a Snowflake connector.", "sources": sources},
            draft_brief,
        )
        await rec.call(agent, "ai-agent", "submit_for_review", {"draft_id": draft["draft_id"]}, draft_brief)
        rec.note("ai-agent", "The agent's server has no approve_draft tool, so it stops here and tells the user the draft waits for review.")

        await rec.read(mei, "mei", "archivist://review-queue", lambda q: [{k: d[k] for k in ("draft_id", "title", "author", "status")} for d in q])
        await rec.call(
            mei, "mei", "reject_draft",
            {"draft_id": draft["draft_id"], "reason": "Say the Snowflake connector sits next to BigQuery on Scale."}, draft_brief,
        )
        await rec.call(
            agent, "ai-agent", "update_draft",
            {"draft_id": draft["draft_id"], "body": "Pulse 3.2 is out. Cohort charts split by plan and channel, Slack "
             "alerts link to the chart that moved, and Scale gets a Snowflake connector next to BigQuery."}, draft_brief,
        )
        await rec.call(agent, "ai-agent", "submit_for_review", {"draft_id": draft["draft_id"]}, draft_brief)
        await rec.call(
            mei, "mei", "approve_draft", {"draft_id": draft["draft_id"], "comment": "Approved"},
            lambda d: {k: d[k] for k in ("doc_id", "title", "kind", "owner")},
        )
        await rec.call(agent, "ai-agent", "search_documents", {"query": "Pulse 3.2 announcement", "kinds": ["published"]}, results_only)
        await rec.read(mei, "mei", "archivist://audit-log", lambda log: [f"{e['actor']} ({e['role']}): {e['action']} {e['target']}" for e in log])

    DOCS.mkdir(exist_ok=True)
    (DOCS / "session.json").write_text(json.dumps(rec.steps, indent=2), encoding="utf-8")
    (DOCS / "example-session.md").write_text(to_markdown(rec.steps), encoding="utf-8")
    print(f"recorded {len(rec.steps)} steps to docs/example-session.md")


def to_markdown(steps: list[dict]) -> str:
    out = [
        "# Example session",
        "",
        "Recorded by `scripts/demo_session.py`: two real MCP clients talk to the server over stdio and share one "
        "knowledge base. `ai-agent` runs with `--role contributor` (what you would give an AI agent) and `mei` with "
        "`--role reviewer` (a person). Results are trimmed to the interesting fields; run the script to see them whole.",
        "",
    ]
    for i, s in enumerate(steps, 1):
        if s["kind"] == "note":
            out += [f"> {s['name']}", ""]
            continue
        label = {"tool": "call", "resource": "read", "list": "list"}[s["kind"]]
        out.append(f"### {i}. `{s['who']}` {label} `{s['name']}`")
        out.append("")
        if s["args"]:
            out += ["```json", json.dumps(s["args"], indent=2), "```", ""]
        out += ["Result" + (" (tool error):" if s["is_error"] else ":"), "", "```json", json.dumps(s["result"], indent=2), "```", ""]
    return "\n".join(out)


if __name__ == "__main__":
    anyio.run(main)
