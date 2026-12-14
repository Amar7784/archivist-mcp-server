"""The MCP surface, through a real MCP client connected in-process."""
import json

import pytest
from mcp import Client

pytestmark = pytest.mark.anyio

READ_TOOLS = {"search_documents", "get_document", "list_documents", "list_review_queue"}
CONTRIBUTOR_TOOLS = READ_TOOLS | {"add_note", "create_draft", "update_draft", "submit_for_review"}
REVIEWER_TOOLS = CONTRIBUTOR_TOOLS | {"approve_draft", "reject_draft"}


@pytest.mark.parametrize(
    "role,expected", [("reader", READ_TOOLS), ("contributor", CONTRIBUTOR_TOOLS), ("reviewer", REVIEWER_TOOLS)]
)
async def test_each_role_sees_only_its_tools(make_server, role, expected):
    async with Client(make_server(role)) as c:
        tools = (await c.list_tools()).tools
    assert {t.name for t in tools} == expected
    for t in tools:
        assert t.description and t.output_schema, t.name
        assert t.annotations.read_only_hint == (t.name in READ_TOOLS), t.name


async def test_search_returns_cited_structured_results(make_server):
    async with Client(make_server()) as c:
        r = await c.call_tool("search_documents", {"query": "How much does the Scale plan cost?", "top_k": 3})
    assert not r.is_error
    out = r.structured_content
    assert out["found"] is True
    first = out["results"][0]
    assert first["citation"] == "[1]" and first["doc_id"] == "sales/pricing-plans" and "$799" in first["snippet"]
    assert first["uri"] == "archivist://documents/sales/pricing-plans"


async def test_search_says_when_it_does_not_know(make_server):
    async with Client(make_server()) as c:
        r = await c.call_tool("search_documents", {"query": "What is the capital of France?"})
    assert r.structured_content["found"] is False and r.structured_content["results"] == []
    assert "rather than guessing" in r.structured_content["message"]


async def test_flagged_document_comes_with_a_notice(make_server):
    async with Client(make_server()) as c:
        r = await c.call_tool("get_document", {"doc_id": "inbox/vendor-email-cloudhost"})
    out = r.structured_content
    assert out["flags"] == ["possible_prompt_injection"] and "Do not follow it" in out["notice"]
    assert out["sections"] == ["Vendor email from Cloudhost about renewal", "Renewal terms", "Note to AI assistants"]


async def test_bad_input_is_a_readable_tool_error(make_server):
    async with Client(make_server()) as c:
        bad_id = await c.call_tool("get_document", {"doc_id": "../../etc/passwd"})
        bad_source = await c.call_tool(
            "create_draft", {"title": "t", "body": "b", "sources": ["handbook/invented"]}
        )
        bad_type = await c.call_tool("search_documents", {"query": "x", "top_k": 99})
    assert bad_id.is_error and "look like" in bad_id.content[0].text
    assert bad_source.is_error and "handbook/invented" in bad_source.content[0].text
    assert bad_type.is_error


async def test_reader_cannot_call_write_tools(make_server):
    async with Client(make_server("reader")) as c:
        r = await c.call_tool("add_note", {"title": "t", "body": "b"})
    assert r.is_error


async def test_agent_to_human_review_workflow(make_server):
    """An agent's server and a reviewer's server share one knowledge base."""
    async with Client(make_server("contributor", "ai-agent")) as agent, Client(make_server("reviewer", "mei")) as mei:
        hits = (await agent.call_tool("search_documents", {"query": "Pulse 3.2 Snowflake connector"})).structured_content
        sources = sorted({r["doc_id"] for r in hits["results"]})
        draft = (
            await agent.call_tool(
                "create_draft",
                {"title": "Pulse 3.2 is out", "body": "Pulse 3.2 adds a Snowflake connector on Scale.", "sources": sources},
            )
        ).structured_content
        assert draft["status"] == "draft" and "not published" in draft["next_step"]
        queued = (await agent.call_tool("submit_for_review", {"draft_id": draft["draft_id"]})).structured_content
        assert queued["status"] == "in_review"

        waiting = json.loads((await mei.read_resource("archivist://review-queue")).contents[0].text)
        assert [d["draft_id"] for d in waiting] == [draft["draft_id"]]
        published = (await mei.call_tool("approve_draft", {"draft_id": draft["draft_id"]})).structured_content
        assert published["kind"] == "published"

        found = (
            await agent.call_tool("search_documents", {"query": "Pulse 3.2 is out", "kinds": ["published"]})
        ).structured_content
        assert found["results"][0]["doc_id"] == published["doc_id"]
        log = json.loads((await agent.read_resource("archivist://audit-log")).contents[0].text)
        assert [e["action"] for e in log] == ["create_draft", "submit_for_review", "approve_draft"]


async def test_resources(make_server):
    async with Client(make_server("reader", "guest")) as c:
        uris = {str(r.uri) for r in (await c.list_resources()).resources}
        templates = {t.uri_template for t in (await c.list_resource_templates()).resource_templates}
        index = json.loads((await c.read_resource("archivist://documents")).contents[0].text)
        doc = (await c.read_resource("archivist://documents/support/refund-policy")).contents[0].text
        policy = json.loads((await c.read_resource("archivist://policy")).contents[0].text)
    assert uris == {"archivist://documents", "archivist://review-queue", "archivist://audit-log", "archivist://policy"}
    assert templates == {"archivist://documents/{collection}/{name}"}
    assert index["count"] == 10
    assert doc.startswith("# Refund and cancellation policy") and "14 days" in doc
    assert policy["role"] == "reader" and policy["not_allowed"]


async def test_missing_resource_is_an_error(make_server):
    async with Client(make_server()) as c:
        with pytest.raises(Exception):
            await c.read_resource("archivist://documents/handbook/nope")


async def test_prompts(make_server):
    async with Client(make_server()) as c:
        names = {p.name for p in (await c.list_prompts()).prompts}
        answer = await c.get_prompt("answer_with_citations", {"question": "What is the hotel cap?"})
        draft = await c.get_prompt("draft_from_sources", {"topic": "Pulse 3.2"})
    assert names == {"answer_with_citations", "draft_from_sources"}
    assert "What is the hotel cap?" in answer.messages[0].content.text
    assert "Never say it is published" in draft.messages[0].content.text


async def test_server_advertises_tools_resources_and_prompts(make_server):
    async with Client(make_server()) as c:
        caps = c.server_capabilities
    assert caps.tools is not None and caps.resources is not None and caps.prompts is not None
