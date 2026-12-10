"""LLM Gateway : point d'entrée unique vers les modèles (API compatible OpenAI)."""
from openai import BadRequestError, OpenAI

from llm import usage
from llm.config import LLMConfig, load_config

MALFORMED_TOOL_CALL_RETRIES = 3


class LLMGateway:
    def __init__(self, config: LLMConfig | None = None):
        self.config = config or load_config()
        self._client = OpenAI(
            base_url=self.config.base_url,
            api_key=self.config.api_key,
            timeout=self.config.timeout,
            max_retries=self.config.max_retries,
        )

    def chat(self, messages: list[dict], tools: list[dict] | None = None, **kwargs):
        """Retourne le message de l'assistant (contenu et/ou tool_calls)."""
        params = {"model": self.config.model, "messages": messages,
                  "temperature": self.config.temperature, **kwargs}
        if tools:
            params["tools"] = tools
        # gpt-oss produit parfois un appel d'outil mal formé (ex. "nom<|channel|>commentary") que l'API rejette
        # en 400 : l'échantillonnage étant aléatoire, un nouvel essai suffit généralement.
        for attempt in range(MALFORMED_TOOL_CALL_RETRIES + 1):
            try:
                response = self._client.chat.completions.create(**params)
                usage.record(getattr(response, "usage", None))
                return response.choices[0].message
            except BadRequestError as e:
                malformed = "tool call validation failed" in str(e) or "tool_use_failed" in str(e)
                if not (tools and malformed) or attempt == MALFORMED_TOOL_CALL_RETRIES:
                    raise


def mcp_tool_to_openai(tool) -> dict:
    """Convertit un outil MCP (fastmcp) au format `tools` de l'API OpenAI."""
    return {"type": "function", "function": {
        "name": tool.name, "description": tool.description or "", "parameters": tool.input_schema}}
