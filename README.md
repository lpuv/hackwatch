# hackwatch

Watches ROM hack releases, builds the patched ROM ahead of time, and installs it once you approve.

You get a Pushover notification with a link to a small approval page. Tap **Update**, and hackwatch:

1. refuses if a save for that game changed in the last 15 minutes, since you're probably playing
2. backs up the saves
3. archives the old ROM
4. installs the new one under the same file name, so saves and RomM entries stay linked
5. tells you when RomM has it, ready to download on your handheld

If anything fails, it rolls back.

Built for a RomM library, with a handheld that downloads games from RomM (e.g. Cocoon's Amber) and syncs its saves folders back with Syncthing. The playing check and the save backups read those folders.

## What it can follow

- **Sources:**
  - `github_release`: latest release plus an asset regex
  - `web_regex`: any page, with regexes for the version, patch link, checksums and notes
- **Patches:**
  - BPS, UPS and IPS (pure Python, CRC-checked)
  - xdelta (via `xdelta3`)
  - X/Y Legacy patch sets (headless, through [Legacy Patcher](https://github.com/cRz-Shadows/Legacy_Patcher))
- **Patch chains:** a hack built on another hack, e.g. Boundless Black 2 → Definitive. A new base that the next patch doesn't support yet waits instead of breaking.
- **Notify-only:** for hacks whose downloads can't be automated. You get the alert and mark the update installed yourself.
- **3DS output:** can be re-compressed to Azahar's `.zcci`.

See `hacks.example.yaml` for every option.

## Deploy

1. Copy `hacks.example.yaml` to `$DATA_DIR/hacks.yaml` and set the paths.
2. Put clean base ROMs in `$DATA_DIR/bases/`, named as in the config.
3. Create `.env` next to `compose.yaml`:

   ```sh
   PUID=1000                 # owner of your library
   PGID=1000
   ROMS_DIR=/path/to/roms
   SAVES_DIR=/path/to/saves
   DATA_DIR=/path/to/hackwatch-data
   PUSHOVER_TOKEN=...
   PUSHOVER_USER=...
   # optional: rescan RomM, leave a version note on the game and say when it's ready
   ROMM_URL=http://127.0.0.1:8080
   ROMM_TOKEN=...            # client token with roms.read, roms.user.write, tasks.run
   ```

4. Build, test and start:

   ```sh
   docker build --target test .
   docker compose up -d --build
   ```

## Develop

```sh
uv sync
uv run pytest
```
