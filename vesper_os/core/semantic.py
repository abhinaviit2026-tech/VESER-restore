"""Semantic / intent normalization layer (requirements #7 and #8).

VESPER must understand indirect, paraphrased, multilingual and incomplete
instructions. This layer does the cheap, deterministic part *before* the planner
LLM runs:

* **normalize()** rewrites Hindi/Hinglish verbs and common synonyms to a
  canonical English form (reusing the verb mapping baked into ``vesper.py``'s
  Gemini system prompt), so "mujhe kal yaad dilana" and "don't let me forget
  tomorrow" arrive at the planner looking alike.
* **intent_hint()** fast-tags an utterance with a canonical intent when one
  family of paraphrases clearly dominates (all the "remind me" variants →
  ``reminder``), which the planner can use as a steer.

The heavy lifting — mapping free-form language onto the actual tool catalog —
is still done by the embedding shortlist (registry) plus the planner LLM. This
layer just removes surface variation so both work better.
"""

from __future__ import annotations

import re

# ── canonical verb / synonym map ─────────────────────────────────────────────
# Left: regex (word-boundary wrapped automatically). Right: canonical English.
# Hindi/Hinglish entries mirror the guidance in vesper.py's Gemini prompt.
_VERB_MAP: list[tuple[str, str]] = [
    (r"kholo|khol do|open karo", "open"),
    (r"band karo|band kar do|close karo", "close"),
    (r"chalao|chala do|bajao|baja do", "play"),
    (r"dikhao|dikha do|dekho", "show"),
    (r"likho|likh do|note banao", "write a note"),
    (r"bhejo|bhej do|send karo", "send"),
    (r"dhundo|dhund do|khojo|search karo", "search"),
    (r"yaad rakho|yaad rakhna|yaad dilana|yaad dila dena", "remember"),
    (r"bhool jao|bhula do|hata do", "forget"),
    (r"research karo|gehri research", "research"),
    (r"push karo", "git push"),
    (r"pull karo", "git pull"),
    (r"commit karo", "git commit"),
    (r"kholna|kholiye|khol de|khol dena|khulwa do", "open"),
    (r"band kr|band krdo|band krde|close krdo|close krde|hatao|hata do", "close"),
    (r"chala|chalana|chala de|play kr|play krdo|play krde|baja|bajana|baja de|suna|suna do|sunao", "play"),
    (r"dikha|dikhana|dikha de|dekh le|dekhna|show kr|show krdo", "show"),
    (r"likh|likhna|likh de|likh dena|note kr|note krdo|note likh|type kr|type krdo", "write a note"),
    (r"bhej|bhejna|bhej de|bhej dena|bhijwa do|bhijwa de|send kr|send krdo", "send"),
    (r"dhund|dhundna|dhund de|khoj|khojna|khoj le|search kr|search krdo|talash kr", "search"),
    (r"yaad kr|yaad krlo|yaad rakh le|save kr|save krdo|store kr", "remember"),
    (r"bhul ja|bhula de|bhulna|delete kr|delete krdo|mita do|mita de", "forget"),
    (r"research kr|research krdo|padh ke bata|gehri khoj", "research"),
    (r"push kr|push krdo|push krde", "git push"),
    (r"pull kr|pull krdo|pull krde", "git pull"),
    (r"commit kr|commit krdo|commit krde", "git commit"),
    (r"bana|bana do|bana de|banana|banao|create kr|create krdo", "create"),
    (r"hatao|hata do|hata de|nikaal|nikaal do|nikaal de|remove kr|remove krdo", "remove"),
    (r"le jao|le ja|shift kr|shift krdo|move kr|move krdo", "move"),
    (r"copy kr|copy krdo|copy krde|nakal kr", "copy"),
    (r"rename kr|rename krdo|naam badal|naam badal do|naam badal de", "rename"),
    (r"install kr|install krdo|install krde|daal do|daal de|daalo", "install"),
    (r"uninstall kr|uninstall krdo|hata do|nikaal do", "uninstall"),
    (r"download kr|download krdo|download krde", "download"),
    (r"upload kr|upload krdo|upload krde", "upload"),
    (r"extract kr|extract krdo|nikaalo|nikaal lo", "extract"),
    (r"run kr|run krdo|run krde|chala do|execute kr", "run"),
    (r"stop kr|stop krdo|rok do|rok de|rukk ja|band kr", "stop"),
    (r"restart kr|restart krdo|dobara chalu kr|phir se chalu kr", "restart"),
    (r"check kr|check krdo|dekh le|dekh lo|jaanch kr", "check"),
    (r"samjha|samjhao|samjha do|samjha de|explain kr|explain krdo", "explain"),
    (r"solve kr|solve krdo|haal kr|haal krdo|is sawaal ka jawab", "solve"),
    (r"ghuma|ghuma do|rotate kr|rotate krdo", "rotate"),
    (r"bada kr|bada krdo|bada krde|chhota kr|chhota krdo|scale kr", "scale"),
    (r"save kr|save krdo|save krde|bacha le|bacha lo", "save"),
    (r"padh|padh le|padh lo|padhna|read kr|read krdo", "read"),
    (r"bol|bol do|bol de|bata|bata do|bata de|batana|batao", "tell"),
    (r"soch|soch le|socho|think kr", "think"),
    (r"ruk|ruk ja|ruko|theher ja|theher|wait kr|intezaar kr", "wait"),
    (r"jaldi kr|jaldi krdo|fast kr|speed up", "hurry"),
    (r"connect kr|connect krdo|jod do|jod de", "connect"),
    (r"disconnect kr|disconnect krdo|alag kr|alag krdo", "disconnect"),
    (r"update kr|update krdo|update krde", "update"),
    (r"fix kr|fix krdo|theek kr|theek krdo|sahi kr|sahi krdo", "fix"),
    (r"mute kr|mute krdo|awaaz band kr|chup kr", "mute"),
    (r"unmute kr|unmute krdo|awaaz chalu kr", "unmute"),
    (r"maximize kr|maximize krdo|pura kr|full screen kr", "maximize"),
    (r"minimize kr|minimize krdo|neeche kr|chhupa do|chhupa de", "minimize"),
    (r"compare kr|compare krdo|mukabla kr", "compare"),
    (r"merge kr|merge krdo|mila do|mila de", "merge"),
    (r"split kr|split krdo|alag kr|alag krdo|tod do|tod de", "split"),
    (r"share kr|share krdo|share krde", "share"),
    (r"pin kr|pin krdo|chipka do", "pin"),
]

# ── intent families: any phrasing on the left → canonical intent on the right ─
# These let indirect instructions converge. Each pattern is searched as a
# substring/regex over the lowered text.
_INTENT_FAMILIES: dict[str, list[str]] = {
    "reminder": [
        r"remind me",
        r"set a reminder",
        r"don'?t let me forget",
        r"ping me (later|tomorrow|in)",
        r"nudge me",
        r"wake me",
        r"yaad dila",
        r"yaad rakhna",
        r"alarm",
    ],
    "send_message": [
        r"\b(text|message|msg|whatsapp|dm|ping|tell|notify|inform)\b .*\b(to|that)\b",
        r"send (a )?(message|text)",
        r"shoot (a )?(text|message)",
    ],
    "search_web": [
        r"\b(google|search|look up|find( me)?|what'?s the latest|news about)\b",
    ],
    "summarize": [
        r"\b(summari[sz]e|tl;?dr|give me the gist|in short)\b",
    ],
    "schedule_event": [
        r"\b(schedule|book|put.*on (my )?calendar|add.*meeting|set up a meeting)\b",
    ],
    "create_doc": [
        r"\b(create|make|draft|write).*(doc|document|google doc|report)\b",
    ],
    "file_operation": [
        r"\b(folder|file|rename|move|copy|create|delete|hata|bana|naam\s+badal)\b",
        r"\b(desktop\s+pe|c\s+drive|downloads?)\b.*\b(bana|rakh|daal|save|move)\b",
    ],
    "game_launch": [
        r"\b(game|khel|khelna|launch|start)\b.*\b(chalu|khol|open|launch)\b",
        r"\b(chalu|khol|open|launch)\b.*\b(game|khel)\b",
    ],
}

_SYNONYMS: list[tuple[str, str]] = [
    (r"\bgimme\b", "give me"),
    (r"\bpls\b|\bplz\b", "please"),
    (r"\bbtw\b", ""),
    (r"\basap\b", "now"),
    (r"\bwanna\b", "want to"),
    (r"\bgonna\b", "going to"),
]


def _wb(pattern: str) -> re.Pattern:
    return re.compile(rf"(?<!\w)(?:{pattern})(?!\w)", re.IGNORECASE)


_COMPILED_VERBS = [(_wb(p), r) for p, r in _VERB_MAP]
_COMPILED_SYN = [(re.compile(p, re.IGNORECASE), r) for p, r in _SYNONYMS]
_COMPILED_FAMILIES = {
    intent: [re.compile(p, re.IGNORECASE) for p in pats]
    for intent, pats in _INTENT_FAMILIES.items()
}


# ── Hindi postposition stripping ─────────────────────────────────────────────
_POSTPOSITIONS = re.compile(
    r"\s+(?:ko|se|mein|me|m|pe|par|ka|ke|ki|wala|wali|wale|ke\s+liye|ke\s+andar|ke\s+bahar)"
    r"(?=\s|$)",
    re.IGNORECASE,
)

_HINDI_CONNECTORS = re.compile(
    r"\b(?:aur|phir|fir|uske\s+baad|tab|toh|to|then|and\s+then)\b",
    re.IGNORECASE,
)

# ── Hindi location mappings ──────────────────────────────────────────────────
_LOCATION_MAP: list[tuple[str, str]] = [
    (r"desktop\s*pe|desktop\s*par|desktop\s*me|desktop\s*mein", "Desktop"),
    (r"c\s*drive\s*(?:me|mein|m|pe|par)?", "C_DRIVE"),
    (r"d\s*drive\s*(?:me|mein|m|pe|par)?", "D_DRIVE"),
    (r"e\s*drive\s*(?:me|mein|m|pe|par)?", "E_DRIVE"),
    (r"downloads?\s*(?:me|mein|m|pe|par|se)?", "Downloads"),
    (r"documents?\s*(?:me|mein|m|pe|par)?", "Documents"),
    (r"pictures?\s*(?:me|mein|m|pe|par)?", "Pictures"),
    (r"music\s*(?:me|mein|m|pe|par)?", "Music"),
    (r"videos?\s*(?:me|mein|m|pe|par)?", "Videos"),
]
_COMPILED_LOCATIONS = [(_wb(p), r) for p, r in _LOCATION_MAP]


class SemanticLayer:
    def __init__(self, gemini=None, registry=None):
        # gemini/registry are accepted for future LLM-assisted normalization and
        # to keep the constructor stable; the core normalization is rule-based.
        self.gemini = gemini
        self.registry = registry

    def normalize(self, utterance: str) -> str:
        """Return a canonicalized English-leaning version of the utterance."""
        text = " " + (utterance or "").strip() + " "
        for rx, repl in _COMPILED_SYN:
            text = rx.sub(repl, text)
        for rx, repl in _COMPILED_VERBS:
            text = rx.sub(repl, text)
        # Strip Hindi postpositions so entity names stay clean.
        text = _POSTPOSITIONS.sub(" ", text)
        # Normalize Hindi location references.
        for rx, repl in _COMPILED_LOCATIONS:
            text = rx.sub(repl, text)
        # Resolve drive placeholders (avoids re.sub backslash issues).
        for placeholder, path in (("C_DRIVE", "C:\\"), ("D_DRIVE", "D:\\"), ("E_DRIVE", "E:\\")):
            text = text.replace(placeholder, path)
        # Collapse whitespace.
        return re.sub(r"\s+", " ", text).strip()

    def intent_hint(self, utterance: str) -> str | None:
        """Return a canonical intent family if one clearly matches, else None."""
        text = utterance or ""
        best: tuple[int, str] | None = None
        for intent, patterns in _COMPILED_FAMILIES.items():
            hits = sum(1 for rx in patterns if rx.search(text))
            if hits and (best is None or hits > best[0]):
                best = (hits, intent)
        return best[1] if best else None

    def has_chain(self, utterance: str) -> bool:
        """Return True if the utterance contains Hindi/English connectors suggesting multiple steps."""
        return bool(_HINDI_CONNECTORS.search(utterance or ""))

    def annotate(self, utterance: str) -> dict:
        """Convenience bundle for the planner."""
        norm = self.normalize(utterance)
        return {
            "normalized": norm,
            "intent_hint": self.intent_hint(norm),
            "has_chain": self.has_chain(utterance),
        }
