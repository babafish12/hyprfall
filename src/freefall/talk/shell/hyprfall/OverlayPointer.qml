import QtQuick

// Whether they have brought the mouse here. What comes up under a mouse that
// just lies there would else count as pointed at, and never go by itself.
HoverHandler {
    id: root

    property bool brought: false
    property point _since // where it was then
    property bool _kept: false // they had, when this was hidden for a moment

    // From now on it just lies there, until they move it again.
    function rest() {
        brought = _kept = false;
        _since = point.scenePosition;
    }

    onHoveredChanged: {
        const theirs = hovered ? _kept : brought && !parent.visible;
        rest();
        brought = hovered && theirs;
        _kept = !hovered && theirs;
    }
    onPointChanged: {
        const at = point.scenePosition;
        if (hovered && Math.hypot(at.x - _since.x, at.y - _since.y) > 3)
            brought = true;
    }
}
