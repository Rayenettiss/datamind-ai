# embeddings.py
import os
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()


@lru_cache(maxsize=1)
def _get_client():
    """Client Azure OpenAI créé à la demande (aucun accès env/réseau à l'import).
    Endpoint classique Azure OpenAI : https://<resource>.openai.azure.com"""
    from openai import AzureOpenAI
    return AzureOpenAI(
        azure_endpoint=os.getenv("AZURE_OPENAI_EMBEDDING_ENDPOINT"),
        api_key=os.getenv("AZURE_OPENAI_EMBEDDING_API_KEY", os.getenv("AZURE_OPENAI_API_KEY")),
        api_version=os.getenv("AZURE_OPENAI_EMBEDDING_API_VERSION", "2023-05-15"),
    )


def embed_text(text: str) -> list[float]:
    """Retourne l'embedding (liste de floats) pour le texte donné,
    via le déploiement Azure OpenAI configuré."""
    deployment = os.getenv("AZURE_OPENAI_EMBEDDING_DEPLOYMENT", "text-embedding-3-small")
    response = _get_client().embeddings.create(input=text, model=deployment)
    return response.data[0].embedding
