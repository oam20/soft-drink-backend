from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.dependencies import get_optional_user
from app.models import User
from app.schemas.phase3 import PageMeta, PincodeInfoOut, ProductListOut, ProductOut
from app.services import catalog_service

router = APIRouter(tags=["Catalog"])


@router.get("/products", response_model=ProductListOut)
def list_products(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    q: str | None = Query(default=None, max_length=80),
    db: Session = Depends(get_db),
    caller: User | None = Depends(get_optional_user),
):
    items, total = catalog_service.list_products(
        db, page=page, page_size=page_size, q=q, active_only=True, caller=caller
    )
    return {
        "data": items,
        "meta": PageMeta(page=page, page_size=page_size, total=total),
    }


@router.get("/products/{slug}", response_model=ProductOut)
def get_product(
    slug: str = Path(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$"),
    db: Session = Depends(get_db),
    caller: User | None = Depends(get_optional_user),
):
    return catalog_service.get_product_by_slug(db, slug=slug, caller=caller)


@router.get("/pincodes/{pincode}", response_model=PincodeInfoOut)
def lookup_pincode(
    pincode: str = Path(pattern=r"^[1-9][0-9]{5}$"),
    db: Session = Depends(get_db),
):
    return catalog_service.check_pincode(db, pincode=pincode)
