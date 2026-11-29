from app.repositories.models import CarListing, ClientRequest, RequestListing, User
from app.services.listings import store_listing
from sqlalchemy import func, select


async def test_repeated_listing_updates_without_duplicate_links(session):
    user = User(telegram_id=1, name="Manager")
    session.add(user)
    await session.flush()
    first = ClientRequest(assigned_user_id=user.id, department="AST", filters={})
    second = ClientRequest(assigned_user_id=user.id, department="AST", filters={})
    session.add_all([first, second])
    await session.flush()
    data = {"source": "fixture", "external_id": "car-1", "price": 10000}
    listing = await store_listing(session, first.id, data)
    updated = await store_listing(session, first.id, {**data, "price": 11000})
    await store_listing(session, second.id, data)
    assert listing.id == updated.id
    assert await session.scalar(select(func.count()).select_from(CarListing)) == 1
    assert await session.scalar(select(func.count()).select_from(RequestListing)) == 2
    link = await session.scalar(select(RequestListing).where(RequestListing.request_id == first.id))
    assert link.reasons
