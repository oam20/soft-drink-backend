import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from app.core.database import Base, build_engine, get_db
from app.core.security import rate_limiter
from app.main import app
from app.scripts.seed import seed_database


@pytest.fixture()
def test_db_engine():
    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    with TestingSessionLocal() as db:
        seed_database(db)
    yield engine, TestingSessionLocal
    Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client(test_db_engine):
    _engine, TestingSessionLocal = test_db_engine
    rate_limiter.reset()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
