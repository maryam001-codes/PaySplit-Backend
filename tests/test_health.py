from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db
from app.main import create_app
from tests.db_utils import make_test_engine


def test_health_check_ok() -> None:
    engine = make_test_engine()
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    app = create_app()

    def override_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["service"] == "PaySplit API"


def test_health_check_db_unavailable_returns_503() -> None:
    class BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise OperationalError("SELECT 1", {}, Exception("down"))

    app = create_app()
    app.dependency_overrides[get_db] = lambda: BrokenSession()
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["database"] == "unavailable"


def test_root_points_to_docs_and_health() -> None:
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as client:
        res = client.get("/")
        assert res.status_code == 200
        assert res.json()["docs"] == "/docs" and res.json()["health"] == "/health"
        assert client.head("/").status_code == 200
