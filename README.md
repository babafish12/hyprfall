<p align="center">
  <img src="assets/logo/hyprfall-256.png" alt="The logo of Hyprfall: a slanted H whose right side ends in a point, as if it were diving" width="112">
</p>

<h1 align="center">Hyprfall</h1>

<p align="center">
  <b>Say what you want done on your Hyprland desktop, and your own Claude Code does it with the real mouse and keyboard.</b>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="Licence: MIT"></a>
  <img src="https://img.shields.io/badge/Hyprland-0.57-17181c" alt="Tested with Hyprland 0.57">
  <img src="https://img.shields.io/badge/version-0.8.2-ffc83d" alt="Version 0.8.2">
</p>

<p align="center">
  <img src="assets/demo/work.gif" alt="Somebody says: Hyprfall, extend the two books that are due on Friday. The icon in the bar changes from listening to working, the mouse glides to two buttons and clicks them, and a note says that both books are extended." width="860">
</p>

<p align="center"><sub>Recorded from the real program: bar, mouse, clicks and notes. The voice, Claude's answers and the library are made up for the recording. <a href="#the-recordings">How it was made</a></sub></p>

Hyprfall listens for its name, turns your words into text on your own computer, and gives them to the [Claude Code](https://claude.com/claude-code) you have installed, together with a screenshot. Claude answers with plain lines such as `click 1148 226 | Extend`, a safety gate checks each one, and Hyprfall carries it out. You need no API key: it runs on your Claude plan.

It is built on [Freefall](https://github.com/walidboulanouar/freefall) 0.3.2, an open-source voice and screen agent. Hyprfall is an independent project. It is not affiliated with or endorsed by Freefall, Hyprland, Anthropic or OpenAI.

**Contents:** [What it can do](#what-it-can-do) · [What is new compared with Freefall](#what-is-new-compared-with-freefall) · [How it works](#how-it-works) · [Requirements](#requirements) · [Install](#install) · [Using it](#using-it) · [When it asks](#when-it-asks) · [Which Claude](#which-claude) · [Speed](#speed) · [Settings](#settings) · [Privacy](#privacy) · [Limits](#limits) · [Changelog](#changelog)

## What it can do

- **Work in any window.** "Go to the course page, log in with the saved password and open Physics." It looks at the screen, clicks, types, waits for each page and goes on until all of it is done.
- **Answer on the screen.** "What does this error mean?" The answer appears beside your window while Claude writes it.
- **Point at things.** "Show me where I change my password" draws a circle, a box, an arrow or a note at the place.
- **Listen while it works.** "No, make that Thursday": it stops, looks again and corrects itself.
- **Run your desktop.** "Close Spotify", "send this to workspace 2", "full screen", "do what Super+E does".
- **Do plain things at once.** "Scroll down", "open Firefox", "louder" run without asking Claude at all.
- **Wait.** "Install the updates and tell me when they are done."
- **Take a written request.** Tap Super+Space and type instead.

### It answers and points

<img src="assets/demo/explain.gif" alt="Asked which of the books is about glaciers, Hyprfall writes an answer into a card at the top right, paragraph by paragraph, and draws a red circle around the book Rivers of Ice with the note: this one." width="860">

### You can correct it while it works

<img src="assets/demo/correct.gif" alt="Hyprfall has typed that the books come back on Tuesday. The person says: no, make that Thursday. The icon shows listening, then got it, and the text in the field is replaced by one that says Thursday." width="860">

### It asks before risky steps you did not ask for

<img src="assets/demo/ask.gif" alt="Asked only to put a question into a field, Claude also tries to click Send. A window asks: Click Send? The person says no, and the message stays unsent." width="860">

<sub>All three are recordings of the real program with a made-up voice, made-up answers and a made-up window. In the last one the answer was written so that Claude goes too far.</sub>

## What is new compared with Freefall

Freefall 0.3.2 is an app for the Mac, with previews for Windows and for Linux under X11, and works with many models through API keys. Everything in this table was added here, on top of that version:

| New in Hyprfall | |
|---|---|
| `hyprfall talk` | The whole assistant for Hyprland, driven by your own Claude Code instead of an API key |
| Real input on Wayland | Mouse and keyboard through Wayland's virtual input protocols, in your own keyboard layout |
| Screenshots on Hyprland | With the windows of password managers painted black |
| A name to call it by | It listens all the time if you want, and turns speech into text on your computer |
| Talking to it while it works | Adding, correcting, holding it back and stopping, with the name or without |
| An icon in the bar | For DMS; shows whether it hears you, works, asks or is muted |
| Answers and drawings on the screen | A card that grows while Claude writes, circles, boxes, arrows and notes |
| Windows and workspaces | Straight through Hyprland, with your own key bindings and rules known to Claude |
| Waiting for slow things | Up to 15 minutes in one request |
| A window with all settings | `hyprfall app`, in English and German |

**From Freefall come** the command language, the core of the safety gate, the on-device speech models and the code for other models. **Hyprfall is for Linux only.** On a Mac or on Windows, use [Freefall itself](https://github.com/walidboulanouar/freefall): its apps for those are not in this repository. `hyprfall run`, `serve` and `mcp` are still here, nearly as they were in 0.3.2, but not developed further; Freefall's [README for 0.3.2](https://github.com/walidboulanouar/freefall/blob/v0.3.2/README.md) explains them.

**Why the code still says `freefall`:** the Python package keeps its name, so that changes from Freefall can be taken over without rewriting every import. The old command `freefall` also still works.

## How it works

```mermaid
flowchart LR
  voice["“Hyprfall, …”<br>or Super+Space held"] --> stt["Speech to text<br>on this computer"]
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

Claude Code runs without any tools: no shell, no files, no MCP servers. All it can do is write those lines. Each one runs as soon as it is written, so the first click often happens while Claude is still writing the second.

## Requirements

Tested on one computer: Arch Linux, Hyprland 0.57, DMS 2.2 and Python 3.13. Other setups may work, but nobody has checked.

- Hyprland with its Lua configuration.
- Claude Code, with `claude` signed in.
- Python 3.12 or 3.13, and [uv](https://docs.astral.sh/uv/).
- `grim`, `zenity`, `notify-send`, `pactl` and `parec` (on Arch: `grim zenity libnotify libpulse`).
- For the window: GTK 4, libadwaita and PyGObject for the system's own Python (on Arch: `gtk4 libadwaita python-gobject`).
- For the icon in the bar and the answers on the screen: [DMS](https://github.com/AvengeMedia/DankMaterialShell) (Dux Modular Shell, before that DankMaterialShell). Without it, Hyprfall uses small notes and notifications instead.
- Your user in the `input` group: that is how Hyprfall notices that you take the mouse or press Esc. Every program you run can then read your keyboard, so decide whether you want that.
- About 0.8 GB of memory for the speech model and 150 MB for the waiting Claude Code.

## Install

```bash
git clone https://github.com/babafish12/hyprfall && cd hyprfall
uv tool install --python 3.13 ".[local-stt]"
hyprfall speech-model install parakeet:v3      # 670 MB, once, checked by SHA-256
hyprfall talk --check                          # says what is missing
hyprfall bar install                           # the icon in the bar, and answers on the screen
hyprfall app --install                         # adds Hyprfall to your app launcher
hyprfall talk                                  # leave it running
```

Then open `hyprfall app`, and turn on *Always listen for the name* under Voice if you want to call it. Until then it hears you only while you hold Super+Space.

**After every login:**

```bash
cp packaging/linux/hyprfall-talk.service ~/.config/systemd/user/
systemctl --user enable --now hyprfall-talk
```

If something is missing, a notification says what, and it stays off until you start it again. After anything else that ends it, it starts by itself.

**Update:** `git pull`, then `uv tool install --python 3.13 --reinstall ".[local-stt]"`, `hyprfall bar install` and `systemctl --user restart hyprfall-talk`. The bar works with a copy of its part, so it needs the third step.

**Remove:** `systemctl --user disable --now hyprfall-talk`, `hyprfall bar remove`, `uv tool uninstall hyprfall`. Settings are in `~/.config/hyprfall`, data and speech models in `~/.hyprfall`.

### Coming from Freefall for Hyprland (0.7 and older)

Both have a command called `freefall`, so uninstall the old one first: `systemctl --user disable --now freefall-talk`, then `uv tool uninstall freefall`. The first start of Hyprfall copies your settings, data and speech models and leaves the originals alone. `hyprfall bar install` takes the place of the old icon. The two never run at the same time. "Freefall" still works as a name to call it by, unless you set one of your own.

## Using it

### Talk to it

- **Say the name and what to do, in one breath.** "Hyprfall, open the calendar", "Hyprfall, answer Anna that I'm ten minutes late", "Hyprfall, what does this error mean?" Turn it on under Voice, *Always listen for the name*. The icon in the bar shows that it hears you.
- **Or hold Super+Space, speak, let go.** That works with and without the name.
- **Several things at once.** "Go to the course page, log in with the saved password and open Physics" runs to the end: Hyprfall waits for each page, looks at it and goes on.
- **Go on without the name.** For 8 seconds after an answer you can just continue: "and now the second one", "no, the other Anna". It remembers the conversation for 15 minutes, so "it" and "there" are understood. After about five screenshots Claude gets a new conversation with a short summary of the last requests, because a long one makes every answer slower.
- **Talk to it while it works,** with the name or without: "the later train is fine too", "and send it to Anna as well". It finishes the step it is on, looks at the screen again with your words, and then carries on, corrects itself or does more. The icon shows that it hears you, and for a moment that your words have arrived.
- **Hold it back:** begin with "no", "wait" or "wrong", forbid it ("don't send that"), or say the name. Then nothing more is clicked until you have finished speaking, or for 8 seconds at most if you did not say the name. Something that sends, deletes or pays also waits for up to 2 seconds while you are still speaking, whatever you say.
- **"Wait a moment"** keeps the request open: it does nothing until you say "okay" or "go on".
- **Stop:** say "stop" (with or without the name), press Esc, or tap Super+Space. What you want instead can follow at once.
- **Let it wait.** "Install the updates and tell me when they are done": it looks at the screen again when something has changed there, after a minute at the latest. Meanwhile you can use the computer, or lock the screen. While you work in another window, it goes by the title of the one it waits for and leaves yours in front. That waiting does not count against the time limit. After 15 minutes of it, or earlier if nothing moves any more, it stops and says so.
- **Start over:** "forget everything" ends the conversation, and the next request knows nothing of it. While it works, say the name with it.
- **Your mouse and keyboard win.** When you use them, Hyprfall waits until your hands are still, looks again and goes on. It can also stop instead: *When I use the mouse or keyboard*, under Behaviour.
- **Plain commands run at once,** without Claude: "open Firefox", "close Firefox", "go to workspace 3", "full screen", "scroll down", "new tab", "go back", "undo", "louder", "sound off", "next song", "open YouTube" (also Google, Gmail, Google Maps, GitHub, Wikipedia, ChatGPT, Netflix and Reddit, unless there is an app of that name).
- **Write instead of speaking:** tap Super+Space while nothing runs, and a field opens on the screen. It is the same conversation, so you can speak, then write, then speak. The overview of the window has a field too, and `hyprfall talk --once "what is on the screen?"` does one request in a terminal and prints each step.

Words with the name, with the key held or typed are surely meant for Hyprfall. Without the name, Claude works out from the words and the screen whether they were. What was meant for somebody else changes nothing, and neither does a plain "okay" or "thanks", unless it is waiting. Where people talk all the time, or a film runs, only "stop" still interrupts it without the name. Everything else waits for its next look at the screen, and more than 15 seconds of talk without a pause are dropped: say the name there.

It understands 25 European languages and answers in yours. Its own notes and questions are in German or English.

### The icon in the bar

`hyprfall bar install` puts it into the bar of DMS, on every monitor that shows the bar. Each state has its own shape as well as its own colour:

<img src="assets/demo/states.gif" alt="The icon in the bar in nine states, one after the other: ready, listening, thinking, working, got it, asking you, muted, no sound, problem." width="660">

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
| Off | Hyprfall is not running. |

A click mutes it, or starts it when it is off; while it works or has a problem, a click shows what is going on. A right click opens the settings. The icon follows Hyprfall without polling, and turns to *off* by itself if Hyprfall crashes. Muting survives a restart.

Before it changes the settings of DMS, the command keeps a copy of them. It adds one entry and leaves the rest of the file as it was. `hyprfall bar remove` takes the entry out again, `hyprfall bar status` says how things are.

### Answers on the screen

Ask about what you see, and the answer appears on the monitor you work on, with headings, lists and code if it needs them. "Show me where I change my password" draws a circle, a box, an arrow or a note at the right place.

The text never takes the keyboard away from your app, and clicks go through everything but the card itself. It grows while Claude writes it, and a long answer scrolls. It is hidden for the moment a screenshot is taken, so Claude never sees its own answers.

Once the request is over, an answer goes by itself when there was time to read it: after 10 seconds if it is short, after 28 if it has 50 words, after 2 minutes at the latest, and not before 20 seconds if something is drawn. Move the pointer onto the card, and it stays as long as the pointer is there. The field you write in goes 8 seconds after you last needed it. *How long an answer stays*, under Screen, makes all that two and a half times as long, or leaves everything until you close it. You can close it earlier: with a click on the cross, with Esc or, while nothing runs, by saying "hide that". Esc also ends a request that is running. The next request replaces it.

`hyprfall app` has a demonstration under Screen that shows all of this without looking at your screen or using your microphone.

### Windows and workspaces

Hyprfall talks to Hyprland directly for these, so no key is pressed and nothing depends on which window is in front:

- "Close Spotify", "close this window", "close everything on workspace 3". Windows are closed the way their own button does it, so an app can still ask whether to save. It is ended by force only if you say so.
- "Go to workspace 3", "send this to workspace 2", "bring the files here", "switch to Firefox".
- "Full screen", "make it wider", "let it float", "put it on the left", "minimise it", "go to the other monitor".
- "Lock the screen", "log out", "shut down": only when you said just that, with the name.

Claude also knows your Hyprland configuration in short: your keys, workspaces, window rules and monitors, and which windows are open. It is read from the running Hyprland and renewed when you change the configuration, so "do what Super+E does" and "which key closes a window?" work without a look at the screen. Hyprfall never closes itself or the bar.

### The window

<img src="assets/demo/window.png" alt="On the right the window of Hyprfall: ready, say Hyprfall and what to do, a field to write a request, and the last request with its time. On the left the made-up library window." width="860">

`hyprfall app` has every setting, the last requests with each step, practising the name, a field to write in, and a demonstration.

## When it asks

A step you asked for just runs. Who says "and log in" is not asked whether to click *Log in*. A risky step you did not mention, such as a *Delete* on the way to something else, comes up as a question; "No" is preselected, and no answer within a minute is a no. You can answer by voice.

For each kind of step there is a setting: signing in, sending and posting, deleting, paying and ordering, closing windows and tabs, commands in a terminal, locking and shutting down, and everything else that looks risky.

| Value | What it means |
|---|---|
| `"unless_said"` | Ask only if your own words did not ask for it. The default, except for paying. What is written on a page never counts as your words, and what is said without the name while it works only once Claude has taken it as meant for it. What you forbid afterwards ("but don't delete anything") makes it ask again. |
| `"always"` | Ask every time. The default for paying and ordering. |
| `"never"` | Never ask. What is always refused stays refused. |

**It can still go wrong.** It uses your real mouse and keyboard, and a model can misread a screen. Press Esc or say "stop" at any time. Some commands in a terminal are refused whatever the settings say: deleting your home folder, the system or the whole disk, and running a script straight from the internet. That check reads the text and can be got around, so it is no sandbox, and Freefall itself refuses more by now. [SECURITY.md](SECURITY.md) has the details.

## Which Claude

You choose the model under Claude in the window, or with `talk_model`. All three work with the Claude Code you have:

| Model | Setting | |
|---|---|---|
| **Claude Sonnet 5.6** | `claude-sonnet-5-6` | The default, at low effort |
| **Claude Opus 5.6** | `claude-opus-5-6` | Began sooner here, uses up a plan faster |
| **Claude Haiku 5.5** | `claude-haiku-5-5` | The smallest; not measured here |

In 12 requests side by side on 27 December 2026, Opus 5.6 at low effort began to answer 0.6 to 1.1 seconds earlier than Sonnet 5.6. That is one small measurement on one day, not a benchmark. By [list price](https://platform.claude.com/docs/en/about-claude/pricing) Opus 5.6 costs twice as much per token.

## Speed

| What you say | First step | Done |
|---|---:|---:|
| "Scroll down", "open Firefox" | 0.2 s | 0.2 s |
| "Go to workspace 3", "close Firefox" | under 0.1 s | under 0.1 s |
| "Click Save" | 0.7 to 0.9 s | about 2 s |
| "When is the first assignment due?", answered from the screen | | 1.2 to 1.9 s |
| "Go to the course page, log in with the saved password and open Physics": five pages, each 0.6 s slow | 1.2 s | 13 s |

Counted from the end of the sentence, which is 0.7 seconds of silence or the key let go. A few runs each on 27 December 2026 with Sonnet 5.6 at low effort, a 3840×1200 monitor and a 16-core laptop: single measurements, not a benchmark.

## Settings

All of them are in the window, and in `~/.config/hyprfall/config.toml`. A change in the window replaces that one line and applies at once.

<details>
<summary><b>Every setting, its default and what it does</b></summary>

| Setting | Default | What it does |
|---|---|---|
| `talk_always_listen` | `false` | Listen for the name all the time. The microphone stays on. |
| `talk_name` | `"Hyprfall"` | What you call it. |
| `talk_name_variants` | `[]` | How speech to text writes the name when it mishears you. *Practise the name* in the window fills this in. |
| `talk_followup_s` | `8.0` | Seconds after an answer in which you can go on without the name. `0` turns it off. |
| `talk_interject` | `true` | While a request runs, everything said near the microphone goes to Claude, also without the name, so that you can add to it or correct it. `false`: only with the name or the key, or within 4 seconds after your own words. "Stop" works either way. |
| `talk_pause_ms` | `700` | Silence that ends a sentence. Shorter is quicker, longer leaves time to think. |
| `talk_in_calls` | `false` | Listen for the name also while another program records, such as a video call. While a request runs, what is said in the call then goes to Claude as well, unless `talk_interject` is off. |
| `talk_hotkey` | `"SUPER + SPACE"` | The key to hold, written as in Hyprland; `""` for none. It is bound while Hyprfall runs; your `hyprland.lua` is not touched. A combination you already use is refused. |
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
| `talk_overlay` | `true` | Answers and drawings on the screen. Needs the icon in the bar (`hyprfall bar install`). |
| `talk_answers_stay` | `"reading"` | How long they stay once the request is over: `"reading"` as long as it takes to read them, `"longer"` two and a half times that and at least 30 seconds, `"until_closed"` until you close them. |
| `talk_text_color`, `talk_text_background` | `""` | Colours of that text, as `"#rrggbb"`. Empty: those of the desktop's theme. |
| `talk_mouse_speed` | `"instant"` | `"instant"` jumps, `"fast"` glides in about 0.12 s, `"natural"` in about 0.35 s; a longer way takes longer. |
| `talk_notes` | `true` | Small notes at the top right, where the bar or the answers on the screen are missing. |
| `talk_messages` | `"all"` | Answers as notifications when they are not on the screen: `"all"`, `"problems"` or `"none"`. |

</details>

## Privacy

In short: the sound never leaves your computer. **Your words as text and screenshots of the monitor it works on go to Anthropic**, through your Claude Code, while a request runs and for what you say in the 8 seconds after it.

- **Speech** becomes text on this computer. The sound is never sent, and neither the sound nor the text is written to disk.
- **While it listens for its name** the microphone stays on, and your desktop shows it as in use. The beginning of whatever is said nearby, about 1.6 seconds, or twice that if it sounds a little like the name, becomes text on this computer. If it does not start with the name, it is dropped there and then.
- **What follows the name** goes to Anthropic as text, through your Claude Code. So does what you say while you hold the key.
- **For 8 seconds after an answer** you can go on without the name, so what is said then goes to Anthropic too. `talk_followup_s = 0` turns that off.
- **While a request runs,** everything said near the microphone becomes text here and goes to Anthropic, also without the name and whoever says it, a film included. Not sent are only "stop", a plain "okay" or "thanks" while it is not waiting and, where people talk all the time, more than 15 seconds of talk without a pause. `talk_interject = false` turns that off. Then only two things still go there without the name: what is said in the 4 seconds after your own words, which `talk_followup_s = 0` turns off too, and what is said while Hyprfall waits for your answer to a question.
- **Claude is told to ignore** what was not meant for it, but by then it has been sent.
- **Screenshots** of the monitor it works on go to Anthropic too, a few per request, more when it waits for something slow, and count towards your plan. To save time, one may be taken at a pause while somebody speaks nearby. It stays in memory and is dropped if the words were not for Hyprfall.
- **Your Hyprland configuration in short, and the titles of your open windows,** go to Anthropic with your requests. Windows of password managers and those in `exclude_bundle_ids` are left out, and commands that contain a password or token are not sent. `talk_desk_knowledge = false` keeps the configuration here.
- **Password managers and password prompts** are painted black, by the class of their window. A password shown in a browser or a terminal is not recognised, so do not use it with one on screen.
- **A muted microphone** is switched on when it starts to listen for the name. Mute it later and it stays muted, and so does Hyprfall. With the key alone it is on only while the key is held, also if Hyprfall crashes. While another program records, Hyprfall does not listen for its name, and it never switches on a microphone you muted for a call.
- **Your keyboard** is read only while the key is held or a request runs. Which key you press is not looked at, apart from Esc and Return.
- **The last requests** in the window, with every step, are in memory only. They are gone after a restart, or when you clear them there or say "forget everything". An answer that comes as a notification may stay in your desktop's own list of notifications.
- **The log** (`journalctl --user -u hyprfall-talk`) has counts, times and problems, never your words.
- **Claude Code** runs without any tools: no shell, no files, none of your hooks, plugins, memory or MCP servers, and no session is saved. All it can do is write lines such as `click 120 300 | Log in`, and Hyprfall runs those.

## Limits

- On Linux there is no list of the buttons on screen, so Claude names what it clicks, and the safety gate judges by that name. A page that tricks Claude into a wrong name could get around a question. Keep an eye on it, and press Esc if it goes wrong.
- The speech models do not know the word "Hyprfall" and write it as "Hyperfall" or "Hyper fall". Those count, and so does "Freefall". Ordinary words that sound similar, such as "Überfall" or "Hypervisor", are left out. If your voice is written in another way, *Practise the name* in the window teaches it. This was tested with written text only, not yet with many voices.
- The microphone of a closed laptop sits next to the fan. Hyprfall tells your voice from that noise and from typing, at any level, but a voice no louder than the fan is misheard about one time in three. Loud music or a film in the room can hide the name too. Open the lid, or pick another input device.
- What is said without the name while it works can be taken wrongly, both ways: a word to somebody else as meant for Hyprfall, or a remark to Hyprfall as meant for somebody else. The name makes it certain.
- Every look at the screen is one question to Claude, about a second. Products with a model that watches live video react faster within a page.
- The icon and the answers on the screen need DMS. Other bars, such as Waybar, are not supported yet.
- Hyprland only. Sway and KDE do not offer everything it needs. Emoji cannot be typed.
- Interrupting it was tested with simulated voices and scripted answers, not measured with many people. How well a name is recognised depends on your voice and microphone.
- Developed and used on one computer so far. Expect rough edges elsewhere.

## The recordings

The pictures above come from [`scripts/animations`](scripts/animations). It starts Hyprland, DMS and Hyprfall in a box without network, real screen or input devices, plays the scenes and records them. The service, the safety gate, the bar, the card, the drawings, the mouse and the typing are the real code. The voice is a tone for each word, Claude's answers are written in [`scenes.py`](scripts/animations/scenes.py), and the library is a small made-up window. The times in them say nothing about Claude's speed.

```bash
uv venv /tmp/venv --python 3.13 && uv pip install -p /tmp/venv -e ".[dev,local-stt]"
scripts/animations/box.sh /tmp/stage /tmp/venv dbus-run-session bash /work/scripts/animations/stage.sh work
/tmp/venv/bin/python scripts/animations/gifs.py /tmp/stage assets/demo work
```

It needs `bwrap`, `kwin_wayland`, `wf-recorder`, `ffmpeg`, `magick` and DMS. The other scenes are `explain`, `correct`, `ask` and `states`.

## Changelog

**28 Dec 2026: 0.8.2**

- Changed: this repository is for Linux only. The Mac app, the Windows client, their installers, build scripts, tests and dependencies are gone. For those systems there is [Freefall](https://github.com/walidboulanouar/freefall).
- Changed: `hyprfall doctor` checks this desktop: Hyprland, screenshots, and whether pressing Esc twice can stop everything.
- Removed: `hyprfall bench live`, which needed the Mac app.
- Nothing changes in `hyprfall talk`, the app, the bar or the safety rules.

**28 Dec 2026: 0.8.1**

- New: deleting a home folder, a system folder or the whole disk is refused in every ordinary spelling, such as `rm -r -f ~` or `find ~ -delete`, and not only as `rm -rf`. No setting turns that off.
- New: a script that is downloaded and run in the same line is refused, also when it is saved to a file first. This rule comes from Freefall.
- Fixed: the list of last requests shows an answer without the asterisks of its markdown.

**28 Dec 2026: 0.8.0**

- Changed: Freefall for Hyprland is called Hyprfall now, with the command `hyprfall`, its own folders and a logo of its own. Settings, data and speech models come over by themselves, and "Freefall" still works as a name.
- Changed: ordinary words and pairs of words that only sound like the name, such as "Überfall", "Firewall" or "very well", no longer wake it.
- Changed: this README is new, with recordings of the real program.
- Removed: Freefall's website, pictures and release machinery, which belong to the original.

<details>
<summary><b>Older versions</b>, still called Freefall for Hyprland</summary>

**27 Dec 2026: 0.7.1**

- Changed: a new conversation begins after about five screenshots, and it is told what was said, done and shown before. Claude reads everything again before each answer: in two runs of 40 requests its first line took 1.4 seconds at the beginning and 2.4 at the end.
- New: an answer appears on the screen while Claude writes it. The first words of a longer explanation are there about half a second earlier.
- New: "open YouTube" and other well-known pages, and "sound off" in more wordings, run at once, without Claude.
- The journal shows for every request how many answers and pictures it took.

**27 Dec 2026: 0.7.0**

- New: talk to it while it works, with the name or without. It finishes the step it is on, looks at the screen again with your words, and carries on, corrects itself or does more. Until now words without the name were dropped without a sign when your last ones were more than 4 seconds ago. `talk_interject = false` asks for the name again.
- New: "no, …", "wait, …", "wrong, …" and "don't send that" hold it at once while you go on speaking, without the name too. "Wait a moment" keeps the request open until you say "okay" or "go on".
- New: the icon in the bar shows that it hears you while it works, and for a moment that your words have arrived.
- New: it waits for installations, downloads and other slow things, for up to 15 minutes in one request, and that time does not count against `talk_max_seconds`. Meanwhile you can work in another window or lock the screen. Until now a request ended when Claude had only looked at the screen five times in a row.
- Changed: answers, drawings and the field you write in go by themselves once there was time to read them. Until now they stayed until you closed them. `talk_answers_stay` makes that longer, or leaves them there as before. Run `freefall bar install` again after the update: the bar works with a copy of its part.
- Fixed: what you added to a request was lost when the request failed or ran out of time. Now it is the next one.
- Fixed: "delete nothing", "don't close it" or "not on Continue" could count as your yes to that very step, and what followed a yes or no to a question ("no, send it to Bob instead") was lost.
- Changed: while it works, "forget everything" counts only with the name.
- Changed: a notification about a problem goes by itself on every desktop. It is no longer sent as urgent, so "do not disturb" holds it back like any other.

**27 Dec 2026: 0.6.1**

- Changed: before a small circle, box or arrow is drawn, Claude looks at the enlarged place again. In two runs on made-up calendars, tables, lists and toolbars 107 of 108 marks were on the target, 78 without that look. Such a mark comes 0.8 to 1.6 seconds later.

**27 Dec 2026: 0.6.0**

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

**27 Dec 2026: 0.5.0**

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

- New: `freefall talk` for Linux with Hyprland. Hold Super+Space, speak, and your own Claude Code does it with the real mouse and keyboard.
- New: live mouse and keyboard on Linux through Wayland's virtual input protocols, in the user's own layout, with every character it has no key for.
- New: screenshots on Hyprland with password managers blacked out.
- New: the user's own mouse and keyboard stop the agent on Linux too.
- New settings: `talk_hotkey`, `talk_model`, `talk_effort`.

Before that: the [releases of Freefall](https://github.com/walidboulanouar/freefall/releases).

</details>

## Contributing

Pull requests are welcome. The tests run offline, without a real screen, microphone or Claude. [CONTRIBUTING.md](CONTRIBUTING.md) has the setup and the rules, [SECURITY.md](SECURITY.md) how to report a vulnerability privately.

## Licence and credits

MIT, see [LICENSE](LICENSE). Hyprfall is based on [Freefall](https://github.com/walidboulanouar/freefall) by Walid Boulanouar and its contributors, whose copyright and licence stay in place.

The speech models are downloaded, not included: Parakeet and Canary by NVIDIA (CC BY 4.0), Whisper by OpenAI, as ONNX files by istupakov and onnx-community.

Hyprland, Claude, Claude Code and all other names belong to their owners.
