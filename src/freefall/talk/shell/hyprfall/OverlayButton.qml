import QtQuick
import qs.Common
import qs.Widgets
import qs.DCommon.Widgets

// A small button that stays in the background until the mouse is on it.
Rectangle {
    id: root

    property string icon: ""
    property string word: ""
    property color tint: "white"
    property bool filled: false // the button
    property bool solid: false // the icon

    signal clicked

    implicitWidth: line.width + (word ? 20 : 12)
    implicitHeight: Math.round(Theme.fontSizeSmall * 1.9)
    radius: height / 2
    color: Theme.withAlpha(tint, filled ? (over.containsMouse ? 1 : 0.9) : over.containsMouse ? 0.14 : 0)

    Row {
        id: line

        anchors.centerIn: parent
        spacing: 5

        StyledText {
            visible: root.word !== ""
            anchors.verticalCenter: parent.verticalCenter
            text: root.word
            color: glyph.color
            font.pixelSize: Theme.fontSizeSmall
        }

        DIcon {
            id: glyph

            anchors.verticalCenter: parent.verticalCenter
            name: root.icon
            filled: root.solid
            size: Math.round(Theme.fontSizeSmall * 1.25)
            color: root.filled ? Theme.withAlpha(Theme.standaloneSurface, 1) : root.tint
        }
    }

    MouseArea {
        id: over

        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: root.clicked()
    }
}
