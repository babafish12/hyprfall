.pragma library

// Where things go on the screen: the lines of the marks, the words beside them
// and the card with the answer. Rectangles are {x, y, w, h} in logical pixels
// of the monitor, lines are lists of [x, y] in even steps.

const PEN = 4.5;
const EDGE_OF_LIGHT = 2.4;
const EDGE = 6; // nothing is drawn closer to the edge of the screen
const STEP = 5, POINTS = 130;

function clamp(value, low, high) {
    return Math.max(low, Math.min(Math.max(low, high), value));
}

function overlap(a, b) {
    const w = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
    const h = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
    return w > 0 && h > 0 ? w * h : 0;
}

function grown(r, by) {
    return {
        "x": r.x - by,
        "y": r.y - by,
        "w": r.w + 2 * by,
        "h": r.h + 2 * by
    };
}

function around(points) {
    const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
    const x = Math.min.apply(null, xs), y = Math.min.apply(null, ys);
    return {
        "x": x,
        "y": y,
        "w": Math.max.apply(null, xs) - x,
        "h": Math.max.apply(null, ys) - y
    };
}

// --- lines

// The same line in steps of equal length, so that it is drawn at an even pace.
function even(points) {
    const at = [0];
    for (let i = 1; i < points.length; i++)
        at.push(at[i - 1] + Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]));
    const total = at[at.length - 1], n = clamp(Math.ceil(total / STEP), 2, POINTS), out = [];
    for (let i = 0, k = 0; i <= n; i++) {
        const s = total * i / n;
        while (k < at.length - 2 && at[k + 1] < s)
            k++;
        const f = at[k + 1] > at[k] ? (s - at[k]) / (at[k + 1] - at[k]) : 0;
        out.push([points[k][0] + (points[k + 1][0] - points[k][0]) * f, points[k][1] + (points[k + 1][1] - points[k][1]) * f]);
    }
    return out;
}

// What is drawn around, with room to it but never past the edge of the screen.
function room(mark, wide, high, screen) {
    const left = clamp(mark.x - wide, EDGE, screen.w - EDGE), top = clamp(mark.y - high, EDGE, screen.h - EDGE);
    return {
        "x": left,
        "y": top,
        "w": Math.max(12, clamp(mark.x + mark.w + wide, EDGE, screen.w - EDGE) - left),
        "h": Math.max(12, clamp(mark.y + mark.h + high, EDGE, screen.h - EDGE) - top)
    };
}

// Once around and a little further, like a pen does. Long things get a flatter
// loop: an ellipse around a line of text would reach far beyond it.
function loop(mark, screen) {
    const long = Math.max(mark.w, mark.h) / Math.max(8, Math.min(mark.w, mark.h));
    const n = 2 + Math.min(2.4, (Math.max(1, long) - 1) * 0.5), over = Math.pow(2, 1 / n) - 1;
    const r = room(mark, mark.w / 2 * over + 6, mark.h / 2 * over + 7, screen);
    const a = r.w / 2, b = r.h / 2, x = r.x + a, y = r.y + b;
    const extra = clamp(46 / (a + b), 0.16, 0.6), turn = 2 * Math.PI + extra, out = [];
    const slack = Math.min(5, (a + b) * 0.06);
    for (let i = 0; i <= 240; i++) {
        const t = -2.2 + turn * i / 240, c = Math.cos(t), s = Math.sin(t);
        const off = slack * (i / 240 - 0.5) + Math.sin(2 * t + mark.x) * Math.min(1.4, slack / 3);
        out.push([x + (a + off) * Math.sign(c) * Math.pow(Math.abs(c), 2 / n), y + (b + off) * Math.sign(s) * Math.pow(Math.abs(s), 2 / n)]);
    }
    return even(out).map(p => [clamp(p[0], EDGE / 2, screen.w - EDGE / 2), clamp(p[1], EDGE / 2, screen.h - EDGE / 2)]);
}

function frame(mark, screen) {
    const r = room(mark, 6, 6, screen), c = Math.min(12, r.w / 3, r.h / 3), out = [];
    const corner = (x, y, from) => {
        for (let i = 0; i <= 8; i++) {
            const t = from + Math.PI / 2 * i / 8;
            out.push([x + c * Math.cos(t), y + c * Math.sin(t)]);
        }
    };
    const right = r.x + r.w, bottom = r.y + r.h, past = Math.min(20, r.w / 3);
    out.push([r.x + c + 2, r.y - 1]);
    corner(right - c, r.y + c, -Math.PI / 2);
    corner(right - c, bottom - c, 0);
    corner(r.x + c, bottom - c, Math.PI / 2);
    corner(r.x + c, r.y + c, Math.PI);
    out.push([r.x + c + past, r.y + 1.5]);
    return even(out);
}

function shaft(mark, screen) {
    const tip = [clamp(mark.x2, 2, screen.w - 2), clamp(mark.y2, 2, screen.h - 2)];
    let dx = tip[0] - mark.x1, dy = tip[1] - mark.y1, length = Math.hypot(dx, dy);
    if (length < 40) { // too short to be seen as one: it comes from further off, out of the open
        if (length < 1) {
            dx = tip[0] - screen.w / 2 || 1;
            dy = tip[1] - screen.h / 2 || 1;
        }
        const k = 70 / Math.hypot(dx, dy);
        dx *= k;
        dy *= k;
        length = 70;
    }
    const from = [clamp(tip[0] - dx, EDGE, screen.w - EDGE), clamp(tip[1] - dy, EDGE, screen.h - EDGE)];
    const bend = Math.min(34, length * 0.13) * (dx >= 0 ? 1 : -1);
    const mid = [(from[0] + tip[0]) / 2 + dy / length * bend, (from[1] + tip[1]) / 2 - dx / length * bend], out = [];
    for (let i = 0; i <= 60; i++) {
        const t = i / 60, u = 1 - t;
        out.push([u * u * from[0] + 2 * u * t * mid[0] + t * t * tip[0], u * u * from[1] + 2 * u * t * mid[1] + t * t * tip[1]]);
    }
    return even(out);
}

function wing(points, side) {
    const tip = points[points.length - 1], back = points[Math.max(0, points.length - 4)];
    const size = clamp(Math.hypot(tip[0] - points[0][0], tip[1] - points[0][1]) * 0.2, 13, 24);
    const t = Math.atan2(back[1] - tip[1], back[0] - tip[0]) + side * 0.52;
    return even([tip, [tip[0] + size * Math.cos(t), tip[1] + size * Math.sin(t)]]);
}

// The lines of a mark in the order they are drawn, each with its share of the time.
function lines(mark, screen) {
    switch (mark.kind) {
    case "circle":
        return [{ "points": loop(mark, screen), "from": 0, "to": 1 }];
    case "box":
        return [{ "points": frame(mark, screen), "from": 0, "to": 1 }];
    case "arrow": {
        const body = shaft(mark, screen);
        return [{ "points": body, "from": 0, "to": 0.7 }, { "points": wing(body, 1), "from": 0.7, "to": 0.85 }, { "points": wing(body, -1), "from": 0.85, "to": 1 }];
    }
    default:
        return [];
    }
}

// The outline of a line as a felt pen leaves it, a little thinner where the pen
// comes down and where it is lifted. The points are text already: while the
// line is drawn, they are only put together.
function outline(points, more, x, y) {
    const n = points.length, left = [], right = [], radius = [];
    const at = (p, dx, dy) => (Math.round((p[0] + dx - x) * 100) / 100) + " " + (Math.round((p[1] + dy - y) * 100) / 100);
    for (let i = 0; i < n; i++) {
        const a = points[Math.max(0, i - 1)], b = points[Math.min(n - 1, i + 1)];
        const dx = b[0] - a[0], dy = b[1] - a[1], length = Math.sqrt(dx * dx + dy * dy) || 1;
        const ends = Math.min(1, 0.62 + i / 12) * Math.min(1, 0.5 + (n - 1 - i) / 12);
        const r = PEN / 2 * (n < 8 ? 0.95 : ends) + more;
        left.push(at(points[i], dy / length * r, -dx / length * r));
        right.push(at(points[i], -dy / length * r, dx / length * r));
        radius.push(Math.round(r * 100) / 100);
    }
    return {
        "left": left,
        "right": right.reverse(),
        "radius": radius
    };
}

// The whole mark: the rectangle it takes, and in there its lines, wide for the
// light edge that sets them off from what is behind, and as they are.
function drawn(mark, screen) {
    const strokes = lines(mark, screen), all = [].concat.apply([], strokes.map(line => line.points));
    const r = all.length ? grown(around(all), 8) : { "x": 0, "y": 0, "w": 0, "h": 0 };
    const x = Math.floor(r.x), y = Math.floor(r.y);
    for (const line of strokes) {
        line.edge = outline(line.points, EDGE_OF_LIGHT, x, y);
        line.ink = outline(line.points, 0, x, y);
    }
    return {
        "mark": mark,
        "lines": strokes,
        "x": x,
        "y": y,
        "w": Math.ceil(r.x + r.w) - x,
        "h": Math.ceil(r.y + r.h) - y
    };
}

// As much of the lines as is drawn by now, as one SVG path to be filled.
// `which`: "edge" or "ink"
function path(drawing, which, progress) {
    let out = "";
    for (const line of drawing.lines) {
        const part = clamp((progress - line.from) / (line.to - line.from), 0, 1);
        if (part <= 0)
            continue;
        const o = line[which], n = o.left.length, last = Math.max(1, Math.round((n - 1) * part));
        const end = o.radius[last], start = o.radius[0];
        out += `M${o.left.slice(0, last + 1).join("L")}A${end} ${end} 0 0 1 ${o.right.slice(n - 1 - last).join("L")}A${start} ${start} 0 0 1 ${o.left[0]}Z`;
    }
    return out;
}

// --- words

// What the person has to see: the thing that is marked.
function target(mark) {
    if (mark.kind === "arrow")
        return { "x": mark.x2 - 16, "y": mark.y2 - 16, "w": 32, "h": 32 };
    if (mark.kind === "note")
        return { "x": mark.x - 2, "y": mark.y - 2, "w": 4, "h": 4 };
    return { "x": mark.x, "y": mark.y, "w": mark.w, "h": mark.h };
}

// The lines of a mark as rectangles along them, `by` to each side.
function covered(drawing, by) {
    const out = [];
    for (const line of drawing.lines) {
        const step = Math.max(1, Math.ceil(line.points.length / 14));
        for (let i = 0; i < line.points.length - 1; i += step)
            out.push(grown(around(line.points.slice(i, i + step + 1)), by));
    }
    return out;
}

// The places a label may have beside its mark, best first: {x, y, side, to}.
// `side` is the edge of the label that faces the mark, `to` the point it is about.
function beside(drawing, size) {
    const mark = drawing.mark, points = drawing.lines[0]?.points, w = size.w, h = size.h, out = [];
    const add = (x, y, side, to) => out.push({ "x": x, "y": y, "w": w, "h": h, "side": side, "to": to });
    if (mark.kind === "note" || mark.kind === "arrow") {
        const start = mark.kind === "note" ? [mark.x, mark.y] : points[0], gap = mark.kind === "note" ? 14 : 7;
        const above = () => [0.5, 0.2, 0.8].forEach(k => add(start[0] - w * k, start[1] - gap - h, "bottom", start));
        const below = () => [0.5, 0.2, 0.8].forEach(k => add(start[0] - w * k, start[1] + gap, "top", start));
        const right = () => [0.5, 0.25, 0.75].forEach(k => add(start[0] + gap, start[1] - h * k, "left", start));
        const left = () => [0.5, 0.25, 0.75].forEach(k => add(start[0] - gap - w, start[1] - h * k, "right", start));
        if (mark.kind === "note") {
            [above, below, right, left].forEach(place => place());
        } else { // where the arrow comes from
            const next = points[Math.min(6, points.length - 1)], dx = next[0] - start[0], dy = next[1] - start[1];
            const sideways = dx > 0 ? [left, right] : [right, left], upright = dy > 0 ? [above, below] : [below, above];
            const order = Math.abs(dx) > Math.abs(dy) ? [sideways[0], upright[0], upright[1], sideways[1]] : [upright[0], sideways[0], sideways[1], upright[1]];
            order.forEach(place => place());
        }
        return out;
    }
    const r = around(points), gap = 13, x = r.x + r.w / 2, y = r.y + r.h / 2;
    const reach = (low, high, at) => clamp(at, low + 14, high - 14);
    add(r.x + r.w + gap, y - h / 2, "left", [r.x + r.w, y]);
    add(r.x - gap - w, y - h / 2, "right", [r.x, y]);
    add(x - w / 2, r.y + r.h + gap, "top", [x, r.y + r.h]);
    add(x - w / 2, r.y - gap - h, "bottom", [x, r.y]);
    for (const at of [r.x, r.x + r.w - w]) {
        const to = reach(r.x, r.x + r.w, at + w / 2);
        add(at, r.y + r.h + gap, "top", [to, r.y + r.h]);
        add(at, r.y - gap - h, "bottom", [to, r.y]);
    }
    for (const at of [r.y, r.y + r.h - h]) {
        const to = reach(r.y, r.y + r.h, at + h / 2);
        add(r.x + r.w + gap, at, "left", [r.x + r.w, to]);
        add(r.x - gap - w, at, "right", [r.x, to]);
    }
    return out;
}

// Where the words of every mark go: on the screen, and on nothing that is
// marked, drawn or written there already. `sizes` are those of the labels,
// `keep` more rectangles to stay off. null for a mark without words.
function labels(drawings, sizes, screen, keep) {
    const targets = drawings.map(drawing => grown(target(drawing.mark), 3)), out = [];
    const strokes = drawings.map(drawing => covered(drawing, 4));
    drawings.forEach((drawing, i) => {
        if (!drawing.mark.text || !sizes[i]) {
            out.push(null);
            return;
        }
        let best = null, least = Infinity;
        beside(drawing, sizes[i]).forEach((spot, rank) => {
            const x = Math.round(clamp(spot.x, EDGE, screen.w - EDGE - spot.w)), y = Math.round(clamp(spot.y, EDGE, screen.h - EDGE - spot.h));
            const moved = Math.abs(x - spot.x) + Math.abs(y - spot.y);
            const at = { "x": x, "y": y, "w": spot.w, "h": spot.h, "side": spot.side, "to": spot.to };
            let cost = rank * 0.6 + moved * 0.35;
            for (const r of targets)
                cost += overlap(at, r) > 0 ? 400 + overlap(at, r) / 10 : 0;
            for (let k = 0; k < drawings.length; k++) {
                if (overlap(at, drawings[k]) > 0) {
                    for (const r of strokes[k])
                        cost += overlap(at, r) > 0 ? 60 : 0;
                }
            }
            for (const r of out)
                cost += r && overlap(grown(at, 4), r) > 0 ? 600 + overlap(at, r) / 10 : 0;
            for (const r of keep)
                cost += overlap(at, r) > 0 ? 80 + overlap(at, r) / 40 : 0;
            if (cost < least) {
                least = cost;
                best = at;
            }
        });
        out.push(best);
    });
    return out;
}

// A box with round corners and a small point that leads to what it is about.
// The path starts at 0, 0 of the label; `spot` is one of labels().
function bubble(spot, radius) {
    const w = spot.w, h = spot.h, r = Math.min(radius, w / 2, h / 2);
    const to = [spot.to[0] - spot.x, spot.to[1] - spot.y];
    const across = spot.side === "top" || spot.side === "bottom", length = across ? w : h;
    const half = Math.min(7, length / 2 - r), at = clamp(across ? to[0] : to[1], r + half, length - r - half);
    const away = { "left": -to[0], "right": to[0] - w, "top": -to[1], "bottom": to[1] - h }[spot.side];
    const tail = half >= 4 && away > 3;
    const depth = Math.min(11, away - 1), lean = clamp((across ? to[0] : to[1]) - at, -10, 10);
    const point = (x, y, before, after) => tail ? `L${before}L${x} ${y}L${after}` : "";
    const top = spot.side === "top" ? point(at + lean, -depth, `${at - half} 0`, `${at + half} 0`) : "";
    const right = spot.side === "right" ? point(w + depth, at + lean, `${w} ${at - half}`, `${w} ${at + half}`) : "";
    const bottom = spot.side === "bottom" ? point(at + lean, h + depth, `${at + half} ${h}`, `${at - half} ${h}`) : "";
    const left = spot.side === "left" ? point(-depth, at + lean, `0 ${at + half}`, `0 ${at - half}`) : "";
    const arc = (x, y) => `A${r} ${r} 0 0 1 ${x} ${y}`;
    return `M${r} 0${top}L${w - r} 0${arc(w, r)}${right}L${w} ${h - r}${arc(w - r, h)}${bottom}L${r} ${h}${arc(0, h - r)}${left}L0 ${r}${arc(r, 0)}Z`;
}

// --- the answer

// Where the card stands: {side, y, up, x}. As far up on the right as it covers
// nothing of `keep`, on the left if it has more room there. `most` is how tall
// it may still become, `free` the part of the screen without bars. Whoever
// reads it does not want it to move: it stays where it was (`before`) unless
// it would now be in the way.
function stand(size, most, free, keep, before) {
    const bottom = free.y + free.h, gap = 12;
    const at = (spot, h) => {
        const x = spot.side === "right" ? free.x + free.w - size.w : free.x;
        return { "x": x, "y": spot.up ? bottom - h : spot.y, "w": size.w, "h": h };
    };
    const covers = (spot, h) => keep.filter(r => overlap(at(spot, h), r) > 0);
    const placed = spot => Object.assign({}, spot, { "x": at(spot, size.h).x, "y": at(spot, size.h).y });
    if (before && covers(before, size.h).length === 0 && at(before, size.h).y >= free.y && at(before, size.h).y + size.h <= bottom)
        return placed(before);
    let best = null, least = Infinity;
    for (const side of ["right", "left"]) {
        const column = keep.filter(r => overlap({ "x": at({ "side": side }, 0).x, "y": free.y, "w": size.w, "h": free.h }, r) > 0);
        const tops = [free.y].concat(column.map(r => Math.ceil(r.y + r.h + gap))).filter(y => y >= free.y && y + size.h <= bottom);
        for (const spot of tops.map(y => ({ "side": side, "y": y, "up": false })).concat({ "side": side, "y": 0, "up": true })) {
            const y = at(spot, size.h).y;
            let cost = (y - free.y) * 0.05 + (side === "left" ? 25 : 0) + (spot.up ? 5 : 0);
            for (const r of covers(spot, size.h))
                cost += 300 + overlap(at(spot, size.h), r) / 20;
            if (covers(spot, most).length > 0 || !spot.up && y + most > bottom)
                cost += 40; // it would have to move later
            if (cost < least) {
                least = cost;
                best = spot;
            }
        }
    }
    return placed(best);
}
