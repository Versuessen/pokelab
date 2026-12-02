"""Scripts executed INSIDE an engine's own virtualenv (not imported by PokeLab).

They must not import `pokelab`: the engine venvs do not have it installed and
must stay isolated (foul-play is GPL-3.0; Metamon pins its own poke-env fork).
"""
