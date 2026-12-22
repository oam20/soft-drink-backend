from math import asin, cos, radians, sin, sqrt
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import Store
from app.schemas.phase5 import StoreInput


def _distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    radius_km = 6371.0088
    d_lat = radians(lat2 - lat1)
    d_lng = radians(lng2 - lng1)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lng / 2) ** 2
    return 2 * radius_km * asin(sqrt(a))


def _serialize(store: Store, distance_km: float | None = None) -> dict:
    value = {column.name: getattr(store, column.name) for column in Store.__table__.columns}
    value["distance_km"] = round(distance_km, 2) if distance_km is not None else None
    return value


def list_stores(
    db: Session,
    *,
    city: str | None = None,
    pincode: str | None = None,
    store_type: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    limit: int = 50,
) -> list[dict]:
    stmt = select(Store).where(Store.is_active.is_(True))
    if city:
        stmt = stmt.where(Store.city.ilike(f"%{city.strip()}%"))
    if pincode:
        stmt = stmt.where(Store.pincode == pincode.strip())
    if store_type:
        stmt = stmt.where(Store.store_type == store_type)

    stores = list(db.scalars(stmt.limit(limit)))
    if latitude is not None and longitude is not None:
        stores.sort(
            key=lambda store: _distance_km(
                latitude, longitude, float(store.latitude), float(store.longitude)
            )
        )
        return [
            _serialize(store, _distance_km(latitude, longitude, float(store.latitude), float(store.longitude)))
            for store in stores
        ]
    return [_serialize(store) for store in stores]


def create_store(db: Session, payload: StoreInput) -> Store:
    store = Store(**payload.model_dump())
    db.add(store)
    db.commit()
    db.refresh(store)
    return store


def update_store(db: Session, store_id, payload: StoreInput) -> Store:
    store = db.get(Store, store_id)
    if not store:
        raise ValueError("store_not_found")
    for key, value in payload.model_dump().items():
        setattr(store, key, value)
    db.commit()
    db.refresh(store)
    return store


def disable_store(db: Session, store_id) -> None:
    store = db.get(Store, store_id)
    if not store:
        raise ValueError("store_not_found")
    store.is_active = False
    db.commit()
