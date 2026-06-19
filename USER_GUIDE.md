# UnboundBank User Guide

**UnboundBank** is a local Pokémon manager for **Pokémon Unbound**. It lets you view, organize, store, trade, and back up the Pokémon in your save file — all on your own machine, without ever touching the original save until you choose to download your changes.

> UnboundBank is an **organizer, not a cheat tool**. It never changes a Pokémon's moves, ability, stats, IVs, EVs, or nature. It moves, sorts, stores, trades, and equips the Pokémon and items you already have.

> **Compatibility:** UnboundBank is built specifically around Pokémon Unbound's save offsets. It will **not** work with any other ROM hack or game.

---

## Getting Started

### Installation

1. Download `UnboundBank-vX.X-windows.zip` from the [releases page](https://github.com/Zero-Hex/Poke-Bank-Unbound/releases)
2. Extract the zip anywhere on your computer (Desktop, Documents, etc.)
3. Double-click `UnboundBank.exe`

Everything is bundled — Python, all dependencies, and all game data. No installs needed.

### First Launch

A small launcher window appears with buttons to:

- **Start PokeBANK** — launches the app and opens it in your browser
- **Check for Updates** — checks GitHub for a newer release (no data sent)
- **Exit** — closes the app and stops the background server

Click **Start PokeBANK** and your browser opens automatically to the app. If it doesn't, visit `http://localhost:5000` manually.

> First launch may take 20–30 seconds while bundled resources are extracted. Later launches are faster.

### Launcher & System Tray

Closing the launcher window (X) **minimizes it to the system tray** (near the clock) rather than quitting — the background server keeps running.

- **Restore:** right-click the PokeBANK tray icon → **Show**
- **Quit completely:** click **Exit** in the launcher, or right-click the tray icon → **Exit**

---

## Loading Your Save

On the upload screen, drag your `.sav` file onto the drop zone, or click it to browse.

Supported formats: `.sav`, `.sa1`, `.sa2`, `.sa3`, `.sa4`, `.srm`, `.SaveRAM`

Once loaded, your trainer info (name, ID, money, badges, playtime) appears in the header.

**Save verification:** UnboundBank validates a save before loading it and will refuse a file it determines may be corrupt, so a bad file can't be silently imported and re-downloaded.

**Automatic backups:** every save you upload is backed up automatically. You can restore any of your **last 10 uploaded saves** at any time from the [History](#history) tab, so an accidental overwrite is never permanent.

### Downloading Your Changes

Any change you make (moving, sorting, equipping items, etc.) sets an orange **Unsaved** badge in the header. When you're ready:

1. Click **Download Save**
2. A modified `.sav` downloads
3. Load that file in your emulator to play with the changes

> Your original save on disk is **never modified**. All edits apply only to the copy you download. Always keep a backup of your original save regardless.

---

## Bank Tab

The **Bank** is your main interface — your in-game PC boxes plus your party.

### Views

Switch between three ways to look at your Pokémon:

- **Grid View** — the classic box grid
- **List View** — a sortable, searchable list, ideal for scanning lots of Pokémon
- **Compact View** — shows all boxes at once, so you can drag Pokémon directly from one box to another

### Viewing Pokémon

- Each Pokémon shows its sprite, nickname (or species name), and level
- **Gold shimmer + ★** marks a shiny
- A **purple background + "evo" badge** marks a Pokémon that can still evolve — shown only when the evolved form isn't already recorded in your Pokédex
- Click any Pokémon to open the **detail panel**: stats, IVs, EVs, moves, ability, nature, held item, and origin (read-only)

### Party & Type Coverage

Your party is shown alongside your boxes. A **type-coverage indicator** summarizes what your current party is strong against, so you can spot gaps at a glance.

> Moving Pokémon into and out of your **party** (and using the box⇄party features) requires that you've obtained the **Porta-PC** in-game.

### Moving & Organizing

- **Drag and drop** Pokémon between slots and boxes
- **Multi-select** several Pokémon — or an entire box — to move them together
- **Move to Box** — send the selection to another box
- **Send to Vault** — move the selection into the Vault (see below)
- **Sort** — automatically sort your boxes; the **Sort Named Boxes** setting controls whether named boxes are included or left untouched
- **Release** — remove Pokémon from your save (single or multi-release), handy for clearing out eggs or unwanted hatches
- **Search** — a **global search** finds Pokémon by name across your Party, PC boxes, and Vault at once
- **Every slot is usable** — earlier sector-boundary "edge" slots and the preset box have been fixed, so a Pokémon can now be moved to any slot in any box

### Item Management

Add or remove a Pokémon's **held item** directly from the tool, drawing from the items you actually have in your bag/Cube.

Item handling is **conserving** — nothing is created or destroyed. Equipping an item pulls one from your bag (and returns any item it replaces); removing a held item returns it to your bag.

### Exports

- **Export Excel** — exports every Pokémon in your boxes and party to a spreadsheet
- **Evo Report** — exports a spreadsheet of every Pokémon with a pending evolution you don't own yet, colour-coded by how it evolves

### Undo

**Multi-step undo** lets you walk back several changes, not just the last one.

---

## Vault Tab

The **Vault** is UnboundBank's own local storage — extra boxes that live on your machine, **outside** the game's save memory. Use it to keep Pokémon you don't need in-game right now, or to ferry Pokémon between different saves.

- **Configurable size:** choose **30, 50, or 100** additional boxes in Settings
- **Send to Vault / Send to Box:** deposit from your boxes, or withdraw back into them
- **Organize:** sort, move, and rename Vault boxes; edit held items just like in the Bank
- **Loss recovery:** the Vault tracks Pokémon per trainer and guards against accidental loss

**How storage stays consistent:** the Vault is kept separately per trainer (not inside the `.sav`), so deposited Pokémon stay with you across saves. Depositing removes a Pokémon from your boxes — **download your save** to keep that change. If you don't download, re-loading the old save restores the Pokémon to your boxes and removes the duplicate from the Vault, so you never end up with two copies.

---

## Trade Tab

The **Trade** feature performs **offline, local trades between two saves on your own machine** — no server, no internet.

- Trade Pokémon from one save to another, drawing from both **PC boxes and Vault boxes**
- Trade your PC Pokémon with your **Party** Pokémon (requires the in-game **Porta-PC**)
- **Sanity checks** validate each trade so you don't end up with a broken or duplicated Pokémon

---

## Pokédex Tab

Track your collection across both the **National** and **Borrius** regional dexes.

### Filters & Search

- **All / Caught / Seen / Missing / Can Evolve** — filter by completion status (Can Evolve shows only Pokémon whose evolution you haven't caught yet)
- **Type** dropdown and **name search**
- **★ Shiny** toggle — view every sprite as its shiny variant, to plan what you want to collect
- **Spoilers ON/OFF** — hide names and sprites for Pokémon you haven't seen yet

The header shows **Caught**, **Seen**, and overall **Completion** percentage.

---

## Teams

Two related tools for building and reusing party setups.

### Team Saver (presets)

Save your current party as a named **preset** and reload it later. Loading a team **rearranges your existing Pokémon** into that setup — it never copies or creates Pokémon.

**Held items are stored as part of the team.** When you swap teams, items can be **stripped** (optional) and returned to your bag, so the same items can be reused across multiple setups without being lost.

### Team Builder

Plan a team before you build it:

- **Import a PokePaste**, or **custom-build** a team by choosing the Pokémon you want
- UnboundBank shows **what you already own** versus **what you still need**
- Save builds and review them at any time

You can also output your current team as a **PokePaste** for quick sharing.

---

## History

The **History** tab is your save safety net. Every save you upload is backed up automatically, and from here you can **restore any of your last 10 uploaded saves** — so an accidental overwrite is never permanent. Backups are stored locally on your machine.

---

## Settings Tab

Manage app preferences from one place:

- **List View** — use the list layout as your default view
- **Spoilers** — hide names and sprites for Pokémon you haven't seen yet in the Pokédex
- **Shiny Toggle** — show sprites as their shiny variants
- **Show all Evolutions** — show the evo indicator on every evolvable Pokémon, not just those whose evolution you don't own yet
- **Confirm Move** — ask for confirmation before moving Pokémon
- **Confirm Release** — ask for confirmation before releasing Pokémon
- **Show Preset Box** — show or hide the preset box used by saved teams
- **Return Items to Bag on Team Load** — strip held items back to your bag when loading a team, so they can be reused on other setups
- **Sort Named Boxes** — include named boxes when sorting (otherwise they're left untouched)
- **Vault Box Count** — choose **30**, **50**, or **100** extra Vault boxes

---

## Update Checker

Click **Check for Updates** in the launcher to see if a newer version exists:

- **Up to date** — you're on the latest release
- **Update available** — a newer version exists; follow the link to the release page
- **Could not reach GitHub** — check your internet connection

> **Privacy:** the update checker only contacts GitHub's public API. No information about your save or system is sent.

---

## Data & Privacy

**Everything is local.** UnboundBank:

- Runs entirely on your computer
- Never uploads your save or any data to the internet
- Collects no usage statistics or telemetry
- Only connects to GitHub's API to check for updates

Your save file is only modified when you click **Download Save**, and only the downloaded copy is affected — your original save on disk is never touched.

---

## Troubleshooting

**The launcher window won't appear**
- On a fresh Windows install you may need the [Visual C++ Redistributable](https://support.microsoft.com/en-us/help/2977003/)
- If running from source, make sure Python 3.11+ is installed and check the console output

**The browser won't open automatically**
- The app is still running — visit `http://localhost:5000` manually

**"Cannot load save" error**
- Make sure the file is a valid Pokémon Unbound `.sav`
- The file must be exactly 131,072 or 131,088 bytes
- A save flagged as possibly corrupt is refused on purpose — try a known-good backup

**Pokémon won't move between boxes**
- Refresh the page and try again

**My changes didn't save in the game**
- You must **Download Save** and load that file in your emulator; the original file never changes

**A sprite won't load**
- Rare — refresh the page. Some forms may not have sprites available

---

## FAQ

**Q: Is this safe to use?**
A: Yes. Your original save is read-only; changes only apply to the copy you download and then load in your emulator. Automatic backups of your last 10 uploads add another safety net. Always keep your own backup too.

**Q: Can I edit my trainer name, ID, moves, IVs, or stats?**
A: No. UnboundBank is an organizer — it displays that information but never edits a Pokémon's moves, ability, stats, IVs, EVs, or nature.

**Q: Can I transfer Pokémon between saves?**
A: Yes — use the **Vault** (deposit from one save, withdraw into another) or the **Trade** tab for direct local trades between two saves.

**Q: Does it work on Mac/Linux?**
A: The pre-built executable is Windows-only. With Python installed you can run from source on Mac/Linux — clone the repo and run `python launcher.py`.

**Q: Why don't the party features work?**
A: Box⇄party features require the in-game **Porta-PC**.

---

## Support

For issues, questions, or feature requests, visit the [GitHub repository](https://github.com/Zero-Hex/Poke-Bank-Unbound).

---

**Version:** 3.0
**Last Updated:** 2026-06-19

*UnboundBank is not affiliated with Nintendo, The Pokémon Company, or Pokémon Unbound. This is a fan-made tool.*
