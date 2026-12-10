# Pi Calendar

A small, self-hosted calendar, to-do list, notes, checklists and file locker
for a Raspberry Pi (or any computer that can run Python). You use it from your
phone and laptop as an app; everything stays on your own hardware.

It's one Python file with a single optional dependency, made to run privately
over [Tailscale](https://tailscale.com) so it works from anywhere without
opening your home network to the internet.

**Just want to try it on a Linux computer?** Download the
[desktop app](#desktop-app-linux-flatpak) from the
[Releases page](https://github.com/HalfGlassEndless/pi-calendar/releases):
no Raspberry Pi needed to start.

<p>
  <img src="docs/screenshots/today.jpg" width="200" alt="Today: overdue and important tasks, today's events, over a mountain wallpaper">
  <img src="docs/screenshots/calendar.jpg" width="200" alt="Month view with coloured event bars over an ocean wallpaper">
  <img src="docs/screenshots/tasks.jpg" width="200" alt="Tasks grouped into lists, with stars for important ones">
  <img src="docs/screenshots/files.jpg" width="200" alt="Files: folders, a Shared folder and a locked Private folder">
</p>
<p>
  <img src="docs/screenshots/desktop.jpg" width="610" alt="The month view on a laptop, over a Milky Way wallpaper">
  <img src="docs/screenshots/themes.jpg" width="200" alt="The theme and wallpaper picker">
</p>

## Contents

- [What it does](#what-it-does)
- [Before you start: how it stays private](#before-you-start-how-it-stays-private)
- [Requirements](#requirements)
- [Install on a Raspberry Pi](#install-on-a-raspberry-pi)
- [Running with Docker](#running-with-docker)
- [Desktop app (Linux, flatpak)](#desktop-app-linux-flatpak)
- [The https address (Tailscale serve)](#the-https-address-tailscale-serve)
- [First start: your account](#first-start-your-account)
- [On the iPhone or iPad](#on-the-iphone-or-ipad)
- [Adding other people](#adding-other-people)
- [Files, the Shared folder and the Private folder](#files-the-shared-folder-and-the-private-folder)
- [Themes and wallpapers](#themes-and-wallpapers)
- [Lock screen widget (iPhone)](#lock-screen-widget-iphone)
- [Laptop pop-up reminders (Linux)](#laptop-pop-up-reminders-linux)
- [Backups and restoring](#backups-and-restoring)
- [Updating](#updating)
- [Configuration reference](#configuration-reference)
- [Command-line tools](#command-line-tools)
- [Troubleshooting](#troubleshooting)
- [Project layout](#project-layout)
- [Credits and licence](#credits-and-licence)

## What it does

- **Today:** overdue tasks pinned in red, today's events and tasks, ★
  important tasks, the next 7 days, and a quick-add box that understands plain
  English: *"Call the dentist tomorrow 9am"*, *"Pay rent on 12/1"*, *"Gym
  friday 6pm"*.
- **Calendar:** month and week views; all-day and multi-day events; repeats
  daily, weekly (on chosen days), monthly or yearly, every N; colours,
  locations, tags and several alerts per event.
- **Holidays:** major US holidays (plus Easter and the clock changes) show on
  the calendar for any year; turn them off under the calendar. The pagan
  Wheel of the Year (Imbolc, Ostara, Beltane, Litha, Lughnasadh, Mabon,
  Samhain, Yule) can be turned on there too: solstices and equinoxes fall on
  their exact astronomical day, and tapping a sabbat shows its lore and some
  ways to honor it.
- **Tag emojis:** common tags get an emoji in front of the title (`birthday`
  🎂, `holiday` 🎉, `work` 💼, `bills` 💵, `doctor` 🩺, …), and a tag that
  starts with its own emoji, like `🎸 band`, uses that one.
- **Tasks:** lists, due dates and times, alerts, and ★ important tasks that
  nag every 15 minutes while overdue (8 AM to 10 PM only).
- **Notes** and **Lists** (reusable checklists like groceries or packing; any
  item can have sub-items, like "Costco" with "cat food" and "candy" under it).
- **Files:** upload from phone or laptop into folders on the server, shown as
  a grid of thumbnails or a list, with a tappable path and a Back button; open
  pictures, video, sound, PDFs and text inside the app with zoom; move,
  rename, download, share and delete, one at a time or several at once
  (**Select**, **Select all**). Drag and drop on a laptop.
- **People:** each person signs in and has their own space. Tick **👥 Shared**
  on an event, task, note or list and everyone sees it, labelled with who
  added it. Files has a **Shared** folder everyone can use.
- **Private folder:** a locked folder in Files for IDs and paperwork, opened
  with a password or Face ID.
- **Alerts everywhere:** notifications on the phone (even with the app
  closed), pop-ups on a Linux laptop, and a calendar feed your phone's
  Calendar app can subscribe to.
- **Themes:** 19 colour themes, 14 built-in public-domain wallpapers (NASA,
  US national parks and wildlife) plus wallpaper sets for the fan themes,
  your own photo, or a shuffle of your own pictures, with a slider so text
  always stays readable.
- **Search** everything with `/` or the magnifier; `#tag` finds tags.
- **Daily backups** of the database, kept for 30 days.

## Before you start: how it stays private

Pi Calendar is built for a **private network**. Accounts have passwords
(stored scrambled with scrypt, with lock-outs after repeated wrong guesses),
but the sign-in is home-made and hasn't been reviewed for facing the open
internet.

- Run it on an address only your own devices can reach: your Tailscale address
  (recommended), or `127.0.0.1` behind `tailscale serve`.
- **Never** port-forward it on your router, and never use Tailscale **Funnel**
  for it.
- Each person has a **personal key** (person icon → *Copy key*) used by things
  that can't type a password: the calendar subscription, the lock screen
  widget and the laptop pop-ups. Anyone with someone's key can read that
  person's calendar and tasks (not their notes or files). Treat it like a
  password.

## Requirements

- **The server:** Python 3.9 or newer. A Raspberry Pi 3, 4 or 5 running
  Raspberry Pi OS is plenty; any Linux, macOS or Windows machine works too.
- **`python3-cryptography`** (optional but recommended): needed for phone
  notifications and Face ID.
- **`python3-pil`** and **`ffmpeg`** (optional): thumbnails of pictures and
  videos in Files. Without them Files shows icons instead.
- Everything else uses only the Python standard library.
- **Tailscale** on the server and on every phone, tablet and laptop that uses
  it. The free plan is enough.
- **For notifications on iPhone/iPad:** iOS 16.4 or newer, the `https://`
  address, and Pi Calendar added to the Home Screen.

## Install on a Raspberry Pi

These steps use a Pi user called `pi` and install into `~/pi-calendar`.
Change both to suit you.

1. **Install Tailscale on the Pi** and sign in
   ([instructions](https://tailscale.com/download/linux)):

   ```bash
   curl -fsSL https://tailscale.com/install.sh | sh
   sudo tailscale up
   tailscale ip -4          # note this 100.x.y.z address
   ```

2. **Install the one extra package:**

   ```bash
   sudo apt update && sudo apt install -y python3 python3-cryptography python3-pil ffmpeg git
   ```

3. **Get Pi Calendar:**

   ```bash
   git clone https://github.com/HalfGlassEndless/pi-calendar.git ~/pi-calendar
   ```

4. **Try it** (replace the address with yours from step 1):

   ```bash
   cd ~/pi-calendar
   PI_CAL_HOST=100.x.y.z python3 server.py
   ```

   On another device with Tailscale on, open `http://100.x.y.z:8081`. You
   should see *Welcome to Pi Calendar*. Stop the server with Ctrl+C for now.

5. **Make it start with the Pi:**

   ```bash
   cp pi-calendar.service.example pi-calendar.service
   nano pi-calendar.service      # change the lines marked CHANGE
   sudo cp pi-calendar.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now pi-calendar
   systemctl status pi-calendar --no-pager
   ```

   The status should say **active (running)**. It now starts on every boot,
   waits for Tailscale, and restarts itself if it ever stops.

6. Set up the [https address](#the-https-address-tailscale-serve), then
   [create your account](#first-start-your-account).

## Running with Docker

The repository includes a `Dockerfile` and `compose.yaml`. Everything Pi
Calendar saves (database, backups, uploaded files, keys) goes in `./data`.

```bash
git clone https://github.com/HalfGlassEndless/pi-calendar.git
cd pi-calendar
nano compose.yaml            # set your time zone (TZ) and the port line
docker compose up -d --build
docker compose logs -f       # Ctrl+C to stop watching
```

- **The port line decides who can reach it.** The default,
  `127.0.0.1:8081:8081`, is reachable only from the machine itself, which is
  what you want with `tailscale serve` in front (next section). To reach it
  directly over Tailscale instead, use `100.x.y.z:8081:8081` with your
  Tailscale address. Avoid `8081:8081` on its own: that opens it to your whole
  local network.
- **Set `TZ`** to your time zone (for example `Europe/London`), or alerts go
  off at the wrong time.
- **Files on another drive:** add a volume such as
  `- /mnt/bigdrive/pi-calendar-files:/data/files`.
- **Your own icon or wallpapers** (see [Themes](#themes-and-wallpapers)):
  mount them into `/app`, e.g. `- ./icon.local.png:/app/icon.local.png:ro`
  and `- ./photos:/app/photos:ro`.
- **Updating:** `git pull && docker compose up -d --build`.

## Desktop app (Linux, flatpak)

Pi Calendar also comes as a desktop app for Linux, so you can try it without a
Raspberry Pi. Download `pi-calendar.flatpak` from the
[latest release](https://github.com/HalfGlassEndless/pi-calendar/releases/latest),
then:

```bash
flatpak install --user pi-calendar.flatpak
```

Open **Pi Calendar** from your app menu. The first time, it asks where to keep
your calendar:

- **On this computer:** it runs its own Pi Calendar in the background, only
  reachable from this computer, with everything kept in
  `~/.var/app/io.github.HalfGlassEndless.PiCalendar/`.
- **On a Pi Calendar server you run:** paste your server's address (for
  example `https://mypi.your-tailnet.ts.net:8443`) and it works like the phone app.

Then you make your account, and a short tour shows you around. Its last page
(also under the person icon) walks you through building your own server; a
calendar kept on the computer can be moved onto it later. Switch between the
two any time from the app's ☰ menu → **Change where it's kept…**.

It needs [Flatpak](https://flatpak.org/setup/) with Flathub; the GNOME
runtime it uses is downloaded automatically. To remove it and everything it
kept: `flatpak uninstall --delete-data io.github.HalfGlassEndless.PiCalendar`.
Building it yourself is covered in `flatpak/README.md`.

## The https address (Tailscale serve)

Phone notifications, Face ID and the iPhone app experience need an `https://`
address. Tailscale can give the server a real certificate on its private
`ts.net` name:

1. In the [Tailscale admin console](https://login.tailscale.com/admin/dns),
   turn on **MagicDNS** and **HTTPS Certificates**.
2. On the server (use the address and port Pi Calendar listens on):

   ```bash
   sudo tailscale serve --bg --https=8443 http://100.x.y.z:8081
   # with Docker on 127.0.0.1:  sudo tailscale serve --bg --https=8443 http://127.0.0.1:8081
   tailscale serve status
   ```

3. Your address is now `https://<machine-name>.<tailnet-name>.ts.net:8443`
   (the status command shows it). It keeps working after reboots.

Port 8443 is used because 443 is often taken by something else (Immich, for
example). If 443 is free you can use `--https=443` and drop the `:8443`.

## First start: your account

Open the app. The first screen is **Welcome to Pi Calendar**: choose your name
and a password. **The first account is the admin**: only it can add people
and reset their passwords. Write the password down.

*Upgrading from an older version without accounts?* Create your account from
the device you trust most first: everything already in Pi Calendar (events,
tasks, notes, lists, files, the Private folder and phones set up for
notifications) becomes the first account's.

After that, a short **welcome tour** shows each new person around (it ends
with an optional guide to building your own Pi Calendar server). Anyone can
open both again from the person icon.

The person icon at the top right holds your account: theme and wallpaper,
the tour and the guide, people, your key, your password, and **Sign out**.
Devices stay signed in for about a year.

## On the iPhone or iPad

1. Install **Tailscale** from the App Store, sign in, and switch it on.
2. In **Safari**, open the `https://…ts.net:8443` address and sign in.
3. Tap Share → **Add to Home Screen** → Add. From now on, open Pi Calendar
   from that icon: it runs full-screen like an app.
4. **Notifications:** Today tab → **Turn on** → Allow. **Send a test** checks
   it works. (Needs iOS 16.4+, the https address and the Home Screen icon.)
5. **Your phone's Calendar app:** Calendar tab → **Add to my phone's
   calendar** → Subscribe. If Safari says the address is invalid, use **copy
   the address** just below it, then on the iPhone: Settings → Apps →
   Calendar → Calendar Accounts → Add Account → Other → **Add Subscribed
   Calendar** → paste → Next, leave **Use SSL** on, and Save.
6. **Face ID for the Private folder:** see
   [the Private folder](#the-private-folder).

Android works the same way in Chrome (menu → *Install app* / *Add to Home
screen*).

## Adding other people

Two parts: let their devices reach the server, then give them an account.

**1. Tailscale: share just the server.** In the Tailscale admin console, on
the **Machines** page, open the **⋯** menu on your server's row → **Share…**,
and invite them by email or send them the link. They install Tailscale on
their phone/tablet, sign in with their own account (any sign-in they like) and
accept. They see only that one machine, not your other devices. (The ⋯ menu
is on the admin website, not in the phone app; a laptop is easiest.)

A shared machine only answers to its **full** name, so they must use
`https://<machine-name>.<tailnet-name>.ts.net:8443`, not the short name.

By default a shared machine is reachable on all its ports. Everything else on
it still needs its own password, but if you'd like them to reach Pi Calendar
only, add a rule in Tailscale's access controls limiting `autogroup:shared` to
port 8443 (see Tailscale's [sharing](https://tailscale.com/kb/1084/sharing)
documentation; note that an allow-everything rule also covers shared users).

**2. Pi Calendar: make their account.** Person icon → **Add a person** →
their name and a starting password → **Add person**. They sign in on each
device and can change the password themselves. The admin can set a new one
any time from the same screen.

Each person sees only their own things, plus anything marked **👥 Shared** and
the **Shared** folder. As the owner of the server you can still read the
files on its drive directly, which is worth telling them.

## Files, the Shared folder and the Private folder

Files are ordinary files and folders on the server, so you can also reach
them over SSH, Samba or a file manager.

| Where | Default | Setting |
|---|---|---|
| The admin's files | `files/<name>/` next to `server.py` | `PI_CAL_FILES` |
| Everyone else's files and **Shared** | the same place as above | `PI_CAL_OTHERS_FILES` (optional, e.g. a second drive) |

- **Uploads** keep both copies if a name is taken (`photo (2).jpg`), and
  refuse a file that would leave less than 200 MB free. Keep the app open
  until an upload finishes.
- **Delete has no trash.** Deleting a folder deletes everything in it.
- **Files on an external or encrypted drive:** set `PI_CAL_FILES_DRIVE` (and
  `PI_CAL_OTHERS_FILES_DRIVE`) to where the drive is mounted. While it's
  unplugged or locked, the Files tab says so instead of quietly filling the SD
  card.
- **Finding your way:** the bar at the top shows where you are; tap any
  folder in it to jump there, or **←** to go up one. The button at its right
  switches between pictures (grid) and a list; each device remembers its
  choice.
- **Several at once:** **Select**, then tap files and folders to tick them
  (or **Select all**), and **Move…**, **Download** or **Delete** them together.
  One file downloads as itself; several, or a folder, come as one `.zip`.
- **Thumbnails:** made the first time a picture or video is shown (so the
  first look at a big folder takes a moment) and kept in a hidden `.thumbs`
  folder next to the files. They stay on the same drive as the files, so a
  Private folder's thumbnails stay inside it. Pictures need `python3-pil`,
  videos need `ffmpeg`.
- **Opening files:** pictures, video, sound, PDFs and text open inside the
  app, with − and + to zoom pictures and PDFs. Anything else downloads; on
  the phone, **Share** passes it to another app.
- **Files aren't part of the daily backup** (only the database is). Back them
  up separately.

### The Private folder

`Files › Private` is locked. Nothing in it can be listed, opened, downloaded,
moved or deleted until it's unlocked; the server enforces this, not just the
app. Each person has their own, with their own password.

- **Set it up:** tap **Private** in Files and choose a password (separate from
  your account password).
- **Moving things in:** **Select** (tick them, then **Move…**), or the ⋯
  on a file → *Move to folder* → 🔒 Private. If it's locked, it asks you to unlock first, then finishes the
  move.
- **It locks again** after 5 minutes without use, when you tap **🔒 Lock**,
  when the app is closed, and whenever the server restarts.
- **Five wrong passwords** in a row means a wait: 30 seconds, doubling up to
  15 minutes.
- **Face ID:** unlock with the password on the phone, tap **Face ID &
  password** → **Add Face ID on this device**. It works only at the `https://`
  address it was added on, and the password always works too.
- It protects files from other app users. It doesn't hide them from someone
  logged in to the server itself.

## Themes and wallpapers

Person icon → **Theme and wallpaper**:

- **Theme:** the colours. COSMIC (the default) follows your device's light or
  dark setting; the others are fixed.
- **Wallpaper:** none, the theme's built-in art, one of the built-in photos,
  a photo of your own (**Choose a photo from this device…** opens the camera
  roll), or **🔀 Shuffle** through a group of pictures. Shuffle shows a new
  picture each time you open the app (after 10 minutes away) and every hour
  while it's open; **🔀 Next** skips to another.
- **The slider** sets how much of the wallpaper shows through. Panels turn
  into frosted glass so text stays readable.

Your choice follows you to every device you sign in on; shuffle picks
separately on each device.

### Adding your own wallpapers

To add a whole group of pictures (which gets its own row and Shuffle button):

```bash
sudo apt install -y python3-pil       # once
python3 add-wallpapers.py "Mountains" ~/Pictures/mountains/
```

This shrinks them to 4K at most, makes thumbnails, and lists them in
`photos/index.local.json`. Copy `photos/` to the server (or rebuild the Docker
image); no restart needed. Your pictures and that list are ignored by git, so
they stay out of any public copy. Only publish pictures you have the rights
to share.

A theme can switch to a group automatically: give it a `photos: "Group name"`
line in `THEMES` in `index.html`.

### Your own app icon

Put a 256×256 PNG next to `server.py` called `icon.local.png`. It's used
instead of the built-in one, and git ignores it.

## Lock screen widget (iPhone)

Shows your next events and open tasks on the Lock Screen or Home Screen, using
the free **Scriptable** app.

1. Install **Scriptable** from the App Store.
2. In Pi Calendar: person icon → **Copy widget script** (it fills in your
   address and key).
3. In Scriptable: **+**, paste, tap the title and name it *Pi Calendar*,
   **Done**.
4. Tap the script to run it once: a preview with your events and tasks should
   appear.
5. Long-press the Lock Screen → **Customize** → Lock Screen → **Add Widgets**
   → **Scriptable** → the wide one. Tap it → **Script** → *Pi Calendar*.
   **Parameter** can be `events`, `tasks` or `both`.

It also works as a Home Screen widget (the large one shows up to 14 lines).
iOS decides how often widgets refresh, roughly every 15 minutes at best.
Tapping the widget opens Pi Calendar in Safari; iOS doesn't let a widget open
a Home Screen web app.

## Laptop pop-up reminders (Linux)

Pop-ups that stay on screen until you click **Done** (ticks the task off),
**Snooze** (10 minutes, 1 hour or tomorrow 9 AM) or **Dismiss**. Alerts that
came due while the laptop was closed are skipped rather than all appearing at
once. The pop-ups keep a copy of the next 48 hours, so they work for a while
without a connection.

Needs `python3-tk` and `python3-pil`, and a systemd user session (most
desktops).

```bash
sudo apt install -y python3-tk python3-pil
mkdir -p ~/.local/bin ~/.config/pi-calendar ~/.config/systemd/user ~/.local/share/applications ~/.local/share/icons
cd pi-calendar/laptop
cp pi-calendar-popups remind-popup pi-calendar-desktop ~/.local/bin/
chmod +x ~/.local/bin/pi-calendar-popups ~/.local/bin/remind-popup ~/.local/bin/pi-calendar-desktop
cp pi-calendar-popups.service pi-calendar-popups.timer ~/.config/systemd/user/
cp local.PiCalendar.desktop ~/.local/share/applications/
cp local.PiCalendar.png ~/.local/share/icons/

# Your server's address, then sign in once to save your key:
echo "https://<machine-name>.<tailnet-name>.ts.net:8443" > ~/.config/pi-calendar/server
pi-calendar-popups --setup

systemctl --user daemon-reload
systemctl --user enable --now pi-calendar-popups.timer
```

- **Pictures in the pop-ups:** put pictures or GIFs in
  `~/.config/pi-calendar/popup-pictures/`; one is chosen at random each time.
  `~/.config/pi-calendar/popup-fallback.png` is used if that folder is empty.
- **The Pi Calendar window:** *Pi Calendar* in your app menu opens it in an
  app-style window (needs Brave, Chromium, Chrome or Edge; otherwise it opens
  your normal browser). To open it at login:
  `cp ~/.local/share/applications/local.PiCalendar.desktop ~/.config/autostart/`

## Backups and restoring

Once a day the server copies the database to `backups/pi-calendar-YYYY-MM-DD.db`
and keeps 30 days. Set `PI_CAL_BACKUPS` to keep them on another drive (and
`PI_CAL_BACKUP_DRIVE` so a missing drive skips the backup instead of filling
the SD card).

To restore one:

```bash
sudo systemctl stop pi-calendar
cp ~/pi-calendar/backups/pi-calendar-2026-11-03.db ~/pi-calendar/pi-calendar.db
sudo systemctl start pi-calendar
```

**Before a big update,** take your own copy too:
`cp pi-calendar.db pi-calendar-before-update.db`.

## Updating

```bash
cd ~/pi-calendar
cp pi-calendar.db pi-calendar-before-update.db
git pull
sudo systemctl restart pi-calendar
```

Newer versions upgrade the database themselves on start. Then swipe the app
closed on your phone and reopen it. With Docker:
`git pull && docker compose up -d --build`.

## Configuration reference

All settings are environment variables: `Environment=` lines in
`pi-calendar.service`, or `environment:` in `compose.yaml`.

| Setting | Default | What it does |
|---|---|---|
| `PI_CAL_HOST` | `0.0.0.0` | Address to listen on. **Set this** to your Tailscale address or `127.0.0.1`. |
| `PI_CAL_PORT` | `8081` | Port to listen on. |
| `PI_CAL_DB` | `pi-calendar.db` next to `server.py` | The database. |
| `PI_CAL_BACKUPS` | `backups/` next to `server.py` | Where daily backups go. |
| `PI_CAL_BACKUP_DRIVE` | (none) | Mount point of the backup drive; backups are skipped while it's missing. |
| `PI_CAL_FILES` | `files/` next to `server.py` | Uploaded files: the admin's, and everyone's unless the next one is set. |
| `PI_CAL_FILES_DRIVE` | (none) | Mount point of that drive; Files says "locked or unplugged" while it's missing. |
| `PI_CAL_OTHERS_FILES` | (none) | Optional: everyone else's files and the Shared folder go here instead. |
| `PI_CAL_OTHERS_FILES_DRIVE` | (none) | Mount point for the above. |
| `PI_CAL_WALLPAPERS` | `wallpapers/` next to `server.py` | People's own wallpaper photos. |
| `PI_CAL_PUSH_KEY` | `push-key.pem` next to `server.py` | The server's notification key (made automatically). Losing it means phones need **Turn on** again. |
| `PI_CAL_PUSH_CONTACT` | `mailto:pi-calendar@example.com` | Contact address sent to Apple's and Google's push services. |
| `PI_CAL_FEED_ALARMS` | `1` | Set to `0` once phone notifications work, so the subscribed calendar doesn't alert a second time. |
| `PI_CAL_DATA` | `data.json` next to `server.py` | Only read once: reminders from the very first version are moved into the database. |

## Command-line tools

Run these on the server, in the Pi Calendar folder (with Docker:
`docker compose exec pi-calendar python3 server.py …`):

| Command | What it does |
|---|---|
| `python3 server.py set-password <Name>` | Sets a new account password (asks for it). Use it if the admin forgets theirs. That person's devices sign in again. |
| `python3 server.py reset-private` | Forgets **everyone's** Private-folder passwords and Face ID devices. The files are untouched. Restart, then set new passwords straight away. |
| `python3 add-wallpapers.py "Group" pictures…` | Adds pictures to the wallpaper picker (see above). |

## Troubleshooting

**The app won't load at all**
- Is Tailscale switched on, on that device? On iPhone it's a switch in the
  Tailscale app.
- Is the server running? `systemctl status pi-calendar --no-pager`, and
  `journalctl -u pi-calendar -n 50` for its messages.
- Is `PI_CAL_HOST` right? It must be an address of the server (`tailscale ip -4`).
  If Tailscale changed it, update the service file and restart.
- After a reboot it waits for Tailscale; give it a minute.

**A shared person can't open it**
- They must use the full `https://<machine>.<tailnet>.ts.net:8443` name;
  short names don't work for shared machines.
- They need to accept the share and have Tailscale switched on.

**Notifications don't arrive on the iPhone**
- The card on the Today tab tells you what's missing: the `https://` address,
  the Home Screen icon (open it from there, not Safari), or
  `python3-cryptography` on the server.
- Check Settings → Notifications → Pi Calendar is allowed, and Focus modes.
- **Send a test** on the Today tab. If it says *Sent to 0 devices*, tap
  **Turn on** again.
- If you restored an old database or lost `push-key.pem`, tap **Turn on**
  again on each device.

**"Safari cannot open the page because the address is invalid"** when
subscribing to the calendar: use the manual route described under
[On the iPhone or iPad](#on-the-iphone-or-ipad), step 5, with **Use SSL** on.

**The phone's Calendar app doesn't show new events**
- iOS refreshes subscriptions on its own schedule. In the Calendar app, tap
  **Calendars** and pull down on the list to refresh.
- Make sure the subscription is ticked in that list.
- Subscriptions made before accounts existed stop updating (the address now
  needs your key): delete the old one under Settings → Apps → Calendar →
  Calendar Accounts → Subscribed Calendars, and subscribe again.

**Something added on one device doesn't show on another**: open windows check
for changes every 30 seconds; tap ↻ to check now.

**Files says "the drive is locked or unplugged"**: the drive named in
`PI_CAL_FILES_DRIVE` (or `PI_CAL_OTHERS_FILES_DRIVE`) isn't mounted. Unlock or
mount it, then refresh. Nothing was written to the SD card meanwhile.

**An upload fails**
- *There isn't enough room left on the drive*: free up space (it always keeps
  200 MB free).
- *Upload failed. Check the connection*: the connection dropped; try again
  and keep the app open until it finishes.

**Files shows icons instead of thumbnails**: install `python3-pil` (pictures)
and `ffmpeg` (videos) on the server and restart it. Its log says which is
missing when it starts. A file that couldn't be previewed once (damaged, or a
format like HEIC) keeps its icon.

**A video won't play in the app**: browsers can't play every format (many
iPhone videos are HEVC). Use **Download** or **Share**.

**A PDF shows as a blank page**: the built-in viewer couldn't load; the app
falls back to the browser's own viewer. Use **Download** if that fails too.

**Forgot your account password**: the admin can set a new one (person icon →
**New password** next to that person's name). The admin themselves:
`python3 server.py set-password <Name>` on the server.

**Forgot your Private-folder password**: `python3 server.py reset-private`
on the server, restart, and set a new one in Files straight away.

**"Too many wrong tries. Wait N seconds."**: five wrong passwords in a row
means a wait that doubles up to 15 minutes. Restarting the server also
clears it.

**No "Unlock with Face ID" button**: Face ID works only on the `https://`
address, only on a device you've added it on (Face ID & password → Add Face
ID on this device), and needs `python3-cryptography` on the server.

**The lock screen widget says "Can't reach the Pi"**: switch Tailscale on.
If your account was made again (so your key changed), copy the widget script
again and paste it over the old one.

**Laptop pop-ups stopped**
- Run `pi-calendar-popups --setup` again (it re-saves your key).
- Check the timer: `systemctl --user status pi-calendar-popups.timer`.
- See what happened: `journalctl --user -u pi-calendar-popups -n 20`.

**`tailscale serve` says the port is in use**: pick another, e.g.
`--https=8444`, and use that port in the address.

**Alerts go off at the wrong time (Docker)**: set `TZ` in `compose.yaml` to
your time zone and run `docker compose up -d` again.

**Something else**: `journalctl -u pi-calendar -n 100` (or
`docker compose logs`) usually says what went wrong. Open an issue with what
you did, what you expected, and that log.

## Project layout

| File | What it is |
|---|---|
| `server.py` | The server: saves everything, works out alerts, makes backups, sends notifications, serves the app |
| `webpush.py` | Encrypts and signs phone notifications (needs `python3-cryptography`) |
| `index.html` | The whole app you see |
| `sw.js` | Lets phones receive notifications while the app is closed |
| `icon.png` | The app icon (overridden by `icon.local.png` if present) |
| `photos/` | Built-in wallpapers, `index.json` listing them, `CREDITS.md` |
| `vendor/` | Mozilla's pdf.js, which shows PDFs inside the app |
| `phone/` | The lock screen widget script for Scriptable |
| `laptop/` | Linux pop-ups, app window launcher and icon |
| `add-wallpapers.py` | Adds your own pictures to the wallpaper picker |
| `pi-calendar.service.example` | systemd service to copy and edit |
| `Dockerfile`, `compose.yaml` | Running it with Docker |
| `flatpak/` | The Linux desktop app: its manifest, window and how to build a release |

Made on the server as it runs (all ignored by git): `pi-calendar.db` (your
data: never copy over it), `backups/`, `files/`, `wallpapers/`,
`push-key.pem`.

## Credits and licence

- Pi Calendar is released under the MIT licence (see `LICENSE`).
- [pdf.js](https://mozilla.github.io/pdf.js/) by Mozilla, Apache License 2.0
  (see `vendor/README.md`).
- Built-in wallpapers are public-domain works by NASA, the US National Park
  Service and the US Fish & Wildlife Service, via Wikimedia Commons; sources
  are in `photos/CREDITS.md`.
- Theme names that refer to games, films or other works are colour schemes
  inspired by them. The wallpaper sets that go with some of them (Howl's
  Moving Castle, Bloodborne, Elden Ring, My Chemical Romance) are **not**
  public domain and not covered by the MIT licence; copyright stays with
  their owners (see `photos/CREDITS.md`).
