import os
from collections.abc import Iterator

os.environ["TRONSCAN_DATABASE_URL"] = "sqlite://"
os.environ["TRONSCAN_API_BASE_URL"] = "https://apilist.tronscanapi.com"

import pytest

from app.database import engine
from app.models import Base


@pytest.fixture(autouse=True)
def clean_database() -> Iterator[None]:
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)
