"""Google Workspace connector — Gmail, Drive, Docs, Sheets, Calendar, Tasks.

One connector, one shared OAuth credential (:class:`GoogleAuth`), many tools.
Every handler builds its service lazily via ``self.auth.service(api, version)``
so nothing touches the network until a Google tool actually runs, and the user
only consents once for the whole suite.

All handlers degrade to a clear :class:`ToolResult` failure (rather than raising)
when credentials are absent, so dry-run and keyless environments stay clean.
"""

from __future__ import annotations

import base64
from email.mime.text import MIMEText

from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec

from ._oauth import GoogleAuth


class GoogleConnector(Connector):
    name = "google"
    requires_auth = True

    def on_load(self) -> None:
        self.auth = GoogleAuth(self.secrets, self.name) if self.secrets else None

    def health_check(self):
        if not self.auth:
            return False, "secret store unavailable"
        return self.auth.available()

    # ── tool catalog ───────────────────────────────────────────────────────────
    def tools(self):
        return self.bind_tools([
            # ── Gmail ──
            ToolSpec(name="google.gmail.send", description="Send an email via Gmail.",
                     params=[ToolParam("to", "string", "recipient email", required=True),
                             ToolParam("subject", "string", "subject", required=True),
                             ToolParam("body", "string", "message body", required=True)],
                     returns="value=message id; data.id",
                     examples=["email John about the meeting", "send a gmail to X",
                               "shoot an email to my boss"],
                     handler=self._gmail_send),
            ToolSpec(name="google.gmail.list", description="List recent Gmail messages (optionally by query).",
                     params=[ToolParam("query", "string", "Gmail search, e.g. is:unread"),
                             ToolParam("k", "integer", "max results")],
                     returns="value=text list; data.messages",
                     examples=["check my email", "any unread emails", "read my latest emails"],
                     side_effects=False, handler=self._gmail_list),
            # ── Drive ──
            ToolSpec(name="google.drive.search", description="Search files in Google Drive.",
                     params=[ToolParam("query", "string", "name/content query", required=True),
                             ToolParam("k", "integer", "max results")],
                     returns="value=top file link; data.results",
                     examples=["find my budget sheet in drive", "search google drive"],
                     side_effects=False, handler=self._drive_search),
            ToolSpec(name="google.drive.share", description="Share a Drive file with an email or make it link-readable.",
                     params=[ToolParam("file_id", "string", "Drive file ID", required=True),
                             ToolParam("email", "string", "person to share with (optional)"),
                             ToolParam("role", "string", "reader|writer|commenter")],
                     returns="value=share link; data.url",
                     examples=["share this doc with my team", "give edit access to X"],
                     handler=self._drive_share),
            # ── Docs ──
            ToolSpec(name="google.docs.create", description="Create a Google Doc with a title and body text.",
                     params=[ToolParam("title", "string", "document title", required=True),
                             ToolParam("body", "string", "document body text")],
                     returns="value=doc url; data.doc_link, data.url, data.id",
                     examples=["create a google doc", "make a doc with this summary",
                               "draft a document about X"],
                     handler=self._docs_create),
            # ── Sheets ──
            ToolSpec(name="google.sheets.create", description="Create a Google Sheet, optionally seeding rows.",
                     params=[ToolParam("title", "string", "spreadsheet title", required=True),
                             ToolParam("rows", "array", "rows as a 2D array", items={"type": "array"})],
                     returns="value=sheet url; data.url, data.id",
                     examples=["create a spreadsheet", "make a google sheet for expenses"],
                     handler=self._sheets_create),
            ToolSpec(name="google.sheets.append", description="Append a row to an existing Google Sheet.",
                     params=[ToolParam("spreadsheet_id", "string", "sheet ID", required=True),
                             ToolParam("values", "array", "one row of cell values", items={"type": "string"}),
                             ToolParam("sheet_range", "string", "A1 range (default Sheet1)")],
                     returns="value=updated range",
                     examples=["add a row to my sheet", "log this in the spreadsheet"],
                     handler=self._sheets_append),
            # ── Calendar ──
            ToolSpec(name="google.calendar.create_event", description="Create a Google Calendar event.",
                     params=[ToolParam("summary", "string", "event title", required=True),
                             ToolParam("start", "string", "ISO start time", required=True),
                             ToolParam("end", "string", "ISO end time"),
                             ToolParam("description", "string", "details"),
                             ToolParam("attendees", "array", "attendee emails", items={"type": "string"})],
                     returns="value=event link; data.url, data.id",
                     examples=["schedule a meeting tomorrow at 3", "put dentist on my calendar",
                               "book a call with X"],
                     handler=self._calendar_create),
            ToolSpec(name="google.calendar.list", description="List upcoming calendar events.",
                     params=[ToolParam("k", "integer", "how many (default 10)")],
                     returns="value=text list; data.events",
                     examples=["what's on my calendar", "my schedule today",
                               "any meetings coming up"],
                     side_effects=False, handler=self._calendar_list),
            # ── Tasks (also the reminder workflow target) ──
            ToolSpec(name="google.tasks.create", description="Create a task/reminder in Google Tasks.",
                     params=[ToolParam("title", "string", "what to do", required=True),
                             ToolParam("due", "string", "ISO due datetime (optional)"),
                             ToolParam("notes", "string", "extra notes")],
                     returns="value=task id; data.id",
                     examples=["remind me tomorrow to call mom", "don't let me forget to pay rent",
                               "ping me later about the report", "set a reminder", "add a task"],
                     handler=self._tasks_create),
            ToolSpec(name="google.tasks.list", description="List open Google Tasks.",
                     params=[ToolParam("k", "integer", "how many")],
                     returns="value=text list; data.tasks",
                     examples=["what are my tasks", "what do I need to do", "my to-do list"],
                     side_effects=False, handler=self._tasks_list),
        ])

    # ── auth guard ──────────────────────────────────────────────────────────────
    def _svc(self, api: str, version: str):
        if not self.auth:
            raise RuntimeError("Google not configured")
        return self.auth.service(api, version)

    @staticmethod
    def _wrap(fn):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"Google API error: {e}")

    # ── Gmail ──
    def _gmail_send(self, to: str, subject: str, body: str) -> ToolResult:
        def go():
            svc = self._svc("gmail", "v1")
            msg = MIMEText(body)
            msg["to"], msg["subject"] = to, subject
            raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
            sent = svc.users().messages().send(userId="me", body={"raw": raw}).execute()
            return ToolResult.success(value=sent["id"], summary=f"Email sent to {to}.", id=sent["id"])
        return self._wrap(go)

    def _gmail_list(self, query: str = "", k: int = 10) -> ToolResult:
        def go():
            svc = self._svc("gmail", "v1")
            res = svc.users().messages().list(userId="me", q=query or "",
                                              maxResults=int(k or 10)).execute()
            msgs = []
            for m in res.get("messages", []):
                full = svc.users().messages().get(
                    userId="me", id=m["id"], format="metadata",
                    metadataHeaders=["From", "Subject"]).execute()
                hdrs = {h["name"]: h["value"] for h in full.get("payload", {}).get("headers", [])}
                msgs.append({"from": hdrs.get("From", ""), "subject": hdrs.get("Subject", ""),
                             "snippet": full.get("snippet", "")})
            lines = [f"{m['from']}: {m['subject']}" for m in msgs] or ["(no messages)"]
            return ToolResult.success(value="\n".join(lines), summary=f"{len(msgs)} emails.",
                                      messages=msgs)
        return self._wrap(go)

    # ── Drive ──
    def _drive_search(self, query: str, k: int = 5) -> ToolResult:
        def go():
            svc = self._svc("drive", "v3")
            res = svc.files().list(
                q=f"name contains '{query}' or fullText contains '{query}'",
                pageSize=int(k or 5),
                fields="files(id,name,webViewLink,mimeType)").execute()
            files = [{"name": f["name"], "url": f.get("webViewLink", ""),
                      "id": f["id"]} for f in res.get("files", [])]
            if not files:
                return ToolResult.fail("no Drive files matched")
            lines = [f"{f['name']} — {f['url']}" for f in files]
            return ToolResult.success(value=files[0]["url"], summary="\n".join(lines),
                                      results=files, url=files[0]["url"])
        return self._wrap(go)

    def _drive_share(self, file_id: str, email: str = "", role: str = "reader") -> ToolResult:
        def go():
            svc = self._svc("drive", "v3")
            if email:
                perm = {"type": "user", "role": role or "reader", "emailAddress": email}
            else:
                perm = {"type": "anyone", "role": role or "reader"}
            svc.permissions().create(fileId=file_id, body=perm,
                                     sendNotificationEmail=bool(email)).execute()
            meta = svc.files().get(fileId=file_id, fields="webViewLink").execute()
            link = meta.get("webViewLink", "")
            who = email or "anyone with the link"
            return ToolResult.success(value=link, summary=f"Shared with {who}.", url=link)
        return self._wrap(go)

    # ── Docs ──
    def _docs_create(self, title: str, body: str = "") -> ToolResult:
        def go():
            docs = self._svc("docs", "v1")
            doc = docs.documents().create(body={"title": title}).execute()
            doc_id = doc["documentId"]
            if body:
                docs.documents().batchUpdate(
                    documentId=doc_id,
                    body={"requests": [{"insertText": {"location": {"index": 1}, "text": body}}]},
                ).execute()
            link = f"https://docs.google.com/document/d/{doc_id}/edit"
            return ToolResult.success(value=link, summary=f"Created Doc '{title}'.",
                                      doc_link=link, url=link, id=doc_id)
        return self._wrap(go)

    # ── Sheets ──
    def _sheets_create(self, title: str, rows=None) -> ToolResult:
        def go():
            sheets = self._svc("sheets", "v4")
            ss = sheets.spreadsheets().create(
                body={"properties": {"title": title}}).execute()
            sid = ss["spreadsheetId"]
            if rows:
                sheets.spreadsheets().values().update(
                    spreadsheetId=sid, range="Sheet1!A1",
                    valueInputOption="USER_ENTERED", body={"values": rows}).execute()
            link = ss.get("spreadsheetUrl", f"https://docs.google.com/spreadsheets/d/{sid}")
            return ToolResult.success(value=link, summary=f"Created Sheet '{title}'.",
                                      url=link, id=sid)
        return self._wrap(go)

    def _sheets_append(self, spreadsheet_id: str, values=None, sheet_range: str = "Sheet1") -> ToolResult:
        def go():
            sheets = self._svc("sheets", "v4")
            res = sheets.spreadsheets().values().append(
                spreadsheetId=spreadsheet_id, range=sheet_range,
                valueInputOption="USER_ENTERED",
                body={"values": [values or []]}).execute()
            updated = res.get("updates", {}).get("updatedRange", "")
            return ToolResult.success(value=updated, summary=f"Appended row to {updated}.")
        return self._wrap(go)

    # ── Calendar ──
    def _calendar_create(self, summary: str, start: str, end: str = "",
                         description: str = "", attendees=None) -> ToolResult:
        def go():
            cal = self._svc("calendar", "v3")
            event = {
                "summary": summary,
                "description": description,
                "start": {"dateTime": start},
                "end": {"dateTime": end or start},
            }
            if attendees:
                event["attendees"] = [{"email": a} for a in attendees]
            created = cal.events().insert(calendarId="primary", body=event).execute()
            link = created.get("htmlLink", "")
            return ToolResult.success(value=link, summary=f"Scheduled '{summary}'.",
                                      url=link, id=created.get("id"))
        return self._wrap(go)

    def _calendar_list(self, k: int = 10) -> ToolResult:
        def go():
            from datetime import datetime, timezone

            cal = self._svc("calendar", "v3")
            now = datetime.now(timezone.utc).isoformat()
            res = cal.events().list(calendarId="primary", timeMin=now,
                                    maxResults=int(k or 10), singleEvents=True,
                                    orderBy="startTime").execute()
            events = []
            for e in res.get("items", []):
                start = e.get("start", {}).get("dateTime", e.get("start", {}).get("date", ""))
                events.append({"summary": e.get("summary", "(no title)"), "start": start})
            lines = [f"{e['start']}: {e['summary']}" for e in events] or ["(nothing upcoming)"]
            return ToolResult.success(value="\n".join(lines), summary=f"{len(events)} events.",
                                      events=events)
        return self._wrap(go)

    # ── Tasks ──
    def _tasks_create(self, title: str, due: str = "", notes: str = "") -> ToolResult:
        def go():
            tasks = self._svc("tasks", "v1")
            body = {"title": title}
            if due:
                body["due"] = due
            if notes:
                body["notes"] = notes
            t = tasks.tasks().insert(tasklist="@default", body=body).execute()
            return ToolResult.success(value=t["id"], summary=f"Added task: {title}.", id=t["id"])
        return self._wrap(go)

    def _tasks_list(self, k: int = 20) -> ToolResult:
        def go():
            tasks = self._svc("tasks", "v1")
            res = tasks.tasks().list(tasklist="@default", maxResults=int(k or 20),
                                     showCompleted=False).execute()
            items = [{"title": t.get("title", ""), "due": t.get("due", "")}
                     for t in res.get("items", [])]
            lines = [f"• {t['title']}" + (f" (due {t['due']})" if t["due"] else "")
                     for t in items] or ["(no open tasks)"]
            return ToolResult.success(value="\n".join(lines), summary=f"{len(items)} tasks.",
                                      tasks=items)
        return self._wrap(go)
