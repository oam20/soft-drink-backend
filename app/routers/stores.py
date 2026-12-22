from uuid import UUID
from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.dependencies import require_admin, verify_csrf
from app.core.problems import ProblemException
from app.models import User
from app.schemas.phase5 import StoreInput, StoreOut
from app.services import store_service

router = APIRouter(prefix="/stores", tags=["Stores"])


@router.get("", response_model=list[StoreOut])
def list_stores(
    city: str | None = Query(default=None, max_length=100),
    pincode: str | None = Query(default=None, pattern=r"^[1-9][0-9]{5}$"),
    store_type: str | None = Query(default=None),
    latitude: float | None = Query(default=None, ge=-90, le=90),
    longitude: float | None = Query(default=None, ge=-180, le=180),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return store_service.list_stores(
        db, city=city, pincode=pincode, store_type=store_type,
        latitude=latitude, longitude=longitude, limit=limit
    )


@router.post("", response_model=StoreOut, status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_csrf)])
def create_store(payload: StoreInput, db: Session = Depends(get_db), _admin: User = Depends(require_admin)):
    return store_service.create_store(db, payload)


@router.get("/admin/all", response_model=list[StoreOut])
def admin_list_stores(db: Session = Depends(get_db), _admin: User = Depends(require_admin)):
    return store_service.list_stores(db, limit=100)


@router.put("/{store_id}", response_model=StoreOut, dependencies=[Depends(verify_csrf)])
def update_store(store_id: UUID, payload: StoreInput, db: Session = Depends(get_db), _admin: User = Depends(require_admin)):
    try:
        return store_service.update_store(db, store_id, payload)
    except ValueError as exc:
        raise ProblemException(status_code=404, code="not_found", title="Store not found") from exc


@router.delete("/{store_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(verify_csrf)])
def disable_store(store_id: UUID, db: Session = Depends(get_db), _admin: User = Depends(require_admin)) -> None:
    try:
        store_service.disable_store(db, store_id)
    except ValueError as exc:
        raise ProblemException(status_code=404, code="not_found", title="Store not found") from exc


