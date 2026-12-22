"""Shared fixtures. Tests never call a real model."""

import pytest

from data.download import ensure_database
from erp_agent.db import Database


@pytest.fixture(scope="session")
def database() -> Database:
    return Database(ensure_database())
