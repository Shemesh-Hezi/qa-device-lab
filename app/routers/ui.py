"""Server-rendered web pages (FR-7). Pages read data through the same services as the API;
buttons call the JSON API with fetch(), so UI and API share one set of rules."""
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.clock import utcnow
from app.config import get_settings
from app.database import get_db
from app.errors import NotFound
from app.security import token_from_request, user_from_token
from app.services import devices as device_service
from app.services import loans as loan_service

router = APIRouter(include_in_schema=False)
templates = Jinja2Templates(directory=Path(__file__).resolve().parent.parent / "templates")

STATUS_TABS = [("", "All"), ("available", "Available"), ("booked", "Booked"), ("checked_out", "Checked out"),
               ("broken", "Broken"), ("retired", "Retired")]


def _page(request: Request, name: str, user, **context):
    return templates.TemplateResponse(request, name, {"user": user, "now": utcnow(), **context})


def _user_or_redirect(request: Request, db: Session):
    return user_from_token(db, token_from_request(request))


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, db: Session = Depends(get_db)):
    if _user_or_redirect(request, db):
        return RedirectResponse("/", status_code=303)
    return _page(request, "login.html", None)


@router.get("/", response_class=HTMLResponse)
def devices_page(request: Request, status: str = "", platform: str = "", q: str = "",
                 page: int = 1, db: Session = Depends(get_db)):
    user = _user_or_redirect(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    status = status if status in dict(STATUS_TABS) else ""
    platform = platform if platform in ("iOS", "Android") else ""
    page = max(page, 1)
    rows, total = device_service.search(db, status=status or None, platform=platform or None,
                                        q=q or None, page=page, page_size=20)
    return _page(request, "devices.html", user,
                 devices=[device_service.to_out(db, d) for d in rows], total=total,
                 page=page, pages=max((total + 19) // 20, 1),
                 counts=device_service.counts(db), tabs=STATUS_TABS,
                 f={"status": status, "platform": platform, "q": q})


@router.get("/devices/{device_id}/view", response_class=HTMLResponse)
def device_page(device_id: int, request: Request, db: Session = Depends(get_db)):
    user = _user_or_redirect(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    try:
        device = device_service.get(db, device_id)
    except NotFound:
        page = _page(request, "not_found.html", user, device_id=device_id)
        page.status_code = 404
        return page
    loans = [loan_service.checkout_out(c) for c in device.checkouts[:10]]
    return _page(request, "device.html", user,
                 d=device_service.to_out(db, device),
                 bookings=[loan_service.booking_out(b)
                           for b in loan_service.upcoming_bookings(db, device_id=device_id)],
                 loans=loans, max_hold=get_settings().max_devices_per_user)


@router.get("/my", response_class=HTMLResponse)
def my_page(request: Request, db: Session = Depends(get_db)):
    user = _user_or_redirect(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    return _page(request, "my.html", user,
                 loans=[loan_service.checkout_out(c) for c in loan_service.my_checkouts(db, user)],
                 bookings=[loan_service.booking_out(b) for b in loan_service.upcoming_bookings(db, user=user)],
                 max_hold=get_settings().max_devices_per_user)
