"""Engine review of one finished battle, run inside Metamon's own venv.

    python metamon_review.py <replay.json> <p1|p2> <Agent> [checkpoint]

Offline only: reads a replay file, never connects to a server.

1. Metamon's replay parser reconstructs the chosen player's first-person view
   (forward fill of the public log, backward fill of hidden info with its team
   predictor), exactly as for its training data.
2. The agent (default Kakuna) reads the whole trajectory once and reports, for
   every decision: the probability its policy gives to the action actually
   played, its own top action, and the critic's advantage A(s, a_played) =
   Q(s, a_played) - V(s) (how much worse than the policy's average the played
   action looked to the critic, in reward units).

Prints one JSON object on the last line of stdout.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def describe(state, idx: int) -> str:
    """Human-readable action from a ReplayState and a universal action index."""
    from metamon.interface import consistent_move_order, consistent_pokemon_order
    if idx < 0:
        return "(unknown)"
    if 4 <= idx <= 8:
        sw = consistent_pokemon_order(state.available_switches)
        j = idx - 4
        return f"switch to {sw[j].name}" if j < len(sw) else f"switch #{j}"
    moves = consistent_move_order(list(state.active_pokemon.moves.values()))
    j = idx - 9 if idx >= 9 else idx
    name = moves[j].name if j < len(moves) else f"move #{j}"
    return ("Tera + " if idx >= 9 else "") + name


def main(argv: list[str]) -> int:
    import metamon_launch as ml
    if os.environ.get("POKELAB_ATTENTION_SHIM", "1") != "0":
        ml.install_attention_shim()
    ml.install_pokeagent_backend_fix()
    import numpy as np
    import torch
    import torch.nn.functional as F
    from amago.loading import RLData, RLData_pad_collate

    from metamon.backend.replay_parser import backward, forward
    from metamon.backend.replay_parser.parse_replays import ReplayParser
    from metamon.interface import UniversalAction, UniversalState
    from metamon.rl.pretrained import get_pretrained_model

    # Metamon's team predictor samples unrevealed sets: seed everything so the
    # same replay always gives the same review.
    import random
    random.seed(0)
    np.random.seed(0)
    torch.manual_seed(0)
    path, side, agent_name = argv[0], argv[1], argv[2]
    ckpt = int(argv[3]) if len(argv) > 3 and argv[3] else None
    data = json.load(open(path, encoding="utf-8"))

    parser = ReplayParser()
    replay = forward.ParsedReplay(gameid=str(data.get("id", "review")),
                                  format=data["formatid"],
                                  time_played=datetime.fromtimestamp(
                                      int(data.get("uploadtime") or datetime.now().timestamp())))
    replay = forward.forward_fill(replay, ReplayParser.clean_log(data))
    pov1, pov2 = backward.backward_fill(replay, team_predictor=parser.team_predictor)
    pov = pov1 if side == "p1" else pov2
    rstates, ractions = parser.povreplay_to_state_action(pov)
    ustates, uacts = parser.state_action_to_obs_action_reward(rstates, ractions)
    turns = [t.turn_number for t in pov.povturnlist]

    model = get_pretrained_model(agent_name)
    exp = model.initialize_agent(checkpoint=ckpt, log=False)
    policy = exp.policy.eval()
    obs_space, act_space = model.observation_space, model.action_space
    obs_space.reset()
    obs = [obs_space.state_to_obs(s) for s in ustates]
    nested = {}
    for o in obs:
        for k, v in o.items():
            nested.setdefault(k, []).append(v)
    n_act = act_space.gym_space.n
    chosen, legal = [], []
    for s, a in zip(ustates[:-1], uacts[:-1]):
        chosen.append(act_space.action_to_agent_output(s, UniversalAction(action_idx=a)))
        legal.append({act_space.action_to_agent_output(s, x)
                      for x in UniversalAction.maybe_valid_actions(s)})
    illegal = torch.ones((len(chosen) + 1, n_act)).bool()
    for i, lg in enumerate(legal):
        for x in lg:
            illegal[i, x] = False
    obs_t = {k: torch.from_numpy(np.stack(v, axis=0)) for k, v in nested.items()}
    obs_t["missing_action_mask"] = torch.tensor(
        [UniversalAction(action_idx=a).missing for a in uacts[:-1]] + [True]).unsqueeze(-1)
    obs_t["illegal_actions"] = illegal
    rews = np.array([model.reward_function(a, b) for a, b in zip(ustates[:-1], ustates[1:])],
                    dtype=np.float32)
    dones = np.zeros_like(rews, dtype=bool)
    dones[-1] = True
    rl = RLData(obs=obs_t,
                actions=F.one_hot(torch.tensor(chosen).long().clamp(min=0), n_act).float(),
                rews=torch.from_numpy(rews).unsqueeze(-1),
                dones=torch.from_numpy(dones).unsqueeze(-1),
                time_idxs=torch.arange(len(chosen) + 1).long().unsqueeze(-1))
    batch = RLData_pad_collate([rl])
    dev = next(policy.parameters()).device
    batch.to(dev)
    with torch.no_grad():
        o = policy.tstep_encoder(obs=batch.obs, rl2s=batch.rl2s)
        s_rep, _ = policy.traj_encoder(seq=o, time_idxs=batch.time_idxs, hidden_state=None)
        dist = policy.actor(s_rep, straight_from_obs={k: batch.obs[k]
                                                      for k in policy.pass_obs_keys_to_actor})
        probs = dist.probs[0, :, -1, :].float().cpu()
        try:
            vals = policy.get_values(batch)
            adv = vals["advantage"][0, :, -1, 0].float().cpu().tolist()
        except Exception as e:  # noqa: BLE001  (critic-less agents)
            adv, adv_err = None, repr(e)
        else:
            adv_err = None
    out = []
    for t, (rs, us, a_univ, a_agent) in enumerate(zip(rstates, ustates, uacts, chosen)):
        if a_univ < 0:
            continue                            # action never revealed in the log
        p = probs[t].clone()
        p[illegal[t]] = 0
        top = int(torch.argmax(p))
        top_univ = act_space.agent_output_to_action(us, top).action_idx \
            if hasattr(act_space, "agent_output_to_action") else top
        # Metamon numbers a decision by the state before it; Showdown shows the
        # action under the NEXT |turn| header. Replacements after a faint happen
        # at the end of the turn they're numbered with.
        tn = turns[t] if t < len(turns) else None
        shown = (tn if us.forced_switch else tn + 1) if tn is not None else None
        out.append({"step": t, "turn": shown,
                    "forced_switch": bool(us.forced_switch),
                    "active": rs.active_pokemon.name if rs.active_pokemon else None,
                    "opponent": rs.opponent_active_pokemon.name
                    if rs.opponent_active_pokemon else None,
                    "played": describe(rs, a_univ), "p_played": float(p[a_agent]),
                    "engine": describe(rs, top_univ), "p_engine": float(p[top]),
                    "advantage": (adv[t] if adv is not None and t < len(adv) else None)})
    print(json.dumps({"agent": agent_name, "checkpoint": ckpt or model.default_checkpoint,
                      "side": side, "decisions": out, "advantage_error": adv_err,
                      "won": bool(pov.winner)}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
