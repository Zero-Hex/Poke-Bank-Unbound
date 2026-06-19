<img width="368" height="561" alt="Snag_3b64e9c3" src="https://github.com/user-attachments/assets/141cc3b3-3f9a-4290-b84b-79c44c4b0c91" />
<img width="1918" height="918" alt="Snag_3b64dfe0" src="https://github.com/user-attachments/assets/c00436cf-c04a-4f07-a4b4-18621a65ecd7" />
<img width="1917" height="911" alt="Snag_3b64cf07" src="https://github.com/user-attachments/assets/833c8802-421c-49bd-a7e2-dd047cf34b24" />

# UnboundBank — Pokémon Unbound Save Manager

A local web app for managing your Pokémon Unbound save file. View and rearrange your PC boxes, inspect party and box Pokémon in detail, build and save teams, manage held items, track your Pokédex across the National and Borrius dexes, trade locally between saves, and store Pokémon in an offline Vault — all on your own machine.

This was specifically created to work with Unbound's offsets, so it will **not** work with any other ROM files (Sorry!).

**Reasoning:**

I got tired of trying to manage organization within my PC for 250+ mons at any given time, so I built a locally hosted app that could organize my mons in one click — and it grew from there. It now includes sort functionality, an evolution finder, an accurate Pokédex (including what you're missing), local trading, an offline Vault, team building, item management, and more. There are Excel exports if you want your data locally, including an evolution helper that lists the evolutions sitting in your boxes that you still need to work on. This never touches your save, but it's always recommended to back up before using.

---

## ✨ What's New in 3.0

- **Team Builder** — import a PokePaste or custom-build a team and instantly see what you already own vs. what you still need; save builds to revisit anytime
- **Team Saver** — store party presets and reload them in one click; held items are saved with the team and (optionally) returned to your bag on swap, so they're reusable across setups
- **Item Management** — add or remove a Pokémon's held item straight from the tool, drawn from your bag (item-conserving — nothing is created or destroyed)
- **History tab** — every uploaded save is backed up automatically; restore any of your **last 10** saves
- **Global search** across your Party, PC boxes, and Vault at once
- **Configurable Vault** — choose **30 / 50 / 100** extra storage boxes
- **Multi-step undo** and **party type-coverage** at a glance
- **Trade sanity checks** to keep local trades safe
- **Any slot, any box** — sector-boundary "edge" slots and the preset box are fixed, so Pokémon can be placed anywhere
- Purple background for evolvable Pokémon is back, plus more options in **Settings**

> See [USER_GUIDE.md](USER_GUIDE.md) for full documentation of every feature.

---

## Usage

### Releases (recommended — no installs needed)

1. Download `UnboundBank-vX.X-windows.zip` from the [Releases](../../releases) page
2. Extract it anywhere
3. Double-click `UnboundBank.exe`
4. Click **Start PokeBANK**, then open **http://localhost:5000** in your browser and drag in your `.sav` file

Everything is bundled — Python, all dependencies, and all game data files.

### Running from source

**Requirements:** Python 3.11+, then `pip install -r requirements.txt`

**Windows:** double-click `run.bat` (or `python launcher.py`) — opens the launcher with the tray icon and update check.

**Mac / Linux (or headless):**
```
python app.py
```
Then open **http://localhost:5000** in your browser. (`app.py` runs the server only; the `launcher.py` window/tray is intended for Windows.)

Your save file is exported from your emulator — in mGBA use *File → Export Save*.

---

## Features

- **Bank** — view all PC boxes and your party in grid, list, or compact view; drag-and-drop; multi-select; sort (with optional named-box handling); release; full per-Pokémon detail; held-item management; Excel + evolution-report exports
- **Vault** — 30/50/100 extra local storage boxes that live outside the save; deposit, withdraw, sort, rename, and recover
- **Trade** — offline local trades between two saves, across PC and Vault, with sanity checks
- **Pokédex** — National and Borrius dexes; filter by caught/seen/missing/can-evolve/type; shiny toggle; spoiler hiding
- **Teams** — Team Saver presets and a Team Builder (PokePaste import / custom build, owned-vs-needed)
- **History** — automatic save backups with restore of your last 10 uploads
- **Settings** — list view, spoilers, shiny toggle, evolution display, move/release confirmations, preset box, item return on team load, named-box sorting, and Vault size

Pokémon that can still evolve show a purple **evo** badge and background (only when you don't already own the evolution). UnboundBank is an **organizer, not a cheat tool** — it never edits a Pokémon's moves, ability, stats, IVs, EVs, or nature.

---

## Version History

### 3.0
- Partial rewrite of the system
- Team Builder (PokePaste import / custom build; see owned vs. needed; save & review)
- Team Saver presets, with held items stored per team and optional return-to-bag on swap
- Item management — equip/remove held items from your bag (item-conserving)
- History tab with automatic save backups (restore last 10 uploaded saves)
- Global search across Vault, PC, and Party
- Configurable Vault count (30 / 50 / 100 extra boxes)
- Multi-step undo
- Party type-coverage indicator
- Trade sanity checks
- Better save verification (won't download a save it flags as possibly corrupt)
- Edge slots and the preset box fixed — Pokémon can be moved to any slot in any box
- Purple background for evolvable Pokémon re-added; more Settings options

### 2.0
- Full rewrite to support future updates
- Sprites downloaded into the build instead of streamed from a CDN (better performance)
- Launcher with a splash screen and a background tray icon — no more visible command window
- Offline Vault: 30 extra local boxes, re-importable anytime
- Multi-move, plus party organization (requires the in-game Porta-PC)
- PokePaste output for your current team
- National and Borrius Pokédex split, with a shiny toggle
- Offline local trading between saves
- Release / multi-release directly from the bank
- Evolution report Excel export
- Settings tab; List View and Compact View
- Drag-and-drop re-added; Check for Updates button

### 1.0
- Store and manage your in-game PC organization
- Quick-sort boxes, with the option to ignore certain named boxes
- Export your team to Excel
- Evolvable Pokémon flagged with a purple **{evo}** tag and background
- Pokédex showing what you've caught, seen, or are missing

---

## Credits & Licenses

- Game data (`data/` folder) sourced from [PUSE](https://github.com/Zannael/PUSE) by Zannael — [MIT License](https://github.com/Zannael/PUSE/blob/master/LICENSE)
- Game source files (`Evolution Table.c`, `species.h`, `items.h`, `moves.h`) from [Dynamic-Pokemon-Expansion](https://github.com/Skeli789/Dynamic-Pokemon-Expansion) by Skeli789 — [WTFPL](https://github.com/Skeli789/Dynamic-Pokemon-Expansion/blob/master/LICENSE)

---

## Notes

- The app runs entirely locally — no data leaves your machine
- The original `.sav` file is never modified; use **Download Save** to get your changes
- UnboundBank is not affiliated with Nintendo, The Pokémon Company, or Pokémon Unbound. This is a fan-made tool.
