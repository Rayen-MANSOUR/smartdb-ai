"""Commandes : python -m company check [profil] | show [profil] | draft catalogue.json [--id ID] [--out company.yaml]."""
import argparse
import sys
from pathlib import Path

import yaml

from company.profile import CompanyProfile, load_profile
from company.validate import check_profile, draft_profile

_DRAFT_HEADER = "# Squelette produit par `python -m company draft` : à compléter (entités, glossaire, métriques, questions).\n"


def _load(ref: str | None) -> CompanyProfile | None:
    try:
        return load_profile(ref)
    except (OSError, ValueError) as e:
        print(f"ERREUR : {e}")
        return None


def _check(args: argparse.Namespace) -> int:
    profile = _load(args.profile)
    if profile is None:
        return 1
    report = check_profile(profile)
    for message in report.errors:
        print(f"ERREUR : {message}")
    for message in report.warnings:
        print(f"AVERTISSEMENT : {message}")
    for message in report.infos:
        print(f"INFO : {message}")
    print(f"Profil « {profile.id} » : {len(report.errors)} erreur(s), {len(report.warnings)} avertissement(s).")
    return 0 if report.ok else 1


def _show(args: argparse.Namespace) -> int:
    profile = _load(args.profile)
    if profile is None:
        return 1
    try:
        sources = len(profile.load_catalog())
        reference = profile.reference_date or profile.default_reference_date() or "(aucune)"
    except (OSError, ValueError) as e:
        sources, reference = f"illisible ({e})", profile.reference_date or "(aucune)"
    print(f"{profile.name} [{profile.id}] : {profile.description}")
    print(f"Langue : {profile.language} · date de référence : {reference} · stratégie de connaissance : {profile.knowledge_strategy}")
    print(f"Catalogue : {profile.catalog} ({sources} sources)")
    print(f"Base de données : {profile.database_hint or '-'}\nDatalake : {profile.datalake_hint or '-'}")
    print(f"Clés de jointure : {', '.join(profile.join_keys) or '-'}")
    print("Entités :")
    for e in profile.entities:
        flags = ", ".join(f for f, on in (("verify", e.verify), ("handoff", e.handoff)) if on) or "aucun contrôle"
        print(f"  - {e.name} ({e.label}) {e.pattern}  ex. {e.example}  [{flags}]")
    print(f"Regex du Critic : {profile.entity_regex().pattern}\nRegex de transmission : {profile.entity_regex(handoff=True).pattern}")
    print(profile.semantic_block() or "Couche sémantique : vide")
    if profile.demo_questions:
        print("Questions de démonstration :", *profile.demo_questions, sep="\n  - ")
    return 0


def _draft(args: argparse.Namespace) -> int:
    try:
        data = draft_profile(args.catalog, args.id)
    except (OSError, ValueError) as e:
        print(f"ERREUR : {e}")
        return 1
    text = _DRAFT_HEADER + yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
    if not args.out:
        print(text, end="")
        return 0
    out = Path(args.out)
    if out.exists():
        print(f"ERREUR : {out} existe déjà (rien n'a été écrit).")
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(f"Squelette écrit dans {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m company", description="Gestion des profils d'entreprise.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, handler, help_text in (("check", _check, "contrôle la cohérence d'un profil"), ("show", _show, "résume un profil")):
        cmd = commands.add_parser(name, help=help_text)
        cmd.add_argument("profile", nargs="?", help="identifiant ou chemin d'un YAML (défaut : COMPANY_PROFILE, sinon novatel)")
        cmd.set_defaults(handler=handler)
    draft = commands.add_parser("draft", help="génère un squelette de company.yaml depuis un catalogue")
    draft.add_argument("catalog", help="chemin d'un catalog.json")
    draft.add_argument("--id", help="identifiant de l'entreprise (défaut : nom du dossier du catalogue)")
    draft.add_argument("--out", help="fichier à créer (affiché à l'écran si absent ; jamais écrasé)")
    draft.set_defaults(handler=_draft)
    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    sys.exit(main())
