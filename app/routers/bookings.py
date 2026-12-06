from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.loans import BookingCreate, BookingOut, CheckoutOut
from app.security import get_current_user
from app.services import loans as loan_service

router = APIRouter(tags=["bookings"])


@router.post("/bookings", response_model=BookingOut, status_code=201)
def create_booking(body: BookingCreate, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    return loan_service.booking_out(loan_service.create_booking(db, user, body))


@router.delete("/bookings/{booking_id}", status_code=204)
def cancel_booking(booking_id: int, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    loan_service.cancel_booking(db, booking_id, user)
    return Response(status_code=204)


@router.get("/bookings/me", response_model=list[BookingOut])
def my_bookings(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return [loan_service.booking_out(b) for b in loan_service.upcoming_bookings(db, user=user)]


@router.get("/me/devices", response_model=list[CheckoutOut])
def my_devices(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Devices currently checked out to me."""
    return [loan_service.checkout_out(c) for c in loan_service.my_checkouts(db, user)]
