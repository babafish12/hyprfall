pragma ComponentBehavior: Bound

import QtQuick

// Three dots that take turns: more is on its way. They step instead of gliding,
// so that hardly anything has to be drawn for them.
Row {
    id: root

    property color color: "white"
    property real size: 14
    property int _turn: 0

    topPadding: Math.round(size * 0.9)
    bottomPadding: Math.round(size * 0.2)
    spacing: Math.round(size * 0.35)

    Timer {
        interval: 320
        repeat: true
        running: root.visible
        onTriggered: root._turn = (root._turn + 1) % 3
    }

    Repeater {
        model: 3

        Rectangle {
            required property int index

            width: Math.round(root.size * 0.4)
            height: width
            radius: width / 2
            color: root.color
            opacity: root._turn === index ? 1 : 0.35
        }
    }
}
