"""Temporal durable job engine connector.

Temporal provides durable execution for long-running workflows with built-in
retries, timeouts, cron scheduling, and pause/resume.  This connector exposes
Temporal's core operations as VESPER tools.

Default server: ``localhost:7233`` (configurable via TEMPORAL_HOST env var).

The connector gracefully degrades when ``temporalio`` is not installed or the
Temporal server is unreachable.
"""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from typing import Any

from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec

log = logging.getLogger("vesper_os.connectors.temporal")

_TEMPORAL_AVAILABLE = False
try:
    from temporalio.client import Client as TemporalClient  # type: ignore[import-untyped]
    _TEMPORAL_AVAILABLE = True
except ImportError:
    TemporalClient = None  # type: ignore[misc,assignment]

_DEFAULT_HOST = "localhost:7233"
_DEFAULT_NAMESPACE = "default"
_TASK_QUEUE = "vesper-tasks"


def _run_async(coro):
    """Run async from sync context."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop and loop.is_running():
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result(timeout=30)
    return asyncio.run(coro)


class TemporalConnector(Connector):
    name = "temporal"

    def on_load(self) -> None:
        self._host = os.environ.get("TEMPORAL_HOST", _DEFAULT_HOST)
        self._namespace = os.environ.get("TEMPORAL_NAMESPACE", _DEFAULT_NAMESPACE)
        self._client = None

    def health_check(self):
        if not _TEMPORAL_AVAILABLE:
            return False, "temporalio not installed (pip install temporalio)"
        try:
            client = _run_async(self._get_client())
            if client:
                return True, f"Temporal connected at {self._host}"
        except Exception as e:  # noqa: BLE001
            return False, f"Temporal unreachable at {self._host}: {e}"
        return False, f"Temporal unreachable at {self._host}"

    def tools(self):
        return self.bind_tools([
            ToolSpec(
                name="temporal.run_workflow",
                description="Run a one-shot Temporal workflow by name.",
                params=[
                    ToolParam("workflow_name", "string",
                              "Name of the registered workflow to run", required=True),
                    ToolParam("args", "string",
                              "JSON-encoded arguments for the workflow"),
                    ToolParam("timeout_seconds", "integer",
                              "Max execution time in seconds", default=300),
                ],
                returns="value=workflow result; data.workflow_id",
                examples=[
                    "run the data-sync workflow",
                    "execute the nightly-backup workflow",
                    "data-sync workflow chala do",
                ],
                handler=self._run_workflow,
            ),
            ToolSpec(
                name="temporal.schedule_workflow",
                description="Schedule a recurring Temporal workflow with a cron expression.",
                params=[
                    ToolParam("workflow_name", "string",
                              "Name of the workflow to schedule", required=True),
                    ToolParam("cron", "string",
                              "Cron expression (e.g. '0 9 * * *' for daily at 9am)",
                              required=True),
                    ToolParam("args", "string",
                              "JSON-encoded arguments for the workflow"),
                ],
                returns="value=schedule confirmation; data.schedule_id",
                examples=[
                    "schedule the email-report workflow daily at 9am",
                    "har roz subah 8 baje data-sync chala do",
                    "run backup every Sunday at midnight",
                ],
                handler=self._schedule_workflow,
            ),
            ToolSpec(
                name="temporal.list_workflows",
                description="List currently running Temporal workflows.",
                params=[
                    ToolParam("status", "string",
                              "Filter by status",
                              enum=["running", "completed", "failed", "all"],
                              default="running"),
                ],
                returns="value=list of workflow executions",
                side_effects=False,
                examples=[
                    "show running workflows", "kaunse workflows chal rahe hain",
                    "list failed workflows", "failed jobs dikhao",
                ],
                handler=self._list_workflows,
            ),
            ToolSpec(
                name="temporal.cancel_workflow",
                description="Cancel a running Temporal workflow by its ID.",
                params=[
                    ToolParam("workflow_id", "string",
                              "ID of the workflow to cancel", required=True),
                ],
                returns="value=cancellation confirmation",
                examples=[
                    "cancel workflow abc-123", "is workflow ko band karo",
                    "stop the data-sync job",
                ],
                handler=self._cancel_workflow,
            ),
        ])

    async def _get_client(self):
        """Get or create a Temporal client connection."""
        return await TemporalClient.connect(self._host, namespace=self._namespace)

    def _run_workflow(self, workflow_name: str, args: str = "",
                      timeout_seconds: int = 300) -> ToolResult:
        if not _TEMPORAL_AVAILABLE:
            return ToolResult.fail("temporalio not installed")
        try:
            import json as _json
            from datetime import timedelta
            parsed_args = _json.loads(args) if args else {}
            workflow_id = f"vesper-{workflow_name}-{uuid.uuid4().hex[:8]}"

            async def _execute():
                client = await self._get_client()
                result = await client.execute_workflow(
                    workflow_name,
                    parsed_args,
                    id=workflow_id,
                    task_queue=_TASK_QUEUE,
                    execution_timeout=timedelta(seconds=timeout_seconds),
                )
                return result

            result = _run_async(_execute())
            return ToolResult.success(
                value=str(result),
                summary=f"Workflow '{workflow_name}' completed (ID: {workflow_id})",
                workflow_id=workflow_id,
            )
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"Workflow execution failed: {e}")

    def _schedule_workflow(self, workflow_name: str, cron: str,
                           args: str = "") -> ToolResult:
        if not _TEMPORAL_AVAILABLE:
            return ToolResult.fail("temporalio not installed")
        try:
            schedule_id = f"vesper-sched-{workflow_name}-{uuid.uuid4().hex[:6]}"
            import json
            from temporalio.client import Schedule, ScheduleActionStartWorkflow, ScheduleSpec

            async def create():
                client = await self._get_client()
                action = ScheduleActionStartWorkflow(workflow_name, json.loads(args or "{}"),
                                                     id=schedule_id, task_queue=_TASK_QUEUE)
                await client.create_schedule(schedule_id, Schedule(
                    action=action, spec=ScheduleSpec(cron_expressions=[cron])))

            _run_async(create())
            return ToolResult.success(
                value=f"Scheduled '{workflow_name}' with cron '{cron}' (ID: {schedule_id})",
                summary=f"Workflow '{workflow_name}' scheduled: {cron}",
                schedule_id=schedule_id,
                cron=cron,
            )
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"Schedule creation failed: {e}")

    def _list_workflows(self, status: str = "running") -> ToolResult:
        if not _TEMPORAL_AVAILABLE:
            return ToolResult.fail("temporalio not installed")
        try:
            async def _fetch():
                client = await self._get_client()
                query = ""
                if status == "running":
                    query = 'ExecutionStatus = "Running"'
                elif status == "completed":
                    query = 'ExecutionStatus = "Completed"'
                elif status == "failed":
                    query = 'ExecutionStatus = "Failed"'

                workflows = []
                async for wf in client.list_workflows(query=query):
                    workflows.append({
                        "id": wf.id,
                        "type": wf.workflow_type,
                        "status": str(wf.status),
                        "start_time": str(wf.start_time),
                    })
                    if len(workflows) >= 50:
                        break
                return workflows

            workflows = _run_async(_fetch())
            return ToolResult.success(
                value=workflows,
                summary=f"{len(workflows)} {status} workflow(s) found",
            )
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"Failed to list workflows: {e}")

    def _cancel_workflow(self, workflow_id: str) -> ToolResult:
        if not _TEMPORAL_AVAILABLE:
            return ToolResult.fail("temporalio not installed")
        try:
            async def _do_cancel():
                client = await self._get_client()
                handle = client.get_workflow_handle(workflow_id)
                await handle.cancel()

            _run_async(_do_cancel())
            return ToolResult.success(
                value=f"Workflow {workflow_id} cancelled",
                summary=f"Cancelled workflow {workflow_id}",
            )
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"Cancel failed: {e}")
