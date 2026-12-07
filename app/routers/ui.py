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

PER_PAGE_OPTIONS = (20, 50, 100)
_AVATAR_COLORS = 6   # .av-0 .. .av-5 in app.css


def _avatar(text: str) -> dict:
    """Initials + a stable colour for a round avatar: 'Galaxy S24' -> 'GS', 'iPhone 15 #1' -> 'IP', 'dana' -> 'DA'."""
    words = [w for w in (text or "?").replace("#", " ").split() if w]
    if len(words) > 1 and words[1][0].isalpha():
        initials = words[0][0] + words[1][0]
    else:                                   # 'iPhone 15', 'Pixel 9', 'dana': first two letters
        initials = words[0][:2]
    return {"initials": initials.upper(), "color": sum(map(ord, text or "")) % _AVATAR_COLORS}


templates.env.filters["avatar"] = _avatar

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
                 page: int = 1, per_page: int = 20, sort: str = "name", db: Session = Depends(get_db)):
    user = _user_or_redirect(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    status = status if status in dict(STATUS_TABS) else ""
    platform = platform if platform in ("iOS", "Android") else ""
    per_page = per_page if per_page in PER_PAGE_OPTIONS else PER_PAGE_OPTIONS[0]
    sort = sort if sort in device_service.SORT_KEYS else "name"
    _, total = device_service.search(db, status=status or None, platform=platform or None,
                                     q=q or None, page=1, page_size=1)
    pages = max((total + per_page - 1) // per_page, 1)
    page = min(max(page, 1), pages)
    rows, total = device_service.search(db, status=status or None, platform=platform or None,
                                        q=q or None, page=page, page_size=per_page, sort=sort)
    first = (page - 1) * per_page + 1 if total else 0
    return _page(request, "devices.html", user,
                 devices=[device_service.to_out(db, d) for d in rows], total=total,
                 page=page, pages=pages, per_page=per_page, per_page_options=PER_PAGE_OPTIONS,
                 first=first, last=min(page * per_page, total),
                 counts=device_service.counts(db), tabs=STATUS_TABS,
                 sort=sort, f={"status": status, "platform": platform, "q": q})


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
