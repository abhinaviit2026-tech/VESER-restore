#!/usr/bin/env python3
"""
VESPER — ADVANCED MODULES v5.1
Drop-in extension for vesper_v5.1.py

1. MultiAgentOrchestrator  — Supervisor/Worker Boss-Worker multi-agent
2. MCTSReasoner            — Monte Carlo Tree Search execution planner
3. MemoryConsolidator      — Idle-triggered sleep-cycle memory compressor
4. FrameDiffTracker        — OpenCV frame-diff VLM anomaly detector
5. DockerSandbox           — Isolated Docker container code executor

INTEGRATION:
    Place this file alongside vesper_v5.1.py, then at the bottom of vesper.__init__:

        from vesper_advanced_v5_1 import (
            MultiAgentOrchestrator, MCTSReasoner,
            MemoryConsolidator, FrameDiffTracker, DockerSandbox
        )
        self.orchestrator     = MultiAgentOrchestrator(self.gemini, self.tts, self.roaster, CONFIG)
        self.mcts             = MCTSReasoner(self.gemini, self.roaster, CONFIG)
        self.consolidator     = MemoryConsolidator(self.memory, self.gemini, self.roaster, CONFIG)
        self.frame_tracker    = FrameDiffTracker(self.gemini, self.tts, self.roaster, CONFIG)
        self.docker_sandbox   = DockerSandbox(self.tts, self.roaster, CONFIG)

    Then in vesper.run(), after self.screen.start():
        self.consolidator.start()
        self.frame_tracker.start(self.screen)
        # Replace self.code_runner with self.docker_sandbox for sandboxed execution
"""

# stdlib
import os
import re
import json
import math
import time
import uuid
import copy
import queue
import random
import logging
import hashlib
import threading
import subprocess
from datetime import datetime, date
from pathlib import Path
from typing import Optional, List, Dict, Any, Callable, Tuple
from concurrent.futures import ThreadPoolExecutor, Future, as_completed, TimeoutError as FuturesTimeout
from dataclasses import dataclass, field

# optional heavy deps
try:
    import numpy as np
    NUMPY_OK = True
except ImportError:
    NUMPY_OK = False

try:
    import cv2
    CV2_OK = True
except ImportError:
    CV2_OK = False

try:
    import docker
    DOCKER_OK = True
except ImportError:
    DOCKER_OK = False

try:
    import requests
    NET_OK = True
except ImportError:
    NET_OK = False

log = logging.getLogger("vesper.advanced")


# ============================================================
#  SHARED UTILITIES
# ============================================================

def _gemini_generate(model: str, prompt: str,
                     temperature: float = 0.3, timeout: int = 60) -> Optional[str]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    try:
        import google.generativeai as genai
        genai.configure(api_key=api_key)
        client = genai.GenerativeModel(model)
        response = client.generate_content(
            prompt,
            generation_config={"temperature": temperature, "max_output_tokens": 8192},
            request_options={"timeout": timeout},
        )
        return (getattr(response, "text", "") or "").strip() or None
    except Exception as e:
        log.debug(f"_gemini_generate ({model}): {e}")
        return None


def _parse_json_block(text: str) -> Optional[Any]:
    if not text:
        return None
    cleaned = re.sub(r"```(?:json)?", "", text, flags=re.IGNORECASE).replace("```", "").strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    for start_ch, end_ch in [('{', '}'), ('[', ']')]:
        start = cleaned.find(start_ch)
        if start == -1:
            continue
        depth, end = 0, -1
        for i, ch in enumerate(cleaned[start:], start):
            if ch == start_ch:
                depth += 1
            elif ch == end_ch:
                depth -= 1
                if depth == 0:
                    end = i
                    break
        if end != -1:
            try:
                return json.loads(cleaned[start:end + 1])
            except json.JSONDecodeError:
                pass
    return None


# ============================================================
#  1. MULTI AGENT ORCHESTRATOR
# ============================================================

@dataclass
class SubTask:
    id:          str
    description: str
    worker_model: str
    depends_on:  List[str] = field(default_factory=list)
    result:      Optional[str] = None
    status:      str = "pending"
    error:       Optional[str] = None


class MultiAgentOrchestrator:
    SUPERVISOR_DECOMPOSE_PROMPT = """
You are the Supervisor Agent for an AI desktop assistant called vesper.
Your job is to break a complex task into parallel sub-tasks for worker agents.

COMPLEX TASK:
{task}

Respond ONLY with a valid JSON array of sub-task objects. Each object must have:
  "id"           : short unique identifier, e.g. "t1", "t2"
  "description"  : exact instruction for the worker (self-contained, actionable)
  "worker_model" : "gemini-2.5-flash"
                   Use 1.5b for tiny isolated tasks, 3b for moderate, 14b for synthesis.
  "depends_on"   : list of task ids that must complete first (empty list if none)

Rules:
- Maximum 6 sub-tasks.
- The LAST task should always be a "synthesis" task that assembles prior results
  and produces the final answer.  It must depend on all earlier task ids.
- Keep tasks atomic: one clear goal each.
- Do NOT include explanatory text outside the JSON array.
"""

    WORKER_EXECUTE_PROMPT = """
You are a Worker Agent in a multi-agent AI pipeline.

YOUR TASK:
{description}

CONTEXT FROM PRIOR TASKS:
{context}

Execute the task thoroughly. Return your result clearly and concisely.
If the task involves writing code, write complete, runnable Python 3.
"""

    SYNTHESIS_PROMPT = """
You are the Supervisor Agent finalising a multi-agent job.

ORIGINAL TASK:
{original_task}

WORKER RESULTS:
{results}

Synthesise a single, coherent final response for the user. Be concise.
"""

    def __init__(self, gemini, tts, roaster, config: dict):
        self._gemini  = gemini
        self._tts     = tts
        self._roaster = roaster
        self._supervisor_model = config.get("GEMINI_MODEL", "gemini-2.5-flash")
        self._max_workers = 4
        self._executor = ThreadPoolExecutor(max_workers=self._max_workers,
                                            thread_name_prefix="vesper-worker")
        self._task_lock = threading.Lock()

    def run(self, task: str) -> str:
        log.info(f"[Orchestrator] Decomposing: {task[:80]}")
        self._tts.speak("Decomposing task into parallel sub-agents, Sir.")

        sub_tasks = self._decompose(task)
        if not sub_tasks:
            log.warning("[Orchestrator] Decomposition failed — falling back to direct LLM.")
            roast = self._roaster.roast("JSON decompose failed")
            log.info(f"[Orchestrator] {roast}")
            raw = _gemini_generate(self._supervisor_model, task)
            return raw or "Could not complete task, Sir."

        log.info(f"[Orchestrator] {len(sub_tasks)} sub-tasks planned.")
        self._tts.speak(f"Spawning {len(sub_tasks)} worker agents now.")

        completed: Dict[str, str] = {}
        task_map:  Dict[str, SubTask] = {st.id: st for st in sub_tasks}

        remaining = list(sub_tasks)
        while remaining:
            ready = [
                st for st in remaining
                if all(dep in completed for dep in st.depends_on)
            ]
            if not ready:
                log.error("[Orchestrator] Deadlock detected — aborting.")
                break

            futures: Dict[Future, SubTask] = {}
            for st in ready:
                context = self._build_context(st, completed)
                fut = self._executor.submit(self._execute_worker, st, context)
                futures[fut] = st
                remaining.remove(st)

            for fut, st in futures.items():
                try:
                    result = fut.result(timeout=120)
                    st.result = result
                    st.status = "done"
                    completed[st.id] = result
                    log.info(f"[Orchestrator] Worker '{st.id}' done: {result[:60]}…")
                except (FuturesTimeout, Exception) as e:
                    st.status = "failed"
                    st.error  = str(e)
                    completed[st.id] = f"[FAILED: {e}]"
                    roast = self._roaster.roast(str(e))
                    log.warning(f"[Orchestrator] Worker '{st.id}' failed: {e}")
                    self._tts.speak(roast)

        final = self._synthesise(task, completed)
        self._tts.speak("All agents complete, Sir. Synthesising results.")
        return final

    def _decompose(self, task: str) -> Optional[List[SubTask]]:
        prompt = self.SUPERVISOR_DECOMPOSE_PROMPT.format(task=task)
        raw    = _gemini_generate(self._supervisor_model, prompt,
                                  temperature=0.1, timeout=60)
        data   = _parse_json_block(raw)
        if not isinstance(data, list):
            return None
        sub_tasks = []
        for item in data:
            if not isinstance(item, dict):
                continue
            sub_tasks.append(SubTask(
                id           = item.get("id",  f"t{len(sub_tasks)+1}"),
                description  = item.get("description", ""),
                worker_model = item.get("worker_model", self._supervisor_model),
                depends_on   = item.get("depends_on", []),
            ))
        return sub_tasks if sub_tasks else None

    def _build_context(self, st: SubTask, completed: Dict[str, str]) -> str:
        if not st.depends_on:
            return "No prior task context."
        parts = []
        for dep_id in st.depends_on:
            result = completed.get(dep_id, "[Not available]")
            parts.append(f"[{dep_id}] {result[:800]}")
        return "\n\n".join(parts)

    def _execute_worker(self, st: SubTask, context: str) -> str:
        st.status = "running"
        prompt = self.WORKER_EXECUTE_PROMPT.format(
            description=st.description,
            context=context,
        )
        result = _gemini_generate(st.worker_model, prompt,
                                  temperature=0.4, timeout=90)
        if result:
            return result
        result = _gemini_generate(self._supervisor_model, prompt,
                                  temperature=0.4, timeout=90)
        return result or f"[Worker {st.id} produced no output]"

    def _synthesise(self, original_task: str, completed: Dict[str, str]) -> str:
        results_block = "\n\n".join(
            f"=== {tid} ===\n{res}" for tid, res in completed.items()
        )
        prompt = self.SYNTHESIS_PROMPT.format(
            original_task=original_task,
            results=results_block[:4000],
        )
        result = _gemini_generate(self._supervisor_model, prompt,
                                  temperature=0.5, timeout=60)
        return result or "Task completed but synthesis failed, Sir."


# ============================================================
#  2. MCTS REASONER
# ============================================================

@dataclass
class MCTSNode:
    action:      str
    description: str
    parent:      Optional["MCTSNode"]  = None
    children:    List["MCTSNode"]      = field(default_factory=list)
    visits:      int                   = 0
    value:       float                 = 0.0
    reward:      float                 = 0.0
    depth:       int                   = 0

    @property
    def ucb1(self) -> float:
        if self.visits == 0:
            return float("inf")
        parent_visits = self.parent.visits if self.parent else 1
        return (self.value / self.visits) + (
            1.41 * math.sqrt(math.log(max(parent_visits, 1)) / self.visits)
        )


class MCTSReasoner:
    N_BRANCHES    = 3
    MCTS_ROLLOUTS = 12
    MAX_DEPTH     = 3

    BRANCH_PROMPT = """
You are an expert AI planning engine.

TASK / CONTEXT:
{context}

ACTION TYPE: {action_type}

Generate exactly {n} alternative execution strategies for this task.
Respond ONLY with a valid JSON array. Each element must have:
  "action"      : a short 3-6 word label
  "description" : a detailed step-by-step plan (max 120 words)
  "risk"        : "low" | "medium" | "high"
"""

    SIMULATE_PROMPT = """
You are an AI outcome predictor.

TASK:
{context}

PROPOSED PLAN:
{plan}

Predict the most likely outcome if this plan is executed.
Be specific about: success probability, potential errors, resource usage.
Keep your prediction under 80 words.
"""

    REWARD_PROMPT = """
You are an AI plan evaluator.

TASK:
{context}

PLAN:
{plan}

PREDICTED OUTCOME:
{outcome}

Rate this plan's suitability for the task on a scale from 0.0 to 1.0.
Consider: correctness, efficiency, safety, robustness.
Respond ONLY with a single float number, e.g. 0.85
"""

    def __init__(self, gemini, roaster, config: dict):
        self._gemini   = gemini
        self._roaster  = roaster
        self._model    = config.get("GEMINI_MODEL", "gemini-2.5-flash")

    def select_best_action(self, context: str, action_type: str = "code") -> Dict[str, Any]:
        log.info(f"[MCTS] Planning '{action_type}' — generating {self.N_BRANCHES} branches.")
        branches = self._generate_branches(context, action_type)
        if not branches:
            log.warning("[MCTS] Branch generation failed — using direct execution.")
            return {"action": "direct", "description": context, "score": 0.5}

        root = MCTSNode(action="root", description="", parent=None)
        child_nodes = []
        for b in branches:
            node = MCTSNode(
                action=b.get("action", "plan"),
                description=b.get("description", ""),
                parent=root,
                depth=1,
            )
            root.children.append(node)
            child_nodes.append(node)

        for node in child_nodes:
            outcome = self._simulate_branch(context, node.description)
            reward  = self._score_branch(context, node.description, outcome)
            node.reward = reward
            node.value  = reward
            node.visits = 1
            root.visits += 1
            log.info(f"[MCTS] Branch '{node.action}' initial reward: {reward:.3f}")

        for _ in range(self.MCTS_ROLLOUTS):
            selected = self._ucb_select(root)
            if selected is root:
                break
            noisy_desc = self._perturb_description(selected.description)
            outcome    = self._simulate_branch(context, noisy_desc)
            reward     = self._score_branch(context, noisy_desc, outcome)
            node = selected
            while node is not None:
                node.visits += 1
                node.value  += reward
                node = node.parent

        best = max(child_nodes, key=lambda n: (n.value / max(n.visits, 1)))
        final_score = best.value / max(best.visits, 1)
        log.info(f"[MCTS] Best branch: '{best.action}' | score: {final_score:.3f}")

        return {
            "action":      best.action,
            "description": best.description,
            "score":       final_score,
        }

    def _generate_branches(self, context: str, action_type: str) -> Optional[List[Dict]]:
        prompt = self.BRANCH_PROMPT.format(
            context=context[:800],
            action_type=action_type,
            n=self.N_BRANCHES,
        )
        raw  = _gemini_generate(self._model, prompt, temperature=0.6)
        data = _parse_json_block(raw)
        if isinstance(data, list) and len(data) > 0:
            return data[:self.N_BRANCHES]
        return None

    def _simulate_branch(self, context: str, plan: str) -> str:
        prompt = self.SIMULATE_PROMPT.format(
            context=context[:600],
            plan=plan[:600],
        )
        result = _gemini_generate(self._model, prompt, temperature=0.4)
        return result or "Simulation unavailable."

    def _score_branch(self, context: str, plan: str, outcome: str) -> float:
        prompt = self.REWARD_PROMPT.format(
            context=context[:400],
            plan=plan[:400],
            outcome=outcome[:300],
        )
        raw = _gemini_generate(self._model, prompt, temperature=0.1)
        if raw:
            m = re.search(r"\b(0\.\d+|1\.0|0|1)\b", raw)
            if m:
                try:
                    return min(1.0, max(0.0, float(m.group(1))))
                except ValueError:
                    pass
        return 0.5

    def _ucb_select(self, node: MCTSNode) -> MCTSNode:
        current = node
        while current.children:
            unvisited = [c for c in current.children if c.visits == 0]
            if unvisited:
                return random.choice(unvisited)
            current = max(current.children, key=lambda c: c.ucb1)
            if current.depth >= self.MAX_DEPTH:
                break
        return current

    @staticmethod
    def _perturb_description(desc: str) -> str:
        inserts = ["efficiently", "carefully", "with error handling",
                   "with logging", "step by step", "with retries"]
        if random.random() < 0.5 and " " in desc:
            words = desc.split()
            idx = random.randint(0, len(words) - 1)
            words.insert(idx, random.choice(inserts))
            return " ".join(words)
        return desc


# ============================================================
#  3. MEMORY CONSOLIDATOR
# ============================================================

class MemoryConsolidator:
    CHECK_INTERVAL  = 60
    IDLE_THRESHOLD  = 300
    CLUSTER_SIZE    = 8
    MAX_CHUNKS      = 200

    COMPRESS_PROMPT = """
You are a memory architect. Below are {n} raw conversation snippets from a
single session of the vesper AI assistant.

RAW ENTRIES:
{entries}

Compress these into ONE concise conceptual memory node (3-5 sentences).
Preserve: key facts, decisions made, tasks completed, user preferences revealed.
Discard: filler, repetition, errors already resolved.
Start with: "SESSION MEMORY [{date}]:"
"""

    def __init__(self, memory, gemini, roaster, config: dict):
        self._memory   = memory
        self._gemini   = gemini
        self._roaster  = roaster
        self._model    = config.get("GEMINI_MODEL", "gemini-2.5-flash")
        self._last_activity = time.time()
        self._running  = False
        self._lock     = threading.Lock()
        self._stats    = {"runs": 0, "entries_compressed": 0, "entries_deleted": 0}

    def start(self):
        self._running = True
        t = threading.Thread(target=self._daemon_loop, daemon=True, name="vesper-consolidator")
        t.start()
        log.info("[Consolidator] Memory consolidation daemon started ✓")

    def stop(self):
        self._running = False

    def ping_activity(self):
        with self._lock:
            self._last_activity = time.time()

    def get_stats(self) -> Dict[str, int]:
        return dict(self._stats)

    def _daemon_loop(self):
        while self._running:
            try:
                time.sleep(self.CHECK_INTERVAL)
                idle = time.time() - self._last_activity
                if idle >= self.IDLE_THRESHOLD:
                    log.info(f"[Consolidator] System idle {idle:.0f}s — triggering consolidation.")
                    self._consolidate()
            except Exception as e:
                roast = self._roaster.roast(str(e))
                log.error(f"[Consolidator] Daemon error: {e} | {roast}")

    def _consolidate(self):
        if not (self._memory and self._memory._ready):
            log.debug("[Consolidator] Memory not ready.")
            return

        today = date.today().isoformat()
        processed_total = 0

        for col_attr, col_name in [("col_lt", "long-term"), ("col_state", "episodic")]:
            col = getattr(self._memory, col_attr, None)
            if col is None:
                continue
            try:
                processed = self._consolidate_collection(col, col_name, today)
                processed_total += processed
            except Exception as e:
                log.warning(f"[Consolidator] Failed on {col_name}: {e}")

        if processed_total > 0:
            self._stats["runs"] += 1
            log.info(f"[Consolidator] Run complete — {processed_total} entries compressed.")

    def _consolidate_collection(self, col, col_name: str, today: str) -> int:
        count = col.count()
        if count == 0:
            return 0

        result = col.get(limit=min(count, self.MAX_CHUNKS))
        documents = result.get("documents", [])
        ids       = result.get("ids", [])
        metadatas = result.get("metadatas", [])

        raw_entries = []
        for doc, doc_id, meta in zip(documents, ids, metadatas):
            if meta and meta.get("consolidated") == today:
                continue
            if not doc or not doc.strip():
                continue
            raw_entries.append((doc_id, doc, meta))

        if not raw_entries:
            log.debug(f"[Consolidator] {col_name}: all entries already consolidated.")
            return 0

        log.info(f"[Consolidator] {col_name}: {len(raw_entries)} raw entries to compress.")
        processed = 0

        clusters = self._cluster_entries(raw_entries, self.CLUSTER_SIZE)

        for cluster in clusters:
            ids_in_cluster   = [e[0] for e in cluster]
            texts_in_cluster = [e[1] for e in cluster]

            compressed = self._compress_cluster(texts_in_cluster, today)
            if not compressed:
                continue

            try:
                col.delete(ids=ids_in_cluster)
                self._stats["entries_deleted"] += len(ids_in_cluster)
            except Exception as e:
                log.warning(f"[Consolidator] Delete failed: {e}")
                continue

            try:
                new_id = f"consolidated_{today}_{uuid.uuid4().hex[:8]}"
                col.add(
                    documents=[compressed],
                    ids=[new_id],
                    metadatas=[{
                        "consolidated": today,
                        "source_count": len(ids_in_cluster),
                        "ts":           datetime.now().isoformat(),
                        "type":         "consolidated_node",
                    }],
                )
                self._stats["entries_compressed"] += len(ids_in_cluster)
                processed += len(ids_in_cluster)
            except Exception as e:
                log.warning(f"[Consolidator] Re-insert failed: {e}")

        return processed

    def _cluster_entries(self, entries: list, cluster_size: int) -> List[list]:
        buckets: Dict[str, list] = {}
        for entry in entries:
            doc = entry[1]
            key = hashlib.md5(doc[:32].encode()).hexdigest()[:4]
            buckets.setdefault(key, []).append(entry)

        clusters = []
        buffer   = []
        for group in buckets.values():
            for entry in group:
                buffer.append(entry)
                if len(buffer) >= cluster_size:
                    clusters.append(buffer[:])
                    buffer = []
        if buffer:
            clusters.append(buffer)
        return clusters

    def _compress_cluster(self, texts: List[str], today: str) -> Optional[str]:
        formatted = "\n---\n".join(
            f"[{i+1}] {t[:300]}" for i, t in enumerate(texts)
        )
        prompt = self.COMPRESS_PROMPT.format(
            n=len(texts), entries=formatted, date=today
        )
        result = _gemini_generate(self._model, prompt, temperature=0.3)
        if result and result.strip():
            return result.strip()
        if self._gemini._ready:
            try:
                return self._gemini.quick_answer(prompt)
            except Exception:
                pass
        return None


# ============================================================
#  4. FRAME DIFF TRACKER
# ============================================================

@dataclass
class ScreenAnomaly:
    bounding_box:  Tuple[int, int, int, int]
    diff_score:    float
    timestamp:     float
    snapshot_b64:  Optional[str] = None
    description:   Optional[str] = None
    auto_heal_offered: bool = False


class FrameDiffTracker:
    CAPTURE_INTERVAL  = 2.5
    ANOMALY_THRESHOLD = 0.035
    MIN_CONTOUR_AREA  = 2000
    COOLDOWN_SECS     = 30
    BLUR_KERNEL       = (15, 15)
    DIFF_THRESH_VAL   = 25

    VLM_ANOMALY_PROMPT = (
        "This is a cropped region of a computer screen that changed suddenly. "
        "Classify in one word: error | captcha | warning | popup | crash | "
        "progress | normal. Then in one sentence explain what you see. "
        "If actionable, add: ACTION_NEEDED"
    )

    def __init__(self, gemini, tts, roaster, config: dict):
        self._gemini       = gemini
        self._tts          = tts
        self._roaster      = roaster
        self._running      = False
        self._prev_gray    = None
        self._latest_anomaly: Optional[ScreenAnomaly] = None
        self._anomaly_lock = threading.Lock()
        self._last_alert   = 0.0
        self._screen       = None
        self._anomaly_queue: queue.Queue = queue.Queue(maxsize=5)

        if not CV2_OK:
            log.warning("[FrameDiff] OpenCV not installed — frame diff disabled. "
                        "pip install opencv-python")
        if not NUMPY_OK:
            log.warning("[FrameDiff] NumPy not installed.")

    def start(self, screen_pipeline):
        if not (CV2_OK and NUMPY_OK):
            return
        self._screen  = screen_pipeline
        self._running = True
        t = threading.Thread(target=self._watch_loop, daemon=True,
                             name="vesper-framediff")
        t.start()
        log.info("[FrameDiff] Frame-diff VLM tracker started ✓")

    def stop(self):
        self._running = False

    def get_latest_anomaly(self) -> Optional[ScreenAnomaly]:
        with self._anomaly_lock:
            return self._latest_anomaly

    def _watch_loop(self):
        while self._running:
            try:
                time.sleep(self.CAPTURE_INTERVAL)
                png_bytes = self._screen.get_latest_png()
                if png_bytes is None:
                    continue
                frame = self._decode_frame(png_bytes)
                if frame is None:
                    continue
                anomaly = self._process_frame(frame, png_bytes)
                if anomaly:
                    self._handle_anomaly(anomaly)
            except Exception as e:
                log.debug(f"[FrameDiff] Watch loop error: {e}")

    def _decode_frame(self, png_bytes: bytes) -> Optional["np.ndarray"]:
        try:
            arr = np.frombuffer(png_bytes, dtype=np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            return img
        except Exception:
            return None

    def _process_frame(self, frame: "np.ndarray",
                        png_bytes: bytes) -> Optional[ScreenAnomaly]:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        blurred = cv2.GaussianBlur(gray, self.BLUR_KERNEL, 0)

        if self._prev_gray is None:
            self._prev_gray = blurred
            return None

        diff = cv2.absdiff(self._prev_gray, blurred)
        self._prev_gray = blurred

        _, thresh = cv2.threshold(diff, self.DIFF_THRESH_VAL, 255, cv2.THRESH_BINARY)

        total_px   = thresh.shape[0] * thresh.shape[1]
        changed_px = int(np.sum(thresh > 0))
        diff_score = changed_px / max(total_px, 1)

        if diff_score < self.ANOMALY_THRESHOLD:
            return None

        contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL,
                                        cv2.CHAIN_APPROX_SIMPLE)
        valid = [c for c in contours if cv2.contourArea(c) > self.MIN_CONTOUR_AREA]
        if not valid:
            return None

        largest = max(valid, key=cv2.contourArea)
        x, y, w, h = cv2.boundingRect(largest)

        pad = 20
        x1  = max(0, x - pad)
        y1  = max(0, y - pad)
        x2  = min(frame.shape[1], x + w + pad)
        y2  = min(frame.shape[0], y + h + pad)

        import base64, io as _io
        cropped = frame[y1:y2, x1:x2]
        _, buf   = cv2.imencode(".png", cropped)
        b64      = base64.b64encode(buf.tobytes()).decode()

        return ScreenAnomaly(
            bounding_box=(x1, y1, x2 - x1, y2 - y1),
            diff_score=diff_score,
            timestamp=time.time(),
            snapshot_b64=b64,
        )

    def _handle_anomaly(self, anomaly: ScreenAnomaly):
        now = time.time()
        if now - self._last_alert < self.COOLDOWN_SECS:
            return

        description = self._classify_with_vlm(anomaly.snapshot_b64)
        anomaly.description = description
        log.info(f"[FrameDiff] Anomaly detected: {description[:80]} "
                 f"(diff={anomaly.diff_score:.3f})")

        with self._anomaly_lock:
            self._latest_anomaly = anomaly

        if description and "action_needed" in description.lower():
            self._last_alert = now
            anomaly.auto_heal_offered = True
            short_desc = description.split("\n")[0][:120]
            msg = (
                f"Sir, I detected a screen change that may need attention: "
                f"{short_desc}. Should I attempt to auto-heal?"
            )
            threading.Thread(
                target=self._tts.speak, args=(msg,), daemon=True
            ).start()

        try:
            self._anomaly_queue.put_nowait(anomaly)
        except queue.Full:
            try:
                self._anomaly_queue.get_nowait()
                self._anomaly_queue.put_nowait(anomaly)
            except Exception:
                pass

    def _classify_with_vlm(self, b64: Optional[str]) -> str:
        if not (b64 and self._gemini._ready):
            return "unknown — VLM unavailable"
        try:
            import google.generativeai as genai
            model = self._gemini._model
            resp  = model.generate_content(
                [{"inline_data": {"mime_type": "image/png", "data": b64}},
                 self.VLM_ANOMALY_PROMPT],
                generation_config={"temperature": 0.1, "max_output_tokens": 120},
                request_options={"timeout": 10},
            )
            return resp.text.strip()
        except Exception as e:
            log.debug(f"[FrameDiff] VLM classify error: {e}")
            return "classification failed"


# ============================================================
#  5. DOCKER SANDBOX
# ============================================================

class DockerSandbox:
    DOCKER_IMAGE    = "python:3.11-slim"
    CONTAINER_TIMEOUT = 120
    MAX_HEAL        = 3
    OUTPUT_SYNC_DIR = str(Path.home() / "Desktop" / "vesperOutput")

    SCRIPT_PROMPT = """
Write a complete Python 3 script to: {task}

Rules:
- Use ONLY the standard library or packages installable via pip.
- Wrap ALL file output in /sandbox/output/ directory.
- Self-contained and runnable inside a Docker python:3.11-slim container.
- Handle ALL exceptions gracefully; print errors to stderr.
- Output ONLY the raw Python code. No markdown fences. No preamble.
"""

    HEAL_PROMPT = """
This Python script failed inside a Docker container.

ERROR:
{error}

BROKEN SCRIPT:
{script}

ORIGINAL TASK: {task}

Fix ONLY the error. Output the corrected Python code directly — no markdown.
"""

    def __init__(self, tts, roaster, config: dict):
        self._tts        = tts
        self._roaster    = roaster
        self._gemini     = None
        self._model      = config.get("GEMINI_MODEL", "gemini-2.5-flash")
        self._sandbox_timeout = config.get("SANDBOX_TIMEOUT", 30)
        self._max_heal   = config.get("SANDBOX_MAX_HEAL", self.MAX_HEAL)
        self._docker     = None
        self._wsl_ok     = False
        self._host_tmp   = Path.home() / ".vesper_docker_jobs"
        self._out_dir    = Path(self.OUTPUT_SYNC_DIR)

        self._host_tmp.mkdir(parents=True, exist_ok=True)
        self._out_dir.mkdir(parents=True, exist_ok=True)

        self._init_backend()

    def inject_gemini(self, gemini):
        self._gemini = gemini

    def run_task(self, task: str) -> str:
        self._tts.speak(f"Spawning isolated sandbox for: {task[:60]}…")
        script = self._generate_script(task)
        if not script:
            return "Could not generate a script for that task, Sir."

        job_id  = uuid.uuid4().hex[:8]
        job_dir = self._host_tmp / job_id
        job_dir.mkdir(parents=True)
        (job_dir / "output").mkdir()

        attempt = 0
        err = ""
        while attempt <= self._max_heal:
            attempt += 1
            result = self._run_in_sandbox(script, job_dir, job_id)
            if result["success"]:
                synced = self._sync_output(job_dir / "output")
                self._cleanup(job_dir)
                out_msg = result["stdout"][:300] if result["stdout"] else "no stdout"
                sync_msg = f"  {len(synced)} file(s) synced to Desktop/vesperOutput." if synced else ""
                return (f"Sandbox execution succeeded, Sir.{sync_msg}\n"
                        f"Output: {out_msg}")
            err = result["stderr"]
            roast = self._roaster.roast(err)
            log.warning(f"[DockerSandbox] Attempt {attempt}: {err[:160]}")
            self._tts.speak(roast)
            if attempt <= self._max_heal:
                script = self._heal_script(task, script, err)
                if not script:
                    break

        self._cleanup(job_dir)
        return (f"Sandbox execution failed after {attempt} attempt(s), Sir. "
                f"Last error: {err[:200]}")

    def _init_backend(self):
        if DOCKER_OK:
            try:
                self._docker = docker.from_env()
                self._docker.ping()
                log.info("[DockerSandbox] Docker backend ✓")
                self._ensure_image()
                return
            except Exception as e:
                log.warning(f"[DockerSandbox] Docker unavailable: {e} — trying WSL2.")

        try:
            res = subprocess.run(["wsl", "--status"], capture_output=True,
                                 text=True, timeout=5)
            if res.returncode == 0:
                self._wsl_ok = True
                log.info("[DockerSandbox] WSL2 backend ✓")
                return
        except Exception:
            pass

        log.warning("[DockerSandbox] Neither Docker nor WSL2 available — "
                    "falling back to subprocess sandbox.")

    def _ensure_image(self):
        def _pull():
            try:
                self._docker.images.get(self.DOCKER_IMAGE)
                log.info(f"[DockerSandbox] Image '{self.DOCKER_IMAGE}' cached ✓")
            except docker.errors.ImageNotFound:
                log.info(f"[DockerSandbox] Pulling '{self.DOCKER_IMAGE}'…")
                self._docker.images.pull(self.DOCKER_IMAGE)
                log.info(f"[DockerSandbox] Pull complete ✓")
            except Exception as e:
                log.warning(f"[DockerSandbox] Image pull: {e}")

        threading.Thread(target=_pull, daemon=True, name="docker-pull").start()

    def _run_in_sandbox(self, script: str, job_dir: Path, job_id: str) -> dict:
        script_path = job_dir / "task.py"
        script_path.write_text(script, encoding="utf-8")

        if self._docker:
            return self._run_docker(job_dir, job_id)
        if self._wsl_ok:
            return self._run_wsl(script_path)
        return self._run_subprocess(script_path)

    def _run_docker(self, job_dir: Path, job_id: str) -> dict:
        container = None
        try:
            container = self._docker.containers.run(
                image=self.DOCKER_IMAGE,
                command="sh -c 'pip install -q requests beautifulsoup4 PyPDF2 "
                        "python-docx pandas openpyxl 2>/dev/null; "
                        "python /sandbox/task.py'",
                volumes={
                    str(job_dir): {
                        "bind": "/sandbox",
                        "mode": "rw",
                    }
                },
                working_dir="/sandbox",
                mem_limit="512m",
                cpu_period=100000,
                cpu_quota=50000,
                network_mode="bridge",
                remove=False,
                detach=False,
                stdout=True,
                stderr=True,
                timeout=self.CONTAINER_TIMEOUT,
            )
            stdout = container.decode("utf-8", errors="replace").strip() if container else ""
            return {"success": True, "stdout": stdout, "stderr": ""}
        except docker.errors.ContainerError as e:
            stderr = e.stderr.decode("utf-8", errors="replace") if e.stderr else str(e)
            return {"success": False, "stdout": "", "stderr": stderr}
        except Exception as e:
            return {"success": False, "stdout": "", "stderr": str(e)}
        finally:
            if container and not isinstance(container, bytes):
                try:
                    container.remove(force=True)
                except Exception:
                    pass

    def _run_wsl(self, script_path: Path) -> dict:
        win_path = str(script_path).replace("\\", "/")
        if len(win_path) > 1 and win_path[1] == ":":
            drive = win_path[0].lower()
            win_path = f"/mnt/{drive}" + win_path[2:]
        try:
            proc = subprocess.run(
                ["wsl", "python3", win_path],
                capture_output=True, text=True,
                timeout=self._sandbox_timeout,
            )
            return {
                "success": proc.returncode == 0,
                "stdout":  proc.stdout.strip(),
                "stderr":  proc.stderr.strip(),
            }
        except subprocess.TimeoutExpired:
            return {"success": False, "stdout": "", "stderr": "WSL2 execution timed out."}
        except Exception as e:
            return {"success": False, "stdout": "", "stderr": str(e)}

    def _run_subprocess(self, script_path: Path) -> dict:
        import sys as _sys
        try:
            proc = subprocess.run(
                [_sys.executable, str(script_path)],
                capture_output=True, text=True,
                timeout=self._sandbox_timeout,
                cwd=str(script_path.parent),
            )
            return {
                "success": proc.returncode == 0,
                "stdout":  proc.stdout.strip(),
                "stderr":  proc.stderr.strip(),
            }
        except subprocess.TimeoutExpired:
            return {"success": False, "stdout": "", "stderr": "Execution timed out."}
        except Exception as e:
            return {"success": False, "stdout": "", "stderr": str(e)}

    def _generate_script(self, task: str) -> Optional[str]:
        prompt = self.SCRIPT_PROMPT.format(task=task)
        code = _gemini_generate(self._model, prompt)
        if not code and self._gemini and self._gemini._ready:
            code = self._gemini.quick_answer(prompt)
        return self._strip_fences(code) if code else None

    def _heal_script(self, task: str, broken: str, error: str) -> Optional[str]:
        prompt = self.HEAL_PROMPT.format(
            error=error[:600], script=broken[:1500], task=task
        )
        code = _gemini_generate(self._model, prompt)
        if not code and self._gemini and self._gemini._ready:
            code = self._gemini.quick_answer(prompt)
        return self._strip_fences(code) if code else None

    def _sync_output(self, output_dir: Path) -> List[str]:
        synced = []
        if not output_dir.exists():
            return synced
        import shutil
        for f in output_dir.iterdir():
            if f.is_file():
                dest = self._out_dir / f.name
                try:
                    shutil.copy2(str(f), str(dest))
                    synced.append(f.name)
                except Exception as e:
                    log.warning(f"[DockerSandbox] Sync failed for {f.name}: {e}")
        return synced

    def _cleanup(self, job_dir: Path):
        import shutil
        try:
            shutil.rmtree(str(job_dir), ignore_errors=True)
        except Exception:
            pass

    @staticmethod
    def _strip_fences(code: str) -> str:
        code = re.sub(r"^```[\w]*\s*", "", code, flags=re.MULTILINE)
        code = re.sub(r"```\s*$",       "", code, flags=re.MULTILINE)
        return code.strip()


# ============================================================
#  INTEGRATION PATCH — copy-paste into vesper.__init__ and vesper.run()
# ============================================================

INTEGRATION_SNIPPET = """
from vesper_advanced_v5_1 import (
    MultiAgentOrchestrator, MCTSReasoner,
    MemoryConsolidator, FrameDiffTracker, DockerSandbox
)

self.orchestrator   = MultiAgentOrchestrator(self.gemini, self.tts, self.roaster, CONFIG)
self.mcts           = MCTSReasoner(self.gemini, self.roaster, CONFIG)
self.consolidator   = MemoryConsolidator(self.memory, self.gemini, self.roaster, CONFIG)
self.frame_tracker  = FrameDiffTracker(self.gemini, self.tts, self.roaster, CONFIG)
self.docker_sandbox = DockerSandbox(self.tts, self.roaster, CONFIG)
self.docker_sandbox.inject_gemini(self.gemini)

self.consolidator.start()
self.frame_tracker.start(self.screen)

if i == "run_complex_task":
    return self.orchestrator.run(intent.get("task", ""))

if i == "run_code":
    task = intent.get("task", "")
    plan = self.mcts.select_best_action(
        context=f"Task: {task}\\nAction type: code execution",
        action_type="code"
    )
    return self.docker_sandbox.run_task(plan["description"])

if i == "browser_agent":
    task = intent.get("task", "")
    plan = self.mcts.select_best_action(
        context=f"Task: {task}\\nAction type: browser navigation",
        action_type="browser"
    )
    return self.browser.execute_task(plan["description"])

self.consolidator.ping_activity()
"""

if __name__ == "__main__":
    print(__doc__)
    print("\\n" + "="*60)
    print("INTEGRATION SNIPPET:")
    print("="*60)
    print(INTEGRATION_SNIPPET)
