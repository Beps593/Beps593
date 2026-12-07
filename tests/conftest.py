import os

# deterministic settings, whatever the local .env says (env vars win over .env)
os.environ["IRONWALLET_BASE_CURRENCY"] = "CHF"
os.environ["IRONWALLET_DB"] = ":memory:"
os.environ["IRONWALLET_OFFLINE"] = "1"          # tests never call external services
for k in [k for k in os.environ if k.startswith("IRONWALLET_FX_")]:
    del os.environ[k]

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
