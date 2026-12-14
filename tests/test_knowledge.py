"""Notes, drafts, the review workflow, permissions and the audit log, at the knowledge-base layer.
These checks hold even if a tool is wired up wrongly, because every write checks the role again."""
import pytest

from archivist.knowledge import InvalidInput, KnowledgeBase, NotFound
from archivist.permissions import Actor, PermissionDenied
from tests.conftest import KB_DIR


def draft_in_review(kb, agent):
    d = kb.create_draft(agent, "Pulse 3.2 announcement", "Pulse 3.2 adds a Snowflake connector.", ["product/release-notes-3-2"])
    return kb.submit(agent, d.draft_id)


def test_note_is_searchable_and_survives_a_restart(kb, agent, state_dir):
    note = kb.add_note(agent, "Acme renewal call", "Acme wants the Snowflake connector before renewing in March.", ["customers"])
    assert note.doc_id.startswith("notes/n-0001-") and note.kind == "note"
    assert kb.search(agent, "Which customer wants Snowflake before renewing?")[0].chunk.doc_id == note.doc_id
    again = KnowledgeBase(KB_DIR, state_dir)
    assert again.get(agent, note.doc_id).body.startswith("Acme wants")


def test_contributor_drafts_and_reviewer_publishes(kb, agent, reviewer):
    d = draft_in_review(kb, agent)
    assert d.status == "in_review"
    assert [x.draft_id for x in kb.queue(reviewer, "in_review")] == [d.draft_id]
    doc = kb.approve(reviewer, d.draft_id, "Looks right")
    assert doc.kind == "published" and doc.owner == "ai-agent"
    assert kb.draft(agent, d.draft_id).status == "published"
    assert kb.search(agent, "Pulse 3.2 announcement", kinds=["published"])[0].chunk.doc_id == doc.doc_id


def test_contributor_can_never_publish(kb, agent):
    d = draft_in_review(kb, agent)
    with pytest.raises(PermissionDenied):
        kb.approve(agent, d.draft_id)
    with pytest.raises(PermissionDenied):
        kb.reject(agent, d.draft_id, "no")
    assert kb.draft(agent, d.draft_id).status == "in_review"


def test_reviewer_cannot_approve_their_own_draft(kb, reviewer):
    d = kb.create_draft(reviewer, "Travel tips", "Book through the travel portal.", ["handbook/expense-policy"])
    kb.submit(reviewer, d.draft_id)
    with pytest.raises(PermissionDenied, match="own draft"):
        kb.approve(reviewer, d.draft_id)


def test_changes_requested_then_resubmitted(kb, agent, reviewer):
    d = draft_in_review(kb, agent)
    with pytest.raises(InvalidInput):
        kb.update_draft(agent, d.draft_id, body="edited while in review")
    sent_back = kb.reject(reviewer, d.draft_id, "Mention the BigQuery connector too.")
    assert sent_back.status == "changes_requested" and "BigQuery" in sent_back.review_comment
    kb.update_draft(agent, d.draft_id, body="Pulse 3.2 adds Snowflake next to BigQuery.")
    assert kb.submit(agent, d.draft_id).status == "in_review"


def test_only_the_author_can_edit(kb, agent):
    d = kb.create_draft(agent, "Draft", "Body", ["sales/pricing-plans"])
    with pytest.raises(PermissionDenied):
        kb.update_draft(Actor("someone-else", "contributor"), d.draft_id, body="hijack")


def test_sources_must_exist_and_are_required_to_submit(kb, agent):
    with pytest.raises(InvalidInput, match="not documents"):
        kb.create_draft(agent, "Made up", "Body", ["handbook/made-up-policy"])
    d = kb.create_draft(agent, "No sources", "Body", [])
    with pytest.raises(InvalidInput, match="at least one source"):
        kb.submit(agent, d.draft_id)


@pytest.mark.parametrize(
    "title,body,tags",
    [("", "body", []), ("x" * 121, "body", []), ("ok", "   ", []), ("ok", "body", ["Bad Tag!"]), ("ok", "b", [f"t{i}" for i in range(9)])],
)
def test_input_validation(kb, agent, title, body, tags):
    with pytest.raises(InvalidInput):
        kb.add_note(agent, title, body, tags)


def test_reader_cannot_write(kb):
    reader = Actor("guest", "reader")
    with pytest.raises(PermissionDenied):
        kb.add_note(reader, "t", "b")
    with pytest.raises(PermissionDenied):
        kb.create_draft(reader, "t", "b", ["sales/pricing-plans"])


@pytest.mark.parametrize("doc_id", ["../../etc/passwd", "/etc/passwd", "handbook/../secrets", "HANDBOOK/x", ""])
def test_document_ids_cannot_escape_the_knowledge_base(kb, agent, doc_id):
    with pytest.raises(InvalidInput):
        kb.get(agent, doc_id)


def test_unknown_document(kb, agent):
    with pytest.raises(NotFound):
        kb.get(agent, "handbook/does-not-exist")


def test_audit_log_records_who_did_what(kb, agent, reviewer):
    d = draft_in_review(kb, agent)
    kb.approve(reviewer, d.draft_id)
    log = kb.audit_log(reviewer)
    assert [(e["actor"], e["action"]) for e in log] == [
        ("ai-agent", "create_draft"),
        ("ai-agent", "submit_for_review"),
        ("mei", "approve_draft"),
    ]


def test_two_processes_see_each_others_changes(state_dir, agent, reviewer):
    agent_kb, reviewer_kb = KnowledgeBase(KB_DIR, state_dir), KnowledgeBase(KB_DIR, state_dir)
    d = draft_in_review(agent_kb, agent)
    reviewer_kb.approve(reviewer, d.draft_id)
    assert agent_kb.draft(agent, d.draft_id).status == "published"
