import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Wayland
import qs.Common
import qs.Widgets
import qs.DCommon.Widgets

// Right under the bar: the box to write in and, below it, a caption. Both go by
// themselves. The compositor keeps the window clear of the bar.
PanelWindow {
    id: root

    property bool open: false // the box is there
    property real stays: 0 // so many seconds after it was of use, 0 until they close it
    property var caption: null // {text, tone}
    property bool boxHidden: false
    property bool captionHidden: false
    property bool locked: false // the screen
    property alias typing: box.typing
    readonly property alias box: box
    readonly property bool clean: gone.clean
    // Where the box is, for the card to stay off it.
    readonly property var taken: open ? {
        "x": Math.round(((screen?.width ?? width) - box.width) / 2),
        "y": 0,
        "w": box.width,
        "h": _bar + box.y + box.height + Theme.spacingM
    } : null
    readonly property real _bar: Hyprland.monitorFor(screen)?.lastIpcObject?.reserved?.[1] ?? Theme.barHeight

    signal expired // the box, by itself

    readonly property bool _box: open && !boxHidden
    readonly property bool _caption: caption !== null && !captionHidden

    visible: !away.running && Quickshell.screens.length > 0 && (open || caption !== null || !gone.clean || linger.running)
    color: "transparent"
    exclusionMode: ExclusionMode.Normal
    anchors.top: true
    implicitWidth: 760
    implicitHeight: 340
    mask: Region {
        item: root._box ? box : null
    }

    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.namespace: "freefall:strip"
    // Also while hidden: what they type then must not land in an app.
    WlrLayershell.keyboardFocus: _typing && !_letting ? WlrKeyboardFocus.Exclusive : WlrKeyboardFocus.None

    // The popout with the button for the box is still closing when that opens,
    // and then leaves the keyboard to the app behind it. To be able to ask for
    // it again, it has to be let go of for a moment.
    property bool _letting: false

    Timer {
        interval: root._letting ? 40 : 150
        repeat: true
        running: box.waiting
        onRunningChanged: root._letting = running && box.had
        onTriggered: root._letting = !root._letting
    }

    // Who clicks into an app wants to write there, but the compositor leaves
    // the keyboard here. So it is asked to tell about clicks, which reach the
    // app as ever.
    readonly property bool _typing: open && box.typing
    on_TypingChanged: _watch()

    function _watch() {
        const stop = "for _, b in ipairs(freefall_clicks or {}) do pcall(function() b:remove() end) end freefall_clicks = nil";
        const start = ["mouse:272", "mouse:273"].map(button => `hl.bind('${button}', hl.dsp.event('freefall-click'), { non_consuming = true })`);
        Quickshell.execDetached(["hyprctl", "eval", _typing ? `${stop} freefall_clicks = { ${start.join(", ")} }` : stop]);
    }

    Connections {
        target: Hyprland
        enabled: root._typing

        function onRawEvent(event) {
            if (event.name === "configreloaded")
                root._watch();
            else if (event.name === "custom" && event.data === "freefall-click" && !box.pointed)
                box.typing = false;
        }
    }

    OverlayGone {
        id: gone
        blank: !root._box && !root._caption
    }

    onOpenChanged: {
        stay.restart();
        _place();
    }
    onCaptionChanged: _place()

    // The caption makes room for the box, but does not jump up when that goes:
    // they may be reading it.
    function _place() {
        pill.below = open || pill.below && caption !== null;
    }

    OverlayStay {
        id: stay
        seconds: root.stays
        least: root.stays
        held: box.needed
        unseen: !root._box || root.locked || !root.visible
        onOver: root.expired()
    }

    // The compositor takes it away with its monitor. It comes back on another.
    onClosed: away.restart()

    Timer {
        id: away
        interval: 300
    }

    Timer {
        id: linger
        interval: 800
        running: !root.open && root.caption === null && gone.clean && root.visible
    }

    // Always there, seen or not: an item that is not visible loses the keyboard.
    OverlayBox {
        id: box

        anchors.horizontalCenter: parent.horizontalCenter
        y: Theme.spacingS
        width: 600
        opacity: root._box ? stay.strength : 0
        enabled: root.open
        moving: away.running
    }

    Rectangle {
        id: pill

        property bool below: false // the box, or where it was

        anchors.horizontalCenter: parent.horizontalCenter
        y: below ? box.y + box.height + Theme.spacingS : Theme.spacingS
        width: Math.min(600, natural.implicitWidth + pill.lead + 34)
        height: said.implicitHeight + 18
        radius: Math.min(height / 2, Theme.windowRadius)
        color: Theme.withAlpha(Theme.standaloneSurface, 1)
        border.width: 1
        border.color: Theme.withAlpha(Theme.surfaceText, 0.16)
        visible: root._caption

        readonly property real lead: tone.visible ? tone.width + 8 : 0

        DIcon {
            id: tone

            anchors {
                left: parent.left
                leftMargin: 14
                verticalCenter: parent.verticalCenter
            }
            visible: name !== ""
            name: ({
                    "ok": "check_circle",
                    "problem": "error"
                })[root.caption?.tone] ?? ""
            size: Math.round(Theme.fontSizeMedium * 1.25)
            color: root.caption?.tone === "problem" ? Theme.error : Theme.success
        }

        StyledText {
            id: natural
            visible: false
            text: said.text
            font: said.font
            wrapMode: Text.NoWrap
        }

        StyledText {
            id: said

            anchors.verticalCenter: parent.verticalCenter
            x: 17 + pill.lead
            width: parent.width - x - 17
            text: root.caption?.text ?? ""
            color: Theme.surfaceText
            font.pixelSize: Theme.fontSizeMedium
            maximumLineCount: 4
            elide: Text.ElideRight
        }
    }
}
