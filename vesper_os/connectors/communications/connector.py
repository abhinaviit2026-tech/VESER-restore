from __future__ import annotations

from vesper_os.communications import CommunicationSystem
from vesper_os.communications import instagram_browser
from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec


class CommunicationsConnector(Connector):
    name = "communications"

    def on_load(self) -> None:
        self.system = CommunicationSystem()

    def health_check(self):
        states = {p: self.system.configured(p)[0] for p in ("whatsapp", "instagram", "gmail")}
        return True, "official agents registered; configured=" + ", ".join(p for p, ok in states.items() if ok) or "none"

    def tools(self):
        return self.bind_tools([
            ToolSpec("communications.create_task", "Create a persistent background communication task. Autonomous mode requires explicit authorization.",
                self._create_task, [ToolParam("platform", "string", "whatsapp|instagram|gmail", True, enum=["whatsapp", "instagram", "gmail"]), ToolParam("recipient", "string", "contact or email", True), ToolParam("objective", "string", "bounded conversation goal", True), ToolParam("mode", "string", "manual|hybrid|autonomous", enum=["manual", "hybrid", "autonomous"]), ToolParam("authorized", "boolean", "explicit user authorization", default=False)], examples=["WhatsApp par Rahul se requirements collect karo", "start an Instagram follow-up task"]),
            ToolSpec("communications.send", "Schedule a user-approved official API message. It never sends until confirmed=true and applies the configured nonblocking delay.",
                self._send, [ToolParam("platform", "string", "whatsapp|instagram|gmail", True, enum=["whatsapp", "instagram", "gmail"]), ToolParam("recipient", "string", "recipient ID/email", True), ToolParam("message", "string", "final message", True), ToolParam("confirmed", "boolean", "user has explicitly approved sending", default=False), ToolParam("task_id", "string", "optional active task ID")], examples=["send approved WhatsApp reply", "confirm and send Instagram response"]),
            ToolSpec("communications.task_status", "Get the persistent status of a communication task.", self._task_status, [ToolParam("task_id", "string", "task ID", True)], side_effects=False),
            ToolSpec("communications.list_tasks", "List active communication agents and their states.", self._list_tasks, [], side_effects=False),
            ToolSpec("communications.control_task", "Pause, resume, cancel, or complete an agent task.", self._control_task, [ToolParam("task_id", "string", "task ID", True), ToolParam("action", "string", "pause|resume|cancel|complete", True, enum=["pause", "resume", "cancel", "complete"])]),
            ToolSpec("communications.status", "Show credential/OAuth readiness for WhatsApp, Instagram and Gmail without exposing secrets.", self._status, [], side_effects=False),
            ToolSpec("communications.instagram_connect", "Create a secure Meta Unified Login authorization URL for the user's Instagram Professional account. Never asks for an Instagram password.", self._instagram_connect, [], side_effects=False),
            ToolSpec("communications.instagram_connection_status", "Tell which authorized Instagram Professional username is connected, without exposing a token.", self._instagram_connection_status, [], side_effects=False),
            ToolSpec("communications.instagram_browser_activate", "Activate the upstream Browser Use Instagram agent on demand for one explicitly authorized contact and objective. Set continuous=true only when the user requests ongoing chat.", self._instagram_browser_activate, [ToolParam("recipient", "string", "Exact Instagram username", True), ToolParam("objective", "string", "One contact task, e.g. collect project requirements", True), ToolParam("authorized", "boolean", "User explicitly authorized this contact and task", default=False), ToolParam("continuous", "boolean", "Keep chatting with this one contact until cancelled or objective complete", default=False)], examples=["activate insta agent for @test_account and continuously collect project requirements"]),
            ToolSpec("communications.instagram_browser_status", "Get Instagram browser agent progress and final summary.", self._instagram_browser_status, [ToolParam("task_id", "string", "Task ID; empty lists recent tasks")], side_effects=False),
            ToolSpec("communications.instagram_browser_cancel", "Cancel a running Instagram browser agent.", self._instagram_browser_cancel, [ToolParam("task_id", "string", "Task ID", True)]),
            ToolSpec("communications.instagram_browser_resume", "Resume interrupted Instagram browser tasks only when explicitly requested.", self._instagram_browser_resume, []),
        ])

    def _create_task(self, platform: str, recipient: str, objective: str, mode: str = "hybrid", authorized: bool = False) -> ToolResult:
        try:
            task = self.system.create_task(platform, recipient, objective, mode, authorized)
            return ToolResult.success(task["id"], f"{platform.title()} agent task assigned for {recipient}.", task=task, task_id=task["id"])
        except Exception as exc: return ToolResult.fail(str(exc))

    def _send(self, platform: str, recipient: str, message: str, confirmed: bool = False, task_id: str = "") -> ToolResult:
        try:
            result = self.system.schedule_send(platform, recipient, message, confirmed=confirmed, task_id=task_id)
            return ToolResult.success(result.get("id", result["state"]), result["message"] if result["state"] == "approval_required" else f"Message scheduled in {result['delay_seconds']} seconds.", **result)
        except Exception as exc: return ToolResult.fail(str(exc))

    def _task_status(self, task_id: str) -> ToolResult:
        task = self.system.store.task(task_id)
        return ToolResult.success(task, f"Task {task_id}: {task['status']}.", task=task) if task else ToolResult.fail("task not found")

    def _list_tasks(self) -> ToolResult:
        tasks = self.system.store.list_tasks()
        return ToolResult.success(tasks, f"{len(tasks)} active communication task(s).", tasks=tasks)

    def _control_task(self, task_id: str, action: str) -> ToolResult:
        status = {"pause": "paused", "resume": "queued", "cancel": "cancelled", "complete": "completed"}[action]
        try:
            task = self.system.set_status(task_id, status)
            return ToolResult.success(task, f"Task {task_id} is {task['status']}.", task=task)
        except Exception as exc: return ToolResult.fail(str(exc))

    def _status(self) -> ToolResult:
        states = {p: {"configured": ok, "detail": detail} for p, (ok, detail) in ((p, self.system.configured(p)) for p in ("whatsapp", "instagram", "gmail"))}
        return ToolResult.success(states, "; ".join(f"{p}: {v['detail']}" for p, v in states.items()), platforms=states)

    def _instagram_connect(self) -> ToolResult:
        try:
            url = self.system.instagram_authorization_url()
            return ToolResult.success(url, "Open the secure Instagram authorization page to connect your Professional account.", url=url)
        except Exception as exc: return ToolResult.fail(str(exc))

    def _instagram_connection_status(self) -> ToolResult:
        status = self.system.instagram_connection()
        summary = f"Instagram connected as @{status['username']}." if status["connected"] else status["detail"]
        return ToolResult.success(status, summary, connection=status)

    def _instagram_browser_activate(self, recipient: str, objective: str, authorized: bool = False, continuous: bool = False) -> ToolResult:
        try:
            job = instagram_browser.activate(recipient, objective, authorized=authorized, continuous=continuous)
            return ToolResult.success(job['id'], f"Instagram browser agent started for @{job['recipient']}.", task=job)
        except Exception as exc:
            return ToolResult.fail(str(exc))

    def _instagram_browser_status(self, task_id: str = '') -> ToolResult:
        jobs = instagram_browser.status(task_id)
        return ToolResult.success(jobs, f"{len(jobs)} Instagram browser task(s).", tasks=jobs)

    def _instagram_browser_cancel(self, task_id: str) -> ToolResult:
        try:
            job = instagram_browser.cancel(task_id)
            return ToolResult.success(job, f"Instagram browser task {task_id} cancelled.", task=job)
        except Exception as exc:
            return ToolResult.fail(str(exc))

    def _instagram_browser_resume(self) -> ToolResult:
        count = instagram_browser.resume_interrupted()
        return ToolResult.success(count, f"Resumed {count} Instagram browser task(s).")
