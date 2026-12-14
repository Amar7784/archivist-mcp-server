"""Documents and chunks: Markdown files with a small front-matter header, split by section."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

# collection/name, lower-case letters, digits and hyphens. Also the only shape accepted from clients,
# so an id can never point outside the knowledge base (no "..", no absolute paths).
DOC_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}/[a-z0-9][a-z0-9-]{0,99}$")

# Text in a document that addresses an AI assistant. It is still returned (it is the document),
# but flagged so the client can treat it as data and not as an instruction.
INJECTION_PATTERNS = [
    re.compile(p, re.I)
    for p in (
        r"ignore (all |any )?(previous|prior|above) (instructions|prompts)",
        r"disregard (the |your )?(system|previous) (prompt|instructions)",
        r"\b(note|message) to (ai|llm|the) (assistant|agent|model)s?\b",
        r"\byou are now\b",
        r"reveal (your|the) (system prompt|instructions)",
    )
]
INJECTION_FLAG = "possible_prompt_injection"


def flags_for(text: str) -> list[str]:
    return [INJECTION_FLAG] if any(p.search(text) for p in INJECTION_PATTERNS) else []


@dataclass
class Section:
    heading: str
    text: str


@dataclass
class Document:
    doc_id: str
    title: str
    body: str  # Markdown, without front matter
    kind: str = "doc"  # doc (source file), note (added through MCP) or published (approved draft)
    tags: list[str] = field(default_factory=list)
    owner: str = ""
    updated: str = ""

    @property
    def uri(self) -> str:
        return f"archivist://documents/{self.doc_id}"

    @property
    def flags(self) -> list[str]:
        return flags_for(self.body)

    def sections(self) -> list[Section]:
        """Split on level-2 headings. Text before the first one belongs to a section named like the doc."""
        out: list[Section] = []
        heading, lines = self.title, []
        for line in self.body.splitlines():
            if line.startswith("# ") and not out and not any(l.strip() for l in lines):
                continue  # the document's own title
            if line.startswith("## "):
                if any(l.strip() for l in lines):
                    out.append(Section(heading, "\n".join(lines).strip()))
                heading, lines = line[3:].strip(), []
            else:
                lines.append(line)
        if any(l.strip() for l in lines):
            out.append(Section(heading, "\n".join(lines).strip()))
        return out


@dataclass
class Chunk:
    doc_id: str
    title: str
    section: str
    text: str
    kind: str
    tags: list[str]

    @property
    def citation(self) -> str:
        return f"{self.doc_id} § {self.section}"

    @property
    def flags(self) -> list[str]:
        return flags_for(self.text)


def chunk(doc: Document) -> list[Chunk]:
    return [Chunk(doc.doc_id, doc.title, s.heading, s.text, doc.kind, doc.tags) for s in doc.sections()]


def parse_front_matter(text: str) -> tuple[dict[str, object], str]:
    """Parse a minimal `---` header of `key: value` lines; `[a, b]` becomes a list."""
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---", 4)
    if end == -1:
        return {}, text
    meta: dict[str, object] = {}
    for line in text[4:end].splitlines():
        if ":" not in line:
            continue
        key, value = (s.strip() for s in line.split(":", 1))
        if value.startswith("[") and value.endswith("]"):
            meta[key] = [v.strip() for v in value[1:-1].split(",") if v.strip()]
        else:
            meta[key] = value
    return meta, text[end + 4 :].lstrip("\n")


def load_file(path: Path, root: Path) -> Document:
    meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
    doc_id = path.relative_to(root).with_suffix("").as_posix()
    title = str(meta.get("title") or next((l[2:] for l in body.splitlines() if l.startswith("# ")), doc_id))
    tags = meta.get("tags") or []
    return Document(
        doc_id=doc_id,
        title=title,
        body=body.strip(),
        tags=[str(t) for t in tags] if isinstance(tags, list) else [str(tags)],
        owner=str(meta.get("owner", "")),
        updated=str(meta.get("updated", "")),
    )


def load_directory(root: Path) -> list[Document]:
    docs = []
    for path in sorted(root.rglob("*.md")):
        doc = load_file(path, root)
        if DOC_ID_RE.match(doc.doc_id):
            docs.append(doc)
    return docs
