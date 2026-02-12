"""tests/conftest.py -- 共享 pytest 夹具。"""

import pytest
from tests.mocks import (
    MockBrowserAutomation,
    MockContactStore,
    MockNotificationChannel,
    MockPlatformMonitor,
    MockPlatformSender,
    MockRelationshipTracker,
    MockSuggestionEngine,
)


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
