"""The window of `hyprfall talk`: what it is doing, and every setting.

Runs in the system's Python, on its own (launch.py): only GTK 4, libadwaita
and the standard library here. It holds nothing itself. The running service
says over its socket (control.py) which settings there are, and saves them.
"""

import importlib.util
import json
import locale
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

HERE = Path(__file__).parent
SOCKET = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "hyprfall" / "talk.sock"
SERVICE = "hyprfall-talk"
PAGES = (
    ("status", "user-home-symbolic"),
    ("voice", "audio-input-microphone-symbolic"),
    ("behaviour", "security-high-symbolic"),
    ("claude", "user-available-symbolic"),
    ("screen", "video-display-symbolic"),
    ("system", "emblem-system-symbolic"),
)
AFTER = {  # setting -> the row below it that is none
    "talk_name_variants": "learn",
    "talk_microphone": "level",
    "talk_memory_minutes": "reset",
    "talk_text_background": "demo",
}
OWN_KEYS = re.compile(r"(?:F\d+|Pause|Scroll_Lock|Insert|Menu|XF86\w+)\Z")  # fine without Super, Ctrl or Alt
PHASE_COLORS = {"ready": "success", "listening": "success", "heard": "success"}
PHASE_COLORS |= {"thinking": "accent", "working": "accent"}
PHASE_COLORS |= {"asking": "warning", "problem": "error", "deaf": "error"}
CSS = """
.phase { font-size: 22pt; font-weight: 700; }
.said { font-size: 13pt; }
textview.about { background: transparent; padding: 10px; }
.log { font-family: monospace; font-size: 10pt; padding: 12px; }
"""


def _texts():
    spec = importlib.util.spec_from_file_location("hyprfall_texts", HERE / "texts.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


texts = _texts()
TEXTS = texts.TEXTS


class Words:
    def __init__(self):
        language = (os.environ.get("LANGUAGE") or locale.getlocale()[0] or os.environ.get("LANG") or "")[:2].lower()
        self.language = language if language in TEXTS else "en"

    def __call__(self, name, /, **values):
        text = TEXTS[self.language].get(name) or TEXTS["en"].get(name) or name
        return text.format(**values) if values else text

    def maybe(self, name):
        return TEXTS[self.language].get(name, "")


T = Words()


def in_full():
    """What is chosen in a row, readable: as it comes, the row cuts it after
    20 letters, and much sooner beside a long line below the title."""

    def setup(_, item):
        item.set_child(Gtk.Label(xalign=1, ellipsize=Pango.EllipsizeMode.END, max_width_chars=32))

    def bind(_, item):
        text, label = item.get_item().get_string(), item.get_child()
        label.set_label(text)
        label.set_width_chars(min(len(text), 24))

    factory = Gtk.SignalListItemFactory()
    factory.connect("setup", setup)
    factory.connect("bind", bind)
    return factory


class Line:
    """The connection to the service. Comes back by itself after a restart."""

    def __init__(self, on_message, on_gone):
        self._on_message, self._on_gone = on_message, on_gone
        self._stream = self._reader = None
        self._waiting, self._number = {}, 0
        self._connect()

    @property
    def open(self):
        return self._stream is not None

    def _connect(self):
        address = Gio.UnixSocketAddress.new(str(SOCKET))
        Gio.SocketClient.new().connect_async(address, None, self._connected)
        return GLib.SOURCE_REMOVE

    def _connected(self, client, result):
        try:
            self._stream = client.connect_finish(result)
        except GLib.Error:
            self._lost()
            return
        self._reader = Gio.DataInputStream.new(self._stream.get_input_stream())
        self._read()
        self.send("watch", self._watching)

    def _watching(self, answer):
        if "state" in answer:
            self._on_message({"connected": True})
            self._on_message(answer)

    def _read(self):
        self._reader.read_line_async(GLib.PRIORITY_DEFAULT, None, self._line)

    def _line(self, reader, result):
        try:
            data, _ = reader.read_line_finish_utf8(result)
        except GLib.Error:
            data = None
        if data is None:
            self._lost()
            return
        message = json.loads(data)
        if "answer" in message:
            then = self._waiting.pop(message["answer"], None)
            if then is not None:
                then(message)
        else:
            self._on_message(message)
        self._read()

    def _lost(self):
        self._stream = self._reader = None
        self._waiting.clear()
        self._on_gone()
        GLib.timeout_add(1000, self._connect)

    def send(self, what, then=None, **more):
        if self._stream is None:
            return
        self._number += 1
        if then is not None:
            self._waiting[self._number] = then
        data = json.dumps({"do": what, "id": self._number, **more}).encode() + b"\n"
        try:
            self._stream.get_output_stream().write_all(data, None)
        except GLib.Error:
            pass  # the reader hears of it


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=T("app"), default_width=980, default_height=720)
        self.state, self.choices = {}, None
        self.fields = {}  # setting -> (a function that shows a value)
        self.built_for, self.closed = None, False
        self._quiet = False  # showing values, not changing them
        self._later = {}
        self.toasts = Adw.ToastOverlay()
        self.set_content(self.toasts)
        self.line = Line(self.on_message, self.on_gone)
        self.show_closed()

    # --- from the service

    def on_message(self, message):
        if message.get("connected"):
            self.line.send("choices", self.on_choices)
        elif "level" in message:
            self.show_level(message["level"])
        elif "state" in message:
            self.state = message["state"]
            T.language = self.state["language"]
            if self.built_for not in (None, T.language):
                self.build()  # they have picked another language
            self.show_state()

    def on_choices(self, answer):
        if "choices" in answer:
            self.choices = answer["choices"]
            self.build()
            self.show_state()

    def on_gone(self):
        self.show_closed()

    # --- the parts of the window

    def show_closed(self):
        if self.closed:
            return  # every second again: a click on the button has to survive that
        self.closed, self.built_for = True, None
        page = Adw.StatusPage(title=T("not_running"), icon_name="audio-input-microphone-symbolic")
        button = Gtk.Button(label=T("start"), halign=Gtk.Align.CENTER)
        button.add_css_class("pill")
        button.add_css_class("suggested-action")
        button.connect("clicked", lambda _: self.service("start"))
        page.set_child(button)
        view = Adw.ToolbarView(content=page)
        view.add_top_bar(Adw.HeaderBar())
        self.toasts.set_child(view)

    def build(self):
        shown = self.stack.get_visible_child_name() if self.built_for else "status"
        self.fields, self.built_for, self.closed = {}, T.language, False
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.list.add_css_class("navigation-sidebar")
        for name, icon in PAGES:
            box = Gtk.Box(spacing=12, margin_top=10, margin_bottom=10, margin_start=6)
            box.append(Gtk.Image(icon_name=icon))
            box.append(Gtk.Label(label=T(f"page_{name}"), xalign=0))
            self.list.append(box)
            build = {"status": self.status_page, "system": self.system_page}.get(name)
            self.stack.add_named(build() if build else self.settings_page(name), name)
        self.list.connect("row-selected", self.on_page)
        side = Adw.ToolbarView(content=Gtk.ScrolledWindow(child=self.list, hscrollbar_policy=Gtk.PolicyType.NEVER))
        side.add_top_bar(Adw.HeaderBar())
        self.title = Adw.WindowTitle()
        main = Adw.ToolbarView(content=self.stack)
        main.add_top_bar(Adw.HeaderBar(title_widget=self.title))
        self.split = Adw.NavigationSplitView(
            sidebar=Adw.NavigationPage(child=side, title=T("app")),
            content=Adw.NavigationPage(child=main, title=T("app")),
            min_sidebar_width=190,
            max_sidebar_width=230,
        )
        self.toasts.set_child(self.split)
        self.list.select_row(self.list.get_row_at_index([n for n, _ in PAGES].index(shown)))

    def on_page(self, _, row):
        if row is not None:
            name = PAGES[row.get_index()][0]
            self.stack.set_visible_child_name(name)
            self.title.set_title(T(f"page_{name}"))
            self.split.set_show_content(True)
            self.line.send("levels", on=name in ("status", "voice"))

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=4))

    # --- overview

    def status_page(self):
        page = Adw.PreferencesPage()
        top = Adw.PreferencesGroup()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=18, margin_bottom=6)
        self.phase = Gtk.Label(css_classes=["phase"])
        self.said = Gtk.Label(css_classes=["said"], wrap=True, justify=Gtk.Justification.CENTER, max_width_chars=60)
        self.microphone = Gtk.Label(css_classes=["dim-label"], wrap=True, justify=Gtk.Justification.CENTER)
        self.meter = Gtk.LevelBar(min_value=0, max_value=1, width_request=260, halign=Gtk.Align.CENTER)
        icon = Adw.ButtonContent(icon_name="microphone-sensitivity-muted-symbolic", label=T("mute"))
        self.mute = Gtk.ToggleButton(child=icon, halign=Gtk.Align.CENTER, tooltip_text=T("mute_about"))
        self.mute.connect("toggled", lambda b: self._quiet or self.line.send("mute", self.on_muted, on=b.get_active()))
        self.stop = Gtk.Button(label=T("stop"), halign=Gtk.Align.CENTER, css_classes=["pill", "destructive-action"])
        self.stop.connect("clicked", lambda _: self.line.send("stop"))
        self.question = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        for name, yes in (("no", False), ("yes", True)):
            button = Gtk.Button(label=T(name), css_classes=["pill"] + ["suggested-action"] * yes)
            button.connect("clicked", lambda _, yes=yes: self.line.send("answer", yes=yes))
            self.question.append(button)
        for widget in (self.phase, self.said, self.meter, self.microphone, self.question, self.stop, self.mute):
            box.append(widget)
        top.add(box)
        page.add(top)
        ask = Adw.PreferencesGroup()
        entry = Adw.EntryRow(title=T("write"), show_apply_button=False)
        send = Gtk.Button(icon_name="go-next-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"])
        send.set_tooltip_text(T("send"))
        entry.add_suffix(send)

        def go(*_):
            if text := entry.get_text().strip():
                entry.set_text("")
                self.line.send("say", self.on_said, text=text)

        entry.connect("entry-activated", go)
        send.connect("clicked", go)
        ask.add(entry)
        page.add(ask)
        clear = Gtk.Button(label=T("clear"), valign=Gtk.Align.CENTER, css_classes=["flat"])
        clear.connect("clicked", lambda _: self.line.send("forget"))
        self.past = Adw.PreferencesGroup(title=T("history"), description=T("history_about"), header_suffix=clear)
        self.past_rows, self.past_shown = [], None
        page.add(self.past)
        return page

    def on_said(self, answer):
        if "error" in answer:
            self.toast(answer["error"])

    def on_muted(self, answer):
        if "error" in answer:
            self.toast(answer["error"])
            self.show_state()  # it must not say "muted" while it listens

    def show_state(self):
        if not self.built_for:
            return
        s, settings = self.state, self.state["settings"]
        # A service from before an update knows neither: it has to be restarted, from here.
        shown, muted = s.get("indicator", s["phase"]), s.get("muted", False)
        self.phase.set_label(T(f"phase_{shown}"))
        self.phase.set_css_classes(["phase", PHASE_COLORS.get(shown, "dim-label")])
        text = s["question"] or (T("quoted", said=s["said"]) if s["said"] else "") or "\n".join(s["problems"])
        if not text and shown != "deaf":
            name = settings["talk_name"] if settings["talk_always_listen"] and not muted else ""
            text = T("how_muted") if muted and not s["key"] else texts.how_to(T, name, s["key"]).replace(" · ", "\n")
        self.said.set_label(text)
        self.said.set_visible(bool(text))
        state, label = s["microphone"]
        self.microphone.set_label(T("mic_silent" if s.get("silent") and state == "on" else f"mic_{state}", label=label))
        self.microphone.set_visible(state != "off" or bool(s["key"]))
        self.meter.set_visible(state == "on")
        self.voice_row.set_visible(state == "on")
        about = T.maybe("set_stt_about")
        if s["download"]:
            about = T("downloading", name=T(s["download"][0]), percent=round(100 * s["download"][1]))
        self.speech_row.set_subtitle(about)
        # As long as a request runs, also while somebody speaks: it must not vanish under their pointer.
        self.stop.set_visible(s["phase"] != "asking" and (bool(s["said"]) or shown == "working"))
        self.question.set_visible(s["phase"] == "asking")
        self.mute.set_visible(muted or settings["talk_always_listen"])
        self.show_past(s["history"])
        self._quiet = True
        self.mute.set_active(muted)
        for key, show in self.fields.items():
            show(settings[key])
        self._quiet = False
        if hasattr(self, "version"):
            self.version.set_subtitle(T("running_since", version=s["version"]))

    def show_past(self, history):
        if history == self.past_shown:
            return
        for row in self.past_rows:
            self.past.remove(row)
        self.past_rows, self.past_shown = [], history
        for item in history:
            row = Adw.ExpanderRow(title=GLib.markup_escape_text(item["said"]), title_lines=2, subtitle_lines=3)
            row.set_subtitle(GLib.markup_escape_text(texts.without_marks(item["text"])))
            row.add_prefix(Gtk.Image(icon_name="object-select-symbolic" if item["ok"] else "dialog-warning-symbolic"))
            when = time.strftime("%H:%M", time.localtime(item["at"]))
            row.add_suffix(Gtk.Label(label=f"{when}  ·  {T('seconds', n=item['seconds'])}", css_classes=["dim-label"]))
            for step in item["steps"]:
                row.add_row(Adw.ActionRow(title=GLib.markup_escape_text(step), title_lines=2))
            row.set_enable_expansion(bool(item["steps"]))
            self.past.add(row)
            self.past_rows.append(row)
        if not history:
            self.past_rows = [Adw.ActionRow(title=T("history_empty"), css_classes=["dim-label"]), self.demo_row()]
            for row in self.past_rows:
                self.past.add(row)

    def show_level(self, level):
        if self.built_for:
            self.meter.set_value(level)
            self.voice_meter.set_value(level)

    # --- settings, as the service lists them

    def settings_page(self, page_name):
        page, groups = Adw.PreferencesPage(), {}
        for setting in self.choices["settings"]:
            if setting["page"] != page_name:
                continue
            name = setting["group"]
            if name not in groups:
                about = T.maybe(f"group_{name}_about")
                groups[name] = Adw.PreferencesGroup(title=T(f"group_{name}"), description=about)
                page.add(groups[name])
            if setting["key"] == "talk_overlay":
                groups[name].add(self.bar_row())
            groups[name].add(getattr(self, f"{setting['kind']}_row")(setting))
            if (after := AFTER.get(setting["key"])) is not None:
                groups[name].add(getattr(self, f"{after}_row")())
        return page

    def change(self, key, value, wait_ms=0):
        """Save it, once nothing more has come for a moment."""
        if self._quiet:
            return
        if key in self._later:
            GLib.source_remove(self._later.pop(key))

        def send():
            self._later.pop(key, None)
            self.line.send("set", lambda answer: self.on_saved(answer), key=key, value=value)
            return GLib.SOURCE_REMOVE

        if wait_ms:
            self._later[key] = GLib.timeout_add(wait_ms, send)
        else:
            send()

    def on_saved(self, answer):
        if "error" in answer:
            self.toast(T("not_saved", why=answer["error"]))
            self.show_state()  # back to what is set

    def names_of(self, setting):
        return {"title": T(f"set_{setting['key']}"), "subtitle": T.maybe(f"set_{setting['key']}_about")}

    def switch_row(self, setting):
        row, key = Adw.SwitchRow(**self.names_of(setting)), setting["key"]
        row.connect("notify::active", lambda r, _: self.change(key, r.get_active()))
        self.fields[key] = row.set_active
        return row

    def pick_row(self, setting, options, change=None):
        """`options`: [(value, what it is called)]. A value of their own that
        is no option gets a line too."""
        change = change or self.change
        row, key = Adw.ComboRow(**self.names_of(setting)), setting["key"]
        values = [v for v, _ in options]
        model = Gtk.StringList.new([name for _, name in options])
        row.set_model(model)
        row.set_list_factory(row.get_factory())  # the list stays as it is
        row.set_factory(in_full())

        def show(value):
            if value not in values:
                values.append(value)
                model.append(T("own_value", value=value))
            row.set_selected(values.index(value))

        row.connect("notify::selected", lambda r, _: change(key, values[r.get_selected()]))
        self.fields[key] = show
        return row

    def choice_row(self, setting):
        key = setting["key"]
        names = {o: T(f"lang_{o}" if key == "stt_language" else o) for o in setting["options"]}
        if key == "talk_takeover":
            names["stop"] = T("stop")
        if key == "stt":
            self.speech_row = self.pick_row(setting, list(names.items()), self.pick_speech)
            return self.speech_row
        return self.pick_row(setting, list(names.items()))

    def pick_speech(self, key, value):
        """A model that is not here yet is loaded first, if they want that."""
        there = next((m for m in self.choices["speech"] if m[0] == value), None)
        if self._quiet or there is None or there[1]:
            self.change(key, value)
            return
        size = f"{there[2] / 1000:.1f} GB" if there[2] >= 1000 else f"{there[2]} MB"
        dialog = Adw.AlertDialog(heading=T("download_ask", name=T(value)), body=T("download_about", size=size))
        dialog.add_response("cancel", T("cancel"))
        dialog.add_response("download", T("download"))
        dialog.set_response_appearance("download", Adw.ResponseAppearance.SUGGESTED)

        def loaded(answer):
            there[1] = "error" not in answer
            if not there[1]:
                self.toast(answer["error"])

        def answered(_, response):
            if response == "download":
                self.line.send("download", loaded, model=value)
            self.show_state()  # until then it stays with the old one

        dialog.connect("response", answered)
        dialog.present(self)

    def microphone_row(self, setting):
        return self.pick_row(setting, [("", T("default_mic")), *map(tuple, self.choices["microphones"])])

    def monitor_row(self, setting):
        monitors = [(n, T("monitor_n", n=n, name=name)) for n, name in self.choices["monitors"]]
        return self.pick_row(setting, [(0, T("under_pointer")), *monitors])

    def number_row(self, setting):
        key = setting["key"]
        row = Adw.SpinRow.new_with_range(setting["low"], setting["high"], setting["step"])
        row.set_title(T(f"set_{key}"))
        row.set_subtitle(T.maybe(f"set_{key}_about"))
        row.connect("notify::value", lambda r, _: self.change(key, r.get_value(), 500))
        self.fields[key] = lambda value: key in self._later or row.set_value(value)
        return row

    def text_row(self, setting, read=str.strip, write=str):
        row, key = Adw.EntryRow(title=T(f"set_{setting['key']}"), show_apply_button=True), setting["key"]
        if about := T.maybe(f"set_{key}_about"):
            row.set_tooltip_text(about)
        row.connect("apply", lambda r: self.change(key, read(r.get_text())))

        def show(value):
            if not row.get_delegate().has_focus() and row.get_text() != write(value):
                row.set_show_apply_button(False)  # it is for what they type, not for this
                row.set_text(write(value))
                row.set_show_apply_button(True)

        self.fields[key] = show
        return row

    def words_row(self, setting):
        return self.text_row(
            setting, read=lambda text: [w.strip() for w in text.split(",") if w.strip()], write=", ".join
        )

    def long_text_row(self, setting):
        key = setting["key"]
        view = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, css_classes=["about"], height_request=150)
        view.set_tooltip_text(T(f"set_{key}_about"))
        view.set_accepts_tab(False)
        text = view.get_buffer()
        all_of_it = lambda: text.get_text(text.get_start_iter(), text.get_end_iter(), False)  # noqa: E731
        text.connect("changed", lambda _: self.change(key, all_of_it(), 1200))
        self.fields[key] = lambda value: view.has_focus() or all_of_it() == value or text.set_text(value)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        about = Gtk.Label(label=T(f"set_{key}_about"), xalign=0, wrap=True, css_classes=["dim-label"])
        box.append(about)
        frame = Gtk.Box(css_classes=["card"], overflow=Gtk.Overflow.HIDDEN)
        view.set_hexpand(True)
        frame.append(view)
        box.append(frame)
        return box

    def color_row(self, setting):
        """Without a value it is the theme's colour, and only the theme knows
        which one that is."""
        row, key = Adw.ActionRow(**self.names_of(setting)), setting["key"]
        theme = Gtk.Label(label=T("theme_color"), css_classes=["dim-label"])
        change = Gtk.Button(label=T("change"), valign=Gtk.Align.CENTER)
        back = Gtk.Button(icon_name="edit-undo-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"])
        back.set_tooltip_text(T("theme_color_back"))
        dialog = Gtk.ColorDialog(title=row.get_title(), with_alpha=False)
        pick = Gtk.ColorDialogButton(dialog=dialog, valign=Gtk.Align.CENTER)
        for widget in (theme, change, back, pick):
            row.add_suffix(widget)

        def show(value):
            color = Gdk.RGBA(0, 0, 0, 0)
            if value:
                color.parse(value)
            pick.set_rgba(color)
            for widget, with_value in ((theme, False), (change, False), (back, True), (pick, True)):
                widget.set_visible(with_value == bool(value))

        def picked(*_):
            color = pick.get_rgba()
            self.change(key, "#" + "".join(f"{round(255 * c):02x}" for c in (color.red, color.green, color.blue)))

        def chosen(_, result):
            try:
                pick.set_rgba(dialog.choose_rgba_finish(result))
            except GLib.Error:
                pass  # they have closed it

        pick.connect("notify::rgba", picked)
        change.connect("clicked", lambda _: dialog.choose_rgba(self, None, None, chosen))
        back.connect("clicked", lambda _: self.change(key, ""))
        self.fields[key] = show
        return row

    def keys_row(self, setting):
        row, key = Adw.ActionRow(**self.names_of(setting)), setting["key"]
        shown = Gtk.Label(css_classes=["dim-label"])
        change = Gtk.Button(label=T("change"), valign=Gtk.Align.CENTER)
        remove = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"])
        remove.set_tooltip_text(T("remove"))
        for widget in (shown, change, remove):
            row.add_suffix(widget)
        change.connect("clicked", lambda _: self.ask_for_keys(key))
        remove.connect("clicked", lambda _: self.change(key, ""))

        def show(value):
            shown.set_label(self.state["key"] if value else T("no_key"))
            remove.set_sensitive(bool(value))

        self.fields[key] = show
        return row

    def ask_for_keys(self, key):
        dialog = Adw.AlertDialog(heading=T("set_talk_hotkey"), body=T("press_keys"))
        dialog.add_response("cancel", T("cancel"))
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)

        def pressed(_, value, code, state):
            name = Gdk.keyval_name(Gdk.keyval_to_lower(value)) or ""
            if name in ("Escape", "") or name.startswith(("Shift", "Control", "Alt", "Super", "Meta", "ISO", "Hyper")):
                return name != "Escape"
            held = Gdk.ModifierType
            parts = [("SUPER", held.SUPER_MASK), ("CTRL", held.CONTROL_MASK), ("ALT", held.ALT_MASK)]
            parts = [text for text, mask in parts if state & mask]
            if not parts and not OWN_KEYS.match(name):
                dialog.set_body(T("keys_alone"))
                return True
            parts += ["SHIFT"] * bool(state & held.SHIFT_MASK)
            dialog.close()
            self.change(key, " + ".join([*parts, name.upper()]))
            return True

        keys.connect("key-pressed", pressed)
        dialog.add_controller(keys)
        dialog.present(self)

    # --- what stands between the settings

    def level_row(self):
        self.voice_meter = Gtk.LevelBar(min_value=0, max_value=1, width_request=200, valign=Gtk.Align.CENTER)
        self.voice_row = Adw.ActionRow(title=T("level"))
        self.voice_row.add_suffix(self.voice_meter)
        return self.voice_row

    def bar_row(self):
        """The symbol in the desktop's own bar. The service knows whether there
        is such a bar, and puts it there or takes it out."""
        row = Adw.SwitchRow(title=T("bar"), subtitle=T("bar_about"), sensitive=False)

        def ask(action, problem=""):
            def show(answer):
                if "error" in answer and action != "status":
                    ask("status", answer["error"])  # why it did not work stays there, and they can try again
                    return
                there = answer.get("available", False)
                row.set_sensitive(there)
                row.set_subtitle(GLib.markup_escape_text(problem) or T("bar_about" if there else "bar_missing"))
                self._quiet, before = True, self._quiet
                row.set_active(answer.get("installed", False))
                self._quiet = before

            row.set_sensitive(False)
            self.line.send("bar", show, action=action)

        row.connect("notify::active", lambda r, _: self._quiet or ask("install" if r.get_active() else "remove"))
        ask("status")
        return row

    def button_row(self, name, clicked):
        """`name`: of the texts for its title, the line below and the button."""
        row = Adw.ActionRow(title=T(name), subtitle=T(f"{name}_about"))
        button = Gtk.Button(label=T(f"{name}_start"), valign=Gtk.Align.CENTER)
        button.connect("clicked", lambda _: clicked())
        row.add_suffix(button)
        return row

    def reset_row(self):
        def done(answer):
            self.toast(answer.get("error") or T("forgotten"))

        return self.button_row("reset", lambda: self.line.send("reset", done))

    def demo_row(self):
        def started(answer):
            row.set_subtitle(GLib.markup_escape_text(answer.get("error") or T("demo_about")))

        row = self.button_row("demo", lambda: self.line.send("demo", started))
        return row

    def learn_row(self):
        row = Adw.ActionRow(title=T("learn"), subtitle=T("learn_about"))
        button = Gtk.Button(label=T("learn_start"), valign=Gtk.Align.CENTER)
        row.add_suffix(button)

        def ask(n, heard):
            row.set_subtitle(T("learn_say", name=self.state["settings"]["talk_name"], n=n))
            self.line.send("learn", lambda answer: got(n, heard, answer))

        def got(n, heard, answer):
            text = " ".join(str(answer.get("heard") or "").strip(" .,!?").split())
            if "error" in answer or not text:
                row.set_subtitle(answer.get("error") or T("learn_nothing"))
                button.set_sensitive(True)
                return
            heard.append(text)
            row.set_subtitle(T("learn_heard", what=text))
            GLib.timeout_add(900, lambda: (ask(n + 1, heard) if n < 3 else done(heard)) and False)

        def done(heard):
            known = self.state["settings"]["talk_name_variants"]
            name = self.state["settings"]["talk_name"]
            # A whole sentence instead of the name would call it all day long.
            new = [h for h in heard if len(h.split()) <= len(name.split()) + 1]
            new = [h for h in dict.fromkeys(new) if h.lower() != name.lower()]
            if new:
                self.change("talk_name_variants", list(dict.fromkeys([*known, *new])))
            row.set_subtitle(f"{T('learn_done')}: {', '.join(heard)}")
            button.set_sensitive(True)

        def start(_):
            button.set_sensitive(False)
            ask(1, [])

        button.connect("clicked", start)
        return row

    # --- the service itself

    def system_page(self):
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(title=T("group_service"))
        self.version = Adw.ActionRow(title=T("running"))
        again = Gtk.Button(label=T("restart"), valign=Gtk.Align.CENTER)
        again.connect("clicked", lambda _: self.service("restart"))
        self.version.add_suffix(again)
        group.add(self.version)
        self.auto = Adw.SwitchRow(title=T("autostart"), subtitle=T("autostart_about"))
        self.show_autostart()
        self.auto.connect(
            "notify::active", lambda r, _: self._quiet or self.service("enable" if r.get_active() else "disable")
        )
        group.add(self.auto)
        page.add(group)
        info = Adw.PreferencesGroup(title=T("group_info"))
        for title, about, action in (
            (T("log"), T("log_about"), self.show_log),
            (T("config_file"), self.state.get("config", ""), self.open_config),
        ):
            row = Adw.ActionRow(title=title, subtitle=about)
            button = Gtk.Button(label=T("open"), valign=Gtk.Align.CENTER)
            button.connect("clicked", lambda _, action=action: action())
            row.add_suffix(button)
            info.add(row)
        page.add(info)
        return page

    def service(self, what):
        def done(process, result):
            try:
                _, _, said = process.communicate_utf8_finish(result)
            except GLib.Error as error:
                said = error.message
            if process.get_exit_status():
                self.toast((said or "").strip()[:300] or f"systemctl {what}")
                self.show_autostart()

        flags = Gio.SubprocessFlags.STDERR_PIPE | Gio.SubprocessFlags.STDOUT_PIPE
        try:
            process = Gio.Subprocess.new(["systemctl", "--user", what, SERVICE], flags)
        except GLib.Error as error:
            self.toast(error.message)
            return
        process.communicate_utf8_async(None, None, done)

    def show_autostart(self):
        argv = ["systemctl", "--user", "is-enabled", SERVICE]
        enabled = subprocess.run(argv, capture_output=True, text=True).stdout.strip() == "enabled"
        self._quiet, before = True, self._quiet
        self.auto.set_active(enabled)
        self._quiet = before

    def show_log(self):
        out = subprocess.run(
            ["journalctl", "--user", "-u", SERVICE, "-n", "300", "--no-pager", "-o", "cat"],
            capture_output=True,
            text=True,
            errors="replace",
        ).stdout
        view = Gtk.TextView(editable=False, monospace=True, css_classes=["log"], wrap_mode=Gtk.WrapMode.WORD_CHAR)
        view.get_buffer().set_text(out)
        scroll = Gtk.ScrolledWindow(child=view, vexpand=True)
        bars = Adw.ToolbarView(content=scroll)
        bars.add_top_bar(Adw.HeaderBar())
        Adw.Dialog(title=T("log"), child=bars, content_width=760, content_height=560).present(self)
        GLib.timeout_add(150, lambda: view.scroll_to_iter(view.get_buffer().get_end_iter(), 0, False, 0, 0) and False)

    def open_config(self):
        Gtk.FileLauncher.new(Gio.File.new_for_path(self.state["config"])).launch(self, None, None)


class App(Adw.Application):
    def do_activate(self):
        window = self.get_active_window()
        if window is None:
            style = Gtk.CssProvider()
            style.load_from_string(CSS)
            Gtk.StyleContext.add_provider_for_display(
                Gdk.Display.get_default(), style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
            window = Window(self)
        window.present()


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "io.github.babafish12.Hyprfall"
    GLib.set_prgname(name)
    sys.exit(App(application_id=name).run(None))
