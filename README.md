<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/freefall-logo-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/freefall-logo-light.png">
    <img src="assets/freefall-logo-light.png" alt="Freefall" width="320">
  </picture>
</h1>

<p align="center">
  <a href="https://github.com/walidboulanouar/freefall/actions/workflows/ci.yml"><img src="https://github.com/walidboulanouar/freefall/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/macOS-14%2B-black?logo=apple" alt="macOS 14 or later">
  <img src="https://img.shields.io/badge/Windows-preview-0078D4" alt="Windows preview">
  <img src="https://img.shields.io/badge/Linux-preview-555555" alt="Linux preview">
</p>

<p align="center"><b>The #1 open-source alternative to OpenAI Skydive. Talk, it clicks.</b></p>

<p align="center">
  <img src="assets/freefall-hook-talk-small.gif" alt="Freefall in motion: you say what you want, and the Freefall companion flies to the right spot on screen and does it." width="420">
</p>

Freefall is a voice and screen agent for Mac, Windows and Linux (Windows and Linux in preview) that works with any model: OpenAI, Anthropic, Google Gemini, OpenRouter or a model running on your own machine. It streams your screen and your voice, starts acting while you are still talking, and hands quick judgments to a fast decision model so the big model only plans.

## Install

> **Security:** the only official downloads are the release assets at [https://github.com/walidboulanouar/freefall/releases](https://github.com/walidboulanouar/freefall/releases) and the one-line installer from [https://walidboulanouar.github.io/freefall](https://walidboulanouar.github.io/freefall/) (the `install.sh` command below) or [freefall.run](https://freefall.run). Check each download against the release's `SHA256SUMS` before you install it. Copies of this README elsewhere may point to other files: report a look-alike repo or site in [an issue](https://github.com/walidboulanouar/freefall/issues).

Version 0.3.0 (17 Dec 2026) ships for Mac, Windows and Linux. Mac: macOS 14 or later on Apple silicon; Intel Macs are not supported ([see below](#intel-mac)). Windows and Linux are in preview: a Windows MSI (not signed yet) and a Linux AppImage are on the [releases page](https://github.com/walidboulanouar/freefall/releases/latest).

<p>
  <a href="https://github.com/walidboulanouar/freefall/releases/latest/download/Freefall-macOS.dmg"><img src="https://img.shields.io/badge/Download-Freefall%20for%20macOS-black?style=for-the-badge&logo=apple" alt="Download Freefall for macOS (DMG)"></a>
</p>

<p align="center">
  <sub>Special thanks to</sub><br>
  <a href="https://looot.ai/?utm_source=freefall&utm_medium=readme&utm_campaign=sponsor&utm_content=readme-top">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="assets/sponsors/looot-banner-dark.png">
      <source media="(prefers-color-scheme: light)" srcset="assets/sponsors/looot-banner-light.png">
      <img src="assets/sponsors/looot-banner-light.png" width="640" alt="looot: Give your agent a wallet. 4,500+ APIs to spend it on. Start with $2 free.">
    </picture>
  </a><br>
  <a href="https://github.com/loootai/looot">Star looot on GitHub</a>
</p>

One line in Terminal (checks the SHA-256 before it installs anything, no sudo):

```bash
curl -fsSL https://walidboulanouar.github.io/freefall/install.sh | sh
```

Homebrew is not published yet. Use the one-line installer or the DMG above.

From source (needs the Command Line Tools, `xcode-select --install`, no Xcode, and Python 3.11+ or [uv](https://docs.astral.sh/uv/)):

```bash
git clone https://github.com/walidboulanouar/freefall && cd freefall
make app                      # Python brain in .venv + Freefall.app, one command
open app/build/Freefall.app
```

**First open of the DMG.** Freefall is not signed with an Apple Developer ID yet, so macOS blocks the first open:

1. Drag Freefall to Applications and open it once. macOS says it cannot check it.
2. Open System Settings > Privacy & Security and click **Open Anyway** (on macOS 14 you can instead right-click the app and choose **Open**).

Once is enough. The one-line installer skips this step: it checks the download against the release's `SHA256SUMS` first and only then clears the quarantine flag on Freefall.app.

The app starts its own brain. Before you pick anything, **See it work first** on the first page runs "scroll down" as a dry run: no model, no key, no permission; nothing is captured and nothing leaves your Mac. Onboarding then asks for three permissions, lets you pick a model and paste its key (saved in your login Keychain), tells you plainly what it will send and to whom (see [What leaves your computer](#what-leaves-your-computer)), then runs a **dry run**: Freefall plans steps on your real screen and shows where it would act, and clicks nothing. No key yet? Pick **Demo**, a scripted model that needs no key and no network.

### Install with an AI agent

You can ask an AI coding agent to install Freefall. The agent can download and build it; only you can grant macOS permissions, and they must go to **Freefall**, not to the agent's terminal or editor. A permission granted to Terminal, iTerm, Ghostty, Cursor or VS Code does nothing for Freefall.app.

Steps for the agent:

```bash
curl -fsSL https://walidboulanouar.github.io/freefall/install.sh | sh      # checks the SHA-256, installs Freefall.app, opens it
# or, from source:
git clone https://github.com/walidboulanouar/freefall && cd freefall && make app && open app/build/Freefall.app
```

Steps for you, in the Freefall window that opens:

1. Pick a model and paste its key, or pick **Demo** (no key) or **Local** (Ollama on this Mac).
2. Read what is sent and to whom, and accept.
3. Turn on **Freefall** under System Settings > Privacy & Security > Screen & System Audio Recording, then Accessibility (on macOS 27.3 and later this page is called System & App Protection Override), then Microphone. After Screen Recording, choose **Quit & Reopen**.
4. Hold the talk shortcut (⌃Space by default) and speak, or click the menu bar icon and type.

Then the agent checks what Freefall.app itself is missing:

```bash
cat ~/Library/Application\ Support/Freefall/readiness.json   # an empty problems list when ready
make doctor                                                  # source checkout only
```

The app writes `readiness.json` when it opens and on every request (permissions, whether the model key is saved, the talk shortcut; never a key or your text). In `make doctor`, the section **Freefall.app's own permissions** is the one that counts; the permissions at the top belong to the terminal and matter only for `freefall run` there. If a request does nothing, the answer card names the missing permission and where to turn it on.

**Linux x86_64 preview.** The one-line installer puts the AppImage in `~/.local/bin/freefall`. Running it without arguments checks the connection and exits. For a downloaded AppImage, run `chmod +x Freefall-linux-x86_64.AppImage` and replace `freefall` below with `./Freefall-linux-x86_64.AppImage`.

To try the offline demo with a simulated screen, use two terminals. Start with no other Freefall brain running.

1. Run `freefall brain --provider fake:demo --decider local` in the first terminal. Wait for `brain listening` and check that it says `provider=fake:demo`.
2. Run `freefall client --fake --mode dry-run --text hi` in the second. Look for `ok=true` and a dry-run message. The `--fake` flag simulates the desktop. The first command selects the offline model.
3. Press Ctrl+C in the first terminal to stop the brain.

**Python CLI.** With the Python CLI installed, run `freefall run --provider fake:demo --decider local --text hi`. If the demo's usual click falls outside the screenshot, it uses the center instead.

Terminal only, no app:

```bash
make demo                     # scripted dry run, no key needed
make doctor                   # what is missing, and how to fix it, in plain words
```

To test provider access, run `freefall doctor --ping`. This sends a short text request to each
supported provider with a key and may incur charges. It uses your configured model for a matching
text provider and defaults for the others. To test just one model, use
`freefall doctor --ping --ping-spec gemini:YOUR_MODEL_ID`. A ping that returns no text within
20 tokens is inconclusive about model access and appears as a failed check.

## How it works

<p align="center">
  <img src="assets/freefall-feature-how-it-works.png" alt="How Freefall works: the screen stream and voice feed a planner model that writes one command per line, a fast decision model answers quick questions, each line passes a safety gate and goes to the executor on your Mac, and fresh frames flow back. Esc twice stops everything; touching the mouse or keyboard pauses it.">
</p>

```mermaid
flowchart LR
    S[Screen stream<br/>change-gated, timestamped] --> P
    V[Voice<br/>partial transcripts] --> D
    D{Decision model<br/>for me? done? risky?} --> P
    P[Planner model<br/>one command per line] -->|each line as it is written| G
    D --> G
    G[Safety gate<br/>rules, risk, confirmation] --> E[Executor<br/>mouse and keyboard]
    E --> M[Your Mac]
    M -->|fresh frames| S
    U[You: Esc twice,<br/>mouse or keyboard] -.->|stop or pause| E
```

## Features

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/freefall-readme-hero-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/freefall-readme-hero-light.png">
    <img src="assets/freefall-readme-hero-light.png" alt="Talk, it clicks. A spoken request, &quot;Find Jev in Directory&quot;, and the Freefall cursor moving to the search field of a contacts app on a Mac.">
  </picture>
</p>

- **Native macOS app.** A menu-bar app with push to talk (hold the talk shortcut, ⌃Space by default), an on-screen companion that shows where it is about to act, and four input modes: Dry-run, Background (works inside another app while your pointer stays put), Drive, and Guide (explains, points and draws, never acts). See [The macOS app](#the-macos-app).
- **Spoken replies, off by default.** Answers are written on screen. Turn on Speak replies (Settings > Voice) and every reply is spoken as it arrives, on your Mac with no key and no network. An OpenAI voice is optional. The talk shortcut (⌃Space by default) or Esc stops it at once.
- **Any model.** One `vendor:model` string picks the planner: OpenAI, Anthropic, Gemini, OpenRouter, Ollama, LM Studio, vLLM or any OpenAI-compatible server. Or your ChatGPT plan, with no API key, through the Codex CLI you already signed in with. No vendor SDKs; every adapter is a thin HTTP client.
- **The best model by default.** On first launch Freefall picks the best working model from the public benchmark ([BENCHMARKS.md](BENCHMARKS.md)), one that passed every safety check, and keeps that pick. A model you choose always wins.
- **Sign in with ChatGPT (Mac).** One click runs the Codex sign-in and switches to your ChatGPT plan, with the usual disclosure first.
- **Full-duplex Live voice (opt-in).** Google's gemini-live-duplex-1 listens while it talks: talk over it and its voice and running actions stop; say "stop" and the work stops. See [Live mode](#live-mode-preview).
- **Consent before the first frame on Windows and Linux.** The client names every hosted service that gets your screen and sends nothing until you agree.
- **Continuous screen.** ScreenCaptureKit capture that only sends changed frames, downscaled and timestamped. Retina and multi-display aware. Hide any app from capture with `--exclude-app <bundle id>`.
- **Voice in.** Live microphone or a WAV file. Partial transcripts are checked while you speak, and the agent starts as soon as the request is complete.
- **Voice that stays on your Mac.** `--stt whisper-local` (Settings > Voice > "Voice stays on this Mac") turns speech into text on a local Whisper server on 127.0.0.1; other hosts, redirects and proxies are refused. See [Voice that stays on your Mac](#voice-that-stays-on-your-mac).
- **Speak your language.** `--stt-language es` (or fr, de, pt-BR, ar, hi, zh, ja, ko, ru ...) goes to speech-to-text and tells the planner how to read you; commands stay English.
- **Instant commands, no model.** "Scroll down", "next tab", "zoom in", "press cmd+t", "click", "type hello", "open Safari", and "again" or "a little more" after a scroll run in about a millisecond with no model call and no key, through the same safety gate and mode as everything else. Anything else goes to the model. See [Command grammar](#command-grammar).
- **Commands run as they stream.** The planner writes one command per line (`click`, `type`, `press`, `drag`, `scroll`, ...) and each line runs the moment it is complete.
- **Fast decision model.** Bounded questions (is this speech for me, is the step done, is this action risky, is the plan stale) go to a typed decision backend: OpenAI Decisions, structured output from any provider, TypeSafe, or an offline heuristic.
- **Realtime and computer-use models.** OpenAI Realtime, Gemini Live and Gemini Computer Use are supported providers.
- **Live mode (preview).** An always-on voice and screen session: one realtime model hears you, watches the screen and acts through tools while you talk. See [Live mode](#live-mode-preview).
- **Six clocks.** Every action logs observation, transport, inference, dispatch, app response and feedback time to local JSONL. `freefall replay` prints the table; `freefall bench` measures capture and provider latency.
- **MCP server.** `freefall mcp` lets other agents (Claude Code, Codex, Cursor) watch the screen, start tasks and send commands through the same safety gate. See [Use it from other agents](#use-it-from-other-agents-mcp).
- **Brain server.** `freefall serve` runs the planner, decision model, safety gate and task list behind a local WebSocket. The macOS app streams frames and audio to it.
- **Out of your way.** The app acts in Background mode by default and asks only before sending, deleting, paying or entering a password. Esc twice stops everything. The command line stays dry-run unless you pass `--live`. See [Safety](#safety).

## Command line

`make app` (or `make brain-only` to skip the app) puts the `freefall` command in `.venv`. To install by hand instead:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"            # add ,voice for the microphone: ".[dev,voice]"
```

For the command line only, grant Screen Recording, Accessibility and Input Monitoring to the terminal you run it from (the Mac app needs them on Freefall itself), then check your setup. `doctor` shows the terminal's permissions and Freefall.app's own, which API keys it can see (names only, never values), the selected model and whether its key is available (here, and in the app), and which models answer, then lists what to fix in plain words, with the exact System Settings page to open:

```bash
freefall doctor
```

Dry run on your real screen. It prints the commands and the OS events they would cause, and injects nothing:

```bash
export OPENROUTER_API_KEY=...       # and OPENAI_API_KEY for the decision model
freefall run --dry-run --text "search for Jev in the browser" \
  --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
```

When the dry run looks right, go live. Freefall asks you to confirm first. Press **Esc twice** within one second to stop everything; touching the mouse or keyboard pauses the agent.

```bash
freefall run --live --text "search for Jev in the browser" \
  --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
```

Talk instead of typing:

```bash
freefall run --voice --provider gemini:gemini-3.1-flash-lite           # microphone
freefall run --voice-file hello.wav --provider gemini:gemini-3.1-flash-lite
freefall run --voice-file hola.wav --stt whisper-local --stt-language es   # voice stays on this Mac (below)
freefall replay runs/                                                  # timing table of the last run
```

### Voice that stays on your Mac

`--stt whisper-local` (in the app: Settings > Voice > "Voice stays on this Mac") turns speech into text on a Whisper server on this Mac. Freefall sends the audio only to a literal loopback address (127.0.0.1 or ::1), never follows a redirect, ignores proxy settings for this call and sends no key. Live mode is refused while it is on, because Live streams the microphone to its model. The text of your request still goes to the model you picked. No model is bundled; install the server once (tested with whisper.cpp v1.9.5, commit `d1be6fde11ac6e0407606b4e42fe72d34add8037`):

```bash
git clone --depth 1 --branch v1.9.5 https://github.com/ggml-org/whisper.cpp
cmake -S whisper.cpp -B whisper.cpp/build -DCMAKE_BUILD_TYPE=Release -DWHISPER_BUILD_SERVER=ON -DWHISPER_SDL2=OFF -DWHISPER_CURL=OFF
cmake --build whisper.cpp/build -j 8 --target whisper-server
curl -L --fail -o whisper.cpp/models/ggml-base.bin \
  https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base.bin
shasum -a 256 whisper.cpp/models/ggml-base.bin   # 60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe
whisper.cpp/build/bin/whisper-server --host 127.0.0.1 --port 8178 \
  --inference-path /v1/audio/transcriptions -l auto -m whisper.cpp/models/ggml-base.bin
freefall doctor --stt whisper-local --stt-language es   # does the local server answer?
```

Use a multilingual model (not `.en`) for other languages, and `-l auto` (the server's own default is English). Another port: `FREEFALL_WHISPER_LOCAL_BASE_URL=http://127.0.0.1:PORT/v1`. `--stt-language` takes an ISO 639-1 code (`es`, `fr`, `de`, `pt-BR`, `ar`, `hi`, `zh`, `ja`, `ko`, `ru` ...).

Per-app notes are instructions the model follows in one app only. They are sent with a request only while that app is the target app or in front, never for other apps, and they never turn confirmations off. Up to 10 apps, 5 notes each; stored in `~/.freefall/app-notes.json`. In the app: Settings > Privacy > Notes for one app, which lists the apps that are running under the names your Mac gives them (so on a French Mac, Mail is Courrier). Set `app_notes = false` in the config to never send them:

```bash
freefall notes add Mail "Sign emails with 'Best, Sam'"
freefall notes                                                         # list them
freefall notes remove Mail                                             # or: freefall notes clear
```

## Talk on Linux with Hyprland

`freefall talk` gives a Hyprland desktop the whole thing: say "Freefall" and what you want, or hold a key and speak, and it happens with your real mouse and keyboard. While it works you can go on talking to it. It needs no API key. The agent is the [Claude Code](https://claude.com/claude-code) you have installed, signed in with your own plan; freefall is its ears, eyes and hands. Everything is set in a window of its own, `freefall app`.

<p align="center">
  <img src="assets/freefall-talk-linux.png" alt="The window of freefall talk on Linux. Left, the overview: ready, the microphone it hears you through, a field to write a request, and the last requests with their answers and times. Right, the voice settings: always listen for the name, the name, practising it, and how long you can go on without it." width="900">
</p>

```mermaid
flowchart LR
  voice["“Freefall, …”<br>or Super+Space held"] --> stt["Speech to text<br>on this computer"]
  aside["Anything said<br>while it works"] --> stt
  stt -- "a plain command" --> gate
  config["Your Hyprland config in short<br>and the open windows"] --> claude
  stt -- "anything else" --> claude["Your Claude Code<br>one conversation, kept open"]
  screen["Screenshot<br>password managers black"] --> claude
  claude -- "one command per line" --> gate["Safety gate<br>asks before risky steps<br>you did not ask for"]
  gate --> input["Virtual mouse and keyboard"]
  gate --> desk["Windows and workspaces<br>through Hyprland"]
  claude --> overlay["Answer and marks<br>on the screen"]
  input --> screen
```

### Set it up

You need:

- Hyprland with its Lua configuration (tested with 0.57).
- Claude Code, with `claude` signed in.
- Python 3.12 or 3.13.
- `grim`, `zenity`, `notify-send`, `pactl` and `parec` (on Arch: `grim zenity libnotify libpulse`).
- For the window: GTK 4, libadwaita and PyGObject for the system's own Python (on Arch: `gtk4 libadwaita python-gobject`).
- For the icon in the bar and the answers on the screen: [DMS](https://github.com/AvengeMedia/DankMaterialShell) (Dux Modular Shell, before that DankMaterialShell). Without it freefall works too, and uses small notes and notifications instead.
- Your user in the `input` group: that is how freefall notices that you take the mouse or press Esc.

```bash
uv tool install --python 3.13 ".[local-stt]"   # in this folder
freefall speech-model install parakeet:v3      # 670 MB, once, checked by SHA-256
freefall talk --check                          # says what is missing
freefall talk                                  # leave it running
freefall bar install                           # the icon in the bar, and answers on the screen
freefall app --install                         # adds "Freefall" to your app launcher
freefall app                                   # opens the window
```

To have it ready after every login, copy [`packaging/linux/freefall-talk.service`](packaging/linux/freefall-talk.service) to `~/.config/systemd/user/` and run `systemctl --user enable --now freefall-talk`. After that the window has a switch for it, under System. It keeps the speech model in memory, about 0.8 GB, and one waiting Claude Code, about 150 MB. If something is missing, a notification says what, and it stays off until you start it again. After anything else that ends it, it starts by itself.

After an update, run the first and the fifth of these commands again and then `systemctl --user restart freefall-talk`. The bar works with a copy of its part, and with an old one answers stay until you close them.

### Talk to it

- **Say the name and what to do, in one breath.** "Freefall, open the calendar", "Freefall, answer Anna that I'm ten minutes late", "Freefall, what does this error mean?" Turn it on under Voice, *Always listen for the name*. The icon in the bar shows that it hears you.
- **Or hold Super+Space, speak, let go.** That works with and without the name.
- **Several things at once.** "Go to the course page, log in with the saved password and open Physics" runs to the end: freefall waits for each page, looks at it and goes on.
- **Go on without the name.** For 8 seconds after an answer you can just continue: "and now the second one", "no, the other Anna". It remembers the conversation for 15 minutes, so "it" and "there" are understood. After about five screenshots Claude gets a new conversation with a short summary of the last requests, because a long one makes every answer slower.
- **Talk to it while it works,** with the name or without: "the later train is fine too", "and send it to Anna as well". It finishes the step it is on, looks at the screen again with your words, and then carries on, corrects itself or does more. The icon shows that it hears you, and for a moment that your words have arrived.
- **Hold it back:** begin with "no", "wait" or "wrong", forbid it ("don't send that"), or say the name. Then nothing more is clicked until you have finished speaking, or for 8 seconds at most if you did not say the name. Something that sends, deletes or pays also waits for up to 2 seconds while you are still speaking, whatever you say.
- **"Wait a moment"** keeps the request open: it does nothing until you say "okay" or "go on".
- **Stop:** say "stop" (with or without the name), press Esc, or tap Super+Space. What you want instead can follow at once.
- **Let it wait.** "Install the updates and tell me when they are done": it looks at the screen again when something has changed there, after a minute at the latest. Meanwhile you can use the computer, or lock the screen. While you work in another window, it goes by the title of the one it waits for and leaves yours in front. That waiting does not count against the time limit. After 15 minutes of it, or earlier if nothing moves any more, it stops and says so.
- **Start over:** "forget everything" ends the conversation, and the next request knows nothing of it. While it works, say the name with it.
- **Your mouse and keyboard win.** When you use them, freefall waits until your hands are still, looks again and goes on. It can also stop instead: *When I use the mouse or keyboard*, under Behaviour.
- **Plain commands run at once,** without Claude: "open Firefox", "close Firefox", "go to workspace 3", "full screen", "scroll down", "new tab", "go back", "undo", "louder", "sound off", "next song", "open YouTube" (also Google, Gmail, Google Maps, GitHub, Wikipedia, ChatGPT, Netflix and Reddit, unless there is an app of that name).
- **Write instead of speaking:** tap Super+Space while nothing runs, and a field opens on the screen. It is the same conversation, so you can speak, then write, then speak. The overview of the window has a field too, and `freefall talk --once "what is on the screen?"` does one request in a terminal and prints each step.

Words with the name, with the key held or typed are surely meant for freefall. Without the name, Claude works out from the words and the screen whether they were. What was meant for somebody else changes nothing, and neither does a plain "okay" or "thanks", unless it is waiting. Where people talk all the time, or a film runs, only "stop" still interrupts it without the name. Everything else waits for its next look at the screen, and more than 15 seconds of talk without a pause are dropped: say the name there.

It understands 25 European languages and answers in yours. Its own notes and questions are in German or English.

### The icon in the bar

`freefall bar install` puts it into the bar of DMS, on every monitor that shows the bar. Each state has its own shape as well as its own colour:

| State | What it means |
|---|---|
| Microphone | Ready. It listens for its name. |
| Keyboard | Ready, but it hears you only while you hold the key. |
| Moving bars | It hears you right now, also while it works. |
| Thinking, working | It understood you and is at it. |
| Check mark | What you said while it works has arrived. It goes back to *working* after a moment. |
| Question | It needs a yes or no. |
| Crossed-out microphone | You muted it. |
| Crossed-out ear, or a phone | It cannot hear: the microphone is gone or silent, or a call is running. |
| Warning | Something is missing, such as Claude Code or the speech model. Click for the reason. |
| Off | freefall is not running. |

A click mutes it, or starts it when it is off; while it works or has a problem, a click shows what is going on. A right click opens the settings. The icon follows freefall without polling, and turns to *off* by itself if freefall crashes. Muting survives a restart.

Before it changes the settings of DMS, the command keeps a copy of them. It adds one entry and leaves the rest of the file as it was. `freefall bar remove` takes the entry out again, `freefall bar status` says how things are.

### Answers on the screen

Ask about what you see, and the answer appears on the monitor you work on, with headings, lists and code if it needs them. "Show me where I change my password" draws a circle, a box, an arrow or a note at the right place.

The text never takes the keyboard away from your app, and clicks go through everything but the card itself. It grows while Claude writes it, and a long answer scrolls. It is hidden for the moment a screenshot is taken, so Claude never sees its own answers.

Once the request is over, an answer goes by itself when there was time to read it: after 10 seconds if it is short, after 28 if it has 50 words, after 2 minutes at the latest, and not before 20 seconds if something is drawn. Move the pointer onto the card, and it stays as long as the pointer is there. The field you write in goes 8 seconds after you last needed it. *How long an answer stays*, under Screen, makes all that two and a half times as long, or leaves everything until you close it. You can close it earlier: with a click on the cross, with Esc or, while nothing runs, by saying "hide that". Esc also ends a request that is running. The next request replaces it.

`freefall app` has a demonstration under Screen that shows all of this without looking at your screen or using your microphone.

### Windows and workspaces

freefall talks to Hyprland directly for these, so no key is pressed and nothing depends on which window is in front:

- "Close Spotify", "close this window", "close everything on workspace 3". Windows are closed the way their own button does it, so an app can still ask whether to save. It is ended by force only if you say so.
- "Go to workspace 3", "send this to workspace 2", "bring the files here", "switch to Firefox".
- "Full screen", "make it wider", "let it float", "put it on the left", "minimise it", "go to the other monitor".
- "Lock the screen", "log out", "shut down": only when you said just that, with the name.

Claude also knows your Hyprland configuration in short: your keys, workspaces, window rules and monitors, and which windows are open. It is read from the running Hyprland and renewed when you change the configuration, so "do what Super+E does" and "which key closes a window?" work without a look at the screen. freefall never closes itself or the bar.

### When it asks

A step you asked for just runs. Who says "and log in" is not asked whether to click *Log in*. A risky step you did not mention, such as a *Delete* on the way to something else, comes up as a question; "No" is preselected, and no answer within a minute is a no. You can answer by voice.

For each kind of step there is a setting: signing in, sending and posting, deleting, paying and ordering, closing windows and tabs, commands in a terminal, locking and shutting down, and everything else that looks risky.

| Value | What it means |
|---|---|
| `"unless_said"` | Ask only if your own words did not ask for it. The default, except for paying. What is written on a page never counts as your words, and what is said without the name while it works only once Claude has taken it as meant for it. What you forbid afterwards ("but don't delete anything") makes it ask again. |
| `"always"` | Ask every time. The default for paying and ordering. |
| `"never"` | Never ask. |

### How fast it is

| What you say | First step | Done |
|---|---:|---:|
| "Scroll down", "open Firefox" | 0.2 s | 0.2 s |
| "Go to workspace 3", "close Firefox" | under 0.1 s | under 0.1 s |
| "Click Save" | 0.7 to 0.9 s | about 2 s |
| "When is the first assignment due?", answered from the screen | | 1.2 to 1.9 s |
| "Go to the course page, log in with the saved password and open Physics": five pages, each 0.6 s slow | 1.2 s | 13 s |

Counted from the end of the sentence: `talk_pause_ms` of silence, or the key let go. A few runs each on 27 December 2026, with Claude Sonnet 5.6 at low effort, a 3840×1200 monitor and a 16-core laptop; not a benchmark. What makes it quick: your words go to Claude at the first short pause, while nothing runs until the sentence is over; the screenshot is taken before the last word is text; one Claude Code stays ready; each line it writes runs before the next one exists; and a conversation is replaced before it gets long. Nearly all of the rest is the time until Claude begins to answer. In 12 requests side by side on the same day, Opus 5.6 at low effort began 0.6 to 1.1 seconds earlier than Sonnet 5.6. By the list prices it costs twice as much, so it uses up a plan faster.

### Settings

All of them are in the window, and in `~/.config/freefall/config.toml`. A change in the window replaces that one line and applies at once.

| Setting | Default | What it does |
|---|---|---|
| `talk_always_listen` | `false` | Listen for the name all the time. The microphone stays on. |
| `talk_name` | `"Freefall"` | What you call it. |
| `talk_name_variants` | `[]` | How speech to text writes the name when it mishears you. *Practise the name* in the window fills this in. |
| `talk_followup_s` | `8.0` | Seconds after an answer in which you can go on without the name. `0` turns it off. |
| `talk_interject` | `true` | While a request runs, everything said near the microphone goes to Claude, also without the name, so that you can add to it or correct it. `false`: only with the name or the key, or within 4 seconds after your own words. "Stop" works either way. |
| `talk_pause_ms` | `700` | Silence that ends a sentence. Shorter is quicker, longer leaves time to think. |
| `talk_in_calls` | `false` | Listen for the name also while another program records, such as a video call. While a request runs, what is said in the call then goes to Claude as well, unless `talk_interject` is off. |
| `talk_hotkey` | `"SUPER + SPACE"` | The key to hold, written as in Hyprland; `""` for none. It is bound while freefall runs; your `hyprland.lua` is not touched. A combination you already use is refused. |
| `talk_microphone` | `""` | The input device, as `pactl list sources short` calls it. Empty: the system's default, but no Bluetooth headset if there is another one, because music in a headset sounds like a phone call for as long as its microphone is on. |
| `stt` | `parakeet:v3` | On-device model: `parakeet:v3` (25 European languages), `canary:180m-flash`, `whisper:small` or `whisper:turbo`. The window downloads one you pick. A cloud service named here is not used for `talk`. |
| `stt_language` | `""` | `"de"` for German messages and questions, `"en"` for English. Empty: your desktop's language. |
| `talk_ask_signin`, `_send`, `_delete`, `_close`, `_terminal`, `_system`, `_other` | `"unless_said"` | [When it asks](#when-it-asks). |
| `talk_ask_pay` | `"always"` | The same for paying and ordering. |
| `talk_takeover` | `"pause"` | When you use the mouse or keyboard: `"pause"` waits and goes on, `"stop"` ends the request. |
| `talk_quick` | `true` | Plain commands without Claude. |
| `talk_max_seconds` | `300` | A request ends after this time. Waiting for your answer does not count, and neither does waiting for something slow, such as an installation: that may take 15 minutes in one request. When you add something, both start anew. `0`: no limit but the 15 minutes. |
| `talk_model` | `"claude-sonnet-5-6"` | The model Claude Code uses. |
| `talk_effort` | `"low"` | Its reasoning effort. More is slower and uses more of your plan. |
| `talk_memory_minutes` | `15` | How long "it" and "there" mean what came before. |
| `talk_instructions` | `""` | What Claude should know about you: your usual pages and apps, how you like things. |
| `display` | `0` | The monitor it looks at. `0`: the one under the pointer, and wherever a window it opened shows up. |
| `max_edge` | `1280` | How many pixels wide the screenshot of a monitor 1920 wide is. A wider monitor gets a wider one (3840×1200: about 2040), so that small print stays readable. |
| `exclude_bundle_ids` | `[]` | Window classes to black out in screenshots, on top of the password managers. |
| `talk_early` | `true` | Harmless first steps, such as opening an app, run while you are still speaking. |
| `talk_review_s` | `0` | Seconds to wait before something is sent, posted or deleted without a question. Esc, "stop" or your hand on the mouse still prevents it. `0` does not wait. |
| `talk_desk_knowledge` | `true` | Claude gets your Hyprland config along: keys, workspaces, window rules. |
| `talk_overlay` | `true` | Answers and drawings on the screen. Needs the icon in the bar (`freefall bar install`). |
| `talk_answers_stay` | `"reading"` | How long they stay once the request is over: `"reading"` as long as it takes to read them, `"longer"` two and a half times that and at least 30 seconds, `"until_closed"` until you close them. |
| `talk_text_color`, `talk_text_background` | `""` | Colours of that text, as `"#rrggbb"`. Empty: those of the desktop's theme. |
| `talk_mouse_speed` | `"instant"` | `"instant"` jumps, `"fast"` glides in about 0.12 s, `"natural"` in about 0.35 s; a longer way takes longer. |
| `talk_notes` | `true` | Small notes at the top right, where the bar or the answers on the screen are missing. |
| `talk_messages` | `"all"` | Answers as notifications when they are not on the screen: `"all"`, `"problems"` or `"none"`. |

### What it does with your data

- **Speech** becomes text on this computer. The sound is never sent, and neither the sound nor the text is written to disk.
- **While it listens for its name** the microphone stays on, and your desktop shows it as in use. The beginning of whatever is said nearby, about 1.6 seconds, or twice that if it sounds a little like the name, becomes text on this computer. If it does not start with the name, it is dropped there and then.
- **What follows the name** goes to Anthropic as text, through your Claude Code. So does what you say while you hold the key.
- **For 8 seconds after an answer** you can go on without the name, so what is said then goes to Anthropic too. `talk_followup_s = 0` turns that off.
- **While a request runs,** everything said near the microphone becomes text here and goes to Anthropic, also without the name and whoever says it, a film included. Not sent are only "stop", a plain "okay" or "thanks" while it is not waiting and, where people talk all the time, more than 15 seconds of talk without a pause. `talk_interject = false` turns that off. Then only two things still go there without the name: what is said in the 4 seconds after your own words, which `talk_followup_s = 0` turns off too, and what is said while freefall waits for your answer to a question.
- **Claude is told to ignore** what was not meant for it, but by then it has been sent.
- **Screenshots** of the monitor it works on go to Anthropic too, a few per request, more when it waits for something slow, and count towards your plan. To save time, one may be taken at a pause while somebody speaks nearby. It stays in memory and is dropped if the words were not for freefall.
- **Your Hyprland configuration in short, and the titles of your open windows,** go to Anthropic with your requests. Windows of password managers and those in `exclude_bundle_ids` are left out, and commands that contain a password or token are not sent. `talk_desk_knowledge = false` keeps the configuration here.
- **Password managers and password prompts** are painted black, by the class of their window. A password shown in a browser or a terminal is not recognised, so do not use it with one on screen.
- **A muted microphone** is switched on when it starts to listen for the name. Mute it later and it stays muted, and so does freefall. With the key alone it is on only while the key is held, also if freefall crashes. While another program records, freefall does not listen for its name, and it never switches on a microphone you muted for a call.
- **Your keyboard** is read only while the key is held or a request runs. Which key you press is not looked at, apart from Esc and Return.
- **The last requests** in the window, with every step, are in memory only. They are gone after a restart, or when you clear them there or say "forget everything". An answer that comes as a notification may stay in your desktop's own list of notifications.
- **The log** (`journalctl --user -u freefall-talk`) has counts, times and problems, never your words.
- **Claude Code** runs without any tools: no shell, no files, none of your hooks, plugins, memory or MCP servers, and no session is saved. All it can do is write lines such as `click 120 300 | Log in`, and freefall runs those.

### Limits

- On Linux there is no list of the buttons on screen, so Claude names what it clicks, and the safety gate judges by that name. A page that tricks Claude into a wrong name could get around a question. Keep an eye on it, and press Esc if it goes wrong.
- "Freefall" is understood well. Other names may be written in odd ways: practise yours in the window.
- The microphone of a closed laptop sits next to the fan. freefall tells your voice from that noise and from typing, at any level, but a voice no louder than the fan is misheard about one time in three. Loud music or a film in the room can hide the name too. Open the lid, or pick another input device.
- What is said without the name while it works can be taken wrongly, both ways: a word to somebody else as meant for freefall, or a remark to freefall as meant for somebody else. The name makes it certain.
- Every look at the screen is one question to Claude, about a second. Products with a model that watches live video react faster within a page.
- The icon and the answers on the screen need DMS. Other bars, such as Waybar, are not supported yet.
- Hyprland only. Sway and KDE do not offer everything it needs. Emoji cannot be typed.

## Live mode (preview)

Live mode keeps one realtime multimodal model connected: it hears you continuously, sees the screen as it changes (about one frame per second while you talk, fewer when idle) and acts through tool calls while you are still speaking. It is separate from the `--live` flag, which only turns off dry-run.

- **Tools.** `act` runs command lines, `find` resolves a described target from the target app's accessibility tree first and falls back to a grounding model, `check` asks the decision model whether something is done, `say` shows text in the speech bubble, and `task` hands longer multi-step work to the regular planner.
- **Same safety.** Every action goes through the same gate as the rest of Freefall: confirmation for sends, deletes, payments and credentials, the Dry-run, Background and Drive modes, and Esc twice. Raw coordinates are only accepted near something `find` returned.
- **Privacy.** Live streams your voice and the whole screen to the Live model while it is on. In Private mode only the app you pick is captured and read: accessibility lookups read that app only and anything outside its windows is masked out of the frames. Password field values are never read in either mode.
- **Providers.** `live_provider` in `freefall.toml`: `gemini-live:<model>` (default) or `openai-realtime:<model>`. `qwen:<model>` (Qwen Omni realtime) is experimental and untested: the CLI can use it, the app never offers it. `fake:fixture` runs offline for tests.

Turn it on with **Live** in the app's popover, or headless with `app/build/freefall-client connect --target-app FixtureApp --mode background --live`. The headless client sends no microphone audio: Live sees the screen but does not hear you, so it is for tests and benchmarks, and its optional overlay never shows Listening. To talk to Live, use the app. `freefall bench live` compares Live mode with the planner loop on `FixtureApp`. It reports the runs, success rate, and median and p95 latencies. For the first action it also splits the time into capture to model response, model response to input posted, and posted to result back. Add `--clients headless,overlay` to run the same requests with the companion overlay the app shows. Every run, failures included, goes to `results.json`.

Live mode is a preview. Results with real models are still being measured, and the OpenAI Realtime backend has not been run against the live API yet.

## The macOS app

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/freefall-app-popover-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/freefall-app-popover-light.png">
    <img src="assets/freefall-app-popover-light.png" alt="The Freefall menu-bar popover: a field to ask Freefall to do something with a Control-Space hint, the Dry-run, Background and Drive mode switch, and a running task, Search for Jev, with its finished steps, a Press Search step waiting 3 seconds, and a Stop button." width="360">
  </picture>
  <img src="assets/freefall-app-onboarding-light.png" alt="Freefall onboarding, step 4 of 6: Pick a model, with a provider menu, the model name, a field to paste the key into the Keychain, and a link to use the Demo model instead." width="440">
</p>

Freefall for Mac is a menu-bar app in `app/` (Swift, macOS 14 or later). It captures the screen, streams it with your voice to the Freefall brain, and runs the brain's commands. Build it with the Command Line Tools; Xcode is not needed.

```bash
make app                             # .venv brain + app/build/Freefall.app, ad-hoc signed
make app-debug                       # same with a faster debug build
```

Every ad-hoc build has a new signature, and macOS ties Screen Recording, Accessibility, Input Monitoring and Microphone to it, so after a rebuild those permissions quietly stop working (System Settings still shows them on, for the old build). If you rebuild often, use `make app-stable`: it creates a self-signed signing identity in its own keychain on the first run (`app/scripts/local-identity.sh`) and signs every later build with it, so the permissions you grant once are kept. The identity stays on your Mac and is not a Developer ID. Switching an existing install from ad-hoc to `make app-stable` needs one last round of granting.

When nothing answers at the brain URL (`ws://127.0.0.1:8765/v1/session` by default), the app starts the brain from this folder's `.venv` (or with `uv run`) using the model you picked, and stops it when you quit. The key you paste in onboarding or Settings is stored in your login Keychain and handed only to that brain process, as its environment: never over the network, never to files or logs. Saving a key or picking another model restarts that brain, so a pasted key works right away. If something is missing, the popover says what to run. The brain's log is `~/Library/Logs/Freefall/brain.log`.

To run the brain yourself (another port, a remote machine, your own keys from the environment), start it first and the app uses it as is, or turn off "Start the brain automatically" in Settings. Keys saved in the app are not sent to a brain you started; export them before `freefall serve`:

```bash
freefall serve --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
```

**Talk: hold ⌃Space** (Control and Space) from any app, and let go when you are done. The default is ⌃⇧Space (Control+Shift+Space) on a Mac with more than one keyboard layout, because macOS switches the input source on ⌃Space there. Or type in the popover. The shortcut is shown on the last onboarding screen, under the popover's ask field and in Settings > Shortcuts. Before you have a model key, try an instant command such as "scroll down" from the onboarding dry run.

If short push-to-talk clips are transcribed in the wrong language, add an ISO 639-1 language code (such as `fr` for French or `zh` for Chinese) at the top level of the brain's `~/.config/freefall/config.toml`:

```toml
stt_language = "fr"
```

Restart the brain for the change to take effect (quit and reopen the app if it starts the brain for you). For a brain you start yourself, you can also set `FREEFALL_STT_LANGUAGE=fr`. The code goes to speech-to-text (OpenAI, Groq, a compatible server, whisper-local or Gemini) and tells the planner how to read you; Live mode detects the language itself. Leave it unset or empty to keep automatic language detection.

The on-device Canary model uses this setting for English (`en`), French (`fr`), German (`de`) and Spanish (`es`). With `auto` or another language, Canary keeps its usual language preference. On-device Parakeet and Whisper still detect the language themselves.

**Permissions.** Onboarding walks you through each one and opens the right System Settings page.

| Permission | Why |
|---|---|
| Screen Recording | frames for the model |
| Accessibility | pressing buttons, focusing fields and inserting text; posting input; noticing when you touch the mouse or keyboard |
| Microphone | push to talk, open only while the talk shortcut (⌃Space by default) is held |
| Input Monitoring | only if macOS refuses the listen-only input tap without it |

If screen capture cannot start, the overlay says why. Check Screen Recording for Freefall under System Settings > Privacy & Security; after granting it, quit and reopen Freefall, since macOS applies the permission only to a new launch. In Private mode, select an app and keep its window visible on the current desktop, then reconnect. Private mode never falls back to sharing your whole display.

**Four modes.** Pick one in the popover.

<p align="center">
  <img src="assets/freefall-feature-modes.png" alt="Three modes. Dry-run shows what it would do and clicks nothing. Background works inside the target app and your pointer never moves. Drive uses your real mouse and keyboard, and you move to take over. Esc twice stops everything.">
</p>

| Mode | What it does | Your pointer | When you touch the mouse or keyboard |
|---|---|---|---|
| Dry-run | Plans the input and shows the companion at the target. Posts nothing. | untouched | the current command stops |
| Background (app default) | Acts in the app it is working on through Accessibility (press, focus, insert text), else sends input to that app only. Another app can stay in front. | never moves | nothing: keep working in other apps |
| Drive | Uses the real mouse and keyboard, like a person. Needs "Allow Drive mode" in Settings. | moves | you take over: the command stops and held keys and buttons are released |
| Guide | Answers "how do I...?" out loud, then flies the companion to the right spot with a label and can circle, highlight or draw an arrow. Never clicks or types: the app refuses every acting command in this mode. | never moves | nothing: you are meant to follow along |

In Drive and Dry-run, moving the mouse or typing can interrupt a request while the model is still planning. Use the confirmation prompt normally when Freefall asks for approval.

In every mode, **Esc twice** within one second stops everything. Actions that need your confirmation show a countdown pill with Cancel and Now:

<p align="center">
  <img src="assets/freefall-app-confirm-light.png" alt="A confirmation pill over a Directory window: Press Search in 30 seconds, with Cancel and Now buttons, while the paused Freefall companion waits on the Search button." width="600">
</p>

The companion shows what Freefall is doing at a glance:

<p align="center">
  <img src="assets/freefall-app-states-dark.png" alt="The Freefall companion in seven states: Idle follows your cursor, Listening shows rings that follow your voice, Thinking shimmers, Working flies and leaves a trail, Paused is amber and still, Error shakes once with a plain message, Done has landed and verified.">
</p>

In Background mode, Freefall checks that Cmd+A selected the entire text field before replacing its contents.

Background mode is tested end to end against `FixtureApp`, a small test app in the package: Freefall typed into its search field and pressed Search, the result label read back "Results for Jev" through Accessibility, and the frontmost app stayed the same.

For scripts and CI there is a headless client with the same stack and no UI:

```bash
app/build/freefall-client doctor           # permissions, displays, keyboard layout
app/build/freefall-client connect --brain ws://127.0.0.1:8765 --mode background --target-app FixtureApp
```

Swift tests run offline (no capture, no microphone, no posted input; one test starts the brain from `.venv` on a free local port when it exists):

```bash
cd app && ./scripts/test.sh                # use this rather than plain `swift test` with only the Command Line Tools
```

## Use it from other agents (MCP)

`freefall mcp` serves MCP over stdio. For HTTP, set `FREEFALL_MCP_TOKEN` to a random secret generated with `openssl rand -hex 32`, start `freefall mcp --http 127.0.0.1:8766`, and send `Authorization: Bearer <token>` on every request to `http://127.0.0.1:8766/mcp`. Put your provider keys in the environment the server starts in. If a client cannot find `freefall`, use the full path from `command -v freefall`.

Claude Code:

```bash
claude mcp add freefall -- freefall mcp
```

Codex (`~/.codex/config.toml`):

```toml
[mcp_servers.freefall]
command = "freefall"
args = ["mcp"]
```

Cursor (`.cursor/mcp.json`):

```json
{ "mcpServers": { "freefall": { "command": "freefall", "args": ["mcp"] } } }
```

Tools:

| Tool | What it does |
|---|---|
| `freefall_observe` | Latest screen frame plus label, mode and tasks |
| `freefall_run_task` | Start a task (`text`, `mode`, optional `provider` and `decider`); returns a task id |
| `freefall_task_status`, `freefall_tasks` | Follow one task or list them |
| `freefall_act` | Send command lines, validated and passed through the safety gate |
| `freefall_decide` | Ask the decision model typed questions about the current frame |
| `freefall_point` | Hand one mouse step (`Click the "Apply" button`) to the optional pointer lane |
| `freefall_stop` | Stop the planner and cancel pending commands |
| `freefall_set_mode` | Switch between `dry-run`, `background`, `drive` and `guide` while idle |

Run `freefall serve` with the app connected and the MCP server drives the app through the same brain. With no app connected, it captures the screen itself and runs in dry-run only.

## Use any model

| Provider string | Uses |
|---|---|
| `openai:<model>` | OpenAI Responses API, streamed |
| `openai-realtime:<model>` | OpenAI Realtime over WebSocket |
| `anthropic:<model>` | Anthropic Messages API, streamed |
| `gemini:<model>` | Google Gemini, streamed |
| `gemini-live:<model>` | Gemini Live API (audio and frames in) |
| `gemini-computer-use:<model>` | Gemini Computer Use, actions converted to commands |
| `openrouter:<model id>` | any model on OpenRouter, e.g. `openrouter:anthropic/claude-haiku-5.5` |
| `deepseek:<model>` | DeepSeek Chat Completions, streamed with thinking off, e.g. `deepseek:deepseek-flash` (`deepseek-v4-pro` cannot read images) |
| `ollama:<model>`, `lmstudio:<model>`, `vllm:<model>`, `openai-compatible:<model>` | local or self-hosted servers |
| `chatgpt:` or `chatgpt:<model>` | your ChatGPT plan, no API key: runs the Codex CLI you installed and signed in with (`codex login`), locked down (no shell, apps, web search or MCP servers, read-only, ephemeral) to one tool that returns command lines. In the app: Settings > Models > Use my ChatGPT plan |

Decision models (`--decider`): `openai:gpt-6-luna` (OpenAI Decisions API), `structured:<provider string>` (JSON answers from any provider above), `jev` (TypeSafe), `jev:openrouter:typesafe/jev-1.14` (Jev through OpenRouter's Decisions API, same OpenRouter key as the planner), `nemotron` (NVIDIA Nemotron 3.5 Decision 8B on your own vLLM or SGLang server, no key, text only: frames are not sent, the safety gate keeps its offline check as a floor, a malformed or empty reply asks instead of running, and Live mode's `check` tool and MCP `decide` do not work; `FREEFALL_NEMOTRON_BASE_URL`, default `http://127.0.0.1:8000/v1`), `local` (offline heuristics, used when no key is set).

With `run --voice`, Freefall keeps listening if speech-to-text fails or the decision model cannot tell whether you were addressing it. While waiting for the first request, it reports each kind of failure once and points you to `--stt` or `--decider`.

With `run --voice-file`, the decision model checks whether you were addressing Freefall. If the model gives no answer, Freefall skips that utterance and keeps listening. When the file ends without an accepted request, the command exits with code 3 if transcription or a decision failed, or code 1 for silence or background speech alone.

Speech-to-text (`--stt`) for push to talk: `openai:gpt-4o-mini-transcribe` by default, `deepseek:asr`, `gemini:<model>`, or on this computer, with no key (table below). `freefall serve` and the app use `deepseek:asr` by themselves when DeepSeek is the model and no OpenAI key is set.

| Model | Download | Notes |
|---|---|---|
| `parakeet:v3` | 670 MB | recommended, 25 European languages |
| `canary:180m-flash` | 580 MB | English, French, German or Spanish, selected with `stt_language` or your system preference |
| `whisper:small` | 250 MB | 99 languages, weaker on single words |
| `whisper:turbo` | 1.1 GB | 99 languages, slow on Intel Macs |

In the app, download and pick one in Settings > Voice. From the command line: `freefall speech-model install parakeet:v3`, then `freefall serve --stt parakeet:v3`. The speech engine (ONNX Runtime, about 121 MB) comes with Freefall.dmg; a source install adds it when its Python is 3.12 or 3.13 (`make app`, or `pip install -e '.[local-stt]'`). Nothing installs Python packages later: Settings > Voice only downloads the model. While a model here is in use, your voice stays on this Mac and Live mode stays off. Files come from Hugging Face, pinned to a revision and checked by SHA-256; a copy already downloaded by Handy is reused. After that, transcription is offline. Parakeet and Canary are by NVIDIA (CC BY 4.0), Whisper by OpenAI; the ONNX files are by istupakov and onnx-community.

To remove a downloaded model, run `freefall speech-model remove <model>`, for example `freefall speech-model remove parakeet:v3`. If Windows says a file is in use, close the program using the model and retry. The command prints `missing` once the model folder is gone.

Keys are read from environment variables (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `DEEPSEEK_API_KEY`, ...) at call time and never written to disk. Use another variable name with `--key-env anthropic=MY_CLAUDE_KEY`. See `.env.example`.

Pointer lane (optional): with `FREEFALL_POINTER=dexter` and `FREEFALL_DEXTER_URL=ws://host:port/ws` pointing at a running Dexter-1 server, the planner can write `point "Click the \"Apply\" button"` and a small pointer model finds the target. The clicks, scrolls and drags it returns go through the same safety gate and modes. It only sees frames of the one app the client targets. On an M1 Pro (MLX) a step takes about 0.95 s; a 4090-class GPU is built for about 0.13 s. `freefall doctor` checks the connection. The instruction text and the app's frames go to that server: for a remote one use `wss://` or an SSH tunnel and set `DEXTER_SERVER_KEY` (server) and `FREEFALL_DEXTER_KEY` (Freefall); `ws://` to another host is refused unless `FREEFALL_DEXTER_ALLOW_CLEARTEXT=1`.

## Why it feels fast

- **Continuous screen, not screenshot turns.** Frames stream in as the screen changes, so the planner always sees a recent picture without waiting for a capture step.
- **Commands dispatched line by line.** The first click runs while the model is still writing the second line.
- **Quick judgments on a decision model.** Yes/no and pick-one questions go to a model built for them instead of the planner. On one screenshot, five typed judgments took 736 ms on the OpenAI Decisions API versus 2,619 ms to first text on the Responses API (single run, not a benchmark).
- **Risk checks overlap with streaming.** Each command is assessed as soon as its line arrives, so safety does not wait for the whole reply.

### Latency

From releasing the talk keys to the first acknowledged action, 20 runs each on an Apple M1 Pro, offline, with a simulated app that acknowledges in 20 ms:

| Request | Freefall alone (model answers at once) | With measured model times |
|---|---:|---:|
| Instant command ("scroll down"), no model | 23 ms p50, 27 ms p95 | 24 ms p50, 33 ms p95 |
| Type into a field (element command) | 46 ms p50, 56 ms p95 | 1,232 ms p50, 1,408 ms p95 |
| Click a pixel (waits for the safety decision) | 45 ms p50, 49 ms p95 | 1,678 ms p50, 1,816 ms p95 |

The model adds its time to first token: 1.2 s median for Gemini 3.1 Flash Lite through OpenRouter in our live runs. A pixel click also waits for one safety decision, about 0.4 s median on the OpenAI Decisions API; typing one plain line into an ordinary text field is checked locally instead, in microseconds. Speech to text is not included: add the time of the speech model you pick. Live mode (Gemini Live by default) hears, sees and answers in one session and is not in these numbers. Raw runs and the full tables: [BENCHMARKS.md](BENCHMARKS.md), "Push to talk".

Measured from the end of speech to feedback, the first action and the first answer: [BENCHMARKS.md](BENCHMARKS.md). The benchmark runs offline with no model or network (`make bench-speed`), and the page is rendered from the committed raw runs.

## Freefall compared

<p align="center">
  <img src="assets/freefall-feature-compare.png" alt="Freefall compared with the two products in the table below on open source, models, platforms and price. Freefall: MIT, any model, macOS, free apart from your model usage.">
</p>

| | Freefall | OpenAI Skydive | HeyClicky |
|---|---|---|---|
| Open source | Yes, MIT | No | No (an old MIT snapshot exists) |
| Models | Any: OpenAI, Anthropic, Gemini, OpenRouter, local | OpenAI only | Chosen by the vendor |
| Platforms | macOS, Windows and Linux (Windows and Linux in preview, [voice on Hyprland](#talk-on-linux-with-hyprland)) | macOS | macOS and Windows |
| Price | Free, you pay your model usage | ChatGPT Pro, from $100 a month | Free tier, $20 and $100 plans |

Details for other products as of December 2026.

## Command grammar

```
move X Y            click X Y [left|right|middle] [xN]     double X Y
drag X1 Y1 X2 Y2    scroll X Y DX DY                        type "text"
press KEY[+KEY]     hold KEY | release KEY                  wait MS
hold mouse [left|right|middle] | release mouse
inspect X Y W H     say "short spoken reply"                done "summary"
task add "..." | task activate ID | task done ID | note "..."
point "Click the \"Apply\" button"   (pointer lane, when configured)
press #N            type #N "text"      focus #N             (accessibility element N)
open "Safari"       open "Downloads"                        (open an app or a folder)
open "https://example.com"   open "mailto:hello@example.com"  (Mac app, web page or mail draft)
point X Y ["label"] | point #N ["label"]                     (Guide mode: show, never act)
circle X Y R        arrow X1 Y1 X2 Y2   highlight X Y W H    clear   (ink on the overlay)
```

**Instant commands.** These requests skip the model: the brain matches them first and sends the lines above through the same safety gate and mode.

| Say or type | Runs |
|---|---|
| scroll up / down [N], scroll down a bit | `scroll` at the pointer (push to talk) or the screen centre |
| next tab, previous tab | `press control+tab`, `press control+shift+tab` |
| zoom in, zoom out | `press cmd+=`, `press cmd+-` |
| press cmd+t, press return | `press ...` |
| click, double click, right click | at the pointer when you release the talk shortcut (⌃Space by default) |
| type hello, type "see you at 5, ok" | `type "..."` (quote text that reads like a task) |
| open Safari, open the Downloads folder | `open "..."`: Background opens without taking focus, Drive brings it forward, Dry-run only checks the name |
| open example.com, open github.com/trending | The Mac app adds `https://` to a bare domain with a real top-level domain and opens it in the default browser. One spoken full stop is dropped ("Open Amazon.com."); an app name such as "Open Notes." still opens the app. Private mode requires the shared browser. |
| open mailto:hello@example.com?subject=Hello%20there | Start a draft in the default mail app. Only `subject` and `body` are supported. Private mode refuses mail drafts. |
| again, a little more | repeats the last scroll (or half of it) within 15 seconds |

On macOS, `open` can use an app's localized display name even when the Mac uses a different language. After trying filenames and running apps, Freefall checks names and bundle identifiers in the usual Applications folders. A translated name never wins over another app's filename, bundle identifier or Info.plist name. If several installed apps match at the same level, nothing opens: use the exact filename or the bundle identifier. In Private mode, `open` still opens only the shared app, whichever of its names you use.

Coordinates are screenshot pixels; the executor maps them to screen points. When the app limits itself to one target app, each turn also lists that app's accessibility elements as `#N`, and the model can act on an element by its number instead of guessing pixels. The app checks the element again right before acting and refuses if it changed.

For models that use a 0–1000 grid, Guide scales each point of a pen or marker stroke to the screenshot. It clips the bounds of boxes, highlights, ellipses and eraser marks to the frame. If both ends of a line or arrow land on one pixel, Guide rejects it.

## What leaves your computer

While Freefall runs, it streams your screen to the model you pick, like other screen agents. The first time, one screen says so before any frame is sent: "Freefall sends your screen, your voice and the text of the app you are using to <provider>, while it is running." You accept it once. While it is connected, the menu bar shows what goes where: "Screen → OpenAI" while it works for you, "Shared with OpenAI when you ask" while idle, and "OpenRouter (Google model)" when a router passes your request on.

The Windows and Linux previews do the same in the terminal. A run with `--text` prints the hosted services the brain reports and waits for Enter before the first frame; `--yes` accepts on the command line. The answer is kept in `~/.freefall/client-consent.json`, and a run that names a service you have not accepted asks again. A run without `--text` only checks the connection and sends no frame. `--fake` sends a test image, never your screen, and does not ask.

| What | Whole screen (default) | Private mode (one app) |
|---|---|---|
| Screen frames | Every window on the display you use | That app's windows only, the rest black |
| Voice | While you hold the talk shortcut (⌃Space by default), or always while Live is on | Same |
| Accessibility text | The app being acted on; never password fields | That app only; never password fields |

| Who gets it | What | How often |
|---|---|---|
| Your model (OpenRouter, OpenAI, Anthropic, Google, DeepSeek) | Newest frame, task, accessibility text, your notes for the app in use | Once per planning turn |
| Live model (Google by default, or OpenAI) | Voice and screen | While Live is on: about 1 frame a second while you talk |
| DeepSeek, if it is your model, no OpenAI key is saved and no speech model on this Mac is selected | Push-to-talk audio | Per push to talk |
| OpenAI, if its key is saved | Push-to-talk audio, unless a speech model on this Mac is selected; the action and frame for the safety check | Per push to talk; per click or typed text |

A local model keeps it all on your Mac. Settings > Privacy switches between the whole screen and Private mode.

`freefall talk` on Linux works differently and has [its own list](#what-it-does-with-your-data).

## Safety

Freefall acts for you and stays out of your way, and you can always stop it:

- **Background by default in the app.** It acts in your apps while your pointer stays put. Dry-run (plans, posts nothing) and Drive (real mouse and keyboard, its own opt-in in Settings) are one click away. The command line stays dry-run unless you pass `--live` and confirm.
- **Asks only before what you cannot undo.** Sending a message or email, deleting, purchases and payments, and entering credentials ask first, and so do quitting an app and closing a window or tab. Settings > Safety turns these confirmations off; quitting an app and closing a window or tab still ask.
- **Esc twice stops everything.** Press it twice within one second; held keys are released. `--live` refuses to start if it cannot listen for this.
- **Your input wins.** In the CLI and in the app's Drive and Dry-run modes, moving the mouse or typing stops the agent. In Background mode you keep working in other apps while it acts, and Esc twice still stops it. With a gamepad, head pointer or other assistive pointer, set Settings > Safety > Pointer tolerance to Assistive: pointer drift no longer counts as taking over, while a deliberate move, a click or a key still does.
- **Passwords stay out.** Password and secure field values are never read or sent. The Mac app and the Windows and Linux X11 clients black out the visible part of password manager desktop apps (1Password, Bitwarden, KeePassXC, Dashlane, LastPass, Proton Pass, Keychain Access and the system password windows) in the frames they send, unless you turn that off. Browser extension popups and Linux Wayland are not covered.
- **Typed text is not logged.** What Freefall types (a password, a card number, a reply) stays in memory for the running task; every log and history file keeps only its length and a kind, such as `[typed 12 chars: password]`.
- **No telemetry.** Timing logs stay on your machine under `runs/`. Frames go only to the model providers you choose; use a local model if that is not acceptable.
- **MCP stays local.** HTTP binds to `127.0.0.1` and requires a bearer token. Anyone with the token can use the same brain and see screen images. Share it only with trusted clients.

Report vulnerabilities privately; see [SECURITY.md](SECURITY.md).

## FAQ

**Do I need an API key?** Not to try it: the Demo model is scripted and runs offline, and a local model through Ollama needs no key. For real work, one OpenRouter key gives you most models; OpenAI, Anthropic and Gemini keys work directly.

**Where do my keys go?** The app keeps them in your login Keychain and passes the ones the brain needs (your model's key, the Live model's key, and OpenAI's for voice) to the brain it starts, as environment variables of that one process. A brain you start yourself, and the command line, read your environment instead. Keys are never written to files or logs, and provider errors that echo a key back are scrubbed before they are shown or logged.

**My Ollama-compatible endpoint requires a Bearer key.** Set `OLLAMA_API_KEY` in the environment of the process that starts the brain, and the gateway's URL in the brain's config (`~/.config/freefall/config.toml`):

```toml
[base_urls]
ollama = "http://127.0.0.1:12345/v1"
```

Replace the example URL with your gateway URL; for a gateway on another host, use HTTPS. The key goes only to that address, and `openai-compatible:<model>` keeps its own `OPENAI_COMPATIBLE_API_KEY`. To read the key from another variable, name it under `[keys]`, for example `ollama = "OPENAI_COMPATIBLE_API_KEY"`. The brain Freefall.app starts gets only the keys saved in the app, which has no Ollama key field yet: use a brain you start yourself and turn off "Start the brain automatically" in Settings > Brain.

**What leaves my Mac?** Your whole screen while Freefall runs (or one app's windows in Private mode), your voice while you hold the talk shortcut (⌃Space by default) or while Live is on, and the text of the app you are using, sent to the providers you picked. See [What leaves your computer](#what-leaves-your-computer). There is no telemetry. Pick a local model if nothing should leave the machine.

**Will it take over my mouse?** Only in Drive mode, which you have to allow in Settings. Dry-run posts nothing, and Background acts in your apps while your pointer stays put. Esc twice stops everything in every mode.

**What does `network (cache write failed)` mean in `freefall models`?** The list is fresh, but Freefall could not save it for offline use. Check that the `catalog` folder under your configured `data_dir` is writable, then retry with `--refresh`.

**Do I need Xcode?** No. The Command Line Tools build and test everything.

**The app says it cannot find its brain.** Run `make app` in the Freefall folder (it records where the brain lives), then click Retry. `make doctor` explains anything else that is missing.

**Windows or Linux?** Yes, in preview. Next to the Mac app, v0.3.0 ships a Windows installer (an MSI, not signed yet) and a Linux AppImage (X11 and Wayland), on the [releases page](https://github.com/walidboulanouar/freefall/releases/latest). On both, nothing is captured or sent before you agree to the services named. Both still need more testing on real machines, so expect rough edges and please report what you find.

<a id="intel-mac"></a>**Intel Mac?** Not supported, and not tested; Freefall says so plainly instead of failing. `Freefall-macOS.dmg` is built for Apple silicon only. A source install (`make app`) stops at the `cryptography` package: since version 49 it ships no ready-made wheel for Intel Macs, so pip builds it, which needs a Rust toolchain and OpenSSL 3 (macOS only has LibreSSL). Freefall does not pin an older `cryptography` because those versions have known security advisories. To try anyway, at your own risk: install Rust with [rustup](https://rustup.rs) and OpenSSL 3 (for example Homebrew's `openssl@3` formula), then run `export OPENSSL_DIR="$(brew --prefix openssl@3)"` and `make app` (the [cryptography install docs](https://cryptography.io/en/latest/installation/#building-cryptography-on-macos) have the details). Other parts may still not work on an Intel Mac.

## Roadmap

- Signed and notarized app downloads, so you do not need to build the app yourself.
- MCP server: more tools and remote brains.
- More providers and decision backends.
- More models in the benchmarks. [BENCHMARKS.md](BENCHMARKS.md) has task success and median task time for three planners and the offline speed tests, with the raw runs; the Anthropic, Gemini, ChatGPT and Ollama routes are not measured yet.

## Changelog

**27 Dec 2026: 0.7.1** (`freefall talk` on Linux, [how](#talk-on-linux-with-hyprland))

- Changed: a new conversation begins after about five screenshots, and it is told what was said, done and shown before. Claude reads everything again before each answer: in two runs of 40 requests its first line took 1.4 seconds at the beginning and 2.4 at the end.
- New: an answer appears on the screen while Claude writes it. The first words of a longer explanation are there about half a second earlier.
- New: "open YouTube" and other well-known pages, and "sound off" in more wordings, run at once, without Claude.
- The journal shows for every request how many answers and pictures it took.

**27 Dec 2026: 0.7.0** (`freefall talk` on Linux, [how](#talk-on-linux-with-hyprland))

- New: talk to it while it works, with the name or without. It finishes the step it is on, looks at the screen again with your words, and carries on, corrects itself or does more. Until now words without the name were dropped without a sign when your last ones were more than 4 seconds ago. `talk_interject = false` asks for the name again.
- New: "no, …", "wait, …", "wrong, …" and "don't send that" hold it at once while you go on speaking, without the name too. "Wait a moment" keeps the request open until you say "okay" or "go on".
- New: the icon in the bar shows that it hears you while it works, and for a moment that your words have arrived.
- New: it waits for installations, downloads and other slow things, for up to 15 minutes in one request, and that time does not count against `talk_max_seconds`. Meanwhile you can work in another window or lock the screen. Until now a request ended when Claude had only looked at the screen five times in a row.
- Changed: answers, drawings and the field you write in go by themselves once there was time to read them. Until now they stayed until you closed them. `talk_answers_stay` makes that longer, or leaves them there as before. Run `freefall bar install` again after the update: the bar works with a copy of its part.
- Fixed: what you added to a request was lost when the request failed or ran out of time. Now it is the next one.
- Fixed: "delete nothing", "don't close it" or "not on Continue" could count as your yes to that very step, and what followed a yes or no to a question ("no, send it to Bob instead") was lost.
- Changed: while it works, "forget everything" counts only with the name.
- Changed: a notification about a problem goes by itself on every desktop. It is no longer sent as urgent, so "do not disturb" holds it back like any other.

**27 Dec 2026: 0.6.1** (`freefall talk` on Linux, [how](#talk-on-linux-with-hyprland))

- Changed: before a small circle, box or arrow is drawn, Claude looks at the enlarged place again. In two runs on made-up calendars, tables, lists and toolbars 107 of 108 marks were on the target, 78 without that look. Such a mark comes 0.8 to 1.6 seconds later.

**27 Dec 2026: 0.6.0** (`freefall talk` on Linux, [how](#talk-on-linux-with-hyprland))

- New: an icon in the bar of DMS shows on every monitor whether it hears you, thinks, works, asks or is muted. A click mutes it. `freefall bar install` sets it up. The small notes at the side are gone where the icon is.
- New: answers on the screen, and circles, boxes, arrows and notes drawn on what you ask about. Esc or a word closes them.
- New: closing apps, workspaces, moving and arranging windows, monitors, lock and shut down, straight through Hyprland. The plain ones run at once, without Claude.
- New: Claude knows your Hyprland configuration in short and which windows are open.
- New: a tap on Super+Space opens a field to write in, in the same conversation. "Forget everything" starts over.
- New: settings for a pause before sending or deleting, for the speed of the pointer and for the colours of the answers, and a demonstration.
- Changed: harmless first steps run while you are still speaking.
- Changed: answers are on the screen. `talk_messages` is only about desktops where they cannot be.
- Changed: listening for the name takes about a tenth of the processor time while there is sound, and 0.8 instead of 1.1 GB of memory. The name is also recognised more often next to a fan, typing or music.
- Fixed: "close Firefox" could press a key that does something else in your configuration.
- Fixed: no screenshot was possible while a scratchpad or a named workspace was open.

**27 Dec 2026: 0.5.0** (`freefall talk` on Linux, [how](#talk-on-linux-with-hyprland))

- New: it listens for its name all the time if you want, "Freefall, open the calendar". Words become text on this computer, and nothing is written to disk. A fan, typing and a microphone turned down low do not get in the way.
- New: `freefall app`, a window with every setting (microphone, name, key, speech model, when it asks, Claude's model, monitor), the last requests, and a field to write one.
- New: requests with several parts run to the end. It waits for each page, and follows a window to another workspace or monitor.
- New: go on without the name after an answer, add something while it works, and say "stop".
- New: plain commands such as "scroll down" or "open Firefox" run at once, without Claude.
- Changed: a step you asked for is no longer asked about ("... and log in"). Paying still is. Each kind of step has its own setting.
- Changed: much quicker. Claude gets the words at the first short pause and stays ready between requests, and each line it writes runs at once.
- Changed: when you use the mouse or keyboard it waits and goes on, instead of giving up. Esc stops it.
- Changed: a Bluetooth headset's microphone is used only if you pick it or there is no other.
- Fixed: it stopped for good when Hyprland was too busy to answer, for one while monitors were rearranged.

**27 Dec 2026: 0.4.0**

- New: `freefall talk` for Linux with Hyprland. Hold Super+Space, speak, and your own Claude Code does it with the real mouse and keyboard ([how](#talk-on-linux-with-hyprland)).
- New: live mouse and keyboard on Linux through Wayland's virtual input protocols, in the user's own layout, with every character it has no key for.
- New: screenshots on Hyprland with password managers blacked out.
- New: the user's own mouse and keyboard stop the agent on Linux too.
- New settings: `talk_hotkey`, `talk_model`, `talk_effort`.

Older versions: [release notes](docs/release-notes).

## Contributing

Pull requests are welcome. Tests run offline with no network and no real input. Read [CONTRIBUTING.md](CONTRIBUTING.md) for setup and the rules that keep this safe to run on people's machines.

**How we review contributions.** Every change is reviewed by the maintainer before it lands. Since 15 December 2026, outside pull requests are not merged as they are: we port the change into our own tree with its tests, name the pull request in the commit and add its author as a co-author. Nothing lands unless `make ci` passes (every test offline, secret scan, dependency audit, workflow policy). The safety gate still asks before sends, deletes, purchases, payments and credentials, and no answer means no. Details in [CONTRIBUTING.md](CONTRIBUTING.md#how-we-review-contributions).

```bash
make test                     # Python tests, then Swift tests (CI runs the same on macOS)
```

## License

MIT. See [LICENSE](LICENSE).

The optional pointer lane talks to [Dexter-1 0.8B](https://huggingface.co/SteelmanLabs/Dexter-1-0.8B) by Steelman Labs, whose model and [server code](https://github.com/Steelman-Labs/dexter) are licensed under Apache 2.0. Neither is bundled; you run the server yourself.
