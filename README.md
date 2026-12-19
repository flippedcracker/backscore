# Movie Listener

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
in the show folder or `folder.jpg` inside the season folder.

**Skip intro.** During an episode's intro a "Skip intro" button appears (or
press S); tick "Auto-skip intros" in a show's overlay to skip them without
asking. Intros are found two ways: a chapter named Intro / Opening in the file,
or, if there is none, by comparing the audio of the first 10 minutes of the
episodes in a season and finding the stretch they share (the theme song, even
after a cold open). Each season is analysed once, in the background, the first
time you open the show or play one of its episodes; it takes roughly a few
seconds per episode. Results are kept in `/cache/intros.json`. A season with a
single episode, or one without a repeated theme, gets no button.

When an episode ends the next one starts automatically. An episode counts as
listened once you reach its last minute. The TV tab only appears when `/tv` is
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
| S | Skip intro (while the button is showing) |
| Esc | Close the details overlay |

## Run on Unraid

1. Copy the **whole** `movie-listener` folder to the server, e.g.
   `/mnt/user/appdata/movie-listener-src`. The build needs `app/` and
   `requirements.txt` as well as the Dockerfile and compose file.
2. In `docker-compose.yml`, change `/mnt/user/Movies` to your movie share.
   To expose several shares, add more lines, e.g. `- /mnt/user/TV:/media/TV:ro`.
3. From an Unraid terminal:

   ```
   cd /mnt/user/appdata/movie-listener-src
   docker compose up -d --build
   ```

   (Or install the "Docker Compose Manager" plugin and point a stack at this folder.)
4. Open `http://<unraid-ip>:8095`.

Without compose: `docker build -t movie-listener .` then
`docker run -d --name movie-listener -p 8095:8080 -v /mnt/user/Movies:/media:ro -v /mnt/user/television:/tv:ro -v /mnt/user/appdata/movie-listener:/cache --restart unless-stopped movie-listener`.

## Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `APP_NAME` | `Movie Listener` | Name shown in the header and browser tab |
| `MEDIA_DIR` | `/media` | Where the movie library is mounted inside the container |
| `TV_DIR` | `/tv` | Where the TV library is mounted inside the container |
| `AUDIO_BITRATE` | `192k` | MP3 bitrate sent to listeners |
| `CACHE_DIR` | `/cache` | Where the library index and resized posters are kept |
| `LIBRARY_RESCAN_HOURS` | `0` | Rescan automatically every N hours. `0` = only at startup and when you press Rescan |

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
