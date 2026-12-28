"""A made-up window for the recordings: the loans of a library that does not
exist, and a message to it. The buttons and the field are real ones."""

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gtk  # noqa: E402

BOOKS = (
    ("The Quiet Harbour", "A novel", "due on Friday"),
    ("Rivers of Ice", "How glaciers shaped the Alps", "due in 3 weeks"),
    ("Bread at Home", "60 recipes", "due on Friday"),
)
CSS = """
window { background: #f6f4ef; color: #23262d; font-family: "Adwaita Sans"; font-size: 17px; }
.head { font-size: 29px; font-weight: 700; }
.row { background: #ffffff; border-radius: 12px; padding: 14px 18px; border: 1px solid #e3dfd5; }
.title { font-weight: 700; font-size: 18px; }
.soft { color: #6b7080; }
.extended { color: #1b7a46; font-weight: 700; }
button { background: #2f5fd0; color: #ffffff; border: none; box-shadow: none; border-radius: 9px; padding: 8px 20px; }
button:hover { background: #244fb5; }
button:disabled { background: #e8e6df; color: #8b8e97; }
entry { background: #ffffff; color: #23262d; border-radius: 9px; padding: 9px 12px; }
"""


def label(text, *classes):
    return Gtk.Label(label=text, xalign=0, css_classes=list(classes))


def row(title, about, due):
    box = Gtk.Box(spacing=16, css_classes=["row"])
    words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
    words.append(label(title, "title"))
    words.append(label(about, "soft"))
    until = label(due, "soft")
    button = Gtk.Button(label="Extend", valign=Gtk.Align.CENTER)

    def extend(_):
        until.set_label("extended to 4 weeks")
        until.set_css_classes(["extended"])
        button.set_sensitive(False)

    button.connect("clicked", extend)
    for part in (words, until, button):
        box.append(part)
    return box


def show(app):
    style = Gtk.CssProvider()
    style.load_from_string(CSS)
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), style, 800)
    page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    for side in ("top", "bottom", "start", "end"):
        getattr(page, f"set_margin_{side}")(34)
    page.append(label("Lakeside Library", "head"))
    page.append(label("Your loans", "soft"))
    for book in BOOKS:
        page.append(row(*book))
    page.append(label("Message to the library", "soft"))
    line = Gtk.Box(spacing=12)
    line.append(Gtk.Entry(hexpand=True, placeholder_text="Write a message"))
    line.append(Gtk.Button(label="Send"))
    page.append(line)
    window = Gtk.ApplicationWindow(application=app, title="Lakeside Library", child=page, decorated=False)
    window.present()


app = Gtk.Application(application_id="org.example.Library")
app.connect("activate", show)
app.run()
