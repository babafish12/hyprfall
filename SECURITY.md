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

The rest of this page is Freefall's own, about the code the two share and the Mac and Windows apps.

## What the project guarantees

- **Disclosure first.** The app streams the whole screen to the model you pick by default and says so on one screen, accepted once, before any frame is sent; the menu bar shows what is sent and to whom while it runs. Private mode sends one app only. The command line injects nothing unless you pass `--live` and confirm at the prompt.
- **Kill switch.** Esc twice within 1 s stops the run and releases held keys. Real mouse or keyboard input pauses the agent. `--live` refuses to start if the listen-only input tap cannot be installed.
- **Confirmation for irreversible actions.** Sending a message or email, deleting, purchases and payments, and entering credentials ask first (the user can turn these off; quitting an app or closing a window or tab still asks). See the Safety section of the README.
- **Passwords stay out.** Password and secure text field values are never read or sent. On macOS the app also blacks out password fields in every frame before it is encoded. The focused password field is always covered, wherever it is: on the whole screen the focused application's focus is checked (so a prompt in another app's panel counts), in Private mode the shared app's. When the app cannot tell whether the focused element is a password field, cannot read its bounds, or does not have Accessibility access, it sends no frame. Other password fields of the front app (or the shared app) are hidden on a best-effort basis, from a scan refreshed at most every half second. Chrome and other Chromium browsers are asked to expose their page content to Accessibility. When a browser reports the page as the focused element, the app asks the page for its focused element and then for the element at the caret. No frame is sent when the page shows no content to Accessibility, when a read fails, or when neither answers and a check of that page has not yet found it free of password fields. While a session runs, these browsers build accessibility trees, which costs them some CPU and memory. This browser path has not yet been checked on a real Mac, so for now treat password fields in Chrome and other Chromium browsers as best effort. While frames are held for more than about 2 s, the app says why and the agent pauses instead of acting on an old screenshot; if the hold lasts, the run stops and names the cause. Fields an app does not report to Accessibility, custom controls, and the Python-only capture of `freefall run` are not covered.
- **No remote telemetry.** Timing logs are local JSONL files under `runs/`. Nothing is sent anywhere except the model and decision providers you configure.
- **No keys on disk.** Keys are read from environment variables at call time. Config files only name the variable. Logs record variable names, never values. Provider error messages are reduced to the error text.
- **Pinned dependencies.** Exact versions in `pyproject.toml`.

## What you should know

- Screenshots of your screen are sent to the model provider you choose, and to the decision provider for risk and verification checks. Use a local server (`ollama:`, `lmstudio:`) if that is not acceptable.
- `runs/*.jsonl` contains the prompts and model output. Typed text (a password, a card number, any value Freefall types) is never written to it, nor to `tasks.sqlite`, `brain.log` or the app's `history.json`: only its length and a kind, such as `[typed 12 chars: password]`. Your requests are kept as you wrote them (a task runs again from its title), so a password you put in a request stays in it. Keep the logs private all the same.
- Password manager desktop apps: the Mac app and the Windows and Linux (X11) clients black out the visible part of their windows in every frame they send, by default: 1Password, Bitwarden, KeePassXC, KeePass, Dashlane, LastPass, Proton Pass and the system's password windows (Keychain Access and Passwords on macOS, Credential Manager on Windows, Passwords and Keys and KDE Wallet on Linux). To turn it off, clear Settings > Privacy > Hide password managers in the Mac app, or pass `--show-password-managers` to the Windows and Linux clients. Browser extension popups and web vaults are not covered, and neither is Linux Wayland. The command line (`freefall run`) on macOS leaves the same apps out of its ScreenCaptureKit capture; its `mss` fallback does not, and `--exclude-app <bundle id>` adds more apps.
- Command line: grant Screen Recording, Accessibility and Input Monitoring only to the terminal you run it from. Mac app: grant Screen Recording, Accessibility and Microphone to Freefall itself (Input Monitoring only if macOS asks), not to a terminal.
