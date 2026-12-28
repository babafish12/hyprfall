"""`hyprfall talk`: say what you want, and it happens (Linux with Hyprland).

The agent is the user's own Claude Code, signed in the way they signed it in.
It has no tools. It writes one command per line, and hyprfall runs each line
on the real screen the moment it is complete.

Hearing
  hotkey.py    the key to hold, bound in the running compositor
  voice.py     whether somebody speaks, also right next to a fan
  listen.py    the microphone all the time: the name, pauses, going on without it
  interject.py what is said while it works: stop, no, okay
  quick.py     requests so plain that they need no Claude

Doing
  app.py       the service: brings the parts together, one request at a time
  agent.py     Claude Code, one process per conversation
  prompt.py    what it is told
  lines.py     what it writes
  run.py       one request, from the first line to "done"
  desktop.py   that request's screenshots, input and safety checks
  consent.py   which steps ask first, and when the user's words were the yes

Showing
  screen.py    notes, notifications and the yes/no question
  words.py     everything the user reads, in their language (texts.py)
  window.py    the window, in the system's Python with GTK (launch.py starts it)
  control.py   the line between the window and the service
  settings.py  every setting, what it allows, and writing it to the config file
"""
