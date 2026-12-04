# context_manager.py
import logging
import os

logger = logging.getLogger(__name__)

TOKEN_LIMIT = int(os.getenv("CONTEXT_TOKEN_LIMIT") or 100_000)

_encoding_cache = None
_fallback_logged = False


def _encoding():
    """Encodage tiktoken (GPT-4o), chargé à la demande. None si indisponible."""
    global _encoding_cache, _fallback_logged
    if _encoding_cache is None:
        try:
            import tiktoken
            _encoding_cache = tiktoken.get_encoding("o200k_base")
        except Exception as e:
            if not _fallback_logged:
                logger.warning("tiktoken indisponible (%s) : estimation len(text)//4", e)
                _fallback_logged = True
            return None
    return _encoding_cache


def count_tokens(text: str) -> int:
    enc = _encoding()
    if enc is None:
        return len(text) // 4
    return len(enc.encode(text))


def truncate_to_tokens(text: str, max_tokens: int) -> str:
    """Tronque `text` pour qu'il ne dépasse pas `max_tokens`, en gardant le début
    et la fin (souvent les parties les plus informatives d'un stack trace ou d'un
    résultat), et en indiquant clairement qu'une troncature a eu lieu."""
    enc = _encoding()
    if enc is None:
        # repli : troncature par caractères (~4 caractères par token)
        if len(text) // 4 <= max_tokens:
            return text
        half = (max_tokens * 4) // 2
        omis = len(text) // 4 - max_tokens
        return f"{text[:half]}\n\n[... contenu tronqué, {omis} tokens omis ...]\n\n{text[-half:] if half else ''}"
    tokens = enc.encode(text)
    if len(tokens) <= max_tokens:
        return text

    half = max_tokens // 2
    head = enc.decode(tokens[:half])
    tail = enc.decode(tokens[-half:]) if half else ""
    return f"{head}\n\n[... contenu tronqué, {len(tokens) - max_tokens} tokens omis ...]\n\n{tail}"


def enforce_token_budget(prompt: str) -> tuple[str, bool]:
    """Vérifie le prompt complet avant envoi au LLM. S'il dépasse TOKEN_LIMIT,
    le tronque et retourne (prompt_tronqué, True). Sinon (prompt_original, False)."""
    limit = TOKEN_LIMIT  # lu à l'appel (patchable dans les tests)
    total = count_tokens(prompt)
    if total <= limit:
        return prompt, False

    # On tronque le prompt entier en dernier recours — les appelants peuvent
    # préférer tronquer un morceau spécifique (code, stdout) avant d'en arriver là.
    return truncate_to_tokens(prompt, limit), True
