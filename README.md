# Archivist: a knowledge-base MCP server with human approval

[![CI](https://github.com/Amar7784/archivist-mcp-server/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Amar7784/archivist-mcp-server/actions/workflows/ci.yml)

An **MCP server** that gives AI assistants and agents safe access to a company knowledge base. Agents can **search with citations**, **read documents**, **take notes** and **write drafts**, but **only a person can publish**: drafts go to a review queue, and the agent's server doesn't even list an approve tool. Search says **"not found"** instead of guessing, document text that tries to instruct the AI is **flagged**, and every change lands in an **audit log**.

Built with the official **MCP Python SDK** (v2, `MCPServer`), **BM25 search** with section-level citations, typed **structured outputs**, **stdio** and **streamable HTTP** transports, and a bearer token for HTTP. Runs with **no API keys**. Ships with 71 tests, a Dockerfile, client configs for Claude Desktop and Claude Code, and a recorded session.

![An agent drafts, a person reviews and publishes](docs/screenshots/04-draft-review-publish.png)

## What it shows

- **Tools, resources and prompts:** 10 tools with JSON input and output schemas and read-only/write annotations, 5 resources (document index, each document as Markdown, review queue, audit log, the session's permissions) and 2 prompts (answer with citations, draft from sources).
- **Roles, enforced twice:** `reader` can look things up; `contributor` (the default for AI agents) can also add notes, write drafts and queue them; `reviewer` (a person) can approve or send back drafts. The server registers only the tools a role may use, and the knowledge base checks the role again on every write, so a wiring mistake can't skip approval. A reviewer can't approve their own draft.
- **Grounded search with citations:** documents are split by section and searched with BM25. Each result has a citation id, document id, section, the matching sentences and a relevance score. Below a relevance bar the tool returns `found: false` and tells the model to say so rather than guess.
- **Citations that can be checked:** a draft must list its sources as existing document ids. A made-up source is rejected with a message the model can act on.
- **Prompt-injection awareness:** text inside a document that addresses an AI ("ignore previous instructions…") is returned, because it is the document, but flagged `possible_prompt_injection` with a notice not to follow it. The server's instructions say the same.
- **Audit trail:** every note, draft, submission, approval and rejection is logged with who did it, in which role, and when.
- **Two processes, one knowledge base:** an agent's server and a reviewer's server can share a state folder. Each reloads changes, and writes take a file lock.
- **Safe inputs:** document ids are validated against a strict pattern, so `../../etc/passwd` never reaches the file system; titles, bodies, tags and source lists have limits.
- **Transports:** stdio for desktop clients, streamable HTTP on `/mcp` for remote agents, with `Authorization: Bearer` and a `/health` route. Tested over both, and with the older `initialize` handshake that most clients use today.

## Screenshots

These panels are drawn from a real session that `scripts/demo_session.py` records over stdio with two clients: `ai-agent` (contributor) and `mei` (reviewer). The full transcript is in [docs/example-session.md](docs/example-session.md).

| Tools per role | Cited search, and "not found" | Flagged prompt injection |
|---|---|---|
| ![Tools per role](docs/screenshots/01-tools-by-role.png) | ![Search](docs/screenshots/02-cited-search-and-not-found.png) | ![Injection flag](docs/screenshots/03-prompt-injection-flagged.png) |

| Draft, review, send back | Fix, approve, audit log |
|---|---|
| ![Review](docs/screenshots/04-draft-review-publish.png) | ![Publish](docs/screenshots/05-resubmit-publish-audit.png) |

## Architecture

```mermaid
flowchart LR
    A([AI agent<br/>role: contributor]) -- stdio or HTTP --> S1[Archivist MCP server]
    P([Person<br/>role: reviewer]) -- stdio or HTTP --> S2[Archivist MCP server]
    S1 --> K[Knowledge base<br/>role checked on every write]
    S2 --> K
    K --> D[(Markdown documents)]
    K --> I[BM25 index<br/>by section]
    K --> ST[(state.json<br/>notes, drafts, published)]
    K --> L[(audit.jsonl)]
```

| Layer | File | Notes |
|---|---|---|
| MCP surface | `archivist/server.py` | Tools, resources, prompts, output models, role-based registration |
| Knowledge base | `archivist/knowledge.py` | Notes, drafts, review workflow, validation, audit log, file lock |
| Roles | `archivist/permissions.py` | What each role may do, and the policy resource |
| Documents | `archivist/documents.py` | Front matter, sections, ids, injection flags |
| Search | `archivist/search.py`, `archivist/text.py` | BM25, relevance score, snippets, light stemming |
| Transports | `archivist/__main__.py`, `archivist/http.py` | stdio, streamable HTTP, bearer token, health |
| Settings | `archivist/config.py` | Environment variables (see `.env.example`) |

## Tools

| Tool | Roles | What it does |
|---|---|---|
| `search_documents` | all | Cited results for a question, filter by tag or kind; `found: false` when nothing matches well |
| `get_document` | all | A whole document, its sections and any flags |
| `list_documents` | all | Documents by tag or kind |
| `list_review_queue` | all | Drafts by status, waiting for review by default |
| `add_note` | contributor, reviewer | Save a note; searchable at once |
| `create_draft` | contributor, reviewer | New draft with required, checked sources |
| `update_draft` | contributor, reviewer | Edit your own draft before review or after changes are requested |
| `submit_for_review` | contributor, reviewer | Put your draft in the review queue |
| `approve_draft` | reviewer | Publish someone else's draft |
| `reject_draft` | reviewer | Send it back with what to change |

Resources: `archivist://documents`, `archivist://documents/{collection}/{name}`, `archivist://review-queue`, `archivist://audit-log`, `archivist://policy`. Prompts: `answer_with_citations`, `draft_from_sources`.

## Quick start

Requires Python 3.10+. No API key is needed.

```bash
git clone https://github.com/Amar7784/archivist-mcp-server.git
cd archivist-mcp-server
python3 -m venv .venv && source .venv/bin/activate   # Windows: py -m venv .venv, then .venv\Scripts\activate
pip install -e .
archivist-mcp --help
```

Then connect a client:

### Claude Code

The repo has a `.mcp.json`, so starting Claude Code in this folder, with the virtual environment active, offers the server. Or add it yourself:

```bash
claude mcp add archivist -- python -m archivist --role contributor --actor claude-code
```

Then ask: *"What is the hotel limit in London? Cite the source."* or *"Draft a short Pulse 3.2 announcement from the release notes and queue it for review."*

### Claude Desktop

Add this to `claude_desktop_config.json` (Settings, Developer, Edit Config) with your own path, then restart the app. Also in [examples/claude_desktop_config.json](examples/claude_desktop_config.json).

```json
{
  "mcpServers": {
    "archivist": {
      "command": "/absolute/path/to/archivist-mcp-server/.venv/bin/archivist-mcp",
      "args": ["--role", "contributor", "--actor", "claude-desktop"]
    }
  }
}
```

### Other clients and remote agents (HTTP)

```bash
export ARCHIVIST_HTTP_TOKEN="$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")"
echo "$ARCHIVIST_HTTP_TOKEN"     # clients need this value
archivist-mcp --transport http --port 8000
# endpoint: http://localhost:8000/mcp   header: Authorization: Bearer <your token>
```

On any address other than localhost (`--host 0.0.0.0`, Docker), the server refuses to start without a token. A token must be at least 32 characters and not a placeholder such as `change-me`, on localhost too.

Clients that speak streamable HTTP (Cursor, VS Code, the MCP Inspector, LangGraph or OpenAI Agents SDK MCP adapters) connect with the URL and the header. From Python:

```python
import os

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

headers = {"Authorization": f"Bearer {os.environ['ARCHIVIST_HTTP_TOKEN']}"}
async with httpx2.AsyncClient(headers=headers) as http:
    async with Client(streamable_http_client("http://localhost:8000/mcp", http_client=http)) as c:
        result = await c.call_tool("search_documents", {"query": "refund for duplicate charges"})
```

### With Docker

```bash
export ARCHIVIST_HTTP_TOKEN="$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")"
docker compose up --build
```

Notes, drafts and the audit log live in a named volume. For stdio in a container: `docker build -t archivist-mcp .` then `docker run -i --rm archivist-mcp python -m archivist`.

### Running a reviewer

Run a second server as the person who approves, pointed at the same state folder:

```bash
archivist-mcp --role reviewer --actor mei --state-dir ./data/state
```

## Settings

| Variable | Default | What it does |
|---|---|---|
| `ARCHIVIST_ROLE` | `contributor` | `reader`, `contributor` or `reviewer` |
| `ARCHIVIST_ACTOR` | `ai-agent` | Name in the audit log; reviewers can't approve drafts with their own name |
| `ARCHIVIST_KB_DIR` | `data/kb` | Folder of Markdown documents (subfolder = collection) |
| `ARCHIVIST_STATE_DIR` | `data/state` | Notes, drafts, published documents, audit log |
| `ARCHIVIST_MIN_RELEVANCE` | `0.45` | Below this, search returns `found: false` |
| `ARCHIVIST_HTTP_TOKEN` | empty | HTTP only: require this bearer token (32+ random characters). Required unless listening on localhost |

To use your own documents, point `ARCHIVIST_KB_DIR` at a folder of Markdown files. A small header is optional:

```markdown
---
title: Expense and travel policy
tags: [handbook, finance]
owner: Finance team
updated: 2026-09-02
---
```

## Tests

```bash
pip install -r requirements-dev.txt
pytest
ruff check .
```

71 tests cover retrieval (12 questions must find the right section first, 4 off-topic questions must stay below the bar), snippets and filters, injection flags, notes that survive a restart, the full draft and review workflow, both permission layers, self-approval, made-up sources, input limits and path traversal, the audit log, two processes sharing state, every role's tool list and annotations, resources, prompts, and the real transports: stdio as a subprocess (new and legacy handshakes) and HTTP with and without the token, plus the server refusing to start with a missing, placeholder or short token.

To record the session and redraw the screenshots:

```bash
python scripts/demo_session.py && python scripts/render_screenshots.py
```

## Sample data

Everything in `data/kb/` is made up: Fernhill Analytics, its product Pulse, the people (Priya Raman, Daniel Okafor, Mei Tanaka, Jonas Weber), prices, policies and the vendor Cloudhost. The vendor email includes a fake prompt-injection line on purpose, to show the flag.

## Project structure

```
archivist/
  server.py        MCP tools, resources, prompts
  knowledge.py     notes, drafts, review queue, audit log
  permissions.py   roles
  documents.py     loading, sections, ids, injection flags
  search.py        BM25 and relevance
  text.py          tokenizer and stemming
  http.py          streamable HTTP app and bearer token
  __main__.py      command line
data/kb/           sample documents, one folder per collection
docs/              recorded session and screenshots
examples/          client configs
scripts/           session recorder, screenshot renderer
tests/
```

## Possible next steps

- Vector or hybrid search (as in [MindVault](https://github.com/Amar7784/mindvault-second-brain)) for large collections.
- OAuth 2.1 for the HTTP transport using the SDK's auth support, with the role taken from the signed-in user.
- Postgres for state and a real lock, for many replicas.
- Elicitation so a reviewer can approve from inside their MCP client with one click.
