import QtQuick
import Quickshell.Wayland
import qs.Common
import qs.DCommon.Widgets

// What a click on the pill opens when there is more to say than its word:
// what hyprfall is doing, what it asks, or why it does not hear.
Column {
    id: root

    required property var bar
    readonly property var words: bar.words
    readonly property bool asks: bar.mood === "asking"
    readonly property bool busy: !asks && (bar.busy || bar.mood === "thinking" || bar.mood === "working")

    // The popout that holds this, from the shell. While hyprfall works, it may
    // not take the keyboard or the next click: both can be hyprfall's.
    property var parentPopout: null
    readonly property bool _aside: busy || asks

    Binding {
        target: root.parentPopout
        when: root.parentPopout !== null && root._aside
        property: "customKeyboardFocus"
        value: WlrKeyboardFocus.None
    }
    Binding {
        target: root.parentPopout
        when: root.parentPopout !== null && root._aside
        property: "backgroundInteractive"
        value: false
    }

    spacing: Theme.spacingM

    Item {
        width: parent.width
        height: Theme.buttonHeightS

        Row {
            anchors.verticalCenter: parent.verticalCenter
            spacing: Theme.spacingS

            WidgetSign {
                anchors.verticalCenter: parent.verticalCenter
                bar: root.bar
                size: Theme.iconSizeMedium
                moving: root.visible && !Theme.reduceMotion
            }

            StyledText {
                anchors.verticalCenter: parent.verticalCenter
                text: root.bar.title
                font.pixelSize: Theme.fontSizeLarge
                font.weight: Theme.fontWeightMedium
            }
        }

        Row {
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter

            DActionButton {
                readonly property bool muted: root.bar.talk?.muted ?? false
                visible: root.bar.talk !== null
                iconName: muted ? "mic_off" : "mic"
                tooltipText: muted ? root.words.unmute : root.words.mute
                onClicked: root.bar.mute(!muted)
            }

            DActionButton {
                visible: root.bar.talk !== null
                iconName: "keyboard"
                tooltipText: root.words.type
                onClicked: root.bar.type()
            }

            DActionButton {
                iconName: "settings"
                tooltipText: root.words.settings
                onClicked: root.bar.settings()
            }
        }
    }

    StyledText {
        width: parent.width
        visible: text !== ""
        // The request stays there while they are heard, or "stop" would jump away under the pointer.
        text: root.bar.busy && !root.asks ? root.bar.doing : root.bar.about
        font.pixelSize: Theme.fontSizeMedium
        maximumLineCount: 12
    }

    // A question can come up just as they press "stop", or "yes" to the one
    // before. So no "yes" where "stop" was, and an answer only counts once the
    // question has been there for a moment.
    Timer {
        id: unread
        interval: 700
    }

    Connections {
        target: root.bar
        function onAboutChanged() {
            unread.restart();
        }
    }

    Row {
        spacing: Theme.spacingS
        visible: root.asks || root.busy

        DButton {
            visible: root.asks
            enabled: !unread.running
            text: root.words.no
            variant: "tonal"
            onClicked: root.bar.answer(false)
        }

        DButton {
            visible: root.asks
            enabled: !unread.running
            text: root.words.yes
            onClicked: root.bar.answer(true)
        }

        DButton {
            visible: root.busy
            text: root.words.stop
            iconName: "stop"
            variant: "tonal"
            danger: true
            onClicked: root.bar.stop()
        }
    }
}
