"""AI layer for SoundScout AI (OpenRouter client + research pipeline)."""

from .openrouter_client import (
    OpenRouterClient,
    OpenRouterError,
    MissingAPIKeyError,
    DEFAULT_MODEL,
    DEFAULT_BASE_URL,
    API_KEY_ENV,
)
from .research_pipeline import ResearchPipeline, ResearchError

__all__ = [
    "OpenRouterClient",
    "OpenRouterError",
    "MissingAPIKeyError",
    "ResearchPipeline",
    "ResearchError",
    "DEFAULT_MODEL",
    "DEFAULT_BASE_URL",
    "API_KEY_ENV",
]
