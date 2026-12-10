"""Référentiels NovaTel : familles, fournisseurs, entrepôts, produits, sites, codes de panne.

Tous les noms sont fictifs. Les colonnes préfixées par `_` sont des variables latentes réservées aux
étapes suivantes (simulation des retards, par exemple) : elles ne sont jamais exportées.
"""
import numpy as np
import pandas as pd

from data.novatel.config import AS_OF_DATE, Scale, module_rng

# (family_code, libellé, catégorie V1, préfixe de modèle, coût de base, unité)
FAMILIES = [
    ("FAM-5G-RRU", "Unité radio distante 5G", "5G", "RRU-5G", 2200, "unité"),
    ("FAM-5G-AAU", "Antenne active 5G massive MIMO", "5G", "AAU-5G", 6500, "unité"),
    ("FAM-5G-BBU", "Unité de traitement en bande de base 5G", "5G", "BBU-5G", 3800, "unité"),
    ("FAM-4G-RRU", "Unité radio distante 4G", "4G", "RRU-4G", 1400, "unité"),
    ("FAM-4G-ENB", "Station de base 4G", "4G", "ENB-4G", 2600, "unité"),
    ("FAM-FIB-OLT", "Terminal de ligne optique", "Fibre", "OLT", 4200, "unité"),
    ("FAM-FIB-ONT", "Terminal réseau optique client", "Fibre", "ONT", 85, "unité"),
    ("FAM-FIB-CBL", "Câble optique et jarretières", "Fibre", "CBL-FO", 45, "bobine"),
    ("FAM-RTR-CORE", "Routeur de cœur de réseau", "Routeur", "RTR-C", 9500, "unité"),
    ("FAM-RTR-EDGE", "Routeur de périphérie", "Routeur", "RTR-E", 1800, "unité"),
    ("FAM-ANT-SEC", "Antenne sectorielle", "Antenne", "ANT-S", 520, "unité"),
    ("FAM-ANT-MW", "Antenne faisceau hertzien", "Antenne", "ANT-MW", 950, "unité"),
]

FAILURE_LABELS = ["Défaut d'alimentation", "Surchauffe", "Perte de signal", "Défaut firmware", "Usure mécanique"]

SUPPLIER_PREFIXES = ["Velt", "Kord", "Nexa", "Arvi", "Zeno", "Lumi", "Tala", "Orbi", "Solv", "Brix", "Quan", "Hely",
                     "Mirk", "Dovo", "Fenn", "Garo", "Ilex", "Jovi", "Kyra", "Lanth", "Maro", "Norv", "Ostr", "Pelo",
                     "Rhev", "Sylv", "Tavo", "Ulmo", "Vexa", "Wynd", "Xylo", "Yara", "Zeph", "Alto", "Bora", "Cavi",
                     "Delm", "Elio", "Fyra", "Gavi", "Horu", "Ivor", "Jaxo", "Kelv", "Lorn", "Mexa", "Nyro", "Opal",
                     "Pryn", "Quor"]
SUPPLIER_SUFFIXES = ["rion Networks", "ax Systems", "ora Telecom", "ium Photonics", "on Wireless", "ys Optics",
                     "ex Communications", "ia Technologies"]
COUNTRIES = ["FR", "DE", "CN", "KR", "SE", "US", "FI", "JP"]

CITIES = [("Paris", "Île-de-France"), ("Lyon", "Auvergne-Rhône-Alpes"), ("Marseille", "Provence-Alpes-Côte d'Azur"),
          ("Lille", "Hauts-de-France"), ("Toulouse", "Occitanie"), ("Nantes", "Pays de la Loire"),
          ("Bordeaux", "Nouvelle-Aquitaine"), ("Strasbourg", "Grand Est"), ("Rennes", "Bretagne"),
          ("Nice", "Provence-Alpes-Côte d'Azur")]
EXTRA_CITIES = [("Dijon", "Bourgogne-Franche-Comté"), ("Tours", "Centre-Val de Loire"), ("Grenoble", "Auvergne-Rhône-Alpes"),
                ("Montpellier", "Occitanie"), ("Rouen", "Normandie"), ("Metz", "Grand Est"), ("Limoges", "Nouvelle-Aquitaine"),
                ("Amiens", "Hauts-de-France"), ("Clermont-Ferrand", "Auvergne-Rhône-Alpes"), ("Angers", "Pays de la Loire"),
                ("Brest", "Bretagne"), ("Pau", "Nouvelle-Aquitaine"), ("Reims", "Grand Est"), ("Nancy", "Grand Est"),
                ("Caen", "Normandie"), ("Perpignan", "Occitanie")]
SITE_KINDS = ["pylone", "shelter", "nro"]


def families() -> pd.DataFrame:
    return pd.DataFrame({
        "family_code": [f[0] for f in FAMILIES], "label": [f[1] for f in FAMILIES], "category": [f[2] for f in FAMILIES],
        "description": [f"{f[1]} — équipement de la catégorie {f[2]}" for f in FAMILIES]})


def failure_codes() -> pd.DataFrame:
    rows = []
    n = 0
    for fam in FAMILIES:
        for label in FAILURE_LABELS:
            n += 1
            rows.append({"failure_code": f"FC-{n:03d}", "label": label, "family_code": fam[0]})
    return pd.DataFrame(rows)


def suppliers(scale: Scale, seed: int) -> pd.DataFrame:
    rng = module_rng(seed, "suppliers")
    n = scale.suppliers
    n_pre, n_suf = len(SUPPLIER_PREFIXES), len(SUPPLIER_SUFFIXES)
    names = [f"{SUPPLIER_PREFIXES[i % n_pre]}{SUPPLIER_SUFFIXES[(i // n_pre + i) % n_suf]}" for i in range(n)]
    tier = rng.choice(["strategic", "preferred", "standard"], n, p=[.15, .35, .5])
    ontime = np.clip(rng.normal(0.88, 0.07, n), 0.65, 0.99)
    risk = np.where(ontime < 0.8, "high", np.where(ontime < 0.9, "medium", "low"))
    return pd.DataFrame({
        "supplier_id": [f"SUP-{i:03d}" for i in range(n)], "name": names,
        "country": rng.choice(COUNTRIES, n),
        "reliability_score": np.nan,  # dérivé des retards réels à l'étape 1.3
        "tier": tier, "payment_terms_days": rng.choice([30, 45, 60], n), "risk_rating": risk,
        "active": rng.random(n) > 0.05,
        "_ontime_rate": ontime.round(3),                       # probabilité de livrer à l'heure
        "_base_lead_days": rng.integers(10, 60, n),            # délai habituel du fournisseur
    })


def warehouses(scale: Scale, seed: int) -> pd.DataFrame:
    rng = module_rng(seed, "warehouses")
    n = scale.warehouses
    return pd.DataFrame({
        "warehouse_id": [f"WH-{i:02d}" for i in range(n)], "city": [c[0] for c in CITIES[:n]],
        "capacity": rng.integers(20_000, 80_000, n), "region": [c[1] for c in CITIES[:n]],
        "kind": ["central" if i == 0 else "regional" for i in range(n)]})


def products(scale: Scale, seed: int, sup: pd.DataFrame) -> pd.DataFrame:
    rng = module_rng(seed, "products")
    n = scale.products
    n_fam = len(FAMILIES)
    sup_ids = sup.supplier_id.to_numpy()
    # Chaque famille est servie par 2 à 4 fournisseurs (spécialisation) : crée de la mono/multi-source réaliste.
    k = min(len(sup_ids), 4)
    eligible = {f[0]: rng.choice(sup_ids, size=int(rng.integers(min(2, k), k + 1)), replace=False) for f in FAMILIES}
    # Garantit que chaque fournisseur sert au moins une famille.
    for s in sup_ids:
        if not any(s in v for v in eligible.values()):
            fam = FAMILIES[int(rng.integers(0, n_fam))][0]
            eligible[fam] = np.append(eligible[fam], s)

    # Au moins un produit par famille, le reste tiré au hasard.
    fam_idx = np.concatenate([np.arange(n_fam), rng.choice(n_fam, max(0, n - n_fam), p=_family_weights())])[:n]
    rng.shuffle(fam_idx)
    fam = [FAMILIES[i] for i in fam_idx]
    supplier_id = [str(rng.choice(eligible[f[0]])) for f in fam]
    base_lead = sup.set_index("supplier_id")._base_lead_days
    lead = np.clip([int(base_lead[s] * rng.uniform(0.7, 1.3)) for s in supplier_id], 7, 90)
    model_no = rng.integers(100, 9999, n)
    return pd.DataFrame({
        "product_id": [f"REF-{i:04d}" for i in range(n)],
        "name": [f"{f[3]}-{m}" for f, m in zip(fam, model_no, strict=True)],
        "category": [f[2] for f in fam],
        "unit_cost": [round(float(f[4] * rng.lognormal(0, 0.25)), 2) for f in fam],
        "supplier_id": supplier_id, "lead_time_days": lead,
        "family_code": [f[0] for f in fam],
        "mpn": [f"{s[-3:]}-{m:04d}-{i % 97:02d}" for i, (s, m) in enumerate(zip(supplier_id, model_no, strict=True))],
        "lifecycle_status": rng.choice(["active", "eol_announced", "eol"], n, p=[.85, .08, .07]),
        "criticality": rng.choice(["A", "B", "C"], n, p=[.15, .35, .5]),
        "uom": [f[5] for f in fam]})


def _family_weights() -> np.ndarray:
    w = np.array([.10, .06, .08, .10, .07, .06, .14, .12, .04, .08, .08, .07])
    return w / w.sum()


def sites(scale: Scale, seed: int) -> pd.DataFrame:
    rng = module_rng(seed, "sites")
    n = scale.sites
    cities = CITIES + EXTRA_CITIES
    pick = rng.integers(0, len(cities), n)
    start = pd.Timestamp("2008-01-01")
    span = (pd.Timestamp(AS_OF_DATE) - start).days - 365  # mis en service au moins un an avant la date de référence
    return pd.DataFrame({
        "site_id": [f"SITE-{i:04d}" for i in range(n)], "city": [cities[i][0] for i in pick],
        "region": [cities[i][1] for i in pick], "kind": rng.choice(SITE_KINDS, n, p=[.55, .3, .15]),
        "commissioning_date": (start + pd.to_timedelta(rng.integers(0, span, n), "D")).date})


def build_reference(scale: Scale, seed: int) -> dict[str, pd.DataFrame]:
    """Tables de référence cohérentes entre elles, dans l'ordre de dépendance."""
    sup = suppliers(scale, seed)
    return {"product_families": families(), "failure_codes": failure_codes(), "suppliers": sup,
            "warehouses": warehouses(scale, seed), "products": products(scale, seed, sup), "sites": sites(scale, seed)}
