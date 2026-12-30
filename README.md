# Better Skip Mod

A *Resident Evil Requiem* mod that cleanly skips the slow intro sections and Chloe's Orphanage on repeat playthroughs — no map loading, no trigger spam, and modular options in Fluffy Mod Manager.

Download on [Nexus Mods](https://www.nexusmods.com/games/residentevilrequiem/mods/3570).

## What's Included

- **Better Skip Mod (Main):** Skips the opening cutscene and Grace's Wrenwood Hotel & flashback intro, starting straight at Leon's street section. The **2 Antique Coins** and **1 Green Herb** from the hotel are added to Grace's Item Box.
- **Skip Leon Intro (Optional Addon):** Skips Leon's street intro and starts straight at Grace waking up in the Care Center, keeping Leon's starting gear and adding the street items (**1 Green Herb**, **10 Handgun Ammo**, and **1 Hand Grenade**) to his inventory. Works with or without the main mod enabled.
- **Skip Orphanage (Optional Addon):** Skips Chloe's Orphanage flashback section. Works with or without the main mod enabled.

## Requirements

- **REFramework** (with **Enable Loose File Loader** checked in the in-game menu)
- **Fluffy Mod Manager**

## Installation

1. Install **REFramework**, launch the game, press **Insert**, and check **LooseFileLoader** → **Enable Loose File Loader**.
2. Extract the release zip into your **Fluffy Mod Manager** mods folder (`Games\RE9\Mods`).
3. Enable **Better Skip Mod** in Fluffy — click the **+** icon next to it to toggle **Skip Leon Intro** and/or **Skip Orphanage** as you prefer.

## Building from Source

```powershell
python build_mod.py --schema path/to/rszre9.json
```

You can also set the `RE9_SCHEMA_PATH` environment variable (or place `rszre9.json` in the repo root, which is gitignored) and optionally pass `--skip-orphanage path/to/SkipOrphanage/natives/stm` (or set `SKIP_ORPHANAGE_SRC`; otherwise the existing files inside `Better Skip Mod - Skip Orphanage` are reused).

The build outputs the mod folders and a single archive at `dist/Better Skip Mod-v1.0.2.zip`.

## Credits

- **Kussy** for the original `SkipOrphanage` method and Orphanage skip files.
