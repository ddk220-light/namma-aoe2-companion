# Namma AoE2 Companion

Optional, semi-transparent Windows overlay & auto-launcher for **Steam Age of Empires II: Definitive Edition**, built to pair with **NammaPUBobot**.

## Download
Grab `NammaCompanion-win-Setup.exe` from the [Latest Release](https://github.com/ddk220-light/namma-aoe2-companion/releases/latest).

> **Windows SmartScreen note:** On the first install only, Windows may show *"Windows protected your PC"*. Click **More info → Run anyway**. Future auto-updates will not show this warning.

## Setup
See [docs/SETUP.md](docs/SETUP.md) (or run `/link_pc` in Discord for a pairing code and step-by-step instructions).

## Releasing a new version
```bash
git tag v0.1.1
git push origin v0.1.1
```
GitHub Actions builds the Windows installer and publishes it automatically. Installed apps auto-update on launch and every 30 minutes while idle.
