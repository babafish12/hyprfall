# Security

Hyprfall hears you, sees your screen and controls your real mouse and keyboard. Treat it like any program with those powers.

## Reporting a vulnerability

Please report privately: on GitHub, open the **Security** tab of this repository and choose **Report a vulnerability**. Do not open a public issue. If the problem is in code that comes from [Freefall](https://github.com/walidboulanouar/freefall), report it there too.

## `hyprfall talk` (Linux, Hyprland)

- **It acts at once.** There is no dry run in this mode. Esc, "stop" or a tap on the key ends a request, and your own mouse and keyboard always come first.
- **What asks first:** paying and ordering always, by default. Other risky steps (signing in, sending, deleting, closing, commands in a terminal, shutting down) ask unless your own words asked for them. Each kind has a setting, and "never ask" is one of the choices.
- **The gate judges a click by the name Claude gives it.** Hyprland offers no list of the buttons on the screen. A page made to trick the model can get a wrong name past the gate. This is a real limit, not a theoretical one: watch what it does on pages you do not trust.
- **Claude Code has no tools here.** No shell, no files, no MCP servers, no hooks. It can only write command lines, and Hyprfall runs those through the gate. But it can type, also into a terminal that is open.
- **Always refused in typed text,** whatever you asked for and however the settings stand:
  - deleting the whole disk, a home folder, a system folder such as `/etc` or `/usr`, or everything in one: `rm -r -f ~`, `rm --recursive /`, `rm ~/*`, `find ~ -delete`, `find / -exec rm {} +`, `cd ~ && rm -r *`, also behind `env` or `sh -c`.
  - running what was just downloaded: `curl … | sh`, `bash <(curl …)`, `sh -c "$(curl …)"`, `curl -o a.sh …; bash a.sh`.
  - every `sudo` and every `rm -rf`, also of a folder with a name, `mkfs` and `dd if=`.

  `rm -r build`, `rm -r ~/Downloads/old`, `find . -name "*.pyc" -delete` and a download that is only saved are not refused. Whether they ask is up to your settings.
- **That is a check of the text, not a sandbox.** It reads what is typed and does not know what a shell makes of it. It misses, for example, a path in a variable (`x=~; rm -r $x`), `rm -r *` in a terminal that already stands in your home folder, a download that is run on a later line, a script in a file, and other programs that delete. Do not leave it alone with a terminal and files you cannot lose, and keep a backup.
- **Freefall itself refuses more.** Hyprfall is built on Freefall 0.3.2 and has taken over only its later rule for downloads. Freefall also refuses every `rm -r`, turning the computer off by a command, `chmod -R` and `chown -R` of the whole disk or a home folder, `dd` onto a device, running decoded text, sending an SSH key over the network, and more hidden spellings.
- **Leave `hyprfall serve` on this computer.** With `--host` it listens to other computers without asking them for a token; Freefall's newer version does not allow that. `hyprfall talk` does not use it.
- **What leaves the computer** is in the [README](README.md#privacy).

The rest of this page is Freefall's own, about the code the two share: `hyprfall run`, `serve` and `mcp`.

## What the project guarantees

- **Dry run first.** The command line injects nothing unless you pass `--live` and confirm at the prompt.
- **Kill switch.** Esc twice within 1 s stops the run and releases held keys. Real mouse or keyboard input pauses the agent. `--live` refuses to start if it cannot listen for that.
- **Confirmation for irreversible actions.** Sending a message or email, deleting, purchases and payments, and entering credentials ask first (the user can turn these off; quitting an app or closing a window or tab still asks).
- **No remote telemetry.** Timing logs are local JSONL files under `runs/`. Nothing is sent anywhere except the model and decision providers you configure.
- **No keys on disk.** Keys are read from environment variables at call time. Config files only name the variable. Logs record variable names, never values. Provider error messages are reduced to the error text.
- **Pinned dependencies.** Exact versions in `pyproject.toml`.

## What you should know

- Screenshots of your screen are sent to the model provider you choose, and to the decision provider for risk and verification checks. Use a local server (`ollama:`, `lmstudio:`) if that is not acceptable.
- `runs/*.jsonl` contains the prompts and model output. Typed text (a password, a card number, any value Freefall types) is never written to it, nor to `tasks.sqlite` or `brain.log`: only its length and a kind, such as `[typed 12 chars: password]`. Your requests are kept as you wrote them (a task runs again from its title), so a password you put in a request stays in it. Keep the logs private all the same.
- Password manager desktop apps: on Hyprland their windows are painted black in every screenshot: 1Password, Bitwarden, KeePassXC, KeePass, Dashlane, LastPass, Proton Pass, Passwords and Keys and KDE Wallet. Browser extension popups and web vaults are not covered, and neither is the `mss` capture that `hyprfall run` can use elsewhere. `--exclude-app` adds more apps.
