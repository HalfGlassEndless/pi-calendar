// Pi Calendar widget, for the free "Scriptable" app on the iPhone.
//
// Shows your next events and open tasks on the Lock Screen or Home Screen.
// Don't type the two lines below by hand: in Pi Calendar, tap your name,
// then "Copy widget script", and paste the whole thing into a new script
// in Scriptable. That fills in your Pi's address and your personal key.
const SERVER = "__SERVER__";
const KEY = "__KEY__";

// When adding the widget, its "Parameter" can be: events, tasks or both.
const SHOW = (args.widgetParameter || "both").trim().toLowerCase();

// Ask the Pi; if it can't be reached (Tailscale off, away from signal),
// show what it said last time instead.
const fm = FileManager.local();
const cache = fm.joinPath(fm.cacheDirectory(), "pi-calendar-widget.json");
let data = null;
let old = false;
try {
  const request = new Request(`${SERVER}/api/widget?key=${encodeURIComponent(KEY)}`);
  request.timeoutInterval = 10;
  data = await request.loadJSON();
  if (!data || !data.events) throw new Error("no data");
  fm.writeString(cache, JSON.stringify(data));
} catch (error) {
  if (fm.fileExists(cache)) {
    data = JSON.parse(fm.readString(cache));
    old = true;
  }
}

const family = config.widgetFamily || "medium";
const lockScreen = family.startsWith("accessory");
const widget = new ListWidget();
widget.url = SERVER + "/#today";                        // tapping opens Pi Calendar
widget.refreshAfterDate = new Date(Date.now() + 15 * 60 * 1000);
if (lockScreen) widget.addAccessoryWidgetBackground = true;

function eventLine(e) {
  return `${e.day}${e.time ? " " + e.time : ""}  ${e.title}`;
}

function taskLine(t) {
  const mark = t.overdue ? "‼" : t.important ? "★" : "☐";
  return `${mark} ${t.title}${t.due ? " · " + t.due : ""}`;
}

function add(text, size, bold, faded) {
  const line = widget.addText(text);
  line.font = bold ? Font.boldSystemFont(size) : Font.systemFont(size);
  line.lineLimit = 1;
  if (faded) line.textOpacity = 0.6;
  return line;
}

if (!data) {
  add("Pi Calendar", 12, true);
  add("Can't reach the Pi", 11, false, true);
} else if (family === "accessoryInline") {
  // The single line above the clock
  const first = SHOW === "tasks" ? data.tasks[0] && taskLine(data.tasks[0])
    : data.events[0] ? eventLine(data.events[0]) : data.tasks[0] && taskLine(data.tasks[0]);
  add(first || "Nothing coming up", 12);
} else if (family === "accessoryCircular") {
  // The small round one: how many tasks are still open
  const count = add(String(data.open_tasks), 20, true);
  count.centerAlignText();
  add("tasks", 9).centerAlignText();
} else {
  const room = { accessoryRectangular: 3, small: 6, medium: 6, large: 14, extraLarge: 14 }[family] || 6;
  const size = lockScreen ? 12 : 13;
  let events = SHOW === "tasks" ? [] : data.events;
  let tasks = SHOW === "events" ? [] : data.tasks;
  // Share the space: events get up to two thirds when there are both.
  if (events.length && tasks.length) {
    const forEvents = Math.min(events.length, Math.max(1, Math.round(room * 2 / 3)),
                               room - Math.min(tasks.length, Math.ceil(room / 3)));
    events = events.slice(0, forEvents);
    tasks = tasks.slice(0, room - events.length);
  } else {
    events = events.slice(0, room);
    tasks = tasks.slice(0, room);
  }
  if (!lockScreen) {
    add("Pi Calendar" + (old ? " (not updated)" : ""), 11, true, true);
    widget.addSpacer(4);
  }
  events.forEach((e) => add(eventLine(e), size, e.day === "Today"));
  tasks.forEach((t) => add(taskLine(t), size, t.overdue));
  if (!events.length && !tasks.length) add("Nothing coming up", size, false, true);
  if (!lockScreen) widget.addSpacer();
}

if (config.runsInWidget) {
  Script.setWidget(widget);
} else {
  await widget.presentMedium();                           // preview when run inside Scriptable
}
Script.complete();
