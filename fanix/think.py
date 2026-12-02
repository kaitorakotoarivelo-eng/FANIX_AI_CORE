"""Gestion des blocs <think>…</think> des modèles à réflexion (type Qwen3)."""
import re

_DONE = re.compile(r"<think>.*?</think>", re.DOTALL)


def split_think(text: str) -> tuple[str, bool]:
    """Retourne (texte visible, réflexion_en_cours). Retire les blocs de réflexion."""
    visible = _DONE.sub("", text)
    pos = visible.find("<think>")
    thinking = pos != -1
    if thinking:
        visible = visible[:pos]
    return visible.lstrip(), thinking
