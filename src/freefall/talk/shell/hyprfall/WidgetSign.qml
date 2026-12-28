import QtQuick
import QtQuick.Shapes
import qs.Common
import qs.DCommon.Widgets

// The picture for a mood: an icon, hyprfall's own mark, a turning wheel, or
// strokes that rise with the voice and walk while hyprfall works out what was
// said.
Item {
    id: root

    required property var bar
    property color color: Theme.primary
    property real size: 16
    property int strokes: 5 // an odd number
    property bool moving: false

    readonly property string shows: {
        switch (bar.mood) {
        case "off":
            return "mark";
        case "starting":
        case "working":
            return "wheel";
        case "listening":
            return "voice";
        case "thinking":
            return "steps";
        case "heard":
            return "check";
        case "asking":
            return "help";
        case "problem":
            return "warning";
        case "muted":
            return "mic_off";
        case "deaf":
            return bar.mic === "in_call" ? "call" : "hearing_disabled";
        }
        return bar.mic === "off" ? "keyboard" : "mic"; // it may only listen while the key is held
    }

    readonly property int stroke: Math.max(2, Math.round(size / 6))
    readonly property int gap: Math.max(1, Math.round(size / 9))
    readonly property int widest: strokes * stroke + (strokes - 1) * gap
    property int step: 0
    property var levels: [0, 0, 0]
    property var heights: []

    implicitWidth: row.visible ? widest : size
    implicitHeight: size

    onShowsChanged: {
        step = 0;
        levels = [0, 0, 0];
        heights = [];
    }

    // The newest level is in the middle and runs outwards. A little chance
    // makes it look like a voice and not like the same stroke five times.
    Connections {
        target: root.bar.line
        function onHeard(level) {
            root.levels = [Math.sqrt(level), root.levels[0], root.levels[1]];
            root.heights = Array.from({ length: root.strokes }, (_, n) => {
                const age = Math.abs(n - (root.strokes - 1) / 2);
                return root.levels[age] * (1 - age * 0.15) * (0.6 + Math.random() * 0.4);
            });
        }
    }

    DIcon {
        anchors.centerIn: parent
        visible: !mark.visible && !row.visible && !wheel.visible
        name: visible ? root.shows : ""
        size: root.size
        color: root.color
        filled: true
    }

    Shape {
        id: mark
        anchors.centerIn: parent
        width: root.size
        height: root.size
        visible: root.shows === "mark"
        preferredRendererType: Shape.CurveRenderer

        ShapePath {
            strokeWidth: -1
            fillColor: root.color
            scale: Qt.size(root.size / 64, root.size / 64)
            PathSvg {
                path: "M8 2L22 8V21L42 29V16L56 22V48L49 62L42 48V41L22 33V46L8 40Z"
            }
        }
    }

    Row {
        id: row
        anchors.centerIn: parent
        spacing: root.gap
        visible: root.shows === "voice" || root.shows === "steps"

        Repeater {
            model: root.strokes

            Rectangle {
                required property int index
                readonly property real part: {
                    if (root.shows === "voice")
                        return root.heights[index] ?? 0;
                    return index === root.step % (root.strokes + 2) ? 0.4 : 0;
                }

                anchors.verticalCenter: parent.verticalCenter
                width: root.stroke
                height: root.stroke + part * (root.size - root.stroke)
                radius: width / 2
                color: root.color

                Behavior on height {
                    enabled: root.moving
                    NumberAnimation {
                        duration: 100
                    }
                }
            }
        }
    }

    Item {
        id: wheel
        anchors.centerIn: parent
        width: root.size
        height: root.size
        visible: root.shows === "wheel"

        Repeater {
            model: wheel.visible ? 8 : 0

            Rectangle {
                required property int index
                readonly property real angle: index * Math.PI / 4

                width: Math.max(2, root.size / 6)
                height: width
                radius: width / 2
                x: (root.size - width) / 2 * (1 + Math.sin(angle))
                y: (root.size - width) / 2 * (1 - Math.cos(angle))
                color: root.color
                opacity: 1 - (root.step + 8 - index) % 8 * 0.11
            }
        }
    }

    // In steps, because an animation would redraw the whole bar at the full
    // refresh rate for as long as hyprfall works.
    Timer {
        running: root.moving && (wheel.visible || root.shows === "steps")
        interval: wheel.visible ? 100 : 120
        repeat: true
        onTriggered: root.step = (root.step + 1) % 280
    }
}
