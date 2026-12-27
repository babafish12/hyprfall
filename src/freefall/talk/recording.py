"""Running their `hyprland.lua` once more, to see what it asks for.

The running Hyprland says which keys are bound but not to what: "a function".
That stands in the config, which is a program. Here it runs in a process of
its own, with an `hl` that writes down what it is asked for and does nothing.
No program is started, nothing can be written, only the folder of the config
can be read, and a config that never ends is stopped.
"""

from __future__ import annotations

import asyncio
import json
import os
import resource
import shutil
from pathlib import Path

RECORD_S = 3.0
INTERPRETERS = ("lua", "lua5.5", "lua5.4", "lua5.3", "luajit")
_LIMITS = (
    (resource.RLIMIT_FSIZE, 0),
    (resource.RLIMIT_NPROC, 0),
    (resource.RLIMIT_CPU, 2),
    (resource.RLIMIT_AS, 512 * 1024 * 1024),
)

RECORDER = r"""
local main, home, known = ...
local folder = main:match("^(.*)/") or "."
local out = { binds = {}, starts = {}, windows = {}, workspaces = {}, gestures = {}, files = 0 }
local G, doing, submap, later, starting, timers = {}, {}, "", {}, {}, 0

local function note(list, item) list[#list + 1] = item return item end

-- Stands for everything nobody needs here: whatever is done with it, nothing happens.
local nothing = {}
local function same() return nothing end
local function zero() return 0 end
local meta = { __call = same, __newindex = function() end, __len = zero, __tostring = function() return "" end }
function meta.__index(_, key) if type(key) ~= "number" then return nothing end end
function meta.__pairs() return next, {} end
function meta.__concat(a, b) return tostring(a) .. tostring(b) end
function meta.__lt() return false end
meta.__le = meta.__lt
for _, sum in ipairs({ "add", "sub", "mul", "div", "mod", "pow", "unm", "idiv" }) do meta["__" .. sum] = zero end
setmetatable(nothing, meta)

-- files: only those next to the config, and only to read

local function inside(path)
  path = tostring(path):gsub("^~", function() return home end)
  if path:sub(1, 1) ~= "/" then path = folder .. "/" .. path end
  path = path:gsub("/%./", "/")
  return path:sub(1, #folder + 1) == folder .. "/" and not path:find("/../", 1, true) and path or nil
end

local function chunk(path)
  path = inside(path)
  local file = path and io.open(path, "r")
  local text = file and file:read("*a")
  if file then file:close() end
  if not text then return nil end
  out.files = out.files + 1
  return load(text, "@" .. path, "t", G)
end

local function copy(from) local to = {} for k, v in pairs(from) do to[k] = v end return to end

for _, name in ipairs({ "assert", "error", "ipairs", "next", "pairs", "pcall", "rawequal", "rawget", "rawlen", "rawset",
  "select", "setmetatable", "getmetatable", "tonumber", "tostring", "type", "xpcall", "unpack", "_VERSION" }) do
  G[name] = _G[name]
end
for _, name in ipairs({ "math", "string", "table", "utf8", "coroutine", "bit32", "bit" }) do
  if _G[name] then G[name] = copy(_G[name]) end
end
G._G = G
function G.print() end
function G.collectgarbage() return 0 end
function G.load(text, name, _, env)
  if type(text) == "function" then
    local parts = {}
    for part in text do if part == "" then break end parts[#parts + 1] = part end
    text = table.concat(parts)
  end
  return load(text, name, "t", env or G)
end
function G.loadfile(path) return chunk(path) or same end
function G.dofile(path) return (chunk(path) or same)() end
G.package = { path = folder .. "/?.lua;" .. folder .. "/?/init.lua", cpath = "", loaded = {}, preload = {} }
function G.require(name)
  local loaded = G.package.loaded
  if loaded[name] ~= nil then return loaded[name] end
  local load_it, place = G.package.preload[name], nil
  for pattern in tostring(G.package.path):gmatch("[^;]+") do
    if load_it then break end
    place = pattern:gsub("%?", (name:gsub("%.", "/"):gsub("%%", "%%%%")))
    load_it = chunk(place)
  end
  if not load_it then return nothing end
  loaded[name] = true
  local result = load_it(name, place)
  if result ~= nil then loaded[name] = result end
  return loaded[name]
end

local function silent()  -- a program that says nothing
  local said = false
  local handle = { close = function() return true end, write = same, lines = function() return function() end end }
  function handle.read() if said then return nil end said = true return "" end
  return handle
end
G.io = { popen = silent, write = same, lines = function() return function() end end, close = same, type = io.type,
  stdout = nothing, stderr = nothing, stdin = nothing }
function G.io.open(path, mode)
  path = not tostring(mode or "r"):find("[wa+]") and inside(path)
  if path then return io.open(path, "r") end
  return nil, "not here", 2
end
G.os = { date = os.date, time = os.time, clock = os.clock, difftime = os.difftime, setlocale = same }
function G.os.execute() return nil, "exit", 1 end
function G.os.exit() error("exit") end
function G.os.remove() return nil, "not here", 2 end
G.os.rename, G.os.tmpname = G.os.remove, function() return "" end
local shown = { HOME = "~", XDG_CONFIG_HOME = "~/.config", XDG_SESSION_TYPE = "wayland", XDG_CURRENT_DESKTOP = "Hyprland" }
function G.os.getenv(name)  -- of the others only that they are there
  return shown[name] or (" " .. known .. " "):find(" " .. tostring(name) .. " ", 1, true) and "$" .. name or nil
end
G.debug = { traceback = function(text) return text end }
function G.debug.getinfo(what, how)
  local info = debug.getinfo(type(what) == "number" and what + 1 or what, how)
  if info then info.func = nil end
  return info
end

-- hl: writes down what it is asked for

local function action(path)
  return setmetatable({}, {
    __index = function(_, key) return action(path == "" and key or path .. "." .. key) end,
    __call = function(_, ...) return { does = path, args = { ... } } end,
  })
end

local function handle(item)
  local h = {}
  function h.remove() item.off = true end
  function h.set_enabled(_, on) item.off = on == false end
  function h.is_enabled() return not item.off end
  h.unbind = h.remove
  return setmetatable(h, { __index = same })
end

local function into(list, run, ...)
  local before = doing
  doing = list
  debug.sethook(function() error("too long", 0) end, "", 20000000)
  local ok, result = pcall(run, ...)
  debug.sethook()
  doing = before
  return ok, result
end

local hl = { dsp = action("") }
local function add(list) return function(spec) return handle(note(list, { spec = spec })) end end
hl.window_rule, hl.workspace_rule, hl.gesture = add(out.windows), add(out.workspaces), add(out.gestures)

function hl.bind(keys, what, options)
  local item = note(out.binds, { keys = tostring(keys), submap = submap, options = options })
  if type(what) == "function" then
    item.does, item.effects = "function", {}
    note(later, function() into(item.effects, what) end)
  elseif type(what) == "table" then
    item.does, item.args = what.does, what.args
  end
  return handle(item)
end
function hl.unbind(keys)
  local function plain(text) return (tostring(text):gsub("%s", "")) end
  for _, item in ipairs(out.binds) do if plain(item.keys) == plain(keys) then item.off = true end end
end
function hl.define_submap(name, reset, define)
  local before = submap
  submap = tostring(name)
  pcall(define or reset)
  submap = before
end
function hl.exec_cmd(command) note(doing, { does = "exec_cmd", args = { command } }) end
function hl.dispatch(what)
  if type(what) == "function" then pcall(what) elseif type(what) == "table" and what.does then note(doing, what) end
  return { ok = true }
end
function hl.on(event, run)
  if event == "hyprland.start" then note(starting, run) end
  return handle({})
end
function hl.timer(run)
  timers = timers + 1
  if timers < 50 then pcall(run) end
  return handle({})
end

local screen = setmetatable({ name = "monitor", id = 0, x = 0, y = 0, width = 1920, height = 1080, scale = 1,
  focused = true }, { __index = same })
local workspace = setmetatable({ id = 1, name = "1", monitor = screen, special = false }, { __index = same })
local window = setmetatable({ class = "app", title = "", address = "0x1", floating = false, fullscreen = 0,
  pinned = false, workspace = workspace, monitor = screen }, { __index = same })
for name, value in pairs({ get_monitors = { screen }, get_monitor = screen, get_active_monitor = screen,
  get_monitor_at_cursor = screen, get_active_workspace = workspace, get_workspace = workspace,
  get_active_window = window, get_window = window, get_windows = { window }, get_workspaces = { workspace },
  get_workspace_windows = { window }, get_layers = {}, get_devices = {}, get_loaded_plugins = {},
  get_current_submap = "", get_cursor_pos = { x = 0, y = 0 }, version = "0.57.0", is_key_down = false }) do
  hl[name] = function() return value end
end
G.hl = setmetatable(hl, { __index = same })

-- and then

local function json(value, depth)
  local kind = type(value)
  if kind == "string" then
    return '"' .. value:gsub('[%c"\\]', function(c) return ("\\u%04x"):format(c:byte()) end) .. '"'
  elseif kind == "number" and value == value and value > -1e15 and value < 1e15 then
    return value % 1 == 0 and ("%.0f"):format(value) or ("%.6g"):format(value)
  elseif kind == "boolean" then
    return tostring(value)
  elseif kind ~= "table" or value == nothing or depth > 8 then
    return "null"
  end
  local parts, list = {}, #value > 0 or next(value) == nil
  if list then
    for i = 1, #value do parts[i] = json(value[i], depth + 1) end
    return "[" .. table.concat(parts, ",") .. "]"
  end
  for key, v in pairs(value) do parts[#parts + 1] = json(tostring(key), 9) .. ":" .. json(v, depth + 1) end
  return "{" .. table.concat(parts, ",") .. "}"
end

local program = chunk(main)
if program then out.ok = into(out.starts, program) end
for _, run in ipairs(starting) do into(out.starts, run) end
for _, probe in ipairs(later) do probe() end
io.write(json(out, 0))
"""


async def record(config: Path) -> dict:
    """What the config asks Hyprland for. Empty when it could not be run."""
    lua = next((found for name in INTERPRETERS if (found := shutil.which(name))), None)
    if lua is None:
        return {}
    arguments = (str(config), str(Path.home()), " ".join(os.environ))
    pipe, null = asyncio.subprocess.PIPE, asyncio.subprocess.DEVNULL
    try:
        process = await asyncio.create_subprocess_exec(
            lua, "-", *arguments, stdin=pipe, stdout=pipe, stderr=null, env={}, cwd="/"
        )
    except OSError:
        return {}
    try:
        for what, most in _LIMITS:  # it waits for its program and has done nothing so far
            resource.prlimit(process.pid, what, (most, most))
        async with asyncio.timeout(RECORD_S):
            written, _ = await process.communicate(RECORDER.encode())
        found = json.loads(written.decode("utf-8", "replace"))
    except (OSError, TimeoutError, ValueError):
        return {}
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    return found if isinstance(found, dict) and found.get("files") else {}
