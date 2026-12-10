"""Interface de l'ERP (lecture seule). Le connecteur actuel appelle l'API ERP simulée ; un connecteur SAP/Dynamics pourrait
l'implémenter sans changer le serveur MCP ni l'agent. Aucune écriture n'existe dans cette interface."""
from abc import ABC, abstractmethod

from connectors.erp.models import ErpPage


class ErpConnector(ABC):
    source_type = "erp"

    @abstractmethod
    async def health(self) -> bool: ...

    @abstractmethod
    async def purchase_orders(self, **filters) -> ErpPage: ...

    @abstractmethod
    async def shipments(self, **filters) -> ErpPage: ...

    @abstractmethod
    async def goods_receipts(self, **filters) -> ErpPage: ...

    @abstractmethod
    async def invoices(self, **filters) -> ErpPage: ...

    @abstractmethod
    async def price_list(self, supplier_id: str, limit: int = 100, offset: int = 0) -> ErpPage: ...
