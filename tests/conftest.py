import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.catalog.management.commands.seed_solara import seed_database


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def seeded_db(db):
    seed_database()


@pytest.fixture
def api_client(seeded_db):
    return APIClient()
