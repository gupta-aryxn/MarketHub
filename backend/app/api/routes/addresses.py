"""MarketHub API Route Handler."""

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.db.session import get_db
from app.models import (
    User,
    UserAddress,
)
from app.schemas import (
    AddressCreate,
    AddressResponse,
    AddressUpdate,
)

logger = logging.getLogger(__name__)

router = APIRouter()



@router.get("/api/addresses", response_model=list[AddressResponse])
def get_user_addresses(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve saved delivery addresses for the authenticated user."""
    addresses = (
        db.query(UserAddress)
        .filter(UserAddress.user_id == current_user.id)
        .order_by(UserAddress.is_default.desc(), UserAddress.id.desc())
        .all()
    )
    return addresses


@router.post("/api/addresses", response_model=AddressResponse, status_code=status.HTTP_201_CREATED)
def create_user_address(
    payload: AddressCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Save a new delivery address for the authenticated user."""
    existing_count = db.query(UserAddress).filter(UserAddress.user_id == current_user.id).count()
    should_be_default = payload.is_default or (existing_count == 0)

    if should_be_default:
        db.query(UserAddress).filter(UserAddress.user_id == current_user.id).update({"is_default": False})

    new_address = UserAddress(
        user_id=current_user.id,
        full_name=payload.full_name.strip(),
        phone=payload.phone.strip(),
        street_address=payload.street_address.strip(),
        apartment=payload.apartment.strip() if payload.apartment else None,
        city=payload.city.strip(),
        state=payload.state.strip(),
        pincode=payload.pincode.strip(),
        country=payload.country.strip() or "India",
        is_default=should_be_default,
        address_type=payload.address_type.upper() if payload.address_type else "HOME",
    )
    db.add(new_address)
    db.commit()
    db.refresh(new_address)
    return new_address


@router.put("/api/addresses/{address_id}", response_model=AddressResponse)
def update_user_address(
    address_id: int,
    payload: AddressUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update an existing delivery address."""
    addr = (
        db.query(UserAddress)
        .filter(UserAddress.id == address_id, UserAddress.user_id == current_user.id)
        .first()
    )
    if not addr:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Address not found")

    if payload.is_default:
        db.query(UserAddress).filter(UserAddress.user_id == current_user.id, UserAddress.id != addr.id).update({"is_default": False})

    if payload.full_name is not None:
        addr.full_name = payload.full_name.strip()
    if payload.phone is not None:
        addr.phone = payload.phone.strip()
    if payload.street_address is not None:
        addr.street_address = payload.street_address.strip()
    if payload.apartment is not None:
        addr.apartment = payload.apartment.strip()
    if payload.city is not None:
        addr.city = payload.city.strip()
    if payload.state is not None:
        addr.state = payload.state.strip()
    if payload.pincode is not None:
        addr.pincode = payload.pincode.strip()
    if payload.country is not None:
        addr.country = payload.country.strip()
    if payload.is_default is not None:
        addr.is_default = payload.is_default
    if payload.address_type is not None:
        addr.address_type = payload.address_type.upper()

    db.commit()
    db.refresh(addr)
    return addr


@router.delete("/api/addresses/{address_id}")
def delete_user_address(
    address_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete a saved delivery address."""
    addr = (
        db.query(UserAddress)
        .filter(UserAddress.id == address_id, UserAddress.user_id == current_user.id)
        .first()
    )
    if not addr:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Address not found")

    was_default = addr.is_default
    db.delete(addr)
    db.commit()

    if was_default:
        first_rem = (
            db.query(UserAddress)
            .filter(UserAddress.user_id == current_user.id)
            .order_by(UserAddress.id.desc())
            .first()
        )
        if first_rem:
            first_rem.is_default = True
            db.commit()

    return {"message": "Address deleted successfully"}


@router.patch("/api/addresses/{address_id}/default", response_model=AddressResponse)
def set_default_user_address(
    address_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Set an address as the primary/default delivery address."""
    addr = (
        db.query(UserAddress)
        .filter(UserAddress.id == address_id, UserAddress.user_id == current_user.id)
        .first()
    )
    if not addr:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Address not found")

    db.query(UserAddress).filter(UserAddress.user_id == current_user.id).update({"is_default": False})
    addr.is_default = True
    db.commit()
    db.refresh(addr)
    return addr
