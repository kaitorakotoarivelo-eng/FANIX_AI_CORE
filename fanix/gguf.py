"""Lecture minimale des métadonnées d'un fichier GGUF (architecture, couches, modèle de chat)."""
import os
import struct
from dataclasses import dataclass
from typing import Optional


class GGUFError(Exception):
    pass


@dataclass
class GGUFInfo:
    arch: str = ""
    name: str = ""
    n_layers: int = 0
    n_embd: int = 0
    n_head: int = 0
    n_head_kv: int = 0
    head_dim: int = 0
    ctx_train: int = 0
    chat_template: str = ""
    size_bytes: int = 0


_FIXED = {0: ("B", 1), 1: ("b", 1), 2: ("<H", 2), 3: ("<h", 2), 4: ("<I", 4), 5: ("<i", 4),
          6: ("<f", 4), 7: ("?", 1), 10: ("<Q", 8), 11: ("<q", 8), 12: ("<d", 8)}
_STR = 8
_ARR = 9
_WANT_STR = ("general.architecture", "general.name", "tokenizer.chat_template")
_WANT_NUM = (".block_count", ".embedding_length", ".attention.head_count", ".attention.head_count_kv",
             ".context_length", ".attention.key_length")


def _num(f, t):
    fmt, size = _FIXED[t]
    return struct.unpack(fmt, f.read(size))[0]


def _string(f, keep: bool) -> Optional[str]:
    (n,) = struct.unpack("<Q", f.read(8))
    if n > 64 * 1024 * 1024:
        raise GGUFError("Chaîne trop grande : fichier GGUF invalide.")
    if keep:
        return f.read(n).decode("utf-8", "replace")
    f.seek(n, os.SEEK_CUR)
    return None


def _skip_or_read_array(f, keep: bool):
    et, count = struct.unpack("<IQ", f.read(12))
    if et in _FIXED:
        size = _FIXED[et][1]
        if keep and count <= 1024:
            return [_num(f, et) for _ in range(count)]
        f.seek(size * count, os.SEEK_CUR)
        return None
    if et == _STR:
        for _ in range(count):
            _string(f, False)
        return None
    raise GGUFError("Type de tableau GGUF non géré.")


def read_info(path: str) -> GGUFInfo:
    info = GGUFInfo()
    try:
        info.size_bytes = os.path.getsize(path)
        with open(path, "rb", buffering=1 << 20) as f:
            if f.read(4) != b"GGUF":
                raise GGUFError("Ce fichier n'est pas un modèle GGUF.")
            (version,) = struct.unpack("<I", f.read(4))
            if version < 2:
                raise GGUFError("Version GGUF trop ancienne.")
            _tensors, kv_count = struct.unpack("<QQ", f.read(16))
            if kv_count > 100000:
                raise GGUFError("Fichier GGUF invalide.")
            nums: dict[str, int] = {}
            for _ in range(kv_count):
                key = _string(f, True) or ""
                (vt,) = struct.unpack("<I", f.read(4))
                if vt == _STR:
                    val = _string(f, key in _WANT_STR)
                    if key == "general.architecture":
                        info.arch = val or ""
                    elif key == "general.name":
                        info.name = val or ""
                    elif key == "tokenizer.chat_template":
                        info.chat_template = val or ""
                elif vt == _ARR:
                    val = _skip_or_read_array(f, key.endswith(_WANT_NUM))
                    if isinstance(val, list) and val and key.endswith(_WANT_NUM):
                        nums[key] = int(max(val))
                elif vt in _FIXED:
                    val = _num(f, vt)
                    if key.endswith(_WANT_NUM):
                        nums[key] = int(val)
                else:
                    raise GGUFError("Type de valeur GGUF inconnu.")
    except (OSError, struct.error) as e:
        raise GGUFError(f"Lecture du modèle impossible ({e}).") from e

    def pick(suffix: str) -> int:
        for k, v in nums.items():
            if k.endswith(suffix):
                return v
        return 0

    info.n_layers = pick(".block_count")
    info.n_embd = pick(".embedding_length")
    info.n_head = pick(".attention.head_count")
    info.n_head_kv = pick(".attention.head_count_kv") or info.n_head
    info.ctx_train = pick(".context_length")
    info.head_dim = pick(".attention.key_length") or (info.n_embd // info.n_head if info.n_head else 0)
    return info
