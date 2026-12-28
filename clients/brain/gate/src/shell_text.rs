//! Two readings of a shell line that need more than a pattern. Port of
//! `freefall/safety/shell_text.py`: does the line delete the whole disk, a
//! home folder or a system folder ([`deletes_everything`]), and does it run
//! a file it has just downloaded ([`runs_downloaded_file`], Freefall's own).
//! Both take [`crate::normalize_for_deny`]'s output.

use std::collections::HashSet;
use std::sync::OnceLock;

use regex::{Captures, Regex};

/// Python `dangerous_text`: the deny check on normalized text, for every
/// platform.
pub fn dangerous_text(plain: &str) -> bool {
    crate::deny_text(plain) || deletes_everything(plain) || runs_downloaded_file(plain)
}

// --- deleting everything ---------------------------------------------------

const RUNS_NEXT: &str = "env command builtin exec nohup nice ionice chrt setsid time timeout stdbuf unbuffer \
    caffeinate arch flock parallel taskset unshare busybox toybox sudo doas su pkexec run0 xargs eval sh bash zsh \
    dash ksh ash csh tcsh mksh yash fish";
const SHELLS: &str = "sh bash zsh dash ksh ash csh tcsh mksh yash fish";
const KEYWORDS: &str = "if then elif else while until do ! { }";
const TOP: &str = "home users root bin boot dev etc lib lib32 lib64 libx32 mnt media opt proc run sbin srv sys usr \
    var nix system library applications volumes private";
const NARROWS: &str = "-mtime -mmin -ctime -cmin -atime -amin -size -empty -user -group -uid -gid -perm -links \
    -inum -newer -regex -iregex -lname -ilname -samefile";
const NAMES: &str = "-name -iname -path -ipath -wholename -iwholename";

fn one_of(list: &str, word: &str) -> bool {
    !word.is_empty() && list.split_ascii_whitespace().any(|w| w == word)
}

fn under(top: &str) -> &'static str {
    match top {
        "usr" => "bin include lib lib32 lib64 libexec local sbin share src",
        "var" => "lib",
        "private" => "etc var",
        _ => "",
    }
}

struct Patterns {
    hidden_name: Regex,
    said: Regex,
    quoted_mark: Regex,
    redirection: Regex,
    braces: Regex,
    home: Regex,
    every: Regex,
    recursive: Regex,
}

fn patterns() -> &'static Patterns {
    static P: OnceLock<Patterns> = OnceLock::new();
    P.get_or_init(|| {
        let re = |p: &str| Regex::new(&p.replace("BLANK", r"[ \t\n\r\x0c\x0b]")).expect("shell text pattern compiles");
        Patterns {
            hidden_name: re(r"\$\(+BLANK*([A-Za-z0-9_./-]+)BLANK*\)+|`BLANK*([A-Za-z0-9_./-]+)BLANK*`"),
            said: re(r"\$\(BLANK*(?:echo|printf)BLANK+([^()`]*)\)|`BLANK*(?:echo|printf)BLANK+([^()`]*)`"),
            quoted_mark: re(r#"\\([();])|(['"])[();]['"]"#),
            redirection: re(r"[0-9]{0,2}(?:>>?|<)&?BLANK*[^ \t\n\r\x0c\x0b;&|()<>`]*"),
            braces: re(r"\{([^{}]*,[^{}]*)\}"),
            home: re(r"^(?:\$HOME|\$\{HOME)"),
            every: re(r"^(?:[*?.]|\[[!^][^\]]*\])*\*(?:[*?.]|\[[!^][^\]]*\])*$"),
            recursive: re(r"^(?:-[A-Za-z]*[rR][A-Za-z]*|--r(?:e(?:c(?:u(?:r(?:s(?:i(?:ve?)?)?)?)?)?)?)?)$"),
        }
    })
}

/// `$` in the regex crate matches only at the end, as `fullmatch` does.
fn every(part: &str) -> bool {
    patterns().every.is_match(part)
}

fn blank(c: char) -> bool {
    matches!(c, ' ' | '\t' | '\n' | '\r' | '\x0c' | '\x0b')
}

fn name(word: &str) -> String {
    last_part(word).to_ascii_lowercase()
}

/// `_spelled_out`: `~/{*,.*}` as the words the shell makes of it, up to 64.
fn spelled_out(word: &str) -> Vec<String> {
    let mut done = Vec::new();
    let mut waiting = vec![word.to_string()];
    while done.len() + waiting.len() <= 64 {
        let Some(w) = waiting.pop() else { break };
        match patterns().braces.captures(&w) {
            None => done.push(w),
            Some(m) => {
                let all = m.get(0).expect("whole match");
                for part in m[1].split(',') {
                    waiting.push(format!("{}{part}{}", &w[..all.start()], &w[all.end()..]));
                }
            }
        }
    }
    done.extend(waiting);
    done
}

/// `_HOME.match`: how much of the word is `$HOME`, `${HOME}` or `${HOME...}`.
fn home_variable(word: &str) -> Option<usize> {
    let end = patterns().home.find(word)?.end();
    let next = word[end..].chars().next();
    if next.is_some_and(|c| c.is_ascii_alphanumeric() || c == '_') {
        return None;
    }
    if word.starts_with("${") {
        return word[end..].find('}').map(|i| end + i + 1);
    }
    Some(end)
}

type Place = Option<Vec<String>>;

/// `_place`: the folders of a path from the root on.
fn place(word: &str, here: &Place) -> Place {
    let (mut parts, rest) = if let Some(end) = home_variable(word) {
        (vec!["home".to_string()], format!("~{}", &word[end..]))
    } else if word.starts_with('~') {
        (vec!["home".to_string()], word.to_string())
    } else if word.starts_with('/') {
        (Vec::new(), word.to_string())
    } else {
        (here.clone()?, word.to_string())
    };
    for part in rest.split('/') {
        match part {
            ".." => {
                parts.pop();
            }
            "" | "." => {}
            _ => parts.push(part.to_ascii_lowercase()),
        }
    }
    Some(parts)
}

fn protected(place: Place, home_too: bool) -> bool {
    let Some(mut parts) = place else { return false };
    while parts.last().is_some_and(|p| every(p)) {
        parts.pop();
    }
    let Some(top) = parts.first() else { return true };
    if top == "home" || top == "users" {
        return home_too && parts.len() <= 2;
    }
    match parts.len() {
        1 => one_of(TOP, top) || top.contains(['*', '?', '[']),
        2 => one_of(under(top), &parts[1]),
        _ => false,
    }
}

fn any_protected<'a>(words: impl IntoIterator<Item = &'a str>, here: &Place, home_too: bool) -> bool {
    words
        .into_iter()
        .any(|word| spelled_out(word).iter().any(|w| protected(place(w, here), home_too)))
}

fn rm_deletes(args: &[&str], here: &Place) -> bool {
    let (mut recursive, mut options) = (false, true);
    let mut targets = Vec::new();
    for a in args {
        if options && *a == "--" {
            options = false;
        } else if options && a.starts_with('-') && *a != "-" {
            recursive = recursive || patterns().recursive.is_match(a);
        } else {
            targets.push(*a);
        }
    }
    if recursive {
        return any_protected(targets, here, true);
    }
    // `rm ~/*` still takes every file in it
    let all: Vec<String> = targets
        .iter()
        .flat_map(|t| spelled_out(t))
        .filter(|w| every(last_part(w)))
        .collect();
    any_protected(all.iter().map(String::as_str), here, true)
}

fn find_reaches(args: &[&str], here: &Place) -> bool {
    let start = args.iter().take_while(|a| matches!(**a, "-H" | "-L" | "-P")).count();
    let end = start
        + args[start..]
            .iter()
            .take_while(|a| !a.starts_with('-') && **a != "!")
            .count();
    let paths = if start == end { &["."][..] } else { &args[start..end] };
    let mut narrow = false;
    for k in end..args.len() {
        if k > 0 && matches!(args[k - 1], "!" | "-not") {
            continue;
        }
        if one_of(NARROWS, args[k])
            || args[k].starts_with("-newer")
            || (one_of(NAMES, args[k]) && args.get(k + 1).is_some_and(|p| !every(last_part(p))))
        {
            narrow = true;
        }
    }
    any_protected(paths.iter().copied(), here, !narrow)
}

fn find_deletes(args: &[&str]) -> bool {
    for (k, a) in args.iter().enumerate() {
        match *a {
            "-delete" => return true,
            "-exec" | "-execdir" | "-ok" | "-okdir" => {
                let (runs, _) = command(&args[k + 1..], false);
                return runs
                    .first()
                    .is_some_and(|w| matches!(name(w).as_str(), "rm" | "unlink" | "shred"));
            }
            _ => {}
        }
    }
    false
}

fn assigns(word: &str) -> bool {
    word.split_once('=')
        .is_some_and(|(n, _)| !n.is_empty() && n.chars().all(|c| c == '_' || c.is_ascii_alphanumeric()))
}

/// `_command`: a command without what only starts it, and whether xargs
/// hands it more arguments.
fn command<'a, 'b>(words: &'b [&'a str], wrapped: bool) -> (&'b [&'a str], bool) {
    let skip = words.iter().take_while(|w| one_of(KEYWORDS, w) || assigns(w)).count();
    let words = &words[skip..];
    if words.is_empty() || !(wrapped || one_of(RUNS_NEXT, &name(words[0]))) {
        return (words, false);
    }
    for (k, w) in words.iter().enumerate() {
        match name(w).as_str() {
            "rm" | "find" => {
                let more = words[..k]
                    .iter()
                    .any(|x| matches!(name(x).as_str(), "xargs" | "parallel"));
                return (&words[k..], more);
            }
            "cd" => return (&words[k..], false),
            _ => {}
        }
    }
    (words, false)
}

/// `deletes_everything(text)`: a line that deletes the root, a home folder,
/// a system folder or everything in one.
pub fn deletes_everything(text: &str) -> bool {
    let p = patterns();
    let either = |m: &Captures| {
        m.get(1)
            .or_else(|| m.get(2))
            .map_or(String::new(), |g| g.as_str().to_string())
    };
    let text = p.quoted_mark.replace_all(text, " ");
    let text = text.replace(['\'', '"', '\\'], "").replace("<<<", " ");
    let text = p.said.replace_all(&text, either);
    let text = p.hidden_name.replace_all(&text, either);
    let text = p.redirection.replace_all(&text, " ");
    let mut here: Place = None;
    for line in text.split([';', '&', '(', ')', '`', '\r', '\n']) {
        let stages: Vec<Vec<&str>> = line
            .split('|')
            .map(|stage| {
                stage
                    .split(blank)
                    .filter(|w| !w.is_empty())
                    .take_while(|w| !w.starts_with('#'))
                    .collect()
            })
            .collect();
        let last_shell = stages
            .iter()
            .rposition(|words| words.first().is_some_and(|w| one_of(SHELLS, &name(w))));
        let mut given = false; // an earlier stage lists a protected place for xargs
        for (n, words) in stages.iter().enumerate() {
            let (words, more) = command(words, last_shell.is_some_and(|last| n < last));
            let Some((first, args)) = words.split_first() else {
                continue;
            };
            match name(first).as_str() {
                "rm" if rm_deletes(args, &here) || (more && given) => return true,
                "find" => {
                    let reaches = find_reaches(args, &here);
                    if reaches && find_deletes(args) {
                        return true;
                    }
                    given = given || reaches;
                }
                "echo" | "printf" | "ls" => {
                    given = given || any_protected(args.iter().copied().filter(|a| !a.starts_with('-')), &here, true);
                }
                "cd" | "pushd" => {
                    let to = args.iter().find(|a| !a.starts_with('-')).copied().unwrap_or("~");
                    here = place(to, &here);
                }
                _ => {}
            }
        }
    }
    false
}

// --- downloading a file and running it --------------------------------------

/// Python `_WRAP`: programs that run the command after them.
const WRAP_NAMES: [&str; 22] = [
    "env",
    "command",
    "exec",
    "nohup",
    "xargs",
    "busybox",
    "nice",
    "setsid",
    "time",
    "stdbuf",
    "timeout",
    "sudo",
    "doas",
    "caffeinate",
    "unbuffer",
    "arch",
    "ionice",
    "chrt",
    "flock",
    "parallel",
    "taskset",
    "unshare",
];

/// Python `_WORD`'s separators: ASCII whitespace, quotes, `<`, `>`, `|`.
fn word_break(c: char) -> bool {
    matches!(
        c,
        ' ' | '\t' | '\n' | '\r' | '\x0c' | '\x0b' | '\'' | '"' | '<' | '>' | '|'
    )
}

/// `_WORD.findall(text)`.
fn shell_words(text: &str) -> Vec<&str> {
    text.split(word_break).filter(|w| !w.is_empty()).collect()
}

/// `_SAVE_TOKEN.findall(text)`: the words, and each `>` as its own token.
fn save_tokens(text: &str) -> Vec<&str> {
    let mut out = Vec::new();
    let mut start = None;
    for (i, c) in text.char_indices() {
        if word_break(c) {
            if let Some(s) = start.take() {
                out.push(&text[s..i]);
            }
            if c == '>' {
                out.push(">");
            }
        } else if start.is_none() {
            start = Some(i);
        }
    }
    if let Some(s) = start {
        out.push(&text[s..]);
    }
    out
}

fn last_part(word: &str) -> &str {
    word.rsplit('/').next().unwrap_or(word)
}

/// `_file_name`: the last path part, ASCII letters lowered.
fn file_name(word: &str) -> String {
    last_part(word.trim_end_matches('/')).to_ascii_lowercase()
}

fn is_fetch(word: &str) -> bool {
    let w = last_part(word);
    w.eq_ignore_ascii_case("curl") || w.eq_ignore_ascii_case("wget")
}

fn add_name(names: &mut HashSet<String>, word: &str) {
    let name = file_name(word);
    if !name.is_empty() && name != "-" {
        names.insert(name);
    }
}

/// `_OUTPUT_OPTION.fullmatch`: `-o`, `-O`, a short cluster ending in one
/// (`-fsSLo`), `--output`, `--output-document`.
fn output_option(t: &str) -> bool {
    if t == "--output" || t == "--output-document" {
        return true;
    }
    let Some(rest) = t.strip_prefix('-') else {
        return false;
    };
    rest.ends_with(['o', 'O']) && rest.chars().all(|c| c.is_ascii_alphanumeric())
}

/// `_ATTACHED_OUTPUT.fullmatch`: the file name in `--output=a.sh`,
/// `--output-document=a.sh` or `-oa.sh` (the first o or O after letters
/// and digits, with something after it).
fn attached_output(t: &str) -> Option<&str> {
    for long in ["--output=", "--output-document="] {
        if let Some(v) = t.strip_prefix(long) {
            if !v.is_empty() {
                return Some(v);
            }
        }
    }
    let rest = t.strip_prefix('-')?;
    for (i, c) in rest.char_indices() {
        if (c == 'o' || c == 'O') && i + 1 < rest.len() {
            return Some(&rest[i + 1..]);
        }
        if !c.is_ascii_alphanumeric() {
            return None;
        }
    }
    None
}

/// `_saved_names`: where the curl or wget in this command saves.
fn saved_names(command: &str) -> HashSet<String> {
    let mut names = HashSet::new();
    for stage in command.split('|') {
        let tokens = save_tokens(stage);
        let fetch = tokens.iter().any(|t| is_fetch(t));
        let tee = tokens.first().is_some_and(|t| file_name(t) == "tee");
        let mut take = false;
        for (i, t) in tokens.iter().enumerate() {
            if *t == ">" {
                take = true;
                continue;
            }
            if take {
                take = false;
                add_name(&mut names, t);
            } else if t.starts_with('-') {
                if output_option(t) {
                    take = true;
                } else if let Some(v) = attached_output(t) {
                    add_name(&mut names, v);
                }
                continue;
            }
            if tee && i > 0 {
                add_name(&mut names, t);
            } else if fetch && t.contains('/') && !is_fetch(t) {
                add_name(&mut names, t.split(['?', '#']).next().unwrap_or(t));
            }
        }
    }
    names
}

/// `_RUNNER_NAME.fullmatch`: a shell, an interpreter, source or `.`.
fn runner_name(word: &str) -> bool {
    let w = word.to_ascii_lowercase();
    let w = w.as_str();
    let tail = |prefix: &str| {
        w.strip_prefix(prefix)
            .is_some_and(|r| r.chars().all(|c| c.is_ascii_digit() || c == '.'))
    };
    matches!(w, "fish" | "ruby" | "node" | "nodejs" | "osascript" | "source" | ".")
        || w.strip_suffix("sh")
            .is_some_and(|p| matches!(p, "" | "ba" | "z" | "da" | "k" | "a" | "c" | "tc" | "mk" | "ya"))
        || tail("python")
        || tail("perl")
        || tail("php")
}

/// `_WRAP_ARG.fullmatch`: `VAR=value` or a number such as `5` or `1.5s`.
fn wrap_arg(word: &str) -> bool {
    let b = word.as_bytes();
    if let Some(eq) = b.iter().position(|&c| !(c.is_ascii_alphanumeric() || c == b'_')) {
        if eq > 0 && b[eq] == b'=' {
            return true;
        }
    }
    if b.is_empty() || !b[0].is_ascii_digit() {
        return false;
    }
    let end = if b.len() > 1 && matches!(b[b.len() - 1], b's' | b'm' | b'h' | b'd' | b'S' | b'M' | b'H' | b'D') {
        b.len() - 1
    } else {
        b.len()
    };
    b[1..end].iter().all(|&c| c.is_ascii_digit() || c == b'.')
}

/// `_runs_saved`: this pipeline stage runs a saved file.
fn runs_saved(words: &[&str], saved: &HashSet<String>) -> bool {
    let mut i = 0;
    while i < words.len()
        && (WRAP_NAMES.iter().any(|n| last_part(words[i]).eq_ignore_ascii_case(n)) || wrap_arg(words[i]))
    {
        i += 1;
        while i < words.len() && words[i].starts_with('-') {
            i += 1;
        }
    }
    if i == words.len() {
        return false;
    }
    if words[i].contains('/') && saved.contains(&file_name(words[i])) {
        return true;
    }
    if runner_name(last_part(words[i])) {
        return words[i + 1..]
            .iter()
            .find(|w| !w.starts_with('-'))
            .is_some_and(|a| saved.contains(&file_name(a)));
    }
    false
}

/// `runs_downloaded_file(text)`: a later command on the same line runs a
/// file an earlier curl or wget on it saved (`curl -o a.sh x; bash a.sh`).
/// Only -o/-O and `>` targets, tee arguments and URL path ends count as
/// saved names, so prose such as `curl is great; python is better` is not
/// denied. Run it on [`crate::normalize_for_deny`]'s output, as the gate does.
pub fn runs_downloaded_file(text: &str) -> bool {
    for line in text.split(['\r', '\n']) {
        let mut saved: HashSet<String> = HashSet::new();
        for command in line.split([';', '&']) {
            if !saved.is_empty() && command.split('|').any(|stage| runs_saved(&shell_words(stage), &saved)) {
                return true;
            }
            if shell_words(command).iter().any(|w| is_fetch(w)) {
                saved.extend(saved_names(command));
            }
        }
    }
    false
}
