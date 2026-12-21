from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.devices import DeviceCreate, DeviceOut, DevicePage, DeviceUpdate, StatusChange
from app.schemas.loans import BookingOut, CheckoutOut, CheckoutRequest, ReturnRequest
from app.security import get_current_user, require_admin
from app.services import devices as device_service
from app.services import export as export_service
from app.services import loans as loan_service

router = APIRouter(prefix="/devices", tags=["devices"], dependencies=[Depends(get_current_user)])

SortValue = Literal["name", "-name", "os", "-os", "serial", "-serial", "location", "-location", "status", "-status",
                    "holder", "-holder", "created_at", "-created_at", "os_version", "-os_version"]


@router.get("", response_model=DevicePage)
def list_devices(
    status: Literal["available", "booked", "checked_out", "broken", "retired"] | None = None,
    platform: Literal["iOS", "Android"] | None = None,
    q: str | None = Query(default=None, max_length=100, description="Search name, model, serial, OS"),
    include_retired: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    sort: SortValue = "name",
    db: Session = Depends(get_db),
):
    rows, total = device_service.search(db, status=status, platform=platform, q=q,
                                        include_retired=include_retired,
                                        page=page, page_size=page_size, sort=sort)
    return DevicePage(items=[device_service.to_out(db, d) for d in rows],
                      page=page, page_size=page_size, total=total)


@router.post("", response_model=DeviceOut, status_code=201)
def create_device(body: DeviceCreate, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    """Add a device. Admin only (BR-10)."""
    return device_service.to_out(db, device_service.create(db, body, admin))


@router.get("/export.csv", response_class=Response,
            responses={200: {"content": {"text/csv": {}}, "description": "Devices as a CSV file"}})
def export_csv(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """FR-2 / BR-11: admin gets every device; a tester gets only the devices he holds or has booked."""
    return Response(
        content=export_service.to_csv(db, user),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{export_service.filename_for(user)}"'},
    )


@router.get("/{device_id}", response_model=DeviceOut)
def get_device(device_id: int, db: Session = Depends(get_db)):
    return device_service.to_out(db, device_service.get(db, device_id))


@router.patch("/{device_id}", response_model=DeviceOut)
def update_device(device_id: int, body: DeviceUpdate, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    return device_service.to_out(db, device_service.update(db, device_id, body, user))


@router.delete("/{device_id}")
def delete_device(device_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    """Delete a device that was never used (BR-9). Admin only (BR-10).
    A device with history returns 409: retire it instead."""
    return {"deleted": True, "id": device_service.delete(db, device_id, admin)}


@router.post("/{device_id}/status", response_model=DeviceOut)
def change_status(device_id: int, body: StatusChange, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Mark broken / fixed (any user) or retire (admin only, BR-10). Retired is final."""
    return device_service.to_out(db, device_service.change_status(db, device_id, body, user))


@router.post("/{device_id}/checkout", response_model=CheckoutOut)
def checkout(device_id: int, body: CheckoutRequest, db: Session = Depends(get_db),
             user: User = Depends(get_current_user)):
    return loan_service.checkout_out(loan_service.checkout(db, device_id, user, body.due_at))


@router.post("/{device_id}/return", response_model=CheckoutOut)
def return_device(device_id: int, body: ReturnRequest, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    return loan_service.checkout_out(loan_service.return_device(db, device_id, user, body))


@router.get("/{device_id}/bookings", response_model=list[BookingOut])
def device_bookings(device_id: int, db: Session = Depends(get_db)):
    device_service.get(db, device_id)  # 404 if missing
    return [loan_service.booking_out(b) for b in loan_service.upcoming_bookings(db, device_id=device_id)]
