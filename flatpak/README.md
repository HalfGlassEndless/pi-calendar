# Pi Calendar as a flatpak

A desktop app anyone can install. The first time it opens, it asks where to
keep the calendar:

- **On this computer.** It runs its own Pi Calendar server in the background,
  reachable only from this computer (127.0.0.1), with everything saved in the
  app's own folder.
- **On a Pi Calendar server you run.** They type the address of their own Pi
  or home server, and it connects to that, like the phone app does.

Either way, Pi Calendar then shows **Welcome to Pi Calendar**, where you make
your account with a name, a password and the password again. After that it's
**Sign in**. **Change where it's kept…** in the ☰ menu switches between the
two; switching doesn't delete anything.

Nothing in it points at anyone's server. It can't see your home folder, and it
doesn't read your `~/.config/pi-calendar` or `PI_CAL_*` settings.

| File | What it is |
|---|---|
| `io.github.HalfGlassEndless.PiCalendar.yml` | The manifest: runtime, sandbox permissions, and what to install where |
| `pi-calendar-app.py` | The app: the first-run choice, its own server, and a GTK 4 window with WebKit |
| `io.github.HalfGlassEndless.PiCalendar.desktop` | The app-menu entry |
| `io.github.HalfGlassEndless.PiCalendar.metainfo.xml` | What software stores show about it |

The server, the page and the icon come from the repository **through git**:
only committed files go in, so anything gitignored (your data, photos,
`icon.local.png`) can't end up in the flatpak. **Commit your changes before
building**, or the flatpak gets the last committed version.

## Build and install

Once, install the SDK it builds with (about 850 MB):

```bash
flatpak install --user flathub org.gnome.Sdk//50
```

Then, from this folder, build it and install it for your user:

```bash
flatpak-builder --user --install --force-clean build-dir io.github.HalfGlassEndless.PiCalendar.yml
```

Run it (or find **Pi Calendar** in your app menu):

```bash
flatpak run io.github.HalfGlassEndless.PiCalendar
```

## Making a GitHub release

The flatpak is built from what's **committed** on `main`, so commit first. Then:

1. **Push**, so GitHub has the same code as the bundle:

   ```bash
   git push
   ```

2. **Build into a local repo** (from this folder):

   ```bash
   flatpak-builder --repo=repo --force-clean build-dir io.github.HalfGlassEndless.PiCalendar.yml
   ```

3. **Pack it into one file.** `--runtime-repo` tells people's computers to
   fetch the GNOME runtime from Flathub by themselves:

   ```bash
   flatpak build-bundle --runtime-repo=https://flathub.org/repo/flathub.flatpakrepo repo pi-calendar.flatpak io.github.HalfGlassEndless.PiCalendar
   ```

4. **Post it.** On GitHub: your repository → **Releases** → **Draft a new
   release** → **Choose a tag**, type a new one like `v1.0.0` → a title →
   drag `pi-calendar.flatpak` into the box → **Publish release**. Or from
   the terminal, with the GitHub CLI:

   ```bash
   gh release create v1.0.0 pi-calendar.flatpak --title "Pi Calendar 1.0.0" --notes "First release"
   ```

5. **People install it** after downloading it:

   ```bash
   flatpak install --user pi-calendar.flatpak
   ```

   It shows up as **Pi Calendar** in their app menu. Nothing in it points at
   your server: they keep the calendar on their own computer, or connect it
   to a Pi of their own (the welcome tour's last page walks them through it).

For the next release, bump the `<release>` line in
`io.github.HalfGlassEndless.PiCalendar.metainfo.xml` (version and date),
commit, and repeat with a new tag.

**"min-free-space-percent '3%' would be exceeded"**: flatpak won't write
when less than 3% of the disk is free (about 10 GB on a 334 GB disk). Free up
space (`flatpak uninstall --unused` removes runtimes no app needs), or tell
just this build repo to settle for less, then re-run steps 2 and 3:

```bash
rm -rf repo && ostree init --repo=repo --mode=archive && ostree --repo=repo config set core.min-free-space-size 200MB
```

## Good to know

- Everything it keeps is in `~/.var/app/io.github.HalfGlassEndless.PiCalendar/`:
  the calendar in `data/pi-calendar/` (with daily backups and the server's log),
  sign-ins in `data/webkit/`, and the choice in `config/pi-calendar-app.json`.
  Delete the whole folder to start completely fresh.
- Its own server keeps running only while the window is open, so a calendar
  kept "on this computer" is only reachable from this computer, and only while
  the app is open. To use it from a phone, run Pi Calendar on a Pi or server
  (see the main README) and choose **On a Pi Calendar server you run**.
- Uploads use the desktop's file picker, so you can pick any file without
  giving the app access to your home folder.
- Not in the flatpak yet: picture thumbnails in Files (they need Pillow) and
  phone-style push alerts (they don't work in this window).
- To see or change what the sandbox allows: `flatpak info --show-permissions io.github.HalfGlassEndless.PiCalendar`,
  or Flatseal.
