"""Shared test setup: a system with its own empty event store, and no slow model tests unless they are wanted."""
import os

import pytest

from tests.helpers import FakeDetector, FakeSource
from traffic.store import Store
from traffic.system import System


def pytest_collection_modifyitems(items):
    if os.getenv("RUN_MODEL_TESTS") != "1":
        for item in items:
            if item.get_closest_marker("model"):
                item.add_marker(pytest.mark.skip(reason="set RUN_MODEL_TESTS=1 to run"))


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path)
    yield store
    store.close()


@pytest.fixture
def system(store):
    """Not started: a test calls its parts by hand, or starts it with system.start()."""
    system = System(store, make_detector=FakeDetector, open_it=lambda source: FakeSource(100_000, pause=0.02), waits=(0.01,))
    yield system
    system.close()
