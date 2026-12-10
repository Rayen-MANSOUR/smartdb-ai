import json
import re

import pytest
import yaml

from company import profile as profil_module
from company.__main__ import main
from company.profile import CompanyProfile, EntityType, Metric, Term, load_profile
from company.validate import check_profile, draft_profile

# Regex historiques, recopiées telles qu'elles étaient codées en dur dans agents/critic_agent.py et agents/supervisor.py.
ANCIENNE_REGEX_CRITIC = re.compile(r"\b(?:SUP-\d{3}|REF-\d{4}|CTR-\d{4}-\d{3}|PO-\d{4}-\d{6}|INV-\d{4}-\d{6}|SHP-\d{4}-\d{6})\b")
ANCIENNE_REGEX_SUPERVISEUR = re.compile(r"\b(?:SUP-\d{3}|REF-\d{4}|CTR-\d{4}-\d{3}|FAM-[A-Z0-9]+(?:-[A-Z0-9]+)*)\b")

TEXTE_EXEMPLE = """Le fournisseur SUP-001 (contrat CTR-2023-001) livre REF-0072 et REF-0073 de la famille FAM-5G-AAU.
Commande PO-2025-000123, facture INV-2025-000456, expédition SHP-2025-000789 ; aussi FAM-4G-ENB et FAM-X.
Faux positifs à ignorer : SUP-12, SUP-1234, REF-007, XREF-0072, PO-2025-123, CTR-2023-1, INV-25-000123, fam-5g-aau.
Identifiants collés : (SUP-002), «REF-0100», SUP-003, SUP-003 et CTR-2024-010."""


@pytest.fixture(scope="module")
def novatel() -> CompanyProfile:
    return load_profile("novatel")


def test_regex_verify_novatel_identique_a_lancienne_regex_du_critic(novatel):
    assert novatel.entity_regex().findall(TEXTE_EXEMPLE) == ANCIENNE_REGEX_CRITIC.findall(TEXTE_EXEMPLE)
    assert novatel.entity_regex().findall(TEXTE_EXEMPLE)  # le texte d'exemple contient bien des identifiants


def test_regex_handoff_novatel_identique_a_lancienne_regex_du_superviseur(novatel):
    assert novatel.entity_regex(handoff=True).findall(TEXTE_EXEMPLE) == ANCIENNE_REGEX_SUPERVISEUR.findall(TEXTE_EXEMPLE)
    assert novatel.entity_regex(handoff=True).findall(TEXTE_EXEMPLE)


def test_famille_uniquement_en_handoff_et_commande_uniquement_en_verification(novatel):
    verify, handoff = novatel.entity_regex(), novatel.entity_regex(handoff=True)
    assert not verify.search("FAM-5G-AAU") and handoff.search("FAM-5G-AAU")
    assert verify.search("PO-2025-000123") and not handoff.search("PO-2025-000123")
    assert verify.search("INV-2025-000123") and verify.search("SHP-2025-000123")


def test_les_exemples_du_pack_respectent_leur_propre_motif(novatel):
    for entite in novatel.entities:
        assert re.fullmatch(entite.pattern, entite.example), entite.name


def test_render_remplace_tous_les_jetons(novatel):
    gabarit = ("<<COMPANY>> | <<DB_HINT>> | <<LAKE_HINT>> | <<ENTITY_EXAMPLES>> | <<ID_EXAMPLES>> | <<JOIN_KEYS>> | "
               "<<COMPANY>> encore")
    rendu = novatel.render(gabarit)

    assert "<<" not in rendu and ">>" not in rendu
    assert rendu.startswith("NovaTel | PostgreSQL (suppliers, warehouses, products, inventory, orders, incidents) | fichiers du datalake")
    assert "fournisseur SUP-001" in rendu
    assert "SUP-001, REF-0072" in rendu
    assert "po_number, supplier_id, product_id" in rendu
    assert rendu.endswith("NovaTel encore")


def test_render_laisse_inchange_un_prompt_sans_jeton(novatel):
    assert novatel.render("Aucun jeton ici.") == "Aucun jeton ici."


def test_motif_invalide_refuse_avec_message_clair():
    with pytest.raises(ValueError, match="Motif d'identifiant invalide"):
        EntityType(name="x", label="x", pattern="SUP-(\\d{3}", example="SUP-001")


def test_motif_invalide_dans_un_fichier_yaml_refuse(tmp_path):
    fichier = tmp_path / "societe.yaml"
    fichier.write_text(
        "id: test\nname: Test\nentities:\n  - {name: a, label: a, pattern: '[A-', example: A}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Motif d'identifiant invalide"):
        load_profile(str(fichier))


def test_regex_sans_entite_ne_correspond_a_rien():
    vide = CompanyProfile(id="vide", name="Vide")
    assert vide.entity_regex().findall(TEXTE_EXEMPLE) == []
    assert vide.entity_regex(handoff=True).findall(TEXTE_EXEMPLE) == []


def test_date_de_reference_par_defaut_est_le_as_of_le_plus_recent_du_catalogue(novatel):
    dates = [s["as_of"] for s in novatel.load_catalog() if s.get("as_of")]
    assert dates
    assert novatel.default_reference_date() == max(dates)


def test_bloc_semantique_reprend_les_definitions_du_pack(novatel):
    bloc = novatel.semantic_block()
    assert "open : statut ERP regroupant les commandes pending et shipped" in bloc
    assert "closed : statut ERP correspondant aux commandes delivered" in bloc
    assert "late_days : retard en jours" in bloc
    assert CompanyProfile(id="vide", name="Vide").semantic_block() == ""


def test_profil_par_defaut_est_novatel_puis_variable_denvironnement(monkeypatch, tmp_path):
    monkeypatch.delenv("COMPANY_PROFILE", raising=False)
    assert load_profile().id == "novatel"

    fichier = tmp_path / "autre.yaml"
    fichier.write_text("id: autre\nname: Autre SA\n", encoding="utf-8")
    monkeypatch.setenv("COMPANY_PROFILE", str(fichier))
    assert load_profile().name == "Autre SA"


def test_profil_introuvable_leve_une_erreur_claire():
    with pytest.raises(FileNotFoundError, match="Profil d'entreprise introuvable"):
        load_profile("entreprise_inexistante")


def test_get_profile_est_mis_en_cache_et_reload_le_recharge(monkeypatch):
    monkeypatch.setattr(profil_module, "_profile", None)
    monkeypatch.delenv("COMPANY_PROFILE", raising=False)

    premier = profil_module.get_profile()
    assert profil_module.get_profile() is premier
    assert profil_module.reload_profile() is not premier


# ---- validation : check_profile ------------------------------------------------------------------------------------------------------
CATALOGUE_MINIMAL = [
    {"source_id": "pg_a", "name": "a", "storage": "postgres", "columns": ["a_id", "b_id"], "join_keys": ["a_id"], "as_of": "2025-01-01"},
    {"source_id": "f_b", "name": "b.csv", "storage": "minio", "columns": ["a_id"], "join_keys": ["a_id"], "as_of": "2025-01-02"},
]
ENTITE_VALIDE = EntityType(name="a", label="a", pattern=r"A-\d{2}", example="A-01", verify=True)


def _ecrire_catalogue(dossier, catalogue=None):
    chemin = dossier / "catalog.json"
    chemin.write_text(json.dumps(CATALOGUE_MINIMAL if catalogue is None else catalogue), encoding="utf-8")
    return chemin


def _profil(tmp_path, catalogue=None, **surcharges) -> CompanyProfile:
    """Profil complet et cohérent ; chaque test en modifie un seul aspect."""
    valeurs = {"id": "t", "name": "T", "catalog": str(_ecrire_catalogue(tmp_path, catalogue)), "entities": [ENTITE_VALIDE],
               "metrics": [Metric(name="m", definition="d", source="pg_a")], "join_keys": ["a_id"]}
    return CompanyProfile(**{**valeurs, **surcharges})


def test_profil_coherent_sans_erreur_ni_avertissement(tmp_path):
    rapport = check_profile(_profil(tmp_path))
    assert rapport.ok and rapport.errors == [] and rapport.warnings == []


def test_metrique_dont_la_source_nexiste_pas_est_une_erreur(tmp_path):
    rapport = check_profile(_profil(tmp_path, metrics=[Metric(name="m", definition="d", source="fantome")]))
    assert not rapport.ok
    assert any("source inconnue" in e and "fantome" in e for e in rapport.errors)


@pytest.mark.parametrize("source", ["pg_a", "b.csv", "minio", "postgres", None])
def test_source_de_metrique_acceptee_par_identifiant_nom_ou_stockage(tmp_path, source):
    assert check_profile(_profil(tmp_path, metrics=[Metric(name="m", definition="d", source=source)])).errors == []


def test_exemple_qui_ne_correspond_pas_au_motif_est_une_erreur(tmp_path):
    entite = EntityType(name="a", label="a", pattern=r"A-\d{2}", example="B-01")
    rapport = check_profile(_profil(tmp_path, entities=[entite]))
    assert any("ne correspond pas au motif" in e and "B-01" in e for e in rapport.errors)


def test_exemple_doit_correspondre_en_entier_au_motif(tmp_path):
    entite = EntityType(name="a", label="a", pattern=r"A-\d{2}", example="A-012")
    assert check_profile(_profil(tmp_path, entities=[entite])).errors


def test_noms_dentites_en_double_sont_une_erreur(tmp_path):
    autre = EntityType(name="a", label="autre", pattern=r"Z-\d{2}", example="Z-01")
    rapport = check_profile(_profil(tmp_path, entities=[ENTITE_VALIDE, autre]))
    assert any("en double" in e and "a" in e for e in rapport.errors)


def test_catalogue_illisible_est_une_erreur_sans_planter(tmp_path):
    profil = _profil(tmp_path, catalog=str(tmp_path / "absent.json"))
    rapport = check_profile(profil)
    assert any("Catalogue illisible" in e for e in rapport.errors)


def test_cle_de_jointure_absente_du_catalogue_est_un_avertissement(tmp_path):
    rapport = check_profile(_profil(tmp_path, join_keys=["a_id", "cle_fantome"]))
    assert rapport.ok
    assert rapport.warnings == ["Clé de jointure absente du catalogue : cle_fantome"]


def test_aucune_entite_est_un_avertissement(tmp_path):
    rapport = check_profile(_profil(tmp_path, entities=[]))
    assert rapport.ok and any("Aucune entité" in w for w in rapport.warnings)


def test_couche_semantique_vide_est_un_avertissement(tmp_path):
    rapport = check_profile(_profil(tmp_path, metrics=[], glossary=[]))
    assert rapport.ok and any("Couche sémantique vide" in w for w in rapport.warnings)
    assert check_profile(_profil(tmp_path, metrics=[], glossary=[Term(name="t", definition="d")])).warnings == []


def test_absence_de_date_de_reference_est_un_avertissement(tmp_path):
    sans_date = [{**s, "as_of": ""} for s in CATALOGUE_MINIMAL]
    assert any("Pas de date de référence" in w for w in check_profile(_profil(tmp_path, catalogue=sans_date)).warnings)
    assert check_profile(_profil(tmp_path, catalogue=sans_date, reference_date="2025-06-30")).warnings == []
    assert check_profile(_profil(tmp_path)).warnings == []   # la date vient alors du catalogue


# ---- brouillon : draft_profile -------------------------------------------------------------------------------------------------------
def test_brouillon_deduit_les_indices_et_les_cles_communes(tmp_path):
    brouillon = draft_profile(_ecrire_catalogue(tmp_path), company_id="ma_societe")

    assert brouillon["id"] == "ma_societe" and brouillon["name"] == "Ma Societe"
    assert brouillon["database_hint"] == "PostgreSQL (a)"
    assert brouillon["datalake_hint"] == "fichiers du datalake (b.csv)"
    assert brouillon["join_keys"] == ["a_id"]       # a_id est dans deux sources ; b_id n'est une clé de jointure nulle part
    assert brouillon["entities"] == [] and brouillon["metrics"] == [] and brouillon["glossary"] == []


def test_brouillon_prend_par_defaut_le_nom_du_dossier_du_catalogue(tmp_path):
    dossier = tmp_path / "Ma-Societe"
    dossier.mkdir()
    assert draft_profile(_ecrire_catalogue(dossier))["id"] == "ma_societe"


def test_brouillon_est_un_profil_valide_a_completer(tmp_path):
    brouillon = draft_profile(_ecrire_catalogue(tmp_path), company_id="ma_societe")
    profil = CompanyProfile(**yaml.safe_load(yaml.safe_dump(brouillon, allow_unicode=True)))   # il survit à un aller-retour YAML

    rapport = check_profile(profil)
    assert rapport.errors == []
    assert any("Aucune entité" in w for w in rapport.warnings)
    assert profil.load_catalog() == CATALOGUE_MINIMAL


def test_brouillon_sans_table_ni_fichier_na_pas_dindice(tmp_path):
    documents = [{"source_id": "docs", "storage": "sharepoint", "columns": [], "join_keys": [], "as_of": "2025-01-01"}]
    brouillon = draft_profile(_ecrire_catalogue(tmp_path, documents), company_id="x")
    assert brouillon["database_hint"] == "" and brouillon["datalake_hint"] == "" and brouillon["join_keys"] == []


# ---- commandes : python -m company ---------------------------------------------------------------------------------------------------
def test_commande_check_sur_le_pack_acme(capsys):
    assert main(["check", "acme_rh"]) == 0
    assert "0 erreur(s), 0 avertissement(s)" in capsys.readouterr().out


def test_commande_check_retourne_1_sur_un_profil_en_erreur(tmp_path, capsys):
    _ecrire_catalogue(tmp_path)
    fichier = tmp_path / "societe.yaml"
    fichier.write_text("id: t\nname: T\ncatalog: catalog.json\nmetrics:\n  - {name: m, definition: d, source: fantome}\n", encoding="utf-8")

    assert main(["check", str(fichier)]) == 1
    assert "ERREUR : Métrique « m » : source inconnue" in capsys.readouterr().out


def test_commande_check_sur_un_profil_introuvable(capsys):
    assert main(["check", "entreprise_inexistante"]) == 1
    assert "ERREUR" in capsys.readouterr().out


def test_commande_show_affiche_le_resume_du_profil(capsys):
    assert main(["show", "acme_rh"]) == 0
    sortie = capsys.readouterr().out
    assert "Acme RH [acme_rh]" in sortie and "EMP-0001" in sortie and "heures d'absence" in sortie


def test_commande_draft_ecrit_un_pack_chargeable_sans_jamais_ecraser(tmp_path, capsys):
    catalogue = _ecrire_catalogue(tmp_path)
    sortie = tmp_path / "pack" / "company.yaml"

    assert main(["draft", str(catalogue), "--id", "ma_societe", "--out", str(sortie)]) == 0
    assert load_profile(str(sortie)).id == "ma_societe"

    avant = sortie.read_text(encoding="utf-8")
    assert main(["draft", str(catalogue), "--out", str(sortie)]) == 1
    assert sortie.read_text(encoding="utf-8") == avant
    assert "existe déjà" in capsys.readouterr().out


def test_commande_draft_sans_out_affiche_le_yaml(tmp_path, capsys):
    assert main(["draft", str(_ecrire_catalogue(tmp_path)), "--id", "ma_societe"]) == 0
    affiche = yaml.safe_load(capsys.readouterr().out)
    assert affiche["id"] == "ma_societe" and affiche["join_keys"] == ["a_id"]
