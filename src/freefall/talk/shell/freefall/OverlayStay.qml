import QtQuick

// The time something has that goes by itself. It is not counted while they are at
// it or cannot see it. At the end it fades, and whoever reaches for it meanwhile
// has it back at once.
Item {
    id: root

    property real seconds: 0 // 0 is until they close it
    property real least: 5 // are left when they are done with it
    property bool held: false // they are at it
    property bool unseen: false // it is hidden, or the screen is locked
    property real strength: 1 // how much of it is still there

    signal over

    property real _left: 0
    property int _step: 200
    property int _fading: 450

    // For what has just come up.
    function restart() {
        fade.stop();
        strength = 1;
        _left = seconds;
    }

    onSecondsChanged: restart()
    onHeldChanged: {
        if (fade.running) {
            fade.stop();
            strength = 1;
        }
        if (seconds > 0)
            _left = Math.max(_left, least);
    }
    // Half faded it is of no use when it can be seen again. Not at once, for it
    // is being hidden right now and would be closed in the middle of that.
    onUnseenChanged: {
        if (unseen)
            Qt.callLater(fade.complete);
    }

    Timer {
        interval: root._step
        repeat: true
        running: root._left > 0 && !root.held && !root.unseen
        onTriggered: {
            root._left -= interval / 1000;
            if (root._left <= 0)
                fade.start();
        }
    }

    NumberAnimation {
        id: fade
        target: root
        property: "strength"
        to: 0
        duration: root._fading
        onFinished: root.over()
    }
}
