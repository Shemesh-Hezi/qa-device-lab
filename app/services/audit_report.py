"""FR-5 / BR-12: the audit trail and the Audit Report - all audit logic lives in this one file.

(Requested as "Audit-report.py". Python can't import a module whose name has a hyphen,
so the file is audit_report.py.)

1. record(): every service that changes data calls it, inside the same DB transaction as the change,
   so a change and its audit event are saved together or not at all.
2. resolve_range(): the date range of a report, with its validations (default yesterday -> today).
3. events_for(): the events a user may see (BR-12), newest first.
4. render_html(): the HTML Audit Report.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from html import escape
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clock import utcnow
from app.config import get_settings
from app.errors import InvalidInput
from app.models import AuditEvent, Device, User
from app.security import ADMIN_ROLE

# ---------- what is recorded ----------

EVENTS = {   # action -> label shown in the report
    "device.created": "Device added",
    "device.updated": "Device edited",
    "device.deleted": "Device deleted",
    "device.status_changed": "Status changed",
    "device.checked_out": "Checked out",
    "device.returned": "Returned",
    "booking.created": "Booked",
    "booking.cancelled": "Booking cancelled",
}
FIELDS = {   # device field -> label shown in the report
    "name": "Name", "model": "Model", "platform": "Platform", "os_version": "OS version",
    "serial_number": "Serial number", "location": "Location", "status": "Status", "notes": "Notes",
}
STATUS_LABELS = {"available": "Available", "checked_out": "Checked out", "broken": "Broken", "retired": "Retired",
                 "active": "Active", "cancelled": "Cancelled", "ok": "Works fine"}
MAX_RANGE_DAYS = 366


def snapshot(device: Device) -> dict:
    """The device fields the audit trail tracks, as plain values."""
    return {field: getattr(device, field) for field in FIELDS}


def item_of(device: Device) -> str:
    return f"{device.name} ({device.serial_number})"


def _plain(value):
    if isinstance(value, datetime):        # stored as UTC ISO text, shown in the reader's time zone
        return value.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z") if value.tzinfo is None \
            else value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if hasattr(value, "value"):            # enums
        return value.value
    return value


def change(field: str, before, after) -> dict:
    return {"field": field, "before": _plain(before), "after": _plain(after)}


def diff(before: dict, after: dict) -> list[dict]:
    """Only the fields whose value really changed."""
    return [change(FIELDS.get(f, f), before.get(f), after.get(f))
            for f in after if _plain(before.get(f)) != _plain(after.get(f))]


def record(db: Session, actor: User, action: str, device: Device, changes: list[dict]) -> AuditEvent | None:
    """Adds an audit event to the current transaction (the caller commits). Nothing changed -> no event."""
    if not changes:
        return None
    event = AuditEvent(created_at=utcnow(), user_id=actor.id, username=actor.username, action=action,
                       device_id=device.id, item=item_of(device), changes=changes)
    db.add(event)
    return event


# ---------- the date range of a report ----------

@dataclass(frozen=True)
class DateRange:
    date_from: date
    date_to: date
    tz: str
    start_utc: datetime        # naive UTC, inclusive
    end_utc: datetime          # naive UTC, exclusive (start of the day after date_to)

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.tz)


def _bad(field: str, message: str, code: str = "VALIDATION_ERROR") -> InvalidInput:
    return InvalidInput(message, code=code, rule="BR-12", details={"fields": [{"field": field, "message": message}]})


def today_in(tz: str) -> date:
    return utcnow().replace(tzinfo=UTC).astimezone(ZoneInfo(tz)).date()


def resolve_range(date_from: str | None, date_to: str | None, tz: str | None = None) -> DateRange:
    """Default: yesterday -> today. Validations: real dates, To >= From, no future dates, at most 366 days."""
    tz = (tz or "").strip() or get_settings().display_timezone
    try:
        zone = ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise _bad("tz", f"Unknown time zone '{tz}'") from exc
    today = today_in(tz)

    def parse(value: str | None, field: str, default: date) -> date:
        if value is None or not str(value).strip():
            return default
        try:
            return date.fromisoformat(str(value).strip())
        except ValueError as exc:
            raise _bad(field, f"'{value}' is not a valid date (use YYYY-MM-DD)") from exc

    start = parse(date_from, "date_from", today - timedelta(days=1))
    end = parse(date_to, "date_to", today)
    if end < start:
        raise _bad("date_to", "'To' can't be earlier than 'From'", code="INVALID_DATE_RANGE")
    if start > today or end > today:
        raise _bad("date_to" if end > today else "date_from", "Dates can't be in the future",
                   code="INVALID_DATE_RANGE")
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise _bad("date_from", f"The range can be at most {MAX_RANGE_DAYS} days", code="INVALID_DATE_RANGE")

    def to_utc(day: date) -> datetime:
        return datetime.combine(day, time.min, zone).astimezone(UTC).replace(tzinfo=None)

    return DateRange(start, end, tz, to_utc(start), to_utc(end + timedelta(days=1)))


# ---------- who sees what (BR-12) ----------

def sees_everyone(user: User) -> bool:
    return user.role == ADMIN_ROLE


def events_for(db: Session, user: User, rng: DateRange) -> list[AuditEvent]:
    """BR-12: the admin sees every user's events; a tester only his own. Newest first."""
    query = select(AuditEvent).where(AuditEvent.created_at >= rng.start_utc, AuditEvent.created_at < rng.end_utc)
    if not sees_everyone(user):
        query = query.where(AuditEvent.user_id == user.id)
    return list(db.scalars(query.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())))


# ---------- showing values ----------

def local_time(value: datetime, zone: ZoneInfo) -> str:
    return value.replace(tzinfo=UTC).astimezone(zone).strftime("%Y-%m-%d %H:%M:%S")


def show(value, zone: ZoneInfo) -> str:
    """A before / after value as a reader sees it."""
    if value is None or value == "":
        return ""
    if isinstance(value, str) and len(value) >= 19 and value[4] == "-" and value[10] == "T":
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(zone).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            pass
    return STATUS_LABELS.get(value, str(value)) if isinstance(value, str) else str(value)


def to_dict(event: AuditEvent, zone: ZoneInfo) -> dict:
    return {
        "id": event.id, "at": local_time(event.created_at, zone), "user": event.username,
        "action": event.action, "event": EVENTS.get(event.action, event.action),
        "device_id": event.device_id, "item": event.item,
        "changes": [{"field": c["field"], "before": show(c["before"], zone), "after": show(c["after"], zone)}
                    for c in event.changes],
    }


# ---------- the HTML report ----------

_CSS = """
:root{--ink:#1b1d29;--muted:#6b7080;--line:#e7e7ec;--accent:#d6246e;--soft:#fbe7ef;--ok:#1f8a5b;--bad:#c93636}
*{box-sizing:border-box}body{margin:0;font:14px/1.5 system-ui,"Segoe UI",Arial,sans-serif;color:var(--ink);background:#f8f8fa}
.wrap{max-width:1180px;margin:0 auto;padding:28px 24px 60px}h1{margin:0 0 4px;font-size:24px}
.muted{color:var(--muted)}.meta{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:18px 0}
.meta div{background:#fff;border:1px solid var(--line);border-radius:10px;padding:10px 14px}
.meta b{display:block;font-size:12px;color:var(--muted);font-weight:600;text-transform:uppercase;letter-spacing:.03em}
form.filter{display:flex;gap:12px;align-items:flex-end;flex-wrap:wrap;background:#fff;border:1px solid var(--line);
 border-radius:10px;padding:12px 14px}form.filter label{display:flex;flex-direction:column;font-size:12px;color:var(--muted)}
form.filter input{font:inherit;padding:6px 8px;border:1px solid #ccd;border-radius:7px}
button{font:inherit;border:0;border-radius:8px;padding:8px 14px;cursor:pointer;background:var(--accent);color:#fff;font-weight:600}
button.plain{background:#fff;color:var(--ink);border:1px solid #ccd}.err{color:var(--bad);font-weight:600;min-height:20px}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid var(--line);margin-top:16px}
th,td{padding:8px 10px;border-bottom:1px solid #eee;text-align:left;vertical-align:top}
th{background:#fcfcfd;font-size:12px;text-transform:uppercase;color:var(--muted);letter-spacing:.03em}
tr.first td{border-top:2px solid var(--line)}td.before{color:var(--bad)}td.after{color:var(--ok)}
.tag{display:inline-block;background:var(--soft);color:var(--accent);border-radius:99px;padding:1px 9px;font-weight:600;font-size:12.5px}
.empty{background:#fff;border:1px dashed #ccd;border-radius:10px;padding:30px;text-align:center;margin-top:16px}
@media print{form.filter,.noprint{display:none}body{background:#fff}}
"""

_JS = """
const f=document.querySelector('form.filter'),from=f.date_from,to=f.date_to,err=document.getElementById('range-error');
if(!f.tz.value){try{f.tz.value=Intl.DateTimeFormat().resolvedOptions().timeZone}catch(e){}}
function check(){let m='';if(!from.value||!to.value)m='Choose both dates';else if(to.value<from.value)m="'To' can't be earlier than 'From'";
 else if(to.value>to.max||from.value>from.max)m="Dates can't be in the future";err.textContent=m;return !m}
from.addEventListener('change',check);to.addEventListener('change',check);f.addEventListener('submit',e=>{if(!check())e.preventDefault()});
"""


def render_html(events: list[AuditEvent], user: User, rng: DateRange, error: str | None = None) -> str:
    zone = rng.zone
    scope = "All users" if sees_everyone(user) else "Only your own events"
    generated = local_time(utcnow(), zone)
    today = today_in(rng.tz).isoformat()
    rows = []
    for n, event in enumerate(events, start=1):
        data = to_dict(event, zone)
        changes = data["changes"] or [{"field": "", "before": "", "after": ""}]
        span = len(changes)
        for i, c in enumerate(changes):
            cells = ""
            if i == 0:
                cells = (f'<td rowspan="{span}">{n}</td><td rowspan="{span}">{escape(data["at"])}</td>'
                         f'<td rowspan="{span}" data-testid="audit-user">{escape(data["user"])}</td>'
                         f'<td rowspan="{span}" data-testid="audit-event"><span class="tag">{escape(data["event"])}</span></td>'
                         f'<td rowspan="{span}" data-testid="audit-item">{escape(data["item"])}</td>')
            rows.append(f'<tr class="{"first" if i == 0 else ""}" data-testid="audit-row" data-event-id="{event.id}">'
                        f'{cells}<td data-testid="audit-field">{escape(c["field"])}</td>'
                        f'<td class="before" data-testid="audit-before">{escape(c["before"])}</td>'
                        f'<td class="after" data-testid="audit-after">{escape(c["after"])}</td></tr>')
    if error:
        body = f'<div class="empty" data-testid="audit-error"><b class="err">{escape(error)}</b></div>'
    elif rows:
        body = ('<table data-testid="audit-table"><thead><tr><th>#</th><th>Date &amp; time</th><th>User</th>'
                '<th>Event</th><th>Item</th><th>Data changed</th><th>Before</th><th>After</th></tr></thead>'
                f'<tbody>{"".join(rows)}</tbody></table>')
    else:
        body = '<div class="empty" data-testid="audit-empty">No events in this date range.</div>'
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>QA Device Lab - Audit Report - {rng.date_from} to {rng.date_to}</title><style>{_CSS}</style></head>
<body><div class="wrap">
<h1 data-testid="audit-title">Audit Report</h1>
<div class="muted">QA Device Lab &middot; every change, newest first</div>
<div class="meta">
  <div><b>Generated by</b><span data-testid="audit-generated-by">{escape(user.username)} ({escape(user.role)})</span></div>
  <div><b>Scope</b><span data-testid="audit-scope">{scope}</span></div>
  <div><b>Date range</b><span data-testid="audit-range">{rng.date_from} &rarr; {rng.date_to}</span></div>
  <div><b>Events</b><span data-testid="audit-count">{len(events)}</span></div>
</div>
<form class="filter" method="get" action="/audit/report" data-testid="audit-filter" novalidate>
  <label>From<input type="date" name="date_from" value="{rng.date_from}" max="{today}" required data-testid="audit-from"></label>
  <label>To<input type="date" name="date_to" value="{rng.date_to}" max="{today}" required data-testid="audit-to"></label>
  <input type="hidden" name="tz" value="{escape(rng.tz)}">
  <button type="submit" data-testid="audit-apply">Apply</button>
  <button type="button" class="plain noprint" onclick="window.print()">Print / Save as PDF</button>
  <span class="err" id="range-error" data-testid="audit-range-error"></span>
</form>
{body}
<p class="muted" style="margin-top:14px">Generated {generated} ({escape(rng.tz)}). Times are shown in this time zone.</p>
</div><script>{_JS}</script></body></html>"""


def as_json(events: list[AuditEvent], user: User, rng: DateRange) -> dict:
    return {
        "scope": "all" if sees_everyone(user) else "own",
        "date_from": rng.date_from.isoformat(), "date_to": rng.date_to.isoformat(), "tz": rng.tz,
        "count": len(events), "events": [to_dict(e, rng.zone) for e in events],
    }
