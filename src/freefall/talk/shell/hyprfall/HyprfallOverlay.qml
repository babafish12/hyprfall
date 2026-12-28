import QtQuick
import Quickshell
import Quickshell.Hyprland
import qs.Services

// Shows what the running service (talk/overlay.py) wants to be seen: the
// answer, the marks over the apps, a caption and the box to write in.
//
// It decides nothing itself, except when somebody is done reading: the service
// says how long that takes. Before the service takes a picture or clicks, it
// says "hide" and waits for "hidden": from then on nothing of ours is on the
// screen and nothing of ours takes a click.
Item {
    id: root

    property string pluginId: ""
    property var pluginService: null

    property int _hiding: 0 // the number of the "hide" that waits for its answer
    readonly property bool _locked: IdleService.isShellLocked || SessionService.locked

    function _screen(name) {
        const screens = Quickshell.screens, wanted = name || Hyprland.focusedMonitor?.name;
        return screens.find(screen => screen.name === wanted) ?? screens[0] ?? null;
    }

    function _take(order) {
        switch (order.op) {
        case "set":
            _next = order.card || order.marks?.length ? order : null;
            Qt.callLater(_show);
            break;
        case "clear":
            _next = null;
            Qt.callLater(_show);
            strip.caption = null;
            break;
        case "stay":
            strip.stays = order.box;
            break;
        case "toast":
            if (!strip.open)
                strip.wanted = order.screen || (Hyprland.focusedMonitor?.name ?? "");
            strip.captionHidden = false;
            strip.caption = order;
            fading.interval = 1000 * order.seconds;
            fading.restart();
            break;
        case "input":
            if (order.open)
                _open(order);
            else
                _close();
            break;
        case "hide":
            stage.hidden = strip.boxHidden = strip.captionHidden = true;
            _hiding = order.id;
            _answer();
            break;
        case "unhide":
            _hiding = 0;
            strip.boxHidden = false;
            if (order.only !== "input")
                stage.hidden = strip.captionHidden = false;
            break;
        }
    }

    // The compositor would let the windows fade in on top of what is drawn here.
    function _still() {
        Quickshell.execDetached(["hyprctl", "eval", "hl.layer_rule({ name = 'hyprfall', match = { namespace = '^hyprfall:' }, no_anim = true })"]);
    }
    Component.onCompleted: _still()

    Connections {
        target: Hyprland

        function onRawEvent(event) {
            if (event.name === "configreloaded")
                root._still();
        }
    }

    // Paragraphs and marks often come several at once. They are drawn together,
    // and a "hide" that follows does not have to wait for each of them.
    property var _next: null

    function _show() {
        if (_next && stage.content === null)
            Hyprland.refreshMonitors(); // the bar may have moved since
        if (_next)
            stage.wanted = _next.screen ?? "";
        stage.content = _next;
    }

    // The service hears of which drawing, and what has come since is shown.
    function _gone(how) {
        const id = stage.content.id;
        if (_next === stage.content)
            _next = null;
        _show();
        link.send({
            "do": how,
            "id": id
        });
    }

    readonly property bool _clean: stage.clean && strip.clean
    on_CleanChanged: _answer()

    function _answer() {
        if (_hiding && _clean) {
            link.send({
                "do": "hidden",
                "id": _hiding
            });
            _hiding = 0;
        }
    }

    function _open(order) {
        if (!strip.open)
            strip.wanted = order.screen || (Hyprland.focusedMonitor?.name ?? "");
        strip.boxHidden = false;
        strip.box.hint = order.hint ?? "";
        strip.open = strip.box.typing = true;
    }

    function _close() {
        strip.open = strip.box.typing = false;
        strip.box.clear();
    }

    // Everything they have on the screen belongs to a service that runs.
    function _nothing() {
        _hiding = 0;
        _next = null;
        _show();
        strip.caption = null;
        _close();
        stage.hidden = strip.boxHidden = strip.captionHidden = false;
    }

    OverlayLink {
        id: link

        onOpened: send({
            "do": "overlay",
            "id": 1
        })
        onReceived: message => {
            if (message.overlay)
                root._take(message.overlay);
        }
        onUpChanged: {
            if (!up)
                root._nothing();
        }
    }

    // What the service is doing, for the box, and only while there is one: who
    // asks for this counts as a bar, which shows it in place of a note.
    OverlayLink {
        wanted: strip.open && link.up
        onOpened: send({
            "do": "watch",
            "brief": true,
            "id": 1
        })
        onReceived: message => {
            if (message.state)
                strip.box.brief = message.state;
        }
    }

    Timer {
        id: fading
        onTriggered: strip.caption = null
    }

    OverlayStage {
        id: stage

        property string wanted: ""

        screen: root._screen(wanted)
        there: !wanted || Quickshell.screens.some(screen => screen.name === wanted)
        taken: strip.open && strip.screen === screen ? strip.taken : null
        locked: root._locked
        onDismissed: root._gone("dismissed")
        onExpired: root._gone("expired")
    }

    OverlayStrip {
        id: strip

        property string wanted: ""

        screen: root._screen(wanted)
        locked: root._locked
        onExpired: root._close()
    }

    Connections {
        target: strip.box

        function onSaid(text) {
            link.send({
                "do": "say",
                "text": text
            });
            strip.box.typing = false;
        }

        function onStopped() {
            link.send({
                "do": "stop"
            });
        }

        function onClosed() {
            root._close();
        }
    }

    // Once for both: Enter and Esc change more than one of them.
    readonly property string _typing: JSON.stringify([strip.box.typing, strip.open])
    on_TypingChanged: Qt.callLater(_tell)

    function _tell() {
        link.send({
            "do": "typing",
            "on": strip.box.typing,
            "open": strip.open
        });
    }
}
