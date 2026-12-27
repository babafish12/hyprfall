pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Shapes
import Quickshell
import Quickshell.Hyprland
import Quickshell.Wayland
import qs.Common
import qs.Widgets
import "OverlayPlace.js" as Place

// The answer and the marks, above everything on one monitor. It covers all of
// it, so that the marks can be anywhere, and lets the mouse through except on
// the card. Its size never changes: the compositor would show the old one for
// a moment.
PanelWindow {
    id: root

    property var content: null // the last "set": {first, card, marks, style, stay}
    property bool there: true // the monitor it is meant for: marks fit no other
    property bool hidden: false
    property bool locked: false // the screen, so that nobody can read
    property var taken: null // a rectangle that is in use already
    readonly property bool clean: gone.clean

    signal dismissed // by them
    signal expired // by itself

    readonly property bool _blank: hidden || !content
    readonly property var _card: content?.card ?? null
    // Not the size of the window, which it only gets once it is on the screen.
    readonly property var _area: ({
            "w": screen?.width ?? width,
            "h": screen?.height ?? height
        })

    // The colours they have picked, else those of the theme. With only one of
    // the two, the other has to be readable with it.
    readonly property color _paper: {
        const light = c => 0.3 * c.r + 0.59 * c.g + 0.11 * c.b, own = Theme.withAlpha(Theme.standaloneSurface, 1);
        if (content?.style?.background)
            return content.style.background;
        const ink = content?.style?.text ? Qt.color(content.style.text) : null;
        if (!ink || Math.abs(light(ink) - light(own)) > 0.4)
            return own;
        return light(ink) > 0.5 ? "#17171c" : "#f7f7fa";
    }
    readonly property color _ink: {
        if (content?.style?.text)
            return content.style.text;
        if (content?.style?.background)
            return 0.3 * _paper.r + 0.59 * _paper.g + 0.11 * _paper.b > 0.55 ? "#17171c" : "#f7f7fa";
        return Theme.surfaceText;
    }
    // That of the theme, as far as it can be read on this paper.
    readonly property color _accent: {
        const light = c => 0.3 * c.r + 0.59 * c.g + 0.11 * c.b, c = Theme.primary, k = 0.45;
        if (Math.abs(light(c) - light(_paper)) > 0.4)
            return c;
        return Qt.rgba(c.r * k + _ink.r * (1 - k), c.g * k + _ink.g * (1 - k), c.b * k + _ink.b * (1 - k), 1);
    }
    readonly property color _pen: "#ff2d55"

    visible: !away.running && Quickshell.screens.length > 0 && (content !== null || !gone.clean || linger.running)
    color: "transparent"
    exclusionMode: ExclusionMode.Ignore
    anchors {
        left: true
        right: true
        top: true
        bottom: true
    }
    mask: Region {
        item: root._blank || !root._card || !root._place ? null : card
    }

    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.namespace: "freefall:overlay"
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None

    OverlayGone {
        id: gone
        blank: root._blank
    }

    onContentChanged: stay.restart()

    OverlayStay {
        id: stay
        seconds: root.content?.stay ?? 0
        held: card.visible && card.attended
        unseen: root._blank || root.locked || !root.visible
        onOver: root.expired()
    }

    // The compositor takes it away with its monitor. It comes back on another.
    onClosed: away.restart()

    Timer {
        id: away
        interval: 300
    }

    // The next request often follows at once.
    Timer {
        id: linger
        interval: 800
        running: root.content === null && gone.clean && root.visible
    }

    // --- the marks

    // Every content passes here, also one whose marks belong to a monitor that is
    // gone: else its card would not be given a place.
    readonly property var _drawings: {
        const marks = content?.marks ?? [];
        return there ? marks.map(mark => Place.drawn(mark, _area)) : [];
    }
    property var _spots: [] // where the words of each stand

    // Once for everything that has just changed.
    on_DrawingsChanged: Qt.callLater(_arrange)
    onTakenChanged: {
        if (taken) // else there is only more room, and nothing has to move while they read
            Qt.callLater(_arrange);
    }

    function _arrange() {
        const sizes = _drawings.map((drawing, i) => {
            const word = words.itemAt(i);
            return word ? {
                "w": word.width,
                "h": word.height
            } : null;
        });
        _spots = Place.labels(_drawings, sizes, _area, taken ? [taken] : []);
        _settle();
    }

    Item {
        anchors.fill: parent
        visible: !root._blank
        opacity: stay.strength

        Repeater {
            model: ScriptModel {
                values: root._drawings.map((drawing, i) => JSON.stringify([i, drawing.mark]))
            }

            delegate: Shape {
                id: drawn

                required property int index
                readonly property var drawing: root._drawings[index] ?? Place.drawn({}, root._area)
                property real progress: 0

                x: drawing.x
                y: drawing.y
                width: drawing.w
                height: drawing.h
                // The other renderer leaves steps in lines that are almost level.
                preferredRendererType: Shape.GeometryRenderer
                layer.enabled: true
                layer.samples: width * height > 400000 ? 4 : 8

                NumberAnimation on progress {
                    from: 0
                    to: 1
                    duration: 200
                    easing.type: Easing.InOutSine
                }

                ShapePath {
                    strokeWidth: -1
                    fillColor: "#ffffff"
                    fillRule: ShapePath.WindingFill
                    PathSvg {
                        path: Place.path(drawn.drawing, "edge", drawn.progress)
                    }
                }

                ShapePath {
                    strokeWidth: -1
                    fillColor: root._pen
                    fillRule: ShapePath.WindingFill
                    PathSvg {
                        path: Place.path(drawn.drawing, "ink", drawn.progress)
                    }
                }
            }
        }

        Repeater {
            id: words

            model: ScriptModel {
                values: root._drawings.map((drawing, i) => JSON.stringify([i, drawing.mark.text]))
            }

            delegate: Item {
                id: word

                required property string modelData
                required property int index
                readonly property var spot: root._spots[index] ?? null

                x: spot?.x ?? 0
                y: spot?.y ?? 0
                width: label.width + 26
                height: label.height + 16
                visible: spot !== null

                SequentialAnimation on opacity {
                    PropertyAction {
                        value: 0
                    }
                    PauseAnimation {
                        duration: 70
                    }
                    NumberAnimation {
                        to: 1
                        duration: 150
                    }
                }

                Shape {
                    anchors.fill: parent
                    preferredRendererType: Shape.CurveRenderer

                    ShapePath {
                        strokeWidth: 2
                        strokeColor: root._pen
                        joinStyle: ShapePath.RoundJoin
                        fillColor: root._paper
                        PathSvg {
                            path: word.spot ? Place.bubble(word.spot, 11) : ""
                        }
                    }
                }

                StyledText {
                    id: natural
                    visible: false
                    text: label.text
                    font: label.font
                    wrapMode: Text.NoWrap
                }

                StyledText {
                    id: label
                    anchors.centerIn: parent
                    width: Math.min(280, Math.ceil(natural.implicitWidth))
                    text: JSON.parse(word.modelData)[1]
                    color: root._ink
                    font.pixelSize: Theme.fontSizeMedium
                    font.weight: Theme.fontWeightMedium
                    wrapMode: Text.Wrap
                    elide: Text.ElideRight
                    maximumLineCount: 6
                }
            }
        }
    }

    // --- the card

    readonly property var _bars: Hyprland.monitorFor(screen)?.lastIpcObject?.reserved ?? [0, Theme.barHeight, 0, 0]
    property var _place: null // where the card stands, for as long as it is the same answer
    readonly property string _asked: _card ? _card.title : ""
    on_AskedChanged: _place = null
    readonly property string _around: JSON.stringify([_area, _bars])
    on_AroundChanged: {
        _place = null;
        Qt.callLater(_arrange);
    }

    // The card goes where it covers nothing that is marked.
    function _settle() {
        const gap = Theme.spacingM, keep = _spots.filter(spot => spot).concat(taken ? [taken] : []);
        for (const drawing of _drawings)
            keep.push(Place.target(drawing.mark), ...Place.covered(drawing, 8));
        const free = {
            "x": _bars[0] + gap,
            "y": _bars[1] + gap,
            "w": _area.w - _bars[0] - _bars[2] - 2 * gap,
            "h": _area.h - _bars[1] - _bars[3] - 2 * gap
        };
        const size = {
            "w": card.width,
            "h": card.height
        };
        _place = _card ? Place.stand(size, _card.more ? card.tallest : card.height, free, keep, _place) : null;
    }

    Item {
        anchors.fill: parent
        visible: !root._blank && root._card !== null && root._place !== null
        opacity: stay.strength

        OverlayCard {
            id: card

            x: Math.round(root._place?.x ?? 0)
            y: Math.round(root._place?.y ?? 0)
            widest: Math.min(640, Math.max(480, Theme.fontSizeMedium * 36), root._area.w - 2 * Theme.spacingM)
            tallest: Math.round(root._area.h * 0.6)
            answer: root.content?.first ?? 0
            title: root._card?.title ?? ""
            text: root._card?.text ?? ""
            more: root._card?.more ?? false
            paper: root._paper
            ink: root._ink
            accent: root._accent
            onClosed: root.dismissed()
            onWidthChanged: root._settle()
            onHeightChanged: root._settle()
        }
    }
}
