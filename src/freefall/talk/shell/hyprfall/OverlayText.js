.pragma library

// An answer in simple markdown, taken apart into blocks for OverlayCard.qml.
//
// Not left to Qt's own markdown: that fetches pictures from the net. A page that
// has been read could get its words into an answer, and with such a picture
// carry off what else is in it. Here everything is text first, and only the few
// tags below are ever added to it.

const FENCE = /^\s*(`{3,}|~{3,})\s*[\w+#.-]*\s*$/;
const HEADING = /^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$/;
const ITEM = /^(\s*)(?:([-*+•])|(\d{1,3})[.)])\s+(.*)$/;
const RULE = /^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/;
const QUOTE = /^\s{0,3}>\s?(.*)$/;
const ROW = /^\s*\|?(.+?)\|?\s*$/;
const UNDER_HEAD = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)+\|?\s*$/;

function escaped(text) {
    return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

// Bold, italics, code and struck out text as the tags Qt knows. Of a link the words remain.
function inline(text) {
    const kept = [];
    const keep = html => "\u0001" + (kept.push(html) - 1) + "\u0002";
    const plain = text.replace(/[\u0000-\u0008\u000b-\u001f]/g, "")
        .replace(/(`+)(.+?)\1(?!`)/g, (all, ticks, code) => keep("<code>" + escaped(code.trim()).replace(/ /g, "&nbsp;") + "</code>"))
        .replace(/\\([\\`*_{}\[\]()#+\-.!~|>])/g, (all, sign) => keep(escaped(sign)));
    return escaped(plain)
        .replace(/!?\[([^\]]+)\]\([^)]*\)/g, "<u>$1</u>")
        .replace(/\*\*\*(\S|\S.*?\S)\*\*\*/g, "<b><i>$1</i></b>")
        .replace(/\*\*(\S|\S.*?\S)\*\*/g, "<b>$1</b>")
        .replace(/(^|[^\w])__(\S|\S.*?\S)__(?!\w)/g, "$1<b>$2</b>")
        .replace(/(^|[^\w*])\*([^\s*]|[^\s*][^*]*?[^\s*])\*(?![\w*])/g, "$1<i>$2</i>")
        .replace(/(^|[^\w])_([^\s_]|[^\s_][^_]*?[^\s_])_(?!\w)/g, "$1<i>$2</i>")
        .replace(/~~(\S|\S.*?\S)~~/g, "<s>$1</s>")
        .replace(/\n/g, "<br>")
        .replace(/\u0001(\d+)\u0002/g, (all, n) => kept[n]);
}

function table(rows) {
    const cells = row => ROW.exec(row)[1].split("|").map(cell => inline(cell.trim()));
    const line = (row, tag) => "<tr>" + cells(row).map(cell => `<${tag} align="left">${cell}</${tag}>`).join("") + "</tr>";
    return '<table cellspacing="0">' + line(rows[0], "th") + rows.slice(2).map(row => line(row, "td")).join("") + "</table>";
}

// [{kind, html, level, sign}]: kind is text | heading | item | code | quote | table | rule, `level` the size
// of a heading or how deep an item sits, `sign` what stands in front of it.
function blocks(markdown) {
    const out = [];
    const lines = markdown.replace(/\r\n?/g, "\n").split("\n");
    const add = (kind, text, level, sign) => out.push({
        "kind": kind,
        "text": text,
        "level": level || 0,
        "sign": sign || ""
    });
    let open = null; // the block that a plain next line belongs to
    let within = []; // how far in the items stand that the next one may belong to
    for (let i = 0; i < lines.length; i++) {
        const line = lines[i];
        let m;
        if ((m = FENCE.exec(line))) {
            const code = [];
            while (++i < lines.length && !(FENCE.test(lines[i]) && lines[i].trim().startsWith(m[1])))
                code.push(lines[i]);
            add("code", code.join("\n").replace(/\s+$/, ""));
            open = null;
        } else if (!line.trim()) {
            open = null;
        } else if (RULE.test(line)) {
            add("rule", "");
            open = null;
        } else if ((m = HEADING.exec(line))) {
            add("heading", m[2], m[1].length);
            open = null;
        } else if (line.includes("|") && i + 1 < lines.length && UNDER_HEAD.test(lines[i + 1])) {
            const rows = [line];
            while (++i < lines.length && lines[i].includes("|"))
                rows.push(lines[i]);
            i--;
            out.push({
                "kind": "table",
                "html": table(rows),
                "level": 0,
                "sign": ""
            });
            open = null;
        } else if ((m = ITEM.exec(line))) {
            const task = /^\[([ xX])\]\s+(.*)$/.exec(m[4]);
            const sign = task ? (task[1] === " " ? "☐" : "☑") : m[2] ? "•" : m[3] + ".";
            const at = m[1].replace(/\t/g, "    ").length, before = out[out.length - 1];
            within = (before && before.kind === "item" ? within.filter(outer => outer < at - 1) : []).concat(at);
            add("item", task ? task[2] : m[4], Math.min(3, within.length - 1), sign);
            open = out[out.length - 1];
        } else if ((m = QUOTE.exec(line))) {
            const last = out[out.length - 1];
            if (last && last.kind === "quote" && last === open)
                last.text += "\n" + m[1];
            else
                add("quote", m[1]);
            open = out[out.length - 1];
        } else if (open) {
            open.text += "\n" + line.trim();
        } else {
            add("text", line.trim());
            open = out[out.length - 1];
        }
    }
    return out.map(block => {
        const html = block.html !== undefined ? block.html : block.kind === "code" ? block.text : inline(block.text);
        return {
            "kind": block.kind,
            "html": html,
            "level": block.level,
            "sign": block.sign
        };
    });
}
