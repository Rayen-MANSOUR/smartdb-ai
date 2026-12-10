"""Configuration du générateur NovaTel : échelles, graine, date de référence."""
import hashlib
from dataclasses import dataclass
from datetime import date

import numpy as np

DEFAULT_SEED = 42
AS_OF_DATE = date(2026, 12, 1)  # « aujourd'hui » du jeu de données : aucune date d'événement ne la dépasse


@dataclass(frozen=True)
class Scale:
    name: str
    suppliers: int
    products: int
    warehouses: int
    sites: int
    assets: int
    orders: int
    work_orders: int
    alarms: int


SCALES = {
    "tiny": Scale("tiny", suppliers=6, products=40, warehouses=4, sites=20, assets=200,
                    orders=1_000, work_orders=300, alarms=5_000),
    "small": Scale("small", suppliers=12, products=150, warehouses=10, sites=80, assets=1_500,
                    orders=8_000, work_orders=2_500, alarms=50_000),
    "medium": Scale("medium", suppliers=30, products=600, warehouses=10, sites=300, assets=8_000,
                    orders=40_000, work_orders=12_000, alarms=500_000),
    "large": Scale("large", suppliers=50, products=2_000, warehouses=10, sites=1_000, assets=40_000,
                    orders=100_000, work_orders=50_000, alarms=5_000_000),
}


def get_scale(name: str) -> Scale:
    try:
        return SCALES[name]
    except KeyError:
        raise ValueError(f"Échelle inconnue : {name!r} (choix : {', '.join(SCALES)})") from None


def module_rng(seed: int, module: str) -> np.random.Generator:
    """Générateur propre à un module : ajouter un module ne décale jamais les tirages des autres."""
    digest = int.from_bytes(hashlib.sha256(module.encode()).digest()[:8], "big")
    return np.random.default_rng(np.random.SeedSequence([seed, digest]))
