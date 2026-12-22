from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ProductProfile
from app.schemas import ProductProfileCreate, ProductProfileOut

router = APIRouter(prefix="/api/products", tags=["products"])


@router.get("", response_model=list[ProductProfileOut])
def list_products(db: Session = Depends(get_db)):
    return db.execute(
        select(ProductProfile).order_by(ProductProfile.created_at.desc())
    ).scalars().all()


@router.post("", response_model=ProductProfileOut, status_code=201)
def create_product(payload: ProductProfileCreate, db: Session = Depends(get_db)):
    if payload.verify_threshold >= payload.high_priority_threshold:
        raise HTTPException(
            status_code=400,
            detail="verify_threshold must be strictly lower than high_priority_threshold",
        )
    product = ProductProfile(**payload.model_dump())
    db.add(product)
    db.commit()
    db.refresh(product)
    return product


@router.put("/{product_id}", response_model=ProductProfileOut)
def update_product(
    product_id: int,
    payload: ProductProfileCreate,
    db: Session = Depends(get_db),
):
    product = db.get(ProductProfile, product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Product profile not found")
    if payload.verify_threshold >= payload.high_priority_threshold:
        raise HTTPException(
            status_code=400,
            detail="verify_threshold must be strictly lower than high_priority_threshold",
        )
    for k, v in payload.model_dump().items():
        setattr(product, k, v)
    db.commit()
    db.refresh(product)
    return product


@router.delete("/{product_id}", status_code=204)
def delete_product(product_id: int, db: Session = Depends(get_db)):
    product = db.get(ProductProfile, product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Product profile not found")
    db.delete(product)
    db.commit()
