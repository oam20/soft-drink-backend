from uuid import UUID
from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.dependencies import get_current_user, verify_csrf
from app.core.security import clear_session_cookie
from app.models import User
from app.schemas.phase3 import AddressInput, AddressOut, ProfileUpdate, UserOut
from app.services import auth_service

router = APIRouter(prefix="/me", tags=["Account"])


@router.get("", response_model=UserOut)
def get_me(user: User = Depends(get_current_user)):
    return auth_service.serialize_user(user)


@router.patch(
    "",
    response_model=UserOut,
    dependencies=[Depends(verify_csrf)],
)
def update_me(
    payload: ProfileUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    updated = auth_service.update_profile(db, user, payload)
    return auth_service.serialize_user(updated)


@router.delete(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(verify_csrf)],
)
def delete_me(
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    auth_service.anonymize_user(db, user)
    clear_session_cookie(response, settings=settings)
    return {"status": "anonymization_accepted"}


@router.get("/addresses", response_model=list[AddressOut])
def list_my_addresses(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return auth_service.list_addresses(db, user.id)


@router.post(
    "/addresses",
    status_code=status.HTTP_201_CREATED,
    response_model=AddressOut,
    dependencies=[Depends(verify_csrf)],
)
def add_my_address(
    payload: AddressInput,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return auth_service.create_address(db, user.id, payload)


@router.put(
    "/addresses/{address_id}",
    response_model=AddressOut,
    dependencies=[Depends(verify_csrf)],
)
def replace_my_address(
    address_id: UUID,
    payload: AddressInput,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return auth_service.update_address(db, user.id, address_id, payload)


@router.delete(
    "/addresses/{address_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(verify_csrf)],
)
def remove_my_address(
    address_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    auth_service.delete_address(db, user.id, address_id)
