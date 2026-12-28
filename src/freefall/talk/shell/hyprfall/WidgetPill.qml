import QtQuick
import qs.Common
import qs.DCommon.Widgets
import qs.Modules.DBar.Widgets

// The look of every mood. A ring: it waits for its name. The ring opens up:
// go on talking. Filled: it hears you, or is busy with what you said. Without
// the accent colour: it does not hear you, and the word says why.
Item {
    id: root

    required property var bar
    readonly property bool upright: bar.isVertical
    readonly property string mood: bar.mood
    readonly property bool filled: bar.active
    readonly property bool ring: mood === "ready" || mood === "open"
    readonly property bool wordless: upright || mood === "ready" && !greeting.running

    readonly property color tone: {
        switch (mood) {
        case "off":
        case "starting":
        case "muted":
            return Theme.widgetTextColor;
        case "asking":
        case "deaf":
            return Theme.warning;
        case "problem":
            return Theme.error;
        }
        return Theme.primary;
    }
    readonly property color ground: {
        if (filled)
            return tone;
        if (mood === "off")
            return "transparent";
        if (ring)
            return Theme.withAlpha(Theme.surfaceContainer, 0.8);
        return Theme.blend(Theme.surfaceContainerHigh, tone, mood === "problem" ? 0.2 : 0.08);
    }
    readonly property color ink: {
        if (!filled)
            return mood === "off" || distance(tone, ground) > 0.15 ? tone : Theme.widgetTextColor;
        return distance(Theme.surface, tone) > distance(Theme.surfaceText, tone) ? Theme.surface : Theme.surfaceText;
    }

    function distance(one, other) {
        return Math.abs(Theme.luminance(one) - Theme.luminance(other));
    }

    // The bar keeps `pad` free on both sides of a widget; the pill fills that too.
    readonly property real pad: Theme.snap((bar.barConfig?.widgetPadding ?? SettingsData.barWidgetPaddingDefault) * bar.widgetThickness / 30, 1)
    readonly property real thick: bar.barConfig?.noBackground ? 2 * Math.round(bar.widgetThickness * 0.42) : bar.widgetThickness

    // The filled ones are all as wide as the widest, so they do not jump about
    // while one follows the other.
    readonly property var alike: ["listening", "thinking", "working", "heard", "asking"].map(mood => bar.words.word[mood])
    readonly property real wordWidth: Math.max(...(filled ? alike : [bar.word]).map(word => Math.ceil(metrics.advanceWidth(word))))
    readonly property real signWidth: filled && !upright ? sign.widest : sign.implicitWidth
    readonly property real length: {
        if (upright)
            return filled || mood === "open" ? thick * 1.8 : thick;
        return wordless ? thick : 2 * pad + signWidth + content.spacing + wordWidth;
    }
    property real shownLength: length

    implicitWidth: (upright ? thick : shownLength) - 2 * pad
    implicitHeight: (upright ? shownLength : thick) - 2 * pad

    Behavior on shownLength {
        enabled: !Theme.reduceMotion
        NumberAnimation {
            duration: Theme.shortDuration
            easing.type: Easing.OutCubic
        }
    }

    // When it hears again after it did not, it says so for a moment.
    property string before: "off"
    onMoodChanged: {
        greeting.running = mood === "ready" && ["off", "starting", "problem", "muted", "deaf"].includes(before);
        before = mood;
    }

    Timer {
        id: greeting
        interval: 3000
    }

    FontMetrics {
        id: metrics
        font: label.font
    }

    Rectangle {
        anchors.centerIn: parent
        width: root.upright ? root.thick : root.shownLength
        height: root.upright ? root.shownLength : root.thick
        radius: Math.min(width, height) / 2
        color: root.ground
        border.width: root.ring ? 2 : root.mood === "off" ? 1 : 0
        border.color: Theme.withAlpha(root.tone, root.ring ? 1 : 0.35)
    }

    Row {
        id: content
        anchors.centerIn: parent
        spacing: 6

        Item {
            anchors.verticalCenter: parent.verticalCenter
            width: root.signWidth
            height: sign.size

            WidgetSign {
                id: sign
                anchors.centerIn: parent
                bar: root.bar
                color: root.ink
                size: 2 * Math.round(root.thick * (root.ring ? 0.3 : 0.33))
                strokes: root.upright ? 3 : 5
                moving: root.bar.surfaceLive && !Theme.reduceMotion
            }
        }

        StyledText {
            id: label
            anchors.verticalCenter: parent.verticalCenter
            visible: !root.wordless
            text: root.bar.word
            color: root.filled || root.ring ? root.ink : Theme.widgetTextColor
            opacity: root.mood === "off" ? 0.7 : 1
            font.pixelSize: root.bar.textSize
            font.weight: Font.Medium
            wrapMode: Text.NoWrap
        }
    }

    PillTooltip {
        pill: {
            let item = root.parent;
            while (item && item.isMouseHovered === undefined)
                item = item.parent;
            return item;
        }
        customContent: Component {
            Column {
                width: 270
                spacing: Theme.spacingXS

                StyledText {
                    text: root.bar.title
                    color: Theme.tooltipText
                    font.pixelSize: Theme.fontSizeMedium
                    font.weight: Theme.fontWeightMedium
                }

                StyledText {
                    width: parent.width
                    visible: text !== ""
                    text: root.bar.about
                    color: Theme.tooltipText
                    font.pixelSize: Theme.fontSizeSmall
                    maximumLineCount: 6
                }

                StyledText {
                    readonly property var words: root.bar.words
                    readonly property string click: words.click[root.bar.busy && root.mood === "listening" ? "working" : root.mood] ?? words.more
                    width: parent.width
                    text: [click, ...(root.bar.talk ? [words.middle] : []), words.right].join("\n")
                    color: Theme.withAlpha(Theme.tooltipText, 0.7)
                    font.pixelSize: Theme.fontSizeSmall
                }
            }
        }
    }
}
