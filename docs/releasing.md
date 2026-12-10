# Releasing the desktop app

Every push to `main` runs `.github/workflows/release.yml`:

1. **Tests:** the Python suite (after installing the pinned Showdown with
   `pokelab.py components install showdown`, the same code the app's Setup page
   runs) and the app shell (`cargo test`, a frontend build, the backend stage).
2. **Version:** `<major>.<minor>` from `desktop/src-tauri/tauri.conf.json`, plus
   the run number as the patch, so every build is newer than the last one.
3. **Build:** Linux (`.deb`, `.rpm`, `.AppImage`, on Ubuntu 22.04 for a wide
   glibc range) and Windows (NSIS `-setup.exe`), each with the pinned `uv`
   (`desktop/scripts/fetch-uv.mjs`) as a sidecar and the lab engine as a
   resource (`desktop/scripts/stage-backend.mjs`).
4. **Release:** the bundles, their signatures and `latest.json` go to a GitHub
   release `v<version>`. Installed apps check
   `releases/latest/download/latest.json` on start and offer the update.

Pushes that change only Markdown or `docs/` don't build a release.

## One-time setup

Add three repository secrets (Settings → Secrets and variables → Actions):

| Secret | Value |
|---|---|
| `TAURI_SIGNING_PRIVATE_KEY` | the contents of the updater private key file |
| `TAURI_SIGNING_PRIVATE_KEY_PASSWORD` | its password; leave this secret out for a key without password (the current one) |
| `RELEASE_TOKEN` | a fine-grained personal access token for this repository with **Contents: read and write** and **Workflows: read and write** |

The public half of the key is in `tauri.conf.json` (`plugins.updater.pubkey`).
Installed apps accept only updates signed with the matching private key, so
keep the private key and password somewhere safe. If they are lost, generate a
new pair (`npx tauri signer generate -w pokelab-updater.key`), set the public
key with `node scripts/set-pubkey.mjs pokelab-updater.key.pub` (in `desktop/`),
and update the secrets. Copies installed before that change must then be
updated by hand once.

`GITHUB_TOKEN` can't publish here: it can't tag a commit whose history changes
`.github/workflows`. That's why the workflow needs `RELEASE_TOKEN`.

Without the secrets the workflow still tests and builds. The unsigned installers
are attached to the run as artifacts (Actions → the run → Artifacts), and no
release is published.

## Release notes

`release-notes.md` (repository root) is shown in the app's update notice and on
the release page. Write it for people who use the app, one line per change, in
this plain format (no headings, bold or backticks, because older versions show
the notes as raw text):

```
- Area · Name: what changed and why it matters, in a sentence or two.
```

The file is used when the release changed it; otherwise the commit subjects
since the last release stand in.

## Building locally

```bash
cd desktop
npm ci
node scripts/fetch-uv.mjs        # once: the uv sidecar for this platform
npm run stage-backend            # copy this checkout's lab engine into the bundle
npx tauri dev
npx tauri build --bundles deb --config '{"bundle":{"createUpdaterArtifacts":false}}'
```

Linux needs `libwebkit2gtk-4.1-dev libappindicator3-dev librsvg2-dev patchelf`
(Fedora: `webkit2gtk4.1-devel libappindicator-gtk3-devel librsvg2-devel`).
For the UI alone, run `python pokelab.py api --port 8765 --token dev` and
`npm run dev`, then open `http://localhost:1420/?api=8765&token=dev`.
