import argparse
import asyncio
import sys

QUESTION_PAR_DEFAUT = "Quel fournisseur a le plus de produits ?"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="smartdb-ai",
        description="Pose une question à la plateforme multi-agents et affiche les sources, la réponse et le verdict du Critic.",
    )
    parser.add_argument("question", nargs="*", help=f"question en langage naturel (défaut : « {QUESTION_PAR_DEFAUT} »)")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    question = " ".join(args.question) or QUESTION_PAR_DEFAUT

    # Import différé : --help ne doit déclencher aucun chargement lourd ni aucune connexion à un service.
    from agents.supervisor import ask

    out = asyncio.run(ask(question))
    print("sources :", [s["source_id"] for s in out.get("plan", {}).get("sources", [])])
    print(out.get("answer", ""))
    print("critic :", out.get("verdict", "n/a"))


if __name__ == "__main__":
    main(sys.argv[1:])
