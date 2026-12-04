# agents/loop_guard.py
"""Détection de boucles dans le cycle Executor/Critic."""
import hashlib
import re
from collections import deque
from typing import Optional

_KINDS = {"code", "error", "critic"}


def _normalize(text: str) -> str:
    t = text or ""
    t = re.sub(r"0x[0-9a-fA-F]+", "", t)
    t = re.sub(r"[A-Za-z]:\\[^\s\"']*?\\Temp\\[^\s\"']*", "<tmp>", t)
    t = re.sub(r"/tmp/[^\s\"']*", "<tmp>", t)
    t = re.sub(r"\bline \d+\b", "line N", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _hash(text: str) -> str:
    return hashlib.sha256(_normalize(text).encode("utf-8")).hexdigest()


class LoopGuard:
    def __init__(self, window: int = 3):
        self.window = window
        self._hist: dict[str, deque] = {k: deque(maxlen=window) for k in _KINDS}
        self.reason: Optional[str] = None

    def check(self, kind: str, text: str) -> bool:
        if kind not in _KINDS:
            raise ValueError(f"kind inconnu : {kind}")
        h = _hash(text)
        hist = self._hist[kind]
        if kind == "code":
            # le même code a déjà été proposé récemment
            boucle = h in hist
            hist.append(h)
            if boucle:
                self.reason = ("L'Executor a régénéré un code identique à une tentative "
                               "précédente : boucle détectée, arrêt du pipeline.")
            return boucle
        hist.append(h)
        boucle = len(hist) >= self.window and len(set(hist)) == 1
        if boucle:
            if kind == "error":
                self.reason = (f"La même erreur d'exécution s'est répétée {self.window} fois "
                               "de suite : boucle détectée, arrêt du pipeline.")
            else:
                self.reason = (f"Le Critic a donné le même diagnostic {self.window} fois "
                               "de suite : boucle détectée, arrêt du pipeline.")
        return boucle
