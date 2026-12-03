
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.products import (
    check_product_delivery_serviceability,
    get_product_inquiries,
    get_product_reviews,
    submit_product_review,
    vote_review_helpful,
)
from app.api.routes.seller import reply_to_seller_inquiry
from app.api.routes.support import submit_support_query
from app.core.dependencies import SellerContext
from app.db.session import Base
from app.models.product import Category, Product
from app.models.user import SellerApplication, User
from app.schemas.base import ProductDeliveryCheckRequest, ProductReviewCreate
from app.schemas.seller import SellerInquiryReplyCreate
from app.schemas.support import SupportQueryCreate


@pytest.fixture
def r_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()

@pytest.fixture
def r_setup(r_db):
    seller = User(name="Merchant Alpha", email="merchant_alpha@example.com", role="SELLER", account_status="ACTIVE")
    buyer1 = User(name="Buyer One", email="buyer_one@example.com", role="BUYER", account_status="ACTIVE")
    buyer2 = User(name="Buyer Two", email="buyer_two@example.com", role="BUYER", account_status="ACTIVE")
    r_db.add_all([seller, buyer1, buyer2])
    r_db.commit()

    cat = Category(name="Electronics", slug="electronics")
    r_db.add(cat)
    r_db.commit()

    prod = Product(
        name="Flagship Smartphone Pro",
        description="Premium flagship phone",
        price=79999.0,
        stock_quantity=50,
        seller_id=seller.id,
        category_id=cat.id,
        is_active=True,
        is_cod_eligible=True,
    )
    r_db.add(prod)
    r_db.commit()

    seller_app = SellerApplication(
        user_id=seller.id,
        shop_name="Alpha Store Official",
        business_email="merchant_alpha@example.com",
        business_phone="9876543210",
        pickup_address="123 Tech Park, Bengaluru",
        pincode="560001",
        status="APPROVED",
    )
    r_db.add(seller_app)
    r_db.commit()

    return {
        "seller": seller,
        "seller_app": seller_app,
        "buyer1": buyer1,
        "buyer2": buyer2,
        "prod": prod,
    }

def test_delivery_pincode_serviceability(r_db, r_setup):
    prod = r_setup["prod"]

    # Metro pincode (Bengaluru 56xxxx -> 2 days)
    res = check_product_delivery_serviceability(prod.id, ProductDeliveryCheckRequest(pincode="560001"), r_db)
    assert res.is_serviceable is True
    assert res.estimated_delivery_days == 2
    assert res.cod_available is True
    assert "Metro Express Zone" in res.message

    # Remote pincode (19xxxx -> 6 days)
    res = check_product_delivery_serviceability(prod.id, ProductDeliveryCheckRequest(pincode="190001"), r_db)
    assert res.is_serviceable is True
    assert res.estimated_delivery_days == 6
    assert "Special Transit Zone" in res.message

    # Unserviceable blacklist pincode
    res = check_product_delivery_serviceability(prod.id, ProductDeliveryCheckRequest(pincode="999999"), r_db)
    assert res.is_serviceable is False
    assert res.estimated_delivery_days == 0

def test_reviews_lifecycle_and_helpful_voting(r_db, r_setup):
    prod = r_setup["prod"]
    seller = r_setup["seller"]
    buyer1 = r_setup["buyer1"]
    buyer2 = r_setup["buyer2"]

    # 1. Seller cannot review their own product
    with pytest.raises(HTTPException) as exc_info:
        submit_product_review(prod.id, ProductReviewCreate(rating=5, title="Self praise", comment="Self review is forbidden"), seller, r_db)
    assert exc_info.value.status_code == 400
    assert "Sellers cannot submit reviews" in exc_info.value.detail

    # 2. Buyer1 creates a verified review
    rev_item = submit_product_review(
        prod.id,
        ProductReviewCreate(rating=5, title="Stunning Camera Quality", comment="Best phone 120Hz display."),
        buyer1,
        r_db,
    )
    assert rev_item.id is not None
    assert rev_item.rating == 5

    # 3. Author cannot vote their own review helpful
    with pytest.raises(HTTPException) as exc_info:
        vote_review_helpful(prod.id, rev_item.id, buyer1, r_db)
    assert exc_info.value.status_code == 400
    assert "Authors cannot vote their own reviews" in exc_info.value.detail

    # 4. Buyer2 votes Buyer1 review helpful
    v_res = vote_review_helpful(prod.id, rev_item.id, buyer2, r_db)
    assert v_res.helpful_count == 1
    assert v_res.has_voted is True

    # 5. Fetch reviews summary for PDP
    summary = get_product_reviews(product_id=prod.id, credentials=None, db=r_db)
    assert summary.total_reviews == 1
    assert summary.average_rating == 5.0
    assert summary.rating_distribution[5] == 1
    assert summary.reviews[0].id == rev_item.id
    assert summary.reviews[0].helpful_count == 1

def test_inquiries_and_seller_replies_sync(r_db, r_setup):
    prod = r_setup["prod"]
    seller = r_setup["seller"]

    # 1. Buyer submits public product inquiry
    query_resp = submit_support_query(
        SupportQueryCreate(
            name="Buyer One",
            email="buyer_one@example.com",
            subject="Warranty and Charger in box",
            message="Does this package include a 65W fast charger in the box?",
            product_id=prod.id,
            is_public=True,
        ),
        credentials=None,
        db=r_db,
        background_tasks=None,
    )
    query_id = query_resp["id"]

    # 2. Verify inquiry appears on PDP inquiries API
    inq_res = get_product_inquiries(prod.id, r_db)
    assert inq_res.total == 1
    assert inq_res.inquiries[0].id == query_id
    assert inq_res.inquiries[0].question == "Does this package include a 65W fast charger in the box?"
    assert len(inq_res.inquiries[0].replies) == 0

    # 3. Seller replies to customer inquiry
    seller_ctx = SellerContext(user=seller, application=r_setup["seller_app"])
    reply_to_seller_inquiry(
        query_id=query_id,
        reply_data=SellerInquiryReplyCreate(message="Yes! The box contains an official 65W GaN fast charger and USB-C braided cable."),
        background_tasks=None,
        seller=seller_ctx,
        db=r_db,
    )

    # 4. Inquiries on PDP now reflects seller reply with verified seller shop name
    inq_res2 = get_product_inquiries(prod.id, r_db)
    assert inq_res2.total == 1
    assert len(inq_res2.inquiries[0].replies) == 1
    rep = inq_res2.inquiries[0].replies[0]
    assert rep.sender_role == "SELLER"
    assert "Alpha Store Official (Seller)" in rep.sender_name
    assert "65W GaN fast charger" in rep.message
