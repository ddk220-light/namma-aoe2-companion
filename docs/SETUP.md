# NammaPUBobot Windows Companion — Setup Guide

The Windows Companion is an optional, semi-transparent overlay for **Steam Age of Empires II: Definitive Edition**. It listens to NammaPUBobot, auto-launches your game into the match lobby, handles the lobby passcode, hides itself while you're playing, and updates automatically.

---

## 1. Pair your account in Discord
1. Run `/link_pc` in any bot channel.
2. Only **you** can see the reply. It gives you:
   - A **6-character pairing code** (valid for 10 minutes).
   - The download link for `Setup.exe`.

## 2. Install the app (Windows 10/11, Steam AoE2: DE)
1. Download and run `NammaCompanion-win-Setup.exe` from GitHub Releases.
   - It installs per-user into `%LocalAppData%` — **no admin prompt required**.
2. **Windows SmartScreen notice (first install only):**
   - Because the installer is not code-signed yet, Windows may show *"Windows protected your PC"*.
   - Click **More info → Run anyway**.
   - Future auto-updates happen quietly in the background and will **not** show this warning.

## 3. Link your PC & set Display Mode
1. Paste your 6-character code from `/link_pc` into the first-run window and click **Pair PC**.
   - *(The bot server URL fills automatically once `companion.json` is configured.)*
2. Open **AoE2: DE → Options → Graphics** and set Display Mode to **Full Desktop / Borderless** (not Exclusive Fullscreen).
   - This lets the semi-transparent overlay appear over menus and hide cleanly during gameplay.

## 4. Using the Overlay
- **Collapsed:** A small semi-transparent status badge in your chosen corner. Clicks pass straight through to the game.
- **Hover / Click:** Move your mouse over the badge and click `⚙` to open settings:
  - **Allow me to be host** (used for Phase 2 auto-hosting)
  - **Auto-launch & join lobby**
  - **Password mode:** *Copy to clipboard* (recommended) or *Auto-type (experimental)*
  - **Favorite color** (1–8)
  - **Corner & Opacity**
  - **Attach AoE2-only error screenshots** (captures only the AoE2 game area when AoE2 is focused; never captures your taskbar, browser tabs, or other apps)
- **Auto-hide:** The overlay hides automatically while a match is in progress (detected via the bot and your active `.aoe2record` file) and comes back at the score screen / menus.
- **If you're already in a game:** When a Namma match pops while you're mid-match, the app asks with a confirmation pop-up before launching.

## 5. Troubleshooting & Commands
- `/companion_status` — Shows your linked PCs, app version, and online status.
- `/unlink_pc` — Immediately revokes all linked PCs.
- **Send logs:** Click `Send logs` in the overlay (or right-click the system tray icon → *Send Diagnostics*) to upload recent logs for debugging.
- Local logs live at `%APPDATA%\NammaCompanion\logs\companion.log`.
