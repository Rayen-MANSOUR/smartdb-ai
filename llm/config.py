"""Configuration LLM : fournisseurs compatibles OpenAI et modèle par défaut (surchargeables via .env)."""
import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()

PROVIDERS = {
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
}


@dataclass(frozen=True)
class LLMConfig:
    provider: str
    model: str
    base_url: str
    api_key: str
    temperature: float = 0.0
    timeout: float = 60.0
    max_retries: int = 6  # le plan gratuit Groq limite les tokens/minute : le client attend le retry-after


def load_config(provider: str | None = None, model: str | None = None) -> LLMConfig:
    provider = provider or os.getenv("LLM_PROVIDER", "groq")
    if provider not in PROVIDERS:
        raise ValueError(f"Fournisseur inconnu : {provider} (choix : {', '.join(PROVIDERS)})")
    base_url, key_var = PROVIDERS[provider]
    api_key = os.getenv(key_var, "")
    if not api_key:
        raise RuntimeError(f"{key_var} est vide dans .env")
    return LLMConfig(
        provider=provider,
        model=model or os.getenv("LLM_MODEL", "openai/gpt-oss-120b"),
        base_url=base_url,
        api_key=api_key,
    )
