from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.auth import LoginRequest, LoginResponse, UserOut
from app.security import COOKIE_NAME, get_current_user, token_from_request
from app.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest, response: Response, db: Session = Depends(get_db)):
    session, seconds = auth_service.login(db, body.username, body.password)
    response.set_cookie(COOKIE_NAME, session.token, max_age=seconds, httponly=True, samesite="lax")
    user = session.user
    return LoginResponse(token=session.token, expires_in=seconds,
                         user=UserOut(id=user.id, username=user.username, role=user.role))


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    auth_service.logout(db, token_from_request(request))
    response.delete_cookie(COOKIE_NAME)
    response.status_code = 204
    return response


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return UserOut(id=user.id, username=user.username, role=user.role)
