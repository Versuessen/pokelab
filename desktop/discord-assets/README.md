# Discord application art

PokeLab's Discord status needs a Discord application (discord.com/developers → New Application, name it "PokeLab").
Its Application ID is `1580318701217910796`, built in as the default in `src-tauri/src/presence.rs`
(override with `POKELAB_DISCORD_APP_ID` at build or run time).

Upload these files under **Rich Presence → Art Assets**, using the file name (without .png) as the asset key:

| Key | Used for |
|---|---|
| `pokelab` | Large image when no Pokémon is shown (app screens, "Only the format" mode) |
| `training` | Small badge while a training runs |
| `paused` | Small badge while a training is paused |
| `done` | Small badge when a training finished |
| `stopped` | Small badge when a training stopped with an error |

Pokémon artwork comes from Showdown's sprite URLs; Discord fetches those itself.
