from .base import Connector, SyncResult
from .demo import DemoConnector
from .gocardless import GoCardlessConnector

REGISTRY: dict[str, Connector] = {
    DemoConnector.name: DemoConnector(),
    GoCardlessConnector.name: GoCardlessConnector(),
}

__all__ = ["Connector", "SyncResult", "REGISTRY"]
