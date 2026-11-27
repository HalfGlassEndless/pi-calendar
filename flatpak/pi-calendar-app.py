#!/usr/bin/env python3
"""Pi Calendar as a desktop app.

On first start it asks where to keep your calendar:
  - On this computer: it runs its own Pi Calendar server in the background,
    only reachable from this computer, with everything saved in the app's
    own folder (~/.var/app/<APP_ID>/data/pi-calendar).
  - On a server you run: it connects to the address you give, like the
    phone app does.
Either way Pi Calendar then asks you to make your account (name, password,
password again) the first time, and to sign in after that.

The window is GTK 4 with WebKit (the engine behind GNOME Web); both come
with the GNOME runtime.
"""
import ctypes
import json
import os
import signal
import socket
import subprocess
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import Gio, GLib, Gtk, WebKit  # noqa: E402

APP_ID = "io.github.HalfGlassEndless.PiCalendar"
# Where the manifest installs server.py and the files it serves.
SERVER_DIR = Path(os.environ.get("PI_CAL_APP_SERVER_DIR", "/app/share/pi-calendar"))
# Inside the flatpak these are the app's own folders under ~/.var/app/<APP_ID>.
SETTINGS = Path(GLib.get_user_config_dir()) / "pi-calendar-app.json"
DATA_DIR = Path(GLib.get_user_data_dir()) / "pi-calendar"
START_TIMEOUT_MS = 20_000


def load_settings():
    try:
        settings = json.loads(SETTINGS.read_text())
        return settings if isinstance(settings, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(settings):
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(settings, indent=2))


def port_is_free(port):
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def tidy_address(text):
    text = text.strip().rstrip("/")
    if text and "://" not in text:
        text = "https://" + text
    return text


def die_with_parent():
    """Run in the server process: stop it if the app goes away unexpectedly."""
    PR_SET_PDEATHSIG = 1
    ctypes.CDLL("libc.so.6", use_errno=True).prctl(PR_SET_PDEATHSIG, signal.SIGTERM)


class LocalServer:
    """Pi Calendar's own server.py, run just for this app."""

    def __init__(self):
        self.process = None
        self.port = None

    def start(self, settings):
        # Keep the same port each time if it's free: the page's own settings
        # (like the theme on this device) are remembered per address.
        port = settings.get("port")
        if not isinstance(port, int) or not port_is_free(port):
            port = free_port()
            settings["port"] = port
            save_settings(settings)
        self.port = port

        DATA_DIR.mkdir(parents=True, exist_ok=True)
        # Only our own settings: none of the PI_CAL_* ones from your shell.
        env = {k: v for k, v in os.environ.items() if not k.startswith("PI_CAL_")}
        env.update(
            PI_CAL_HOST="127.0.0.1",          # this computer only, not the network
            PI_CAL_PORT=str(port),
            PI_CAL_DB=str(DATA_DIR / "pi-calendar.db"),
            PI_CAL_BACKUPS=str(DATA_DIR / "backups"),
            PI_CAL_FILES=str(DATA_DIR / "files"),
            PI_CAL_WALLPAPERS=str(DATA_DIR / "wallpapers"),
            PI_CAL_PUSH_KEY=str(DATA_DIR / "push-key.pem"),
            PI_CAL_DATA=str(DATA_DIR / "data.json"),
            PYTHONUNBUFFERED="1",
            PYTHONDONTWRITEBYTECODE="1",
        )
        log = open(DATA_DIR / "server.log", "w")
        self.process = subprocess.Popen(
            [sys.executable, str(SERVER_DIR / "server.py")], env=env, cwd=DATA_DIR,
            stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            preexec_fn=die_with_parent)
        log.close()
        return f"http://127.0.0.1:{port}/"

    def running(self):
        return self.process is not None and self.process.poll() is None

    def answering(self):
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=0.2):
                return True
        except OSError:
            return False

    def log_tail(self, lines=15):
        try:
            return "\n".join((DATA_DIR / "server.log").read_text().splitlines()[-lines:])
        except OSError:
            return ""

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.process = None


class PiCalendar(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)
        self.window = None
        self.view = None
        self.server = LocalServer()
        self.settings = load_settings()

    # ----- Starting up -----

    def do_activate(self):
        # Opening it again just brings the window you already have forward.
        if self.window:
            self.window.present()
            return
        self.window = Gtk.ApplicationWindow(application=self, title="Pi Calendar",
                                            default_width=1100, default_height=800)
        self.window.set_titlebar(self.make_header())
        self.add_actions()
        if self.settings.get("mode") in ("local", "remote"):
            self.open_calendar()
        else:
            self.show_chooser()
        self.window.present()

    def do_shutdown(self):
        self.server.stop()
        Gtk.Application.do_shutdown(self)

    def make_header(self):
        menu = Gio.Menu()
        menu.append("Reload", "app.reload")
        menu.append("Change where it's kept…", "app.change")
        button = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                tooltip_text="Menu")
        header = Gtk.HeaderBar()
        header.pack_end(button)
        return header

    def add_actions(self):
        for name, callback, keys in (("reload", self.on_reload, ["<Control>r", "F5"]),
                                     ("change", self.on_change, [])):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)
            if keys:
                self.set_accels_for_action(f"app.{name}", keys)

    # ----- First start: where to keep it -----

    def show_chooser(self, error=""):
        self.lookup_action("reload").set_enabled(False)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                      halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
                      margin_start=32, margin_end=32, margin_top=32, margin_bottom=32)
        box.set_size_request(420, -1)

        def text(markup, css=None):
            label = Gtk.Label(wrap=True, xalign=0, use_markup=True, label=markup)
            if css:
                label.add_css_class(css)
            box.append(label)
            return label

        text("Where should Pi Calendar keep your calendar?", "title-2")

        here = Gtk.Button(label="On this computer")
        here.add_css_class("suggested-action")
        here.connect("clicked", lambda _b: self.choose("local"))
        box.append(here)
        text("Everything stays on this computer, in the app's own folder. "
             "Good for one computer, or for trying it out.", "dim-label")

        box.append(Gtk.Separator(margin_top=12, margin_bottom=12))

        text("<b>On a Pi Calendar server you run</b>")
        text("A Raspberry Pi or home server running Pi Calendar, so your phone "
             "and other computers can use the same calendar.", "dim-label")
        entry = Gtk.Entry(placeholder_text="https://my-pi.my-tailnet.ts.net:8443",
                          text=self.settings.get("server", ""))
        connect = Gtk.Button(label="Connect")
        entry.connect("activate", lambda _e: connect.emit("clicked"))
        connect.connect("clicked", lambda _b: self.choose("remote", entry.get_text()))
        row = Gtk.Box(spacing=6)
        entry.set_hexpand(True)
        row.append(entry)
        row.append(connect)
        box.append(row)

        error_label = text(GLib.markup_escape_text(error), "error")
        error_label.set_visible(bool(error))
        self.chooser_error = error_label
        self.window.set_child(box)

    def choose(self, mode, address=""):
        if mode == "remote":
            address = tidy_address(address)
            if not address.startswith(("http://", "https://")) or address.count("://") != 1:
                self.chooser_error.set_text("That doesn't look like an address, e.g. "
                                            "https://my-pi.my-tailnet.ts.net:8443")
                self.chooser_error.set_visible(True)
                return
            self.settings["server"] = address
        self.settings["mode"] = mode
        save_settings(self.settings)
        self.open_calendar()

    def on_change(self, _action, _param):
        self.server.stop()
        self.show_chooser()

    # ----- The calendar -----

    def make_view(self):
        # A saved session, so you stay signed in. In the sandbox these land
        # in ~/.var/app/<APP_ID>/data and .../cache.
        data = Path(GLib.get_user_data_dir()) / "webkit"
        cache = Path(GLib.get_user_cache_dir()) / "webkit"
        session = WebKit.NetworkSession.new(str(data), str(cache))
        session.get_cookie_manager().set_persistent_storage(
            str(data / "cookies.sqlite"), WebKit.CookiePersistentStorage.SQLITE)
        session.connect("download-started", self.on_download)
        view = WebKit.WebView(network_session=session)
        view.connect("decide-policy", self.on_decide_policy)
        view.bind_property("title", self.window, "title")
        return view

    def open_calendar(self):
        self.view = self.view or self.make_view()
        if self.settings["mode"] == "remote":
            self.show_view(self.settings["server"])
            return
        if self.server.running():
            self.show_view(f"http://127.0.0.1:{self.server.port}/")
            return
        url = self.server.start(self.settings)
        spinner = Gtk.Spinner(spinning=True, width_request=32, height_request=32,
                              halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.window.set_child(spinner)
        waited = [0]

        def check():
            if self.server.answering():
                self.show_view(url)
                return GLib.SOURCE_REMOVE
            waited[0] += 100
            if not self.server.running() or waited[0] >= START_TIMEOUT_MS:
                self.server.stop()
                self.show_chooser("Pi Calendar couldn't start on this computer.\n\n"
                                  + self.server.log_tail())
                return GLib.SOURCE_REMOVE
            return GLib.SOURCE_CONTINUE

        GLib.timeout_add(100, check)

    def show_view(self, url):
        self.lookup_action("reload").set_enabled(True)
        if self.view.get_parent() is None:
            self.window.set_child(self.view)
        self.view.load_uri(url)

    def on_reload(self, _action, _param):
        if self.view:
            self.view.reload()

    def on_decide_policy(self, view, decision, kind):
        # Links that would open a new tab go to your normal browser instead
        # (through the desktop's "open URI" portal; no permission needed).
        if kind == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION:
            uri = decision.get_navigation_action().get_request().get_uri()
            Gtk.UriLauncher.new(uri).launch(self.window, None, None, None)
            decision.ignore()
            return True
        return False

    def on_download(self, session, download):
        download.connect("decide-destination", self.on_destination)

    def on_destination(self, download, suggested_name):
        # Needs --filesystem=xdg-download in the manifest.
        folder = (GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
                  or GLib.get_home_dir())
        download.set_destination(unused_path(folder, suggested_name or "download"))
        return True


def unused_path(folder, name):
    """folder/name, or folder/name (2) etc. if that's taken."""
    path = Path(folder) / Path(name).name
    stem, suffix, n = path.stem, path.suffix, 2
    while path.exists():
        path = path.with_name(f"{stem} ({n}){suffix}")
        n += 1
    return str(path)


if __name__ == "__main__":
    sys.exit(PiCalendar().run(sys.argv))
