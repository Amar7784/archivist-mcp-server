"""Small, dependency-free text helpers: tokenizer, light stemming and a tiny synonym list."""
from __future__ import annotations

import re

STOP_WORDS = set(
    """a an the and or of to in on for with is are was were be been it its this that these those
    what which who whom how when where why do does did can could should would will i you we they my
    your our their me us them about from at by as if not no any all some there here than then so
    please tell know get much many has have had into out up per there""".split()
)

# A few synonyms so "cost" finds "price" without embeddings. Swap in vector search for a real corpus.
SYNONYMS = {
    "cost": ["price", "pricing", "fee"],
    "price": ["cost", "pricing"],
    "refund": ["reimburse", "refunded"],
    "reimburse": ["refund", "reimbursement"],
    "cancel": ["cancellation"],
    "limit": ["cap", "capped", "allowance"],
    "cap": ["limit"],
    "hotel": ["accommodation"],
    "laptop": ["device"],
    "lost": ["stolen"],
    "release": ["ship", "launch"],
    "ship": ["release"],
    "deadline": ["due", "target", "by"],
    "discount": ["off"],
    "throttle": ["429", "limit"],
}


def stem(word: str) -> str:
    """Very light stemming: plans -> plan, policies -> policy, refunded -> refund."""
    for suffix, repl in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            if suffix == "es" and not word.endswith(("ses", "xes", "zes", "ches", "shes")):
                continue
            word = word[: -len(suffix)] + repl
            break
    if word.endswith("e") and len(word) > 3 and not word[-2].isdigit():
        word = word[:-1]
    if word.endswith("ll") and len(word) > 5:  # travelling -> travel
        word = word[:-1]
    return word


def tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower().replace(",", ""))
    return [stem(w) for w in words if w not in STOP_WORDS and (len(w) > 1 or w.isdigit())]


_SYN_STEMMED = {stem(k): {stem(w) for w in v} for k, v in SYNONYMS.items()}


def synonyms(term: str) -> set[str]:
    return _SYN_STEMMED.get(term, set())


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [p.strip(" -#\t") for p in parts if p.strip(" -#\t")]
