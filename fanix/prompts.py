"""Construction des prompts (formats de discussion) et gestion de la taille du contexte."""

TEMPLATES = {
    "detect": "Selon le modèle (recommandé)",
    "llama3": "Llama 3 / 3.1",
    "chatml": "ChatML (Qwen, etc.)",
    "auto": "Laisser KoboldCpp choisir",
}

CHARS_PER_TOKEN = 3.0  # estimation prudente pour le français


def stop_sequences(template: str) -> list[str]:
    if template == "llama3":
        return ["<|eot_id|>", "<|end_of_text|>", "<|start_header_id|>"]
    if template == "chatml":
        return ["<|im_end|>", "<|im_start|>"]
    return []


def trim_messages(messages: list[dict], budget_chars: int) -> list[dict]:
    """Garde les messages les plus récents qui tiennent dans le budget (au moins le dernier)."""
    kept: list[dict] = []
    total = 0
    for m in reversed(messages):
        size = len(m["content"]) + 20
        if kept and total + size > budget_chars:
            break
        kept.append(m)
        total += size
    kept.reverse()
    return kept


def _budget(system: str, ctx: int, max_tokens: int) -> int:
    return max(800, int((ctx - max_tokens) * CHARS_PER_TOKEN) - len(system))


def chat_messages(system: str, messages: list[dict], ctx: int, max_tokens: int) -> list[dict]:
    """Liste de messages pour l'API OpenAI-compatible (mode 'auto')."""
    trimmed = trim_messages(messages, _budget(system, ctx, max_tokens))
    out = [{"role": "system", "content": system}] if system.strip() else []
    return out + [{"role": m["role"], "content": m["content"]} for m in trimmed]


def build_prompt(template: str, system: str, messages: list[dict], ctx: int, max_tokens: int,
                 no_think: bool = False) -> str:
    """Prompt brut pour llama3 / chatml.

    Pas de <|begin_of_text|> : KoboldCpp ajoute lui-même le jeton BOS (sinon il serait doublé).
    """
    trimmed = trim_messages(messages, _budget(system, ctx, max_tokens))
    parts: list[str] = []
    if template == "chatml":
        if system.strip():
            parts.append(f"<|im_start|>system\n{system.strip()}<|im_end|>\n")
        for m in trimmed:
            parts.append(f"<|im_start|>{m['role']}\n{m['content'].strip()}<|im_end|>\n")
        parts.append("<|im_start|>assistant\n")
        if no_think:  # réflexion désactivée : on pré-remplit un bloc vide (méthode officielle Qwen3)
            parts.append("<think>\n\n</think>\n\n")
    else:  # llama3
        if system.strip():
            parts.append(f"<|start_header_id|>system<|end_header_id|>\n\n{system.strip()}<|eot_id|>")
        for m in trimmed:
            parts.append(f"<|start_header_id|>{m['role']}<|end_header_id|>\n\n{m['content'].strip()}<|eot_id|>")
        parts.append("<|start_header_id|>assistant<|end_header_id|>\n\n")
    return "".join(parts)
