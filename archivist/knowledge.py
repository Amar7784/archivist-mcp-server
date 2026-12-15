"""The knowledge base: source documents, notes, drafts, the review queue and an audit log.

State (notes, drafts, published documents) lives in one JSON file, and the audit log in a JSON-lines
file, both in the state directory. Two server processes can share a state directory, for example an
agent's server (contributor) and a reviewer's server: each reloads the file when it changes, and
writes take a file lock.
"""
from __future__ import annotations

import json
import os
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .documents import DOC_ID_RE, Document, chunk, load_directory
from .permissions import DRAFT, READ, REVIEW, SUBMIT, WRITE_NOTE, Actor, PermissionDenied
from .search import BM25Index, Hit

try:  # POSIX file locks; on Windows a single process is assumed.
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]

TAG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
MAX_TITLE, MAX_BODY, MAX_TAGS, MAX_SOURCES = 120, 20_000, 8, 10

# Draft lifecycle. Only a reviewer moves a draft out of in_review.
EDITABLE = ("draft", "changes_requested")


class NotFound(Exception):
    pass


class InvalidInput(ValueError):
    pass


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "untitled"


@dataclass
class Draft:
    draft_id: str
    title: str
    body: str
    author: str
    sources: list[str]
    tags: list[str]
    status: str = "draft"  # draft -> in_review -> published, or -> changes_requested -> in_review ...
    created: str = field(default_factory=now)
    updated: str = field(default_factory=now)
    reviewer: str | None = None
    review_comment: str | None = None
    published_id: str | None = None


class KnowledgeBase:
    def __init__(self, kb_dir: Path, state_dir: Path) -> None:
        self.kb_dir = Path(kb_dir)
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.state_dir / "state.json"
        self.audit_file = self.state_dir / "audit.jsonl"
        self.lock_file = self.state_dir / ".lock"
        self._mutex = threading.RLock()
        self._source_docs = load_directory(self.kb_dir)
        self._state_mtime: float | None = None
        self.notes: list[Document] = []
        self.published: list[Document] = []
        self.drafts: dict[str, Draft] = {}
        self.counters = {"note": 0, "draft": 0}
        self._docs: dict[str, Document] = {}
        self._index = BM25Index([])
        self._refresh(force=True)

    # ----- state -------------------------------------------------------------------------

    def _refresh(self, force: bool = False) -> None:
        mtime = self.state_file.stat().st_mtime_ns if self.state_file.exists() else None
        if not force and mtime == self._state_mtime:
            return
        raw = json.loads(self.state_file.read_text(encoding="utf-8")) if mtime is not None else {}
        self.notes = [Document(**d) for d in raw.get("notes", [])]
        self.published = [Document(**d) for d in raw.get("published", [])]
        self.drafts = {d["draft_id"]: Draft(**d) for d in raw.get("drafts", [])}
        self.counters = raw.get("counters", {"note": 0, "draft": 0})
        self._state_mtime = mtime
        docs = self._source_docs + self.notes + self.published
        self._docs = {d.doc_id: d for d in docs}
        self._index = BM25Index([c for d in docs for c in chunk(d)])

    def _save(self) -> None:
        data = {
            "counters": self.counters,
            "notes": [asdict(d) for d in self.notes],
            "published": [asdict(d) for d in self.published],
            "drafts": [asdict(d) for d in self.drafts.values()],
        }
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, self.state_file)
        self._refresh(force=True)

    @contextmanager
    def _writing(self) -> Iterator[None]:
        """Serialise writes within this process (mutex) and across processes (file lock)."""
        with self._mutex, open(self.lock_file, "a") as lock:
            if fcntl:
                fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                self._refresh()
                yield
            finally:
                if fcntl:
                    fcntl.flock(lock, fcntl.LOCK_UN)

    def _audit(self, actor: Actor, action: str, target: str, detail: str = "") -> None:
        entry = {"time": now(), "actor": actor.name, "role": actor.role, "action": action, "target": target}
        if detail:
            entry["detail"] = detail
        with open(self.audit_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    # ----- validation --------------------------------------------------------------------

    @staticmethod
    def _clean_title(title: str) -> str:
        title = " ".join(title.split())
        if not title:
            raise InvalidInput("A title is required.")
        if len(title) > MAX_TITLE:
            raise InvalidInput(f"Titles are limited to {MAX_TITLE} characters.")
        return title

    @staticmethod
    def _clean_body(body: str) -> str:
        body = body.strip()
        if not body:
            raise InvalidInput("The body is empty.")
        if len(body) > MAX_BODY:
            raise InvalidInput(f"The body is limited to {MAX_BODY:,} characters.")
        return body

    @staticmethod
    def _clean_tags(tags: list[str] | None) -> list[str]:
        tags = sorted({t.strip().lower() for t in tags or [] if t.strip()})
        if len(tags) > MAX_TAGS:
            raise InvalidInput(f"Use at most {MAX_TAGS} tags.")
        bad = [t for t in tags if not TAG_RE.match(t)]
        if bad:
            raise InvalidInput(f"Tags use lower-case letters, digits and hyphens: {', '.join(bad)}")
        return tags

    def _clean_sources(self, sources: list[str]) -> list[str]:
        sources = list(dict.fromkeys(s.strip() for s in sources if s.strip()))
        if len(sources) > MAX_SOURCES:
            raise InvalidInput(f"Cite at most {MAX_SOURCES} sources.")
        missing = [s for s in sources if s not in self._docs]
        if missing:
            raise InvalidInput(
                "These sources are not documents in the knowledge base: "
                + ", ".join(missing)
                + ". Use doc_id values returned by search_documents or list_documents."
            )
        return sources

    # ----- reading -----------------------------------------------------------------------

    def documents(self, actor: Actor, tag: str | None = None, kind: str | None = None) -> list[Document]:
        actor.require(READ)
        with self._mutex:
            self._refresh()
            docs = list(self._docs.values())
        return [d for d in docs if (not tag or tag in d.tags) and (not kind or d.kind == kind)]

    def get(self, actor: Actor, doc_id: str) -> Document:
        actor.require(READ)
        if not DOC_ID_RE.match(doc_id or ""):
            raise InvalidInput("Document ids look like 'handbook/expense-policy'.")
        with self._mutex:
            self._refresh()
            doc = self._docs.get(doc_id)
        if doc is None:
            raise NotFound(f"No document with id '{doc_id}'. Use list_documents or search_documents to find one.")
        return doc

    def search(
        self,
        actor: Actor,
        query: str,
        top_k: int = 5,
        tags: list[str] | None = None,
        kinds: list[str] | None = None,
    ) -> list[Hit]:
        actor.require(READ)
        if not query.strip():
            raise InvalidInput("The query is empty.")
        with self._mutex:
            self._refresh()
            return self._index.search(query, top_k=top_k, tags=tags, kinds=kinds)

    def queue(self, actor: Actor, status: str | None = None) -> list[Draft]:
        actor.require(READ)
        with self._mutex:
            self._refresh()
            drafts = list(self.drafts.values())
        return [d for d in drafts if not status or d.status == status]

    def draft(self, actor: Actor, draft_id: str) -> Draft:
        actor.require(READ)
        with self._mutex:
            self._refresh()
            d = self.drafts.get(draft_id)
        if d is None:
            raise NotFound(f"No draft with id '{draft_id}'.")
        return d

    def audit_log(self, actor: Actor, limit: int = 50) -> list[dict[str, str]]:
        actor.require(READ)
        if not self.audit_file.exists():
            return []
        lines = self.audit_file.read_text(encoding="utf-8").splitlines()[-limit:]
        return [json.loads(l) for l in lines if l.strip()]

    # ----- writing -----------------------------------------------------------------------

    def add_note(self, actor: Actor, title: str, body: str, tags: list[str] | None = None) -> Document:
        actor.require(WRITE_NOTE)
        title, body, tags = self._clean_title(title), self._clean_body(body), self._clean_tags(tags)
        with self._writing():
            self.counters["note"] += 1
            n = self.counters["note"]
            note = Document(
                doc_id=f"notes/n-{n:04d}-{slugify(title)}"[:164],
                title=title,
                body=body,
                kind="note",
                tags=tags,
                owner=actor.name,
                updated=now(),
            )
            self.notes.append(note)
            self._save()
            self._audit(actor, "add_note", note.doc_id)
        return note

    def create_draft(
        self, actor: Actor, title: str, body: str, sources: list[str], tags: list[str] | None = None
    ) -> Draft:
        actor.require(DRAFT)
        title, body, tags = self._clean_title(title), self._clean_body(body), self._clean_tags(tags)
        with self._writing():
            sources = self._clean_sources(sources)
            self.counters["draft"] += 1
            draft = Draft(f"d-{self.counters['draft']:04d}", title, body, actor.name, sources, tags)
            self.drafts[draft.draft_id] = draft
            self._save()
            self._audit(actor, "create_draft", draft.draft_id, title)
        return self.drafts[draft.draft_id]

    def _own_editable(self, actor: Actor, draft_id: str) -> Draft:
        d = self.drafts.get(draft_id)
        if d is None:
            raise NotFound(f"No draft with id '{draft_id}'.")
        if d.author != actor.name:
            raise PermissionDenied(f"Draft {draft_id} belongs to {d.author}; only its author can change it.")
        if d.status not in EDITABLE:
            raise InvalidInput(f"Draft {draft_id} is {d.status.replace('_', ' ')} and can't be changed now.")
        return d

    def update_draft(
        self,
        actor: Actor,
        draft_id: str,
        title: str | None = None,
        body: str | None = None,
        sources: list[str] | None = None,
        tags: list[str] | None = None,
    ) -> Draft:
        actor.require(DRAFT)
        with self._writing():
            d = self._own_editable(actor, draft_id)
            if title is not None:
                d.title = self._clean_title(title)
            if body is not None:
                d.body = self._clean_body(body)
            if sources is not None:
                d.sources = self._clean_sources(sources)
            if tags is not None:
                d.tags = self._clean_tags(tags)
            d.updated = now()
            self._save()
            self._audit(actor, "update_draft", draft_id)
        return self.drafts[draft_id]

    def submit(self, actor: Actor, draft_id: str) -> Draft:
        actor.require(SUBMIT)
        with self._writing():
            d = self._own_editable(actor, draft_id)
            if not d.sources:
                raise InvalidInput("Add at least one source before submitting, so a reviewer can check the draft.")
            d.status, d.updated = "in_review", now()
            self._save()
            self._audit(actor, "submit_for_review", draft_id)
        return self.drafts[draft_id]

    def _reviewable(self, actor: Actor, draft_id: str) -> Draft:
        d = self.drafts.get(draft_id)
        if d is None:
            raise NotFound(f"No draft with id '{draft_id}'.")
        if d.status != "in_review":
            raise InvalidInput(f"Draft {draft_id} is {d.status.replace('_', ' ')}, not in review.")
        if d.author == actor.name:
            raise PermissionDenied("A reviewer cannot review their own draft.")
        return d

    def approve(self, actor: Actor, draft_id: str, comment: str = "") -> Document:
        actor.require(REVIEW)
        with self._writing():
            d = self._reviewable(actor, draft_id)
            doc = Document(
                doc_id=f"published/{d.draft_id}-{slugify(d.title)}"[:164],
                title=d.title,
                body=d.body,
                kind="published",
                tags=d.tags,
                owner=d.author,
                updated=now(),
            )
            self.published.append(doc)
            d.status, d.reviewer, d.review_comment = "published", actor.name, comment.strip() or None
            d.published_id, d.updated = doc.doc_id, now()
            self._save()
            self._audit(actor, "approve_draft", draft_id, f"published as {doc.doc_id}")
        return self._docs[doc.doc_id]

    def reject(self, actor: Actor, draft_id: str, reason: str) -> Draft:
        actor.require(REVIEW)
        if not reason.strip():
            raise InvalidInput("Say what needs to change, so the author can fix it.")
        with self._writing():
            d = self._reviewable(actor, draft_id)
            d.status, d.reviewer, d.review_comment, d.updated = "changes_requested", actor.name, reason.strip(), now()
            self._save()
            self._audit(actor, "reject_draft", draft_id, reason.strip()[:200])
        return self.drafts[draft_id]
