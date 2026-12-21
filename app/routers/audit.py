"""FR-5 / BR-12: audit events as JSON, and the HTML Audit Report. The logic is in app/services/audit_report.py."""
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.errors import AppError, NotAuthenticated
from app.security import get_current_user
from app.services import audit_report

router = APIRouter(prefix="/audit", tags=["audit"])

DATE_HELP = "YYYY-MM-DD; default: yesterday (from) and today (to)"


@router.get("/events")
def audit_events(date_from: str | None = Query(None, description=DATE_HELP),
                 date_to: str | None = Query(None, description=DATE_HELP),
                 tz: str | None = Query(None, description="IANA time zone, e.g. Asia/Jerusalem"),
                 db: Session = Depends(get_db), user=Depends(get_current_user)):
    """Audit events, newest first. Admin: every user's events. Tester: only his own (BR-12)."""
    rng = audit_report.resolve_range(date_from, date_to, tz)
    return audit_report.as_json(audit_report.events_for(db, user, rng), user, rng)


@router.get("/report", response_class=HTMLResponse)
def audit_report_page(request: Request, date_from: str | None = None, date_to: str | None = None,
                      tz: str | None = None, db: Session = Depends(get_db)):
    """The HTML Audit Report for a date range (opens from the Audit Report button)."""
    try:
        user = get_current_user(request, db)
    except NotAuthenticated:
        return RedirectResponse("/login", status_code=303)
    try:
        rng = audit_report.resolve_range(date_from, date_to, tz)
    except AppError as error:          # wrong dates: show the report page with the message (422)
        fallback = audit_report.resolve_range(None, None, tz if _valid_tz(tz) else None)
        return HTMLResponse(audit_report.render_html([], user, fallback, error=error.message), status_code=422)
    return HTMLResponse(audit_report.render_html(audit_report.events_for(db, user, rng), user, rng))


def _valid_tz(tz: str | None) -> bool:
    try:
        audit_report.resolve_range(None, None, tz)
        return True
    except AppError:
        return False
