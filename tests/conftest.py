from datetime import date

import pytest

from ironwallet.connectors import REGISTRY
from ironwallet.connectors.demo import DemoConnector
from ironwallet.db import Database
from ironwallet.service import IronWallet

TODAY = date(2026, 12, 6)


@pytest.fixture
def wallet():
    registry = dict(REGISTRY)
    registry["demo"] = DemoConnector(TODAY)
    w = IronWallet(Database(":memory:"), today=TODAY, registry=registry)
    w.load_demo()
    return w
