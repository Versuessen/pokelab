"""Launch `python -m metamon.rl.evaluate ...` with a CPU attention fallback.

Run with Metamon's own interpreter:
    <metamon-venv>/bin/python metamon_launch.py [--probe] -- <evaluate args...>

Why: every Gen 9 capable Metamon checkpoint (Kadabra2-4, Superkazam, Kakuna,
Abra, SmallRLGen9Beta) is configured with amago's `FlashAttention` and a
sliding attention window. flash-attn only builds for NVIDIA CUDA (and some AMD
Instinct parts), so on a CPU or a Radeon consumer GPU the model refuses to load.

This shim keeps the exact same attention *semantics* - causal, sliding window
(left, 0) - implemented with plain PyTorch ops that run anywhere. It is only
installed when flash-attn is genuinely missing; with flash-attn present the
original code runs untouched. Numerics differ slightly: flash-attn computes in
bfloat16, this computes in the input dtype (float32 on CPU). See
docs/DECISIONS.md "Metamon on machines without flash-attn".
"""
from __future__ import annotations

import json
import math
import os
import runpy
import sys


def sliding_window_reference(q, k, v, left: int, q_offset):
    """Plain attention: query at absolute position p sees keys [p-left, p].

    q: (B, Lq, H, E); k, v: (B, Lk, H, E); q_offset: (B,) absolute position of
    q[:, 0]. Keys are at absolute positions 0..Lk-1. Returns (B, Lq, H, E).
    """
    import torch

    B, Lq, H, E = q.shape
    Lk = k.shape[1]
    scale = 1.0 / math.sqrt(E)
    scores = torch.einsum("blhe,bshe->bhls", q, k) * scale
    qpos = q_offset[:, None] + torch.arange(Lq, device=q.device)[None, :]   # (B, Lq)
    kpos = torch.arange(Lk, device=q.device)                                # (Lk,)
    diff = qpos[:, :, None] - kpos[None, None, :]                           # (B, Lq, Lk)
    allowed = diff >= 0
    if left >= 0:
        allowed = allowed & (diff <= left)
    scores = scores.masked_fill(~allowed[:, None, :, :], float("-inf"))
    attn = torch.softmax(scores, dim=-1)
    attn = torch.nan_to_num(attn)        # rows with no visible key -> zeros
    return torch.einsum("bhls,bshd->blhd", attn, v)


def install_attention_shim() -> bool:
    """Make amago's FlashAttention usable without the flash_attn package."""
    import torch
    import amago.nets.transformer as T

    if T.flash_attn is not None:
        return False                      # real flash-attn available; do nothing

    def forward(self, qkv, key_cache=None, val_cache=None, cache_seqlens=None):
        q, k, v = qkv.unbind(2)
        left = int(self.window_size[0])
        if key_cache is None or val_cache is None or cache_seqlens is None:
            zero = torch.zeros(q.shape[0], dtype=torch.long, device=q.device)
            return sliding_window_reference(q, k, v, left, zero)
        # flash_attn_with_kvcache semantics: write the new k/v at
        # cache_seqlens (in place), then attend over cache[: seqlen + Lq].
        B, Lq = q.shape[:2]
        idx = torch.arange(B, device=q.device)
        for t in range(Lq):
            key_cache[idx, cache_seqlens + t] = k[:, t].to(key_cache.dtype)
            val_cache[idx, cache_seqlens + t] = v[:, t].to(val_cache.dtype)
        end = int((cache_seqlens + Lq).max())
        kc = torch.nan_to_num(key_cache[:, :end]).to(q.dtype)
        vc = torch.nan_to_num(val_cache[:, :end]).to(q.dtype)
        return sliding_window_reference(q, kc, vc, left, cache_seqlens.long())

    T.flash_attn = True                   # satisfies FlashAttention.__init__'s assert
    T.FlashAttention.forward = torch.compiler.disable(forward)
    return True


def probe() -> dict:
    """Report what this interpreter can do. Printed as one JSON line."""
    out: dict = {"python": sys.version.split()[0]}
    try:
        import metamon
        out["metamon"] = getattr(metamon, "__version__", "installed")
        from importlib.metadata import version
        try:
            out["metamon_dist"] = version("metamon")
        except Exception:
            pass
    except Exception as exc:
        out["metamon_error"] = repr(exc)[:300]
        print(json.dumps(out))
        return out
    try:
        import amago  # noqa: F401
        import amago.nets.transformer as T
        out["amago"] = "ok"
        out["flash_attn"] = T.flash_attn is not None
    except Exception as exc:
        out["amago_error"] = repr(exc)[:300]
    try:
        import torch
        out["torch"] = torch.__version__
        out["cuda"] = bool(torch.cuda.is_available())
        out["rocm"] = bool(getattr(torch.version, "hip", None))
    except Exception as exc:
        out["torch_error"] = repr(exc)[:300]
    try:
        from metamon.rl.pretrained import get_pretrained_model_names
        out["models"] = sorted(get_pretrained_model_names())
    except Exception as exc:
        out["models_error"] = repr(exc)[:300]
    try:
        import argparse
        from metamon.rl.evaluate.__main__ import add_cli
        p = add_cli(argparse.ArgumentParser())
        out["evaluate_module"] = "metamon.rl.evaluate"
        out["evaluate_flags"] = sorted(a for act in p._actions for a in act.option_strings)
        et = next((a for a in p._actions if "--eval_type" in a.option_strings), None)
        out["eval_types"] = list(et.choices) if et and et.choices else []
    except Exception as exc:
        out["evaluate_error"] = repr(exc)[:300]
    out["cache_dir"] = os.environ.get("METAMON_CACHE_DIR")
    print(json.dumps(out))
    return out


def main(argv: list[str]) -> int:
    if argv and argv[0] == "--probe":
        probe()
        return 0
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    if os.environ.get("POKELAB_ATTENTION_SHIM", "1") != "0":
        if install_attention_shim():
            print("[pokelab] flash-attn missing: using sliding-window attention shim", flush=True)
    module = os.environ.get("POKELAB_METAMON_MODULE", "metamon.rl.evaluate")
    sys.argv = [module] + argv
    runpy.run_module(module, run_name="__main__", alter_sys=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
