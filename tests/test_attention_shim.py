"""The CPU attention fallback must match flash-attn's sliding-window semantics.

Runs inside Metamon's venv (torch + amago live there, not in PokeLab's).
Skipped when Metamon is not installed.
"""
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MM_PY = ROOT / "external" / "metamon" / ".venv-metamon" / "bin" / "python"

SCRIPT = r'''
import sys, torch
sys.path.insert(0, sys.argv[1])
import metamon_launch as M
import amago.nets.transformer as T
torch.manual_seed(0)
B, L, H, E, W = 2, 12, 3, 8, 4
qkv = torch.randn(B, L, 3, H, E)
q, k, v = qkv.unbind(2)
# 1) unbounded window == plain causal attention
mask = torch.triu(torch.ones(L, L, dtype=torch.bool), 1)
s = torch.einsum("blhe,bshe->bhls", q, k) / E ** 0.5
ref = torch.einsum("bhls,bshd->blhd", torch.softmax(s.masked_fill(mask, -torch.inf), -1), v)
full = M.sliding_window_reference(q, k, v, -1, torch.zeros(B, dtype=torch.long))
assert (full - ref).abs().max() < 1e-5
# 2) window W against brute force
assert M.install_attention_shim()
fa = T.FlashAttention(causal=True, dropout=0.0, window_size=(W, 0)).eval()
out = fa(qkv)
for i in range(L):
    lo = max(0, i - W)
    a = torch.softmax(torch.einsum("bhe,bshe->bhs", q[:, i], k[:, lo:i+1]) / E ** 0.5, -1)
    assert (out[:, i] - torch.einsum("bhs,bshd->bhd", a, v[:, lo:i+1])).abs().max() < 1e-5
# 3) incremental kv-cache decoding == full forward
kc, vc = torch.zeros(B, 32, H, E), torch.zeros(B, 32, H, E)
inc = torch.cat([fa(qkv[:, i:i+1], kc, vc, torch.full((B,), i, dtype=torch.long))
                 for i in range(L)], 1)
assert (inc - out).abs().max() < 1e-5
print("SHIM_OK")
'''


@pytest.mark.skipif(not MM_PY.exists(), reason="Metamon venv not installed")
def test_shim_matches_reference():
    r = subprocess.run([str(MM_PY), "-c", SCRIPT, str(ROOT / "pokelab" / "engine_shims")],
                       capture_output=True, text=True, timeout=300)
    assert "SHIM_OK" in r.stdout, r.stderr[-2000:]
