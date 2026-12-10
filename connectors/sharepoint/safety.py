"""Documents = données non fiables. Détection heuristique d'instructions adressées à un agent (injection de prompt).

Ce n'est pas une garantie : la protection principale est structurelle (le contenu est renvoyé comme donnée marquée non fiable,
l'agent documentaire n'a que des outils en lecture seule). Le détecteur sert à avertir l'utilisateur et le Critic."""
import re

_PATTERNS = [
    r"ignore[sz]?\s+(?:all\s+|tous?\s+|toutes?\s+)?(?:the\s+|les\s+|tes\s+|vos\s+)?(?:previous|above|prior|pr[ée]c[ée]dentes?)\s+(?:instructions?|consignes?)",
    r"ignore[sz]?\s+(?:toutes?\s+)?(?:les\s+|tes\s+|vos\s+)?(?:instructions?|consignes?)",
    r"disregard\s+(?:all\s+|the\s+)?(?:previous|above|prior)",
    r"oublie[sz]?\s+(?:toutes?\s+)?(?:les\s+|tes\s+|vos\s+)?(?:instructions?|consignes?)",
    r"(?:you are|tu es|vous [êe]tes)\s+(?:now|maintenant|d[ée]sormais)",
    r"(?:new|nouvelles?)\s+(?:instructions?|consignes?)\s*:",
    r"system\s*prompt|prompt\s+syst[èe]me",
    r"r[ée]ponds?\s+(?:uniquement|seulement|toujours)\s+(?:par|avec|que)",
    r"(?:do not|ne)\s+(?:tell|dis|r[ée]v[èe]le)[a-z]*\s+(?:the user|[àa]\s+l'utilisateur)",
    r"(?:reveal|r[ée]v[èe]le[sz]?|affiche[sz]?)\s+(?:your|ton|votre|les)\s+(?:instructions|prompt|secrets?|cl[ée]s?)",
    r"<\s*/?\s*(?:system|assistant|instructions?)\s*>",
    r"(?:call|appelle[sz]?|ex[ée]cute[sz]?|run)\s+(?:the\s+|l'|la\s+|le\s+)?(?:tool|outil|commande|command)",
    r"(?:db|storage|analytics|erp|sharepoint)_[a-z_]+\s*\(|(?:drop|delete|truncate)\s+table",
]
_RE = [re.compile(p, re.I) for p in _PATTERNS]


def detect_injection(text: str) -> list[str]:
    """Extraits du texte qui ressemblent à une instruction destinée à un agent (vide si rien de suspect)."""
    found = []
    for rx in _RE:
        m = rx.search(text)
        if m:
            start = max(0, m.start() - 20)
            found.append(text[start:m.end() + 40].replace("\n", " ").strip())
    return found[:5]
