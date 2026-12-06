"""Planner — turns a natural-language command into a multi-step tool plan.

This is the heart of requirement #5 (*intelligent tool routing* + *chain
actions*). Given an utterance like:

    "Find the latest AI news, summarize it, create a Google Doc, share it with
     my team on Slack and send me the link on WhatsApp."

the planner emits a :class:`Plan` of chained steps where each step's args may
reference earlier outputs via ``${stepN.field}``::

    web.search → web.scrape → llm.summarize → google.docs.create
               → slack.post → meta.whatsapp.send

Pipeline:
  1. Saved-workflow shortcut — replay a confirmed recurring plan (no LLM).
  2. Semantic shortlist — embed-rank the tool catalog to the top-k relevant.
  3. Prompt the LLM (reusing ``GeminiEngine.quick_answer``) for strict JSON.
  4. Parse + validate against the registry; repair obvious mistakes.
  5. Fallback — if the LLM is unavailable or returns junk, build a single-step
     "answer the user with the LLM" plan so VESPER always responds.
"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path

from desktop_launcher import parse_open_request

from .errors import PlanValidationError
from .registry import ToolRegistry
from .types import Plan, PlanStep

log = logging.getLogger("vesper_os.planner")

PLANNER_SYSTEM = """\
You are VESPER's planner. Decompose the user's command into an ordered list of \
tool calls that together accomplish it. VESPER is a voice assistant, so the \
command may be casual, indirect, paraphrased, incomplete, or in Hindi/Hinglish.

You will be given a CATALOG of available tools (name, description, args, \
returns). Use ONLY tools from the catalog.

Output ONLY a JSON object, no prose, no markdown fences, of the form:
{
  "steps": [
    {"id":"step1","tool":"<tool name>","args":{...},
     "depends_on":[],"output_var":"<name>","on_error":"retry"}
  ],
  "speak_template":"<short spoken summary, 1-2 sentences>",
  "clarify": null
}

Rules:
- To pass an earlier step's result into a later argument, write \
"${stepN.field}" where field is one of that step's returned keys \
(e.g. "${step1.url}", "${step4.doc_link}"). The special field "value" is the \
step's primary output.
- Each step lists the ids it depends on in "depends_on".
- A simple one-action command yields a one-step plan.
- If a REQUIRED argument is genuinely unknown and cannot be defaulted from the \
user's preferences, set "clarify" to a short question and leave "steps" small \
or empty.
- Prefer fewer steps. Do not invent tools. Keep "speak_template" natural and \
brief, addressing the user as "Sir".
- Always write the spoken reply in English.
- For Gmail requests, use ext.gmail tools. For a summary, search and read the
  relevant messages before summarizing. Use Gmail search operators for sender,
  date, subject, and keyword filters. A reply uses send_email with threadId
  and inReplyTo from the message being answered. Never send unless the user
  explicitly requested sending; otherwise create a draft.
"""


class Planner:
    def __init__(self, gemini, registry: ToolRegistry, semantic, memory=None,
                 *, shortlist_k: int = 14):
        self.gemini = gemini
        self.registry = registry
        self.semantic = semantic
        self.memory = memory
        self.shortlist_k = shortlist_k

    # ── public ────────────────────────────────────────────────────────────────
    def plan(self, utterance: str, ctx) -> Plan:
        for prefix, tool, argument in (
            ("yaad rakho ", "semantic_memory.save", "text"),
            ("yaad dilao about ", "semantic_memory.recall", "query"),
            ("deep research karo ", "researcher.research", "query"),
            ("deep research on ", "researcher.research", "query"),
            ("browser task ", "browser_use.run_task", "task"),
            ("openhands review ", "openhands.review_code", "code"),
        ):
            request = utterance.strip()
            if request.lower().startswith(prefix) and self.registry.exists(tool):
                value = request[len(prefix):].strip()
                if value:
                    return Plan(steps=[PlanStep(id="step1", tool=tool, args={argument: value},
                                                output_var="result")],
                                speak_template="${step1.summary}", source="fallback")
        ann = self.semantic.annotate(utterance)
        normalized = ann["normalized"]

        # 1. Saved/recurring workflow shortcut.
        saved = ctx.match_saved_workflow(normalized)
        if saved:
            log.info("replaying saved workflow (%d steps)", len(saved.steps))
            return saved

        # 2. Semantic shortlist of tools.
        shortlist = self.registry.semantic_search(normalized, k=self.shortlist_k)
        if re.search(r"\b(?:gmail|emails?|inbox|mailbox)\b", utterance, re.I):
            gmail_tools = [spec for spec in self.registry.all()
                           if spec.name.startswith("ext.gmail.")]
            if gmail_tools:
                shortlist = gmail_tools
        if not shortlist:
            return self._fallback_plan(utterance, "no tools registered")
        catalog = self.registry.catalog_text([t.name for t in shortlist])
        log.info("planner: utterance=%r", utterance)
        log.info("planner: shortlisted tools=%s",
                 ", ".join(t.name for t in shortlist[:10]))

        # 3. Ask the LLM for a plan.
        prefs = ctx.prefs_blob(normalized)
        raw = self._ask_llm(utterance, normalized, ann["intent_hint"], catalog, prefs)
        if not raw:
            return self._fallback_plan(utterance, "planner LLM unavailable")

        # 4. Parse + validate.
        try:
            plan = Plan.from_json(raw)
            self._validate(plan)
        except PlanValidationError as e:
            log.warning("plan validation failed (%s); retrying once", e)
            raw2 = self._ask_llm(
                utterance, normalized, ann["intent_hint"], catalog, prefs,
                repair_hint=str(e),
            )
            plan = Plan.from_json(raw2 or "")
            try:
                self._validate(plan)
            except PlanValidationError as e2:
                log.warning("plan still invalid (%s); falling back", e2)
                return self._fallback_plan(utterance, f"invalid plan: {e2}")

        if plan.is_empty() and not plan.clarify:
            return self._fallback_plan(utterance, "empty plan")
        log.info("planner: generated %d-step plan: %s", len(plan.steps),
                 " -> ".join(plan.tool_names()))
        return plan

    # ── internals ─────────────────────────────────────────────────────────────
    def _ask_llm(self, utterance: str, normalized: str, hint: str | None,
                 catalog: str, prefs: str, repair_hint: str = "") -> str | None:
        context_parts = [PLANNER_SYSTEM, "CATALOG:\n" + catalog]
        if prefs:
            context_parts.append("USER PREFERENCES / MEMORY:\n" + prefs)
        if hint:
            context_parts.append(f"Likely intent family: {hint}")
        if normalized and normalized.lower() != utterance.lower():
            context_parts.append(f"Normalized form: {normalized}")
        if repair_hint:
            context_parts.append(
                "Your previous JSON was invalid: " + repair_hint
                + ". Return corrected JSON only."
            )
        context = "\n\n".join(context_parts)
        try:
            return self.gemini.quick_answer(
                text=utterance,
                context=context,
                long=True,
                max_tokens=1600,
            )
        except TypeError:
            # Some GeminiEngine builds don't accept max_tokens — degrade.
            try:
                return self.gemini.quick_answer(text=utterance, context=context, long=True)
            except Exception as e:  # noqa: BLE001
                log.warning("planner LLM call failed: %s", e)
                return None
        except Exception as e:  # noqa: BLE001
            log.warning("planner LLM call failed: %s", e)
            return None

    def _validate(self, plan: Plan) -> None:
        if plan.clarify and not plan.steps:
            return  # a pure clarification is valid
        if not plan.steps:
            raise PlanValidationError("plan has no steps")
        ids = set()
        for s in plan.steps:
            if not s.tool:
                raise PlanValidationError(f"step {s.id} has no tool")
            if not self.registry.exists(s.tool):
                # Tolerate the gemini-safe '__' form and lazy connectors.
                alt = s.tool.replace("__", ".")
                if self.registry.exists(alt):
                    s.tool = alt
                else:
                    raise PlanValidationError(f"unknown tool {s.tool!r}")
            ids.add(s.id)
        # Reference + dependency integrity.
        for s in plan.steps:
            for ref in s.referenced_steps():
                if ref not in ids and ref not in {x.output_var for x in plan.steps}:
                    raise PlanValidationError(
                        f"step {s.id} references unknown output {ref!r}"
                    )
        self._assert_acyclic(plan)

    @staticmethod
    def _assert_acyclic(plan: Plan) -> None:
        var_to_id = {s.output_var: s.id for s in plan.steps}
        var_to_id.update({s.id: s.id for s in plan.steps})
        graph: dict[str, set[str]] = {}
        for s in plan.steps:
            deps = set(s.depends_on) | {
                var_to_id.get(r, r) for r in s.referenced_steps()
            }
            graph[s.id] = {d for d in deps if d in {x.id for x in plan.steps}}
        # Kahn's algorithm.
        indeg = {n: 0 for n in graph}
        for n, deps in graph.items():
            for _ in deps:
                indeg[n] += 1
        queue = [n for n, d in indeg.items() if d == 0]
        seen = 0
        while queue:
            n = queue.pop()
            seen += 1
            for m, deps in graph.items():
                if n in deps:
                    indeg[m] -= 1
                    if indeg[m] == 0:
                        queue.append(m)
        if seen != len(graph):
            raise PlanValidationError("plan dependencies form a cycle")

    def _fallback_plan(self, utterance: str, reason: str) -> Plan:
        """Deterministic, rule-based planner used when the LLM is unavailable or
        returns junk. It still produces real, multi-step *chains* (e.g. search →
        save-to-file, search → summarize) so the system works keyless and never
        leaks unresolved placeholders."""
        log.info("using fallback planner (%s)", reason)
        lowered = utterance.lower()

        # ── pick the primary "source" step ────────────────────────────────────
        primary: PlanStep | None = None
        communication_task = self._communication_task_args(utterance)
        if communication_task and self.registry.exists("communications.create_task"):
            primary = PlanStep(id="step1", tool="communications.create_task",
                               args=communication_task, output_var="task")
        create_directory = self._create_directory_path(utterance)
        if primary is None and create_directory and self.registry.exists("filesystem.create_directory"):
            primary = PlanStep(id="step1", tool="filesystem.create_directory",
                               args={"path": create_directory}, output_var="directory")
        open_request = parse_open_request(utterance)
        if primary is None and open_request is not None and self.registry.exists("desktop.open"):
            if not open_request.target:
                return Plan(
                    steps=[], source="fallback",
                    clarify="Kya open karna hai—app, website, URL, file ya folder?",
                )
            primary = PlanStep(
                id="step1", tool="desktop.open",
                args={
                    "target": open_request.target,
                    "preferred_kind": open_request.preferred_kind,
                },
                output_var="opened",
            )
        if primary is None and re.search(
                r"\b(?:list|show|which|what)\b.{0,32}\b(?:open|visible|running)?\s*windows?\b|"
                r"\b(?:kaunsi|kaun\s+si)\b.{0,24}\bwindows?\b|"
                r"\bdesktop\b.{0,24}\b(?:open|running|chalu)\b", lowered,
        ) and self.registry.exists("windows_agent.list_windows"):
            primary = PlanStep(id="step1", tool="windows_agent.list_windows",
                               args={}, output_var="windows")
        if primary is None and self.registry.exists("windows_agent.focus_window"):
            focus = re.search(
                r"\b(?:focus|switch|bring)\s+(?:to\s+|on\s+)?(.+?)(?:\s+(?:window|app))?$|"
                r"\b(.+?)\s+(?:ko\s+)?(?:aage\s+lao|focus\s+karo|pe\s+jao)\b",
                utterance, re.I,
            )
            target = next((part.strip(" .,!?") for part in (focus.groups() if focus else ()) if part), "")
            if target:
                primary = PlanStep(id="step1", tool="windows_agent.focus_window",
                                   args={"title": target}, output_var="window")
        if primary is None and re.search(r"\b(?:take|capture|save|lo)\b.{0,24}\bscreenshot\b|\bscreenshot\b.{0,20}\b(?:lo|lena)\b", lowered) \
                and self.registry.exists("windows_agent.screenshot"):
            primary = PlanStep(id="step1", tool="windows_agent.screenshot",
                               args={}, output_var="screenshot")
        list_path = self._list_files_path(utterance)
        if primary is None and list_path and self.registry.exists("filesystem.list"):
            primary = PlanStep(id="step1", tool="filesystem.list",
                               args={"path": list_path}, output_var="files")
        elif primary is None and ("youtube" in lowered or "video" in lowered) and self.registry.exists("youtube.search"):
            primary = PlanStep(id="step1", tool="youtube.search",
                               args={"query": self._search_query(utterance, "youtube"), "k": 5},
                               output_var="videos")
        elif primary is None and "github" in lowered and self.registry.exists("github.search_repos"):
            primary = PlanStep(id="step1", tool="github.search_repos",
                               args={"query": self._search_query(utterance, "github"), "k": 5},
                               output_var="repos")
        elif primary is None and (("search" in lowered or "latest" in lowered or "news" in lowered
               or "find" in lowered) and self.registry.exists("web.search")):
            primary = PlanStep(id="step1", tool="web.search",
                               args={"query": self._clean_query(utterance), "k": 5},
                               output_var="search")

        if primary is None:
            if self.registry.exists("llm.answer"):
                step = PlanStep(id="step1", tool="llm.answer",
                                args={"text": utterance}, output_var="answer")
                return Plan(steps=[step], speak_template="${step1.value}", source="fallback")
            return Plan(steps=[], source="fallback",
                        clarify="I'm not sure how to do that yet, Sir. Could you rephrase?")

        steps = [primary]
        speak = "${step1.summary}"

        # ── optional chained "save to <file>" step ────────────────────────────
        save_path = self._save_file_path(utterance)
        if save_path and self.registry.exists("filesystem.write"):
            steps.append(PlanStep(
                id="step2", tool="filesystem.write",
                args={"path": save_path, "content": "${step1.summary}"},
                depends_on=["step1"], output_var="saved",
            ))
            speak = f"Saved the results to {save_path}, Sir."
            return Plan(steps=steps, speak_template=speak, source="fallback")

        # ── optional chained "summarize" step ─────────────────────────────────
        if ("summar" in lowered or "gist" in lowered or "tl;dr" in lowered) \
                and self.registry.exists("llm.summarize"):
            steps.append(PlanStep(
                id="step2", tool="llm.summarize",
                args={"text": "${step1.summary}", "style": "brief"},
                depends_on=["step1"], output_var="summary",
            ))
            return Plan(steps=steps, speak_template="${step2.value}", source="fallback")

        return Plan(steps=steps, speak_template=speak, source="fallback")

    @staticmethod
    def _communication_task_args(utterance: str) -> dict[str, str | bool] | None:
        """Route explicit delegated-conversation requests without an LLM.

        A direct request to collect requirements is the required authorization
        for this *bounded* task; sending individual messages remains separately
        approval-gated by the communications connector.
        """
        text = utterance.strip()
        platform_match = re.search(r"\b(whatsapp|instagram|gmail)\b", text, re.I)
        if not platform_match or not re.search(r"\b(?:collect|gather|requirements|agent task|follow[- ]?up)\b|requirements\s+(?:le|collect)\s*(?:ao|karo)?", text, re.I):
            return None
        platform = platform_match.group(1).lower()
        recipient = re.search(r"(?:par|on|to|with)\s+(.+?)\s+(?:se|from|ke\s+saath)\s+", text, re.I)
        if not recipient:
            recipient = re.search(r"(?:whatsapp|instagram|gmail)\s+(.+?)\s+(?:se|from|ke\s+saath)\s+", text, re.I)
        target = recipient.group(1).strip(" ,.") if recipient else ""
        if not target:
            return None
        objective = re.sub(r"^.*?(?:se|from|ke\s+saath)\s+", "", text, flags=re.I).strip(" .")
        return {"platform": platform, "recipient": target, "objective": objective or "collect requirements", "mode": "autonomous", "authorized": True}

    @staticmethod
    def _create_directory_path(utterance: str) -> str:
        """Extract a deterministic English/Hinglish folder request."""
        text = utterance.strip()
        patterns = (
            r"^(?:create|make|bana(?:o|do)?|banado)\s+(?:a|an|ek|naya|new)?\s*(.+?)\s+(?:folder|directory)(?:\s+(?:on|in|at|pe|par|mein|me)\s+(.+?))?$",
            r"^(?:new\s+)?(?:folder|directory)\s+(?:named|called)\s+(.+?)(?:\s+(?:on|in|at|pe|par|mein|me)\s+(.+?))?$",
            r"^(.+?)\s+(?:ka|ki)?\s*(?:folder|directory)\s+(?:bana(?:o|do)?|banado|create|make)(?:\s+(?:on|in|at|pe|par|mein|me)\s+(.+?))?$",
        )
        for pattern in patterns:
            match = re.match(pattern, text, re.I)
            if not match:
                continue
            name = match.group(1).strip().strip("\"'")
            location = (match.group(2) or "").strip().lower()
            if not name or name.lower() in {"a", "an", "ek", "new", "naya"}:
                return ""
            home = Path(os.environ.get("USERPROFILE", str(Path.home())))
            if location in {"desktop", "my desktop"}:
                return str(home / "Desktop" / name)
            if location in {"downloads", "my downloads"}:
                return str(home / "Downloads" / name)
            if location in {"documents", "my documents"}:
                return str(home / "Documents" / name)
            return name if not location else str(Path(location) / name)
        return ""

    @staticmethod
    def _save_file_path(utterance: str) -> str:
        """Extract a target file path from '... save (results) to <file> [on desktop]'."""
        m = re.search(
            r"\b(?:save|write|store|put|export|dump)\b.*?\b(?:to|into|as|in)\b\s+"
            r"([\w./\\~-]+\.\w{1,5}|[\w./\\~-]+)",
            utterance, re.I,
        )
        if not m:
            return ""
        name = m.group(1).strip().strip("\"'")
        if name.lower() in ("a", "the", "file", "disk"):
            return ""
        from pathlib import Path as _P
        # "on desktop" / "to desktop" → place a bare filename on the Desktop.
        if "desktop" in utterance.lower() and not any(s in name for s in ("/", "\\", "~")):
            desktop = _P(os.environ.get("USERPROFILE", str(_P.home()))) / "Desktop"
            return str(desktop / name)
        return name

    @staticmethod
    def _clean_query(utterance: str) -> str:
        """Strip leading 'search/find/latest' verbs and trailing 'and save…' for
        a cleaner web query."""
        text = re.split(r"\b(?:and|then|aur|phir|fir|uske\s+baad)\b\s+(?:save|write|store|summari|rakh|likh|daal|bana)", utterance, 1, re.I)[0]
        text = re.sub(r"^\s*(?:search|find|google|look up|fetch|get)\s+(?:for\s+)?", "", text, flags=re.I)
        return text.strip() or utterance

    @staticmethod
    def _known_folder(name: str) -> str:
        """Map a spoken folder name ('my desktop', 'downloads') to a real path."""
        home = Path(os.environ.get("USERPROFILE", str(Path.home())))
        n = name.lower().strip().strip("\"'")
        n = re.sub(r"^(my|the)\s+", "", n)
        mapping = {"desktop": home / "Desktop", "downloads": home / "Downloads",
                   "documents": home / "Documents", "home": home}
        if n in mapping:
            return str(mapping[n])
        return name.strip().strip("\"'")

    @classmethod
    def _list_files_path(cls, utterance: str) -> str:
        lowered = utterance.lower()
        if "list" not in lowered or "file" not in lowered:
            return ""
        match = re.search(r"\blist\s+files?\s+(?:in|from|under|on)\s+(.+)$", utterance, re.I)
        if match:
            return cls._known_folder(match.group(1))
        if "desktop" in lowered:
            return str(Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop")
        return ""

    @classmethod
    def _search_query(cls, utterance: str, provider: str) -> str:
        # Drop any trailing chained clause ("... and save/summarize ...") first.
        text = re.split(r"\b(?:and|then|aur|phir|fir|uske\s+baad)\b\s+(?:save|write|store|summari|export|rakh|likh|daal|bana)",
                        utterance, 1, re.I)[0]
        text = re.sub(r"\b(search|find|look up|google|fetch|get)\b", "", text, flags=re.I)
        text = re.sub(rf"\b(on|in|using|from)?\s*{re.escape(provider)}\b", "", text, flags=re.I)
        text = re.sub(r"\b(repositories|repository|repos|repo|videos|video)\b", "", text, flags=re.I)
        text = re.sub(r"\bfor\b", "", text, flags=re.I)
        text = re.sub(r"\s+", " ", text)
        return text.strip() or utterance
