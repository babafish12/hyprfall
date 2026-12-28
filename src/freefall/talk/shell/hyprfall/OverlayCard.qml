pragma ComponentBehavior: Bound

import QtQuick
import Quickshell
import qs.Common
import qs.DCommon.Widgets
import qs.Widgets
import "OverlayText.js" as Words

// An answer to read. It grows by paragraphs and never moves what is there
// already: whoever reads begins at the top.
Item {
    id: root

    property int answer: 0 // its number: the title of the same one can change
    property string title: ""
    property string text: ""
    property bool more: false // it is still being written
    property color paper: Theme.withAlpha(Theme.standaloneSurface, 1)
    property color ink: Theme.surfaceText
    property color accent: Theme.primary
    property real widest: 600
    property real tallest: 600

    // They read: the mouse was brought here, they scroll or they copy it.
    readonly property bool attended: pointer.brought || page.moving || copy.copied

    signal closed

    onAnswerChanged: pointer.rest() // the mouse was not brought here for this one

    readonly property real size: Theme.fontSizeMedium
    readonly property color faint: Theme.withAlpha(ink, 0.62)
    readonly property real pad: Math.round(size * 1.25)
    readonly property real _wanted: page.y + body.height + pad
    readonly property string _look: `<style>code{font-family:'${Theme.monoFontFamily}';color:${accent};}b,th{font-weight:600;}th,td{padding:4px 18px 4px 0;}</style>`

    readonly property var _parts: Words.blocks(text)
    property int _had: 0 // so many of them were there before

    on_PartsChanged: Qt.callLater(() => root._had = root._parts.length)

    // Its kind, and for a list which one.
    function _sort(part) {
        return part ? part.kind + (/\d/.test(part.sign) ? " by number" : "") : "";
    }

    readonly property real _reach: {
        let most = 0;
        for (let i = 0; i < list.count; i++)
            most = Math.max(most, list.itemAt(i)?.reach ?? 0);
        return most;
    }

    // As wide as its longest line asks for.
    width: Math.max(Math.min(widest, 420), Math.min(widest, Math.ceil(_reach) + 2 * pad))
    height: Math.min(tallest, _wanted)

    OverlayPointer {
        id: pointer
    }

    ElevationShadow {
        anchors.fill: parent
        level: Theme.elevationLevel3
        fallbackOffset: 6
        targetColor: root.paper
        targetRadius: Theme.windowRadius
        borderColor: Theme.withAlpha(root.ink, 0.16)
        borderWidth: 1
        shadowEnabled: true
    }

    Item {
        id: head

        anchors {
            left: parent.left
            right: parent.right
            top: parent.top
            leftMargin: root.pad
            rightMargin: root.pad - 8
            topMargin: Math.round(root.pad * 0.7)
        }
        height: Math.max(tools.height, question.height)

        StyledText {
            id: question

            anchors {
                left: parent.left
                right: tools.left
                rightMargin: Theme.spacingM
                verticalCenter: parent.verticalCenter
            }
            text: root.title
            color: root.faint
            font.pixelSize: Theme.fontSizeSmall
            maximumLineCount: 2
            elide: Text.ElideRight
        }

        Row {
            id: tools

            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            spacing: 2

            OverlayButton {
                id: copy

                property bool copied: false

                icon: copied ? "check" : "content_copy"
                tint: copied ? root.accent : root.faint
                onClicked: {
                    Quickshell.execDetached(["dms", "cl", "copy", root.text]);
                    copied = true;
                    back.restart();
                }

                Timer {
                    id: back
                    interval: 1200
                    onTriggered: parent.copied = false
                }
            }

            OverlayButton {
                icon: "close"
                word: "Esc"
                tint: root.faint
                onClicked: root.closed()
            }
        }
    }

    DFlickable {
        id: page

        anchors {
            left: parent.left
            right: parent.right
            top: head.bottom
            bottom: parent.bottom
            leftMargin: root.pad
            rightMargin: root.pad
            topMargin: Math.round(root.pad * 0.55)
        }
        contentHeight: body.height + root.pad
        interactive: contentHeight > height + 1
        verticalScrollBar.bottomPadding: Theme.windowRadius / 2
        clip: interactive
        onContentYChanged: {
            if (contentY > 0) // with the wheel, over which the mouse itself lies still
                pointer.brought = pointer.hovered;
        }

        Column {
            id: body

            width: page.width

            Repeater {
                id: list

                // What was there before stays as it is; only what is new is made.
                model: ScriptModel {
                    values: root._parts.map((part, i) => JSON.stringify([i, root._sort(root._parts[i - 1]), part]))
                }

                delegate: Item {
                    id: block

                    required property string modelData
                    required property int index
                    readonly property string before: JSON.parse(modelData)[1]
                    readonly property var part: JSON.parse(modelData)[2]
                    readonly property string kind: part.kind
                    readonly property real gap: {
                        if (!before)
                            return 0;
                        if (kind === "heading")
                            return Math.round(root.size * 1.1);
                        return Math.round(root.size * (before === "heading" || kind === "item" && before === root._sort(part) ? 0.35 : 0.75));
                    }
                    readonly property real inset: {
                        if (kind === "item")
                            return Math.round(root.size * (1.7 + 1.3 * part.level));
                        return kind === "quote" || kind === "code" ? Math.round(root.size * 0.85) : 0;
                    }
                    readonly property real around: kind === "code" ? Math.round(root.size * 0.6) : 0
                    readonly property real reach: words.implicitWidth + inset * (kind === "code" ? 2 : 1)

                    width: body.width
                    height: gap + (kind === "rule" ? 1 : words.height + 2 * around)

                    NumberAnimation on opacity {
                        from: block.index < root._had ? 1 : 0 // one that grows is made anew
                        to: 1
                        duration: 160
                    }

                    Rectangle {
                        visible: block.kind === "code" || block.kind === "rule" || block.kind === "quote"
                        y: block.gap
                        width: block.kind === "quote" ? 3 : parent.width
                        height: parent.height - block.gap
                        radius: block.kind === "code" ? Theme.cornerRadiusS : 1
                        color: Theme.withAlpha(root.ink, block.kind === "code" ? 0.07 : 0.2)
                    }

                    StyledText {
                        visible: block.kind === "item"
                        x: block.inset - width - Math.round(root.size * 0.5)
                        anchors.baseline: words.baseline
                        text: block.part.sign
                        color: root.accent
                        font.pixelSize: root.size
                        font.weight: Theme.fontWeightMedium
                    }

                    StyledText {
                        id: words

                        visible: block.kind !== "rule"
                        x: block.inset
                        y: block.gap + block.around
                        width: parent.width - block.inset - (block.kind === "code" ? block.inset : 0)
                        text: block.kind === "code" ? block.part.html : root._look + block.part.html
                        textFormat: block.kind === "code" ? Text.PlainText : Text.RichText
                        fontToken: block.kind === "code" ? "mono" : "ui"
                        wrapMode: block.kind === "code" ? Text.WrapAnywhere : Text.Wrap
                        elide: Text.ElideNone
                        color: block.kind === "quote" ? root.faint : root.ink
                        font.pixelSize: {
                            if (block.kind === "code")
                                return Math.round(root.size * 0.9);
                            return block.kind === "heading" ? Math.round(root.size * (block.part.level === 1 ? 1.25 : block.part.level === 2 ? 1.12 : 1)) : root.size;
                        }
                        font.weight: block.kind === "heading" ? Theme.fontWeightBold : Theme.fontWeight
                    }
                }
            }

            OverlayDots {
                visible: root.more
                color: root.faint
                size: root.size
            }
        }
    }

    // There is more further down.
    Rectangle {
        anchors {
            left: parent.left
            right: parent.right
            bottom: parent.bottom
            margins: 1
        }
        height: Math.round(root.size * 2.6)
        visible: page.interactive && !page.atYEnd
        bottomLeftRadius: Theme.windowRadius
        bottomRightRadius: Theme.windowRadius
        gradient: Gradient {
            GradientStop {
                position: 0
                color: Theme.withAlpha(root.paper, 0)
            }
            GradientStop {
                position: 0.85
                color: root.paper
            }
        }
    }
}
