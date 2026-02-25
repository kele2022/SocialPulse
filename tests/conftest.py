"""tests/conftest.py -- 共享 pytest 夹具。"""

import pytest


def pytest_configure(config):
    config.addinivalue_line("markers", "perf: performance / load tests")
from tests.mocks import (
    MockBrowserAutomation,
    MockContactStore,
    MockMessageSyncer,
    MockNotificationChannel,
    MockPlatformMonitor,
    MockPlatformSender,
    MockRelationshipTracker,
    MockSuggestionEngine,
)
from impl.contacts_db_impl import JSONContactStore
from impl.platforms.ig.monitor import IGMonitor
from impl.platforms.ig.sender import IGSender
from impl.platforms.ig.syncer import IGMessageSyncer
from impl.platforms.tiktok.monitor import TKMonitor


@pytest.fixture
def browser():
    return MockBrowserAutomation()


@pytest.fixture
def contacts():
    return MockContactStore()


@pytest.fixture
def notifier():
    return MockNotificationChannel()


@pytest.fixture
def monitor():
    return MockPlatformMonitor()


@pytest.fixture
def sender():
    return MockPlatformSender()


@pytest.fixture
def suggestions():
    return MockSuggestionEngine()


@pytest.fixture
def relationships():
    return MockRelationshipTracker()


@pytest.fixture
def tmp_contacts_db(tmp_path):
    """Temporary JSONContactStore backed by tmp_path."""
    db_path = str(tmp_path / "contacts.json")
    return JSONContactStore(db_path=db_path)


@pytest.fixture
def ig_monitor(browser, contacts):
    """IGMonitor with mock browser and contacts."""
    return IGMonitor(browser=browser, contacts=contacts)


@pytest.fixture
def ig_sender(browser, contacts):
    """IGSender with mock browser and contacts."""
    return IGSender(browser=browser, contacts=contacts)


@pytest.fixture
def ig_syncer(browser, contacts):
    """IGMessageSyncer with mock browser and contacts."""
    return IGMessageSyncer(browser=browser, contacts=contacts)


@pytest.fixture
def tk_monitor(browser, contacts):
    """TKMonitor with mock browser and contacts."""
    return TKMonitor(browser=browser, contacts=contacts)
