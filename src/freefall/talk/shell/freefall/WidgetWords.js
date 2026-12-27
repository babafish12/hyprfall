.pragma library

// What the bar says, in the two languages freefall speaks. `word` stands in
// the pill, `about` in its tooltip and its popout.

var DE = {
    word: {
        off: "Aus",
        starting: "Startet",
        ready: "Bereit",
        open: "Sprich weiter",
        listening: "Hört zu",
        thinking: "Versteht",
        working: "Arbeitet",
        heard: "Gehört",
        asking: "Fragt dich",
        problem: "Problem",
        muted: "Stumm"
    },
    about: {
        off: "Freefall läuft nicht und hört nichts.",
        starting: "Freefall hört gleich zu.",
        open: "Sprich einfach weiter, auch ohne „{name}“ zu sagen.",
        listening: "Freefall hört dich gerade.",
        thinking: "Freefall versteht, was du gesagt hast.",
        working: "„{said}“",
        heard: "Freefall hat dich gehört und sieht es sich gleich an.",
        muted: "Freefall hört nichts, bis du es wieder einschaltest."
    },
    title: {
        asking: "Freefall fragt",
        problem: "Es fehlt etwas"
    },
    // Why it is deaf, by what freefall says of the microphone.
    deaf: {
        none: ["Kein Mikro", "Es ist kein Mikrofon da."],
        on: ["Kein Ton", "Vom Mikrofon kommt nichts an."],
        muted: ["Mikro stumm", "Im System stummgeschaltet: {detail}"],
        in_call: ["Im Anruf", "Pausiert, solange ein anderes Programm zuhört: {detail}"]
    },
    click: {
        off: "Klick: starten",
        ready: "Klick: stumm",
        open: "Klick: stumm",
        listening: "Klick: stumm",
        muted: "Klick: wieder zuhören",
        working: "Klick: ansehen und stoppen",
        heard: "Klick: ansehen und stoppen",
        asking: "Klick: antworten"
    },
    more: "Klick: mehr",
    middle: "Mitteltaste: tippen",
    right: "Rechtsklick: Einstellungen",
    say: "Sag „{name}“ und was zu tun ist",
    hold: "halte {key} und sprich",
    or: ", oder ",
    yes: "Ja",
    no: "Nein",
    stop: "Stopp",
    mute: "Stumm",
    unmute: "Wieder zuhören",
    type: "Tippen statt sprechen",
    settings: "Einstellungen",
    no_start: "Freefall liess sich nicht starten"
};

var EN = {
    word: {
        off: "Off",
        starting: "Starting",
        ready: "Ready",
        open: "Go on",
        listening: "Listening",
        thinking: "Thinking",
        working: "Working",
        heard: "Got it",
        asking: "Asking you",
        problem: "Problem",
        muted: "Muted"
    },
    about: {
        off: "Freefall is not running and hears nothing.",
        starting: "Freefall will hear you in a moment.",
        open: "Just go on talking, even without saying “{name}”.",
        listening: "Freefall hears you right now.",
        thinking: "Freefall is working out what you said.",
        working: "“{said}”",
        heard: "Freefall has heard you and looks at it in a moment.",
        muted: "Freefall hears nothing until you turn it on again."
    },
    title: {
        asking: "Freefall asks",
        problem: "Something is missing"
    },
    deaf: {
        none: ["No mic", "There is no microphone."],
        on: ["No sound", "Nothing arrives from the microphone."],
        muted: ["Mic muted", "Muted in the system: {detail}"],
        in_call: ["In a call", "Paused while another program is listening: {detail}"]
    },
    click: {
        off: "Click: start",
        ready: "Click: mute",
        open: "Click: mute",
        listening: "Click: mute",
        muted: "Click: listen again",
        working: "Click: see it and stop it",
        heard: "Click: see it and stop it",
        asking: "Click: answer"
    },
    more: "Click: more",
    middle: "Middle click: type",
    right: "Right click: settings",
    say: "Say “{name}” and what to do",
    hold: "hold {key} and speak",
    or: ", or ",
    yes: "Yes",
    no: "No",
    stop: "Stop",
    mute: "Mute",
    unmute: "Listen again",
    type: "Type instead of talking",
    settings: "Settings",
    no_start: "Freefall could not be started"
};

function of(language) {
    return String(language).startsWith("de") ? DE : EN;
}

function fill(text, values) {
    return text.replace(/\{(\w+)\}/g, (all, key) => values[key] ?? "");
}

// How to give freefall something to do. A name or a key that is off is "".
function how(words, name, key) {
    const ways = [];
    if (name)
        ways.push(fill(words.say, { name }));
    if (key)
        ways.push(fill(words.hold, { key: key.replace(/ /g, "\u00a0") }));
    const said = ways.join(words.or);
    return said && said[0].toUpperCase() + said.slice(1) + ".";
}
