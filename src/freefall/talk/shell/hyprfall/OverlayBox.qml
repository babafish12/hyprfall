import QtQuick
import qs.Common
import qs.Widgets
import qs.DCommon.Widgets

// The box for typed requests. It has the keyboard while they write and gives
// it back with Enter: hyprfall's own typing must reach the apps. A click takes
// it again.
Item {
    id: root

    property bool typing: false
    property string hint: ""
    property var brief: null // what the service is doing, as the bar has it
    readonly property alias pointed: pointer.hovered
    // They are at it, or something goes on that it tells about.
    readonly property bool needed: typing || edit.text.trim() !== "" || pointer.brought || _busy || _phase === "listening" || _phase === "thinking"

    signal said(string text)
    signal stopped
    signal closed

    readonly property bool _german: (brief?.language ?? Qt.locale().name).startsWith("de")
    readonly property string _phase: brief?.indicator ?? "ready"
    // Something runs that can be stopped, also while they are being heard.
    readonly property bool _busy: (brief?.busy ?? false) || ["working", "asking", "heard"].includes(_phase)
    readonly property var _look: ({
            "starting": ["hourglass_top", "Startet …", "Starting …"],
            "ready": ["edit", "Klicken und schreiben", "Click and write"],
            "listening": ["mic", "Hört zu …", "Listening …"],
            "thinking": ["graphic_eq", "Versteht …", "Understanding …"],
            "heard": ["check", "Gehört", "Got it"],
            "working": ["auto_awesome", "Arbeitet …", "Working …"],
            "asking": ["help", "Fragt dich", "Has a question"],
            "problem": ["error", "Etwas geht nicht", "Something is wrong"],
            "muted": ["mic_off", "Stumm, schreiben geht", "Muted, writing works"],
            "deaf": ["hearing_disabled", "Hört nichts, schreiben geht", "Cannot hear, writing works"]
        })[_phase] ?? ["edit", "", ""]
    readonly property string _status: {
        const word = _look[_german ? 1 : 2];
        if (_phase === "asking" && brief?.question)
            return brief.question.replace(/\s+/g, " ");
        return _phase === "working" && brief?.said ? `${word}  ${brief.said.replace(/\s+/g, " ")}` : word;
    }
    readonly property string _prompt: {
        if (_phase === "asking")
            return _german ? "Ja oder nein?" : "Yes or no?";
        return hint || (_german ? "Was soll ich tun?" : "What shall I do?");
    }
    readonly property color _paper: Theme.withAlpha(Theme.standaloneSurface, 1)

    height: Math.max(48, field.height + 24)

    function clear() {
        edit.text = "";
    }

    // At first the keyboard may still belong to something that is closing, and
    // the window asks for it again. Whatever takes it later, like the launcher,
    // they have opened themselves.
    property bool moving: false // to another monitor, because this one is gone
    property bool had: false // the keyboard, since they began to write
    readonly property bool waiting: _missed && fresh.running
    readonly property bool _missed: typing && !edit.activeFocus && !moving

    onTypingChanged: {
        had = edit.activeFocus;
        fresh.running = typing;
        if (typing)
            edit.forceActiveFocus();
    }
    onMovingChanged: {
        if (typing)
            fresh.restart();
    }

    Timer {
        id: fresh
        interval: 600
    }

    Timer {
        interval: 100
        running: root._missed && !fresh.running
        onTriggered: root.typing = false
    }

    function _send() {
        const text = edit.text.trim();
        if (!text)
            return;
        edit.text = "";
        pointer.rest();
        said(text);
    }

    OverlayPointer {
        id: pointer
    }

    ElevationShadow {
        anchors.fill: parent
        level: Theme.elevationLevel3
        fallbackOffset: 6
        targetColor: root._paper
        targetRadius: Math.min(24, Theme.windowRadius)
        borderColor: root.typing ? Theme.primary : Theme.withAlpha(Theme.surfaceText, 0.16)
        borderWidth: root.typing ? 2 : 1
        shadowEnabled: true
    }

    DIcon {
        id: glyph

        x: 16
        y: 24 - height / 2
        name: root._look[0]
        size: Math.round(Theme.fontSizeMedium * 1.3)
        color: root._phase === "problem" || root._phase === "deaf" ? Theme.error : root._busy || root.typing ? Theme.primary : Theme.withAlpha(Theme.surfaceText, 0.75)
    }

    Flickable {
        id: field

        anchors {
            left: glyph.right
            leftMargin: 12
            right: tools.left
            rightMargin: 10
            verticalCenter: parent.verticalCenter
        }
        height: Math.min(edit.implicitHeight, 4 * line.height)
        contentHeight: edit.implicitHeight
        interactive: false
        clip: true

        FontMetrics {
            id: line
            font: edit.font
        }

        TextEdit {
            id: edit

            width: field.width
            font.family: natural.font.family
            font.pixelSize: Theme.fontSizeMedium
            font.weight: Theme.fontWeight
            color: Theme.surfaceText
            selectionColor: Theme.primary
            selectedTextColor: root._paper
            wrapMode: TextEdit.Wrap
            readOnly: !root.typing
            activeFocusOnPress: false
            cursorVisible: root.typing && activeFocus
            onActiveFocusChanged: {
                if (activeFocus)
                    root.had = true;
            }
            onCursorRectangleChanged: {
                const top = cursorRectangle.y, bottom = top + cursorRectangle.height;
                field.contentY = Math.max(0, Math.min(top, Math.max(field.contentY, bottom - field.height)));
            }

            Keys.onPressed: event => {
                if (event.key === Qt.Key_Escape) {
                    root.closed();
                } else if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && !(event.modifiers & Qt.ShiftModifier)) {
                    root._send();
                } else {
                    return;
                }
                event.accepted = true;
            }
        }
    }

    StyledText {
        id: natural

        anchors.left: field.left
        anchors.right: field.right
        anchors.verticalCenter: parent.verticalCenter
        visible: edit.text === ""
        text: root.typing ? root._prompt : root._status
        color: Theme.withAlpha(Theme.surfaceText, root.typing ? 0.5 : 0.75)
        font.pixelSize: Theme.fontSizeMedium
        wrapMode: Text.NoWrap
        maximumLineCount: 1
        elide: Text.ElideRight
    }

    // Over the words too, which would keep the click to themselves.
    MouseArea {
        anchors.fill: parent
        enabled: !root.typing
        cursorShape: Qt.IBeamCursor
        onClicked: root.typing = true
    }

    Row {
        id: tools

        anchors.right: parent.right
        anchors.rightMargin: 10
        y: 24 - height / 2
        spacing: 4

        OverlayButton {
            visible: edit.text.trim() !== ""
            icon: "arrow_upward"
            tint: Theme.primary
            filled: true
            onClicked: root._send()
        }

        OverlayButton {
            visible: root._busy
            icon: "stop"
            solid: true
            word: root._german ? "Stopp" : "Stop"
            tint: Theme.error
            onClicked: root.stopped()
        }

        OverlayButton {
            icon: "close"
            tint: Theme.surfaceVariantText
            onClicked: root.closed()
        }
    }
}
