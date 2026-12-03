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


def install_format_override(real_format: str, agent_format: str) -> None:
    """Let a policy trained on `agent_format` play `real_format`.

    Metamon already does this for Showdown variants (gen9oulongtimer ->
    gen9ou) via metamon.config.FORMAT_ALIASES. We add one more alias and make
    the challenge environment send/accept the REAL format, so the server runs
    e.g. Champions OU while the policy sees "gen9ou". Out of distribution by
    construction: PokeLab labels these results as such.
    """
    import metamon.config as C
    import metamon.env.wrappers as W

    C.FORMAT_ALIASES[real_format.lower()] = agent_format.lower()
    orig = W.ChallengeByUsername.__init__

    def init(self, *args, **kwargs):
        if "battle_format" in kwargs:
            kwargs["battle_format"] = real_format
        elif args:
            args = (real_format,) + tuple(args[1:])
        return orig(self, *args, **kwargs)

    W.ChallengeByUsername.__init__ = init


def install_dex_augment(path: str) -> int:
    """Add species/moves Metamon's frozen dex lacks (e.g. Champions' new Megas).

    Metamon parses battles with its own copy of Showdown's dex. A Mega form
    added after that copy was made (Golisopod-Mega, Dragonite-Mega, ...)
    raises PokedexMissingEntry the moment it appears, and the battle stalls.
    PokeLab dumps the missing entries from the installed Showdown
    (js/dump_dex.js); Metamon's own entries always win on overlap.
    """
    import json as _json
    from metamon.backend.showdown_dex.dex import Dex

    extra = _json.loads(open(path, encoding="utf-8").read())
    orig_pokedex, orig_moves = Dex.load_pokedex, Dex.load_moves
    added = {"n": 0}

    def load_pokedex(self, gen):
        dex = orig_pokedex(self, gen)
        if gen == 9:
            for k, v in extra.get("pokedex", {}).items():
                if k not in dex:
                    v = dict(v)
                    v["baseSpecies"] = v.get("baseSpecies") or v["name"]
                    dex[k] = v
                    added["n"] += 1
        return dex

    def load_moves(self, gen):
        moves = orig_moves(self, gen)
        if gen == 9:
            for k, v in extra.get("moves", {}).items():
                moves.setdefault(k, v)
        return moves

    Dex.load_pokedex, Dex.load_moves = load_pokedex, load_moves
    # Dex.from_gen is cached; instances created during imports already hold
    # their dicts, so merge into those too.
    for gen, inst in list(Dex._gen_data_per_gen.items()):
        if gen == 9:
            for k, v in extra.get("pokedex", {}).items():
                if k not in inst.pokedex:
                    v = dict(v)
                    v["baseSpecies"] = v.get("baseSpecies") or v["name"]
                    inst.pokedex[k] = v
            for k, v in extra.get("moves", {}).items():
                inst.moves.setdefault(k, v)
    _augment_pokeenv(extra)
    return len(extra.get("pokedex", {}))


def _augment_pokeenv(extra: dict) -> None:
    """Same for the poke-env copy Metamon vendors (its own GenData dex)."""
    try:
        from poke_env.data.gen_data import GenData
    except ImportError:
        return

    def merge(inst):
        if getattr(inst, "gen", None) != 9:
            return
        for k, v in extra.get("pokedex", {}).items():
            if k not in inst.pokedex:
                v = dict(v)
                v["baseSpecies"] = v.get("baseSpecies") or v["name"]
                inst.pokedex[k] = v
        for k, v in extra.get("moves", {}).items():
            inst.moves.setdefault(k, v)

    orig_init = GenData.__init__

    def init(self, gen):
        orig_init(self, gen)
        merge(self)

    GenData.__init__ = init
    for inst in list(getattr(GenData, "_gen_data_per_gen", {}).values()):
        merge(inst)


def install_mega_parsing() -> None:
    """Teach Metamon's battle parser that Mega Evolution exists.

    Its forward parser raises SoftLockedGen on any `|-mega|` line (Megas are
    gen 6-7 only in its training data), which freezes the battle. In Showdown
    the form change itself arrives as the `|detailschange|` line just before
    `|-mega|`, and Metamon already handles that (new species, types, stats).
    So `|-mega|POKEMON|SPECIES|STONE` only needs to reveal the stone as the
    held item. `|-zpower|` (gen 7) stays unsupported.
    """
    from metamon.backend.replay_parser import forward
    from metamon.backend.replay_parser.exceptions import SoftLockedGen

    cls = forward.ForwardReplayParser if hasattr(forward, "ForwardReplayParser") else None
    if cls is None:
        cls = next(v for v in vars(forward).values()
                   if isinstance(v, type) and hasattr(v, "_parse_zpower_mega"))

    def parse(self, args):
        if len(args) >= 3 and args[2]:
            try:
                self.curr_turn.get_pokemon_from_str(args[0]).reveal_item(args[2])
            except Exception:
                pass
            return
        raise SoftLockedGen(self.replay.gen)

    cls._parse_zpower_mega = parse


def install_auto_mega() -> None:
    """Mega Evolve whenever the active Pokemon can and the policy attacks.

    Metamon's 13-action space has 4 moves, 5 switches and 4 "move + Tera"
    actions; it has no Mega action because none of its training formats
    (gen 1-4, gen 9 OU) have Mega Evolution. Humans Mega Evolve the holder on
    its first attack almost without exception, so we add the flag to the
    policy's chosen move. The decision WHICH move stays the policy's.
    """
    from poke_env.player import Player
    from metamon.interface import UniversalAction

    orig = UniversalAction.action_idx_to_BattleOrder

    debug = os.environ.get("POKELAB_DEBUG_MEGA") == "1"

    def patched(battle, action_idx):
        order = orig(battle, action_idx)
        if debug:
            req = (getattr(battle, "last_request", None) or {}).get("active") or [{}]
            print(f"[pokelab-mega] turn={battle.turn} can={getattr(battle, 'can_mega_evolve', None)} "
                  f"req={req[0].get('canMegaEvo')} order={order}", flush=True)
        try:
            move = getattr(order, "order", None)
            if (order is not None and getattr(battle, "can_mega_evolve", False)
                    and hasattr(move, "base_power")
                    and not getattr(order, "terastallize", False)):
                return Player.create_order(move, mega=True)
        except Exception:
            pass
        return order

    UniversalAction.action_idx_to_BattleOrder = staticmethod(patched)


def install_pokeagent_backend_fix() -> bool:
    """Upstream bug (metamon 0a00a75): env/wrappers.py selects PokeAgentPlayer
    for battle_backend="pokeagent" but never imports it, so every agent on that
    backend (Abra, Kadabra*, SmallRLGen9Beta, Minikazam, ...) dies with
    NameError before its first battle. Inject the class the branch expects."""
    import metamon.env.wrappers as w
    if hasattr(w, "PokeAgentPlayer"):
        return False
    from metamon.env.metamon_player import PokeAgentPlayer
    w.PokeAgentPlayer = PokeAgentPlayer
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
    real = os.environ.get("POKELAB_REAL_FORMAT", "")
    agent = os.environ.get("POKELAB_AGENT_FORMAT", "")
    if real and agent and real != agent:
        install_format_override(real, agent)
        print(f"[pokelab] playing {real} with a {agent} policy (out of distribution)", flush=True)
    if os.environ.get("POKELAB_DEX_AUGMENT"):
        install_dex_augment(os.environ["POKELAB_DEX_AUGMENT"])
    if os.environ.get("POKELAB_AUTO_MEGA", "1") != "0":
        install_mega_parsing()
        install_auto_mega()
    if install_pokeagent_backend_fix():
        print("[pokelab] patched metamon: PokeAgentPlayer import for the pokeagent backend",
              flush=True)
    module = os.environ.get("POKELAB_METAMON_MODULE", "metamon.rl.evaluate")
    sys.argv = [module] + argv
    runpy.run_module(module, run_name="__main__", alter_sys=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
