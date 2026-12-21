# BackScore

A small web app that lets you browse your existing movie files and listen to
just the audio. Nothing is converted ahead of time: when you press play,
ffmpeg pulls the chosen audio track out of the video file, mixes it down to
stereo, and streams it to the browser as MP3. Your media is mounted read-only.

Features: a slim now-playing bar (poster, title, back 10s, play/pause, forward 30s, volume slider and mute, audio track and speed pickers, full-width seek line), a home screen with your category folders as tiles (each top-level
folder in the library is a category, and movies are found at any depth inside
it), Continue listening, an A–Z list of every movie, instant search, raw
folder browsing, audio
track picker (languages, commentary), playback speed, resume where you left
off (saved per browser), lock-screen controls on phones.

## TV shows

Mount your TV share at `/tv` (the compose file uses `/mnt/user/television`).
Each folder directly inside it is a category, shown with a friendlier name:
`shows` → General, `shows-horror` → Horror, `shows-kids` → Kids. Each folder
inside a category is one show. Episodes are found at any depth inside the show
folder and are numbered from names like `S01E02`, `1x02`, or a `Season 1`
folder plus a leading episode number.

Clicking a show opens its overlay: backdrop, poster, details from
`tvshow.nfo`, a Play / Resume / Play next button, season tabs, and the episode
list (with titles, plots and air dates from each episode's `.nfo`, and
thumbnails named `<episode>-thumb.jpg`). Artwork: `poster.jpg` / `folder.jpg`
and `fanart.jpg` in the show folder; season posters as `season01-poster.jpg`
in the show folder or `folder.jpg` inside the season folder. The TV home screen
has a "Shows without posters" link that lists the shows it found no poster
for, with the images it did see in each show folder.

**Skip intro.** During an episode's intro a "Skip intro" button appears (or
press S); tick "Auto-skip intros" in a show's overlay to skip them without
asking. Intros are found two ways: a chapter named Intro / Opening in the file,
or, if there is none, by comparing the audio of the first 10 minutes of the
episodes in a season and finding the stretch they share (the theme song, even
after a cold open). Each season is analysed once, in the background, the first
time you open the show or play one of its episodes; it takes roughly a few
seconds per episode. Results are kept in `/cache/intros.json`. A season with a
single episode, or one without a repeated theme, gets no button.

**Intros from the .nfo.** If an episode's `.nfo` holds an intro marker,
BackScore uses it and skips its own detection for that episode.
[Curator](https://github.com/flippedcracker/curator) writes these markers:

```xml
<episodedetails>
  …
  <curator>
    <intro start="0.0" end="31.3" source="detected"/>
    <credits start="2712.4" end="2771.0" source="detected"/>
  </curator>
</episodedetails>
```

**Skip credits.** If the `.nfo` also holds a credits marker, a button appears
when the end credits start (or press S). When the credits run to the end of
the file it reads "Next episode" and goes straight on to it; when there's a
scene after them it reads "Skip credits" and jumps to that scene. Tick
"Auto-skip credits" in a show's overlay to do this without asking. BackScore
doesn't look for credits itself: they come only from the `.nfo`.

Set `INTRO_DETECTION=off` to use only markers from `.nfo` files and never
fingerprint audio in BackScore.

When an episode ends the next one starts automatically. An episode counts as
listened once you reach its end credits (when the `.nfo` marks them) or its
last minute. The TV tab only appears when `/tv` is
mounted and has shows in it.

## Now Playing, colors and lock screen

- **Artwork colors.** Each title's accent color (buttons, progress, the glow
  behind the details overlay and Now Playing) is taken from its poster. The
  color is worked out once and kept in `/cache/colors.json`. Titles without a
  poster use the default gold.
- **Now Playing.** Click or tap the title area of the player bar to open a
  full-screen view: large poster over a blurred backdrop, a progress line with
  chapter markers (and the intro marked on TV episodes), the current chapter's
  name, big controls, previous/next (episode for TV, chapter for movies with
  chapters), a chapter list, volume, audio track and speed. Close it with the
  arrow, Esc or Back.
- **Lock screen, CarPlay, Bluetooth.** The phone's lock screen, Control
  Center, CarPlay and headphone/car buttons show the poster, title, show or
  category and a working progress bar, and can play/pause, scrub, skip back 10
  and forward 30 seconds, and go to the next or previous episode (or chapter).

## Install on a phone

- **iPhone / iPad (Safari):** open the app, tap Share, then **Add to Home
  Screen**. It opens full screen with its own icon, no browser bars. A back
  button appears at the top left, since installed apps have no browser Back.
- **Android (Chrome):** menu, then **Add to Home screen** / **Install app**.
  Chrome only does a full install over HTTPS. Over plain `http://<unraid-ip>:8095`
  you still get a home-screen icon, but it may open in a browser tab. To get the
  full app on Android, reach the app through HTTPS (for example your reverse
  proxy, such as Nginx Proxy Manager or SWAG, or Tailscale's HTTPS).
- The icon and the name under it come from `APP_NAME`. After renaming, remove
  and re-add the home-screen icon to pick up the new name.

## Keyboard shortcuts

| Key | Action |
|---|---|
| Space | Play / pause |
| ← / → | Back / forward 10 seconds |
| Shift + ← / → | Back / forward 30 seconds |
| ↑ / ↓ | Volume up / down |
| M | Mute / unmute |
| S | Skip intro, or skip credits (while the button is showing) |
| Esc | Close the details overlay |

## Run on Unraid

### As an Unraid app (template)

The image is built by GitHub Actions and published to
`ghcr.io/flippedcracker/backscore`. All settings are filled in through the
Unraid template.

1. From an Unraid terminal, fetch the template:

   ```
   wget -O /boot/config/plugins/dockerMan/templates-user/my-BackScore.xml \
     https://raw.githubusercontent.com/flippedcracker/backscore/main/unraid/backscore.xml
   ```
2. In the Unraid web UI: **Docker → Add Container**, pick **BackScore** from
   the template list.
3. Set **Movies** and **TV** to your shares. To turn on sign-in, set
   **Sign-in** to `authelia` and fill in the Authelia addresses (see
   [Profiles and sign-in](#profiles-and-sign-in-optional-authelia)). Advanced
   settings (bitrate, rescan interval, session length) are under
   **Show more settings**.
4. **Apply**, then open `http://<unraid-ip>:8095`.

To update, use **Check for Updates** on the Docker tab as with any other app.

### With Docker Compose (build from source)

1. Clone the repo onto the server, e.g. to `/mnt/user/appdata/backscore-src`.
2. In `docker-compose.yml`, change `/mnt/user/Movies` to your movie share.
   To expose several shares, add more lines, e.g. `- /mnt/user/TV:/media/TV:ro`.
3. From an Unraid terminal:

   ```
   cd /mnt/user/appdata/backscore-src
   docker compose up -d --build
   ```

   (Or install the "Docker Compose Manager" plugin and point a stack at this folder.)
4. Open `http://<unraid-ip>:8095`.

Without compose: `docker build -t backscore .` then
`docker run -d --name backscore -p 8095:8080 -v /mnt/user/Movies:/media:ro -v /mnt/user/television:/tv:ro -v /mnt/user/appdata/backscore/cache:/cache -v /mnt/user/appdata/backscore/data:/data --restart unless-stopped backscore`.

## Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `APP_NAME` | `BackScore` | Name shown in the header and browser tab |
| `MEDIA_DIR` | `/media` | Where the movie library is mounted inside the container |
| `TV_DIR` | `/tv` | Where the TV library is mounted inside the container |
| `AUDIO_BITRATE` | `192k` | MP3 bitrate sent to listeners |
| `CACHE_DIR` | `/cache` | Where the library index and resized posters are kept |
| `LIBRARY_RESCAN_HOURS` | `0` | Rescan automatically every N hours. `0` = only at startup and when you press Rescan |
| `DATA_DIR` | `/data` | Where user profiles (`profiles.db`) and the session key are kept |
| `AUTH_MODE` | `off` | `authelia` turns on optional sign-in (see below) |
| `AUTHELIA_URL` | (empty) | Address BackScore uses to ask Authelia directly, e.g. `http://192.168.1.10:9091`. Set this for the no-proxy setup |
| `AUTHELIA_PORTAL_URL` | `AUTHELIA_URL` | Authelia's public sign-in page, e.g. `https://auth.example.com` |
| `APP_URL` | (from request) | BackScore's public address, e.g. `https://backscore.example.com` |
| `AUTH_TRUSTED_PROXIES` | (empty) | Proxy setup only: comma-separated IPs/CIDRs of your reverse proxy |
| `AUTH_LOGOUT_URL` | `<portal>/logout` when direct | Authelia logout page, e.g. `https://auth.example.com/logout` |
| `AUTH_SESSION_DAYS` | `90` | How long a sign-in lasts on a device |
| `AUTH_HEADER_USER` / `_NAME` / `_EMAIL` / `_GROUPS` | `Remote-User` … | Header names, if your proxy uses different ones |
| `SESSION_SECRET` | (generated) | Key that signs session cookies. Generated into `/data/session.key` if not set |
| `INTRO_DETECTION` | `on` | `off`: don't detect intros here; use only intro markers in the episode `.nfo` files |

## Profiles and sign-in (optional, Authelia)

Sign-in is optional. Anyone can still listen without an account; their
progress stays in that browser only. Signed-in users get:

- **Resume across devices**: positions and "listened" marks sync to the server.
- **Favorites**: a heart on every movie and show, plus a Favorites row on each home page.
- **Listened status**: a check button in the details overlay, a check on each
  episode, "Mark season listened", and ✓ badges in lists and posters. Shows
  get a ✓ once every episode is listened, or a bar for how far along you are.
- **At a glance**: ♥ on favorite posters and in lists.
- **Favorites section and filter**: a Favorites tile on the Movies and TV
  pages lists all your favorites, and the ♥ button in the header narrows
  categories, "All" and search to favorites only.
- **Tidy Continue listening**: the × on an item removes it from the row until
  you play it again. Synced like everything else.

The first time someone signs in on a device, whatever they had listened to
anonymously there is added to their profile. Signing out clears that device.

### How it works

Only one path needs Authelia: **`/login`**. Every other page and stream stays
open, so anonymous listening keeps working and audio never round-trips
through Authelia. After `/login` confirms who you are, the app gives the
browser its own signed cookie. There are two ways to wire up `/login`:

- **Direct (simplest, works with a Cloudflare Tunnel).** BackScore asks
  Authelia itself, the same check a reverse proxy would make. It forwards the
  visitor's Authelia cookie to Authelia's `/api/authz/auth-request` endpoint.
  If they're signed in, Authelia answers with their user name; if not, they're
  sent to the Authelia portal and come straight back. No proxy is needed.
  If the browser already has an Authelia session (for example because the
  whole site sits behind Authelia), BackScore signs in automatically on page
  load, without pressing **Sign in**.
- **Behind a reverse proxy.** The proxy sends `/login` through Authelia and
  passes the `Remote-User` headers; the app trusts them only from an IP in
  `AUTH_TRUSTED_PROXIES`.

### Setup: direct (Cloudflare Tunnel, no proxy)

Needs BackScore and Authelia on subdomains of the same domain (Authelia's
session cookie must cover both), e.g. `backscore.example.com` and
`auth.example.com`.

1. In `docker-compose.yml`, uncomment and fill in:

   ```yaml
   - AUTH_MODE=authelia
   - AUTHELIA_URL=http://192.168.1.10:9091            # how BackScore reaches Authelia
   - AUTHELIA_PORTAL_URL=https://auth.example.com     # Authelia's public address
   - APP_URL=https://backscore.example.com            # BackScore's public address
   ```

   `AUTH_LOGOUT_URL` defaults to `<portal>/logout`, so it isn't needed here.
2. Add a public hostname to the tunnel: `backscore.example.com` →
   `http://<unraid-ip>:8095`.
3. In Authelia's configuration, make sure the session cookie covers the parent
   domain, and give BackScore's `/login` a sign-in policy. (A `bypass` there
   would let the request through without a user, and sign-in would fail.)

   ```yaml
   session:
     cookies:
       - domain: example.com
         authelia_url: https://auth.example.com
   access_control:
     rules:
       - domain: backscore.example.com
         resources: ['^/login([?].*)?$']
         policy: one_factor
       - domain: backscore.example.com
         policy: bypass
   ```

   Restart Authelia after changing it.
4. `docker compose up -d --build`, open `https://backscore.example.com` and
   press **Sign in**.

If it doesn't work, the page you land on says why (for example, Authelia
can't be reached at `AUTHELIA_URL`, or the account isn't allowed).

### Setup: behind a reverse proxy

1. In `docker-compose.yml`, uncomment and fill in:

   ```yaml
   - AUTH_MODE=authelia
   - AUTH_TRUSTED_PROXIES=172.18.0.0/16   # the proxy's Docker network or IP
   - AUTH_LOGOUT_URL=https://auth.example.com/logout
   ```

   Keep `AUTH_TRUSTED_PROXIES` as narrow as you can (ideally just the proxy).
   Anything in that range could claim to be any user on `/login`. To find the
   proxy's network: `docker network inspect <network> | grep Subnet`.
2. Make sure the container is reached **through the proxy** for sign-in
   (e.g. `https://listen.example.com`). Signing in over `http://<ip>:8095`
   directly is refused because the request doesn't come from the proxy.
3. In Authelia's `access_control`, give the app's domain `one_factor` (or
   `two_factor`) for `/login`, or for the whole domain; the app only asks on `/login`.

   ```yaml
   access_control:
     rules:
       - domain: listen.example.com
         resources: ['^/login([?].*)?$']
         policy: one_factor
       - domain: listen.example.com
         policy: bypass
   ```

4. Protect `/login` in the proxy:

   **SWAG / Nginx Proxy** (`listen.subdomain.conf`): keep the normal
   `location /` without Authelia, and add

   ```nginx
   location /login {
       include /config/nginx/authelia-location.conf;
       include /config/nginx/proxy.conf;
       include /config/nginx/resolver.conf;
       set $upstream_app backscore;
       set $upstream_port 8080;
       set $upstream_proto http;
       proxy_pass $upstream_proto://$upstream_app:$upstream_port;
   }
   ```

   (and `include /config/nginx/authelia-server.conf;` in the `server` block).

   **Caddy**:

   ```caddy
   listen.example.com {
       @login path /login
       forward_auth @login authelia:9091 {
           uri /api/authz/forward-auth
           copy_headers Remote-User Remote-Groups Remote-Email Remote-Name
       }
       reverse_proxy backscore:8080
   }
   ```

   **Traefik** (labels on this container):

   ```yaml
   - traefik.http.routers.listen.rule=Host(`listen.example.com`)
   - traefik.http.routers.listen-login.rule=Host(`listen.example.com`) && Path(`/login`)
   - traefik.http.routers.listen-login.middlewares=authelia@docker
   - traefik.http.services.listen.loadbalancer.server.port=8080
   ```

5. `docker compose up -d --build`. A **Sign in** button appears in the header.

Profiles live in `/mnt/user/appdata/backscore/data/profiles.db`; include
that folder in your appdata backup.

## Library scans and poster caching

The library index is saved to `/cache/library.json`. On startup the app serves
that saved index straight away and refreshes it once in the background. After
that it only rescans when you press **Rescan library** on the home screen (or
on the timer, if `LIBRARY_RESCAN_HOURS` is set). The page never waits for a
scan, except on the very first run when there is no index yet.

Posters and backdrops are not sent at full size. The first time an image is
needed the app makes a small WebP copy (300 px wide for the grid, 600 px for
the details overlay, 1280 px for backdrops), keeps it in `/cache/images`, and
tells the browser it can cache it for good. After each scan it makes the grid
copies for every poster in the background, so the poster view is fast from the
start. Copies are remade automatically if a poster file changes. Deleting
`/cache` is safe; everything in it is rebuilt.

Posters: switch between List and Posters with the toggle at the top (the
choice is remembered per browser). A poster is found next to each movie as
`<movie name>-poster.jpg` or `<movie name>.jpg`, or as `poster.jpg`,
`folder.jpg`, `cover.jpg` or `movie.jpg` when the folder holds only that one
movie (the usual Radarr / Plex / Jellyfin layout). `.png` and `.webp` work too.
Only real images count: an empty file, a file of zeros or text saved under an
image name is skipped, and the next name on the list is tried.

Clear logos (`clearlogo.png`, or `<movie name>-clearlogo.png` next to a movie
that shares its folder) replace the title text in the details overlay and in
Now Playing. For a TV episode, the show's logo appears above the episode title.
Movies without one get a plain title card. If the folder holds only that movie,
any image with "poster" or "cover" in its name, or its only non-fanart image,
is used too. The home screen has a "Movies without posters" link that lists
each one with the images found in its folder.

Details: clicking a movie opens a details overlay on top of the library
(close it with ✕, Esc, or by clicking outside). It shows the poster over a
backdrop (`fanart.jpg` / `<movie name>-fanart.jpg`, or a blurred poster when
there is none), runtime, audio tracks, and Play or Resume / Start over.
The overlay stays open while the movie plays; its buttons become Pause / Play. If a Kodi-style `.nfo` file sits next
to the movie (`<movie name>.nfo` or `movie.nfo`, as Radarr, Jellyfin and
tinyMediaManager write them), its title, year, plot, genres, rating, director
and cast are shown as well.

Extras are skipped: folders such as `Featurettes`, `Extras`, `Trailers`,
`Behind The Scenes`, and files ending in `-sample` or `-trailer`.

## How streaming and seeking work

`/api/stream?path=…&track=…` looks to the browser like an ordinary
constant-bitrate MP3 file: its size is worked out from the movie's length, and
it answers HTTP Range requests. A request for byte N starts ffmpeg at
N ÷ (bitrate ÷ 8) seconds. Nothing is written to disk. Because of this the
browser can seek natively and reconnect on its own after a pause or a dropped
connection, and iPhones and iPads can play it. The page also retries up to
three times, at the last position, if playback fails.

## Notes

- No login. Keep it on your LAN, or put it behind your reverse proxy / VPN.
- Each listener uses one ffmpeg process; audio-only transcoding is light
  (a few % of one core).

## Development

**On your computer** (needs Python 3 and ffmpeg, e.g. `brew install ffmpeg`):

```
./scripts/dev.sh
```

It creates `.venv`, generates a small fake library in `.dev/` (test-pattern
videos with posters) and serves on `http://localhost:8080`, reloading on code
changes. Point it at real shares with `MEDIA_DIR=… TV_DIR=…`, and try the
signed-in features without Authelia with `DEV_LOGIN_USER=alice` (Sign in then
logs you in as that user; never set this on a real server).

**On your Docker server, next to the real app**, with the real library:

```
./scripts/test-on-server.sh        # build this working copy and start "backscore-test"
./scripts/test-on-server.sh logs
./scripts/test-on-server.sh stop
```

Put the server's details in `scripts/test-server.env` (gitignored; see the top
of the script). The test container has its own cache and profiles, so it never
touches the real app's data.
