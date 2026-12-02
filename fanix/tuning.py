"""Réglage automatique : adapte couches GPU, contexte et format de discussion au modèle et au PC."""
from dataclasses import dataclass, field
from pathlib import Path

from . import hardware
from .gguf import GGUFError, GGUFInfo, read_info

MB = 1024 * 1024
RESERVE_MB = 1100          # mémoire vidéo gardée libre (affichage Windows + tampons de calcul Vulkan)
SAFE_UNKNOWN_VRAM_MB = 4096


@dataclass
class Plan:
    gpu_layers: int = 99
    context_size: int = 4096
    template: str = "auto"          # llama3 | chatml | auto
    thinking_capable: bool = False  # modèle de type Qwen3 (bloc <think>)
    vram_mb: int = 0
    gpu_name: str = ""
    model_label: str = ""
    n_layers: int = 0
    fits_gpu: bool = True
    notes: list[str] = field(default_factory=list)

    @property
    def summary(self) -> str:
        gpu = f"{self.gpu_name or 'GPU'} · {self.vram_mb / 1024:.0f} Go" if self.vram_mb else "CPU"
        if self.n_layers and self.gpu_layers < 99:
            layers = f"{min(self.gpu_layers, self.n_layers)}/{self.n_layers} couches sur le GPU"
        elif self.gpu_layers == 0:
            layers = "calcul sur le CPU"
        else:
            layers = "toutes les couches sur le GPU"
        fmt = {"llama3": "Llama 3", "chatml": "ChatML", "auto": "automatique"}[self.template]
        return f"{self.model_label or 'Modèle'}  ·  {gpu}  ·  {layers}  ·  contexte {self.context_size}  ·  format {fmt}"


def detect_template(info: GGUFInfo) -> str:
    t = info.chat_template
    if "<|im_start|>" in t:
        return "chatml"
    if "<|start_header_id|>" in t:
        return "llama3"
    if info.arch.startswith("qwen"):
        return "chatml"
    return "auto"   # inconnu : on laisse KoboldCpp appliquer le format du modèle


def kv_bytes(info: GGUFInfo, ctx: int) -> int:
    """Taille estimée du cache de contexte (fp16). Prudent pour les architectures hybrides."""
    n_kv = info.n_head_kv or 8
    hd = info.head_dim or 128
    return 2 * info.n_layers * n_kv * hd * 2 * ctx


def make_plan(cfg, tune: bool = True) -> Plan:
    plan = Plan(gpu_layers=int(cfg["gpu_layers"]), context_size=int(cfg["context_size"]))
    model = cfg["model_path"]
    try:
        info = read_info(model)
    except GGUFError as e:
        plan.notes.append(f"Modèle non analysé ({e}) : réglages manuels utilisés.")
        plan.model_label = Path(model).name
        return plan
    plan.model_label = info.name or Path(model).stem
    plan.n_layers = info.n_layers
    plan.template = detect_template(info)
    plan.thinking_capable = "<think>" in info.chat_template or info.arch.startswith("qwen3")
    if not tune:
        return plan

    wanted_ctx = int(cfg["context_size"])
    if info.ctx_train:
        wanted_ctx = min(wanted_ctx, info.ctx_train)

    if cfg["gpu_mode"] == "cpu":
        plan.gpu_layers, plan.context_size, plan.fits_gpu = 0, min(wanted_ctx, 4096), False
        plan.notes.append("Mode CPU : fonctionne partout mais reste lent sur un vieux processeur.")
        return plan

    vram = int(cfg["vram_mb"])
    gpu = hardware.best_gpu()
    if vram <= 0:
        if gpu:
            vram, plan.gpu_name = gpu.vram_mb, gpu.name
        else:
            vram = SAFE_UNKNOWN_VRAM_MB
            plan.notes.append("VRAM non détectée : je suppose 4 Go par prudence "
                              "(tu peux la fixer dans l'écran de démarrage).")
    elif gpu:
        plan.gpu_name = gpu.name
    plan.vram_mb = vram

    n = max(info.n_layers, 1)
    weights_per_layer = info.size_bytes * 0.93 / n
    budget = vram * MB - RESERVE_MB * MB

    def layers_for(ctx: int) -> int:
        per_layer = weights_per_layer + kv_bytes(info, ctx) / n
        return int(budget // per_layer) if per_layer > 0 else 0

    chosen_ctx = wanted_ctx
    layers = layers_for(chosen_ctx)
    for ctx in sorted({wanted_ctx, 4096, 3072, 2048}, reverse=True):
        if ctx > wanted_ctx:
            continue
        chosen_ctx, layers = ctx, layers_for(ctx)
        if layers >= n + 1:
            break
    if layers >= n + 1:
        plan.gpu_layers = 99
    else:
        plan.gpu_layers = max(0, layers)
        plan.fits_gpu = False
        plan.notes.append(
            f"Le modèle ({info.size_bytes / 1024**3:.1f} Go) ne tient pas entièrement dans {vram / 1024:.0f} Go "
            f"de VRAM : {plan.gpu_layers}/{n} couches sur le GPU, le reste sur le CPU (plus lent).")
    if chosen_ctx < wanted_ctx:
        plan.notes.append(f"Contexte réduit à {chosen_ctx} pour économiser la mémoire vidéo.")
    plan.context_size = chosen_ctx
    ram = hardware.ram_mb()
    if ram and info.size_bytes / MB > ram * 0.6 and plan.gpu_layers < n:
        plan.notes.append("Attention : la RAM risque d'être juste pour ce modèle.")
    return plan
