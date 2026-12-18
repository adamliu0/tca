# TCA

Twitch Chat Assistant. A small program that watches your Twitch chat and answers as your existing account.

`!song` and `!playlist` ask Spotify what that account is playing and post the link. `!queue` lists the next song requests. Any other command you add in the window posts the text you wrote.

Replies are sent with an HTTPS request to Twitch. The program does not type into chat, OBS, or a game, and it does not use the keyboard or mouse. Leave its window open in the background while you play.

## What has to be running

The program has to be running to answer. Your PC has to be on and awake. You do not need a second Twitch account, a cloud server, or a program that starts at boot.

A small status window shows whether the program is running and whether Twitch and Spotify are connected. The first launch asks for a Twitch application and a Spotify application in that window. Twitch and Spotify require those applications to be created on their websites. The window opens the right page, copies the redirect URL, and saves what you paste. After the Twitch application is saved, Link Twitch is the sign-in, and the account that signs in is the channel. Spotify is an app on the Spotify account that plays the music, then a sign-in.

When an account is not connected, use its Link button. The browser opens for that sign-in. Unlink signs that account out and leaves the saved client ID and secret in place, so Link can be used again. Those boxes stay on the window whether the account is linked or not. The characters stay hidden until the eye beside the box is clicked, and Copy places the saved value on the clipboard. The window does not take your keyboard or mouse, so leave it in the background while you play.

Spotify can be playing on your PC, phone, or any other device on the same Spotify account. Close the status window when you are done. If you are using the console, press Ctrl+C once and wait a few seconds.

Only one copy of TCA runs at a time. Opening it again brings the window that is already open to the front.

If the internet drops or Twitch disconnects, TCA reconnects by itself. Twitch shows Reconnecting… in the window, and TCA tries again after 5 seconds, then waits longer each time, up to 5 minutes. Unlink or a Twitch login that is no longer valid stops the retries, and Link is offered instead.

## Setup guide

Setup takes about 10 minutes, once. You need the Twitch account you stream on, with two-factor authentication turned on (Twitch requires it to create an application), and the Spotify account that plays your music. Do it before you go live.

### 1. Download and open TCA

Download `TCA.exe` from the [latest release](https://github.com/adamliu0/tca/releases/latest). Make a new folder for it, such as `Documents\TCA`, move `TCA.exe` there, and open it. TCA saves its settings beside the exe, so keep it out of your Desktop or Downloads folder.

Windows may show "Windows protected your PC", because the exe is not signed. Click More info, then Run anyway.

The first launch shows the window below. Status shows that Twitch and Spotify still need setup, and Connections is already open.

![TCA on first launch, with Twitch and Spotify waiting for setup](docs/images/01-first-launch.png)

### 2. Connect Twitch

1. Under Twitch connection, click Open the Twitch console, and sign in with your streaming account.
2. Click Register Your Application and fill it in:
   - Name: anything not already taken on Twitch, such as `TCA yourchannel`.
   - OAuth Redirect URLs: click Copy beside the redirect URL in TCA, then paste it. It is `http://localhost:4343/oauth/callback`.
   - Category: Chat Bot.
   - Client Type: Confidential.
3. Click Create, then Manage on the new application.
4. Copy the Client ID into TCA's Client ID box. Click New Secret, and copy the secret into TCA's Client secret box.
5. Click Save Twitch app. Your browser opens a Twitch page that asks to authorize TCA. Click Authorize.

![The Twitch connection form in TCA](docs/images/02-twitch-app.png)

Twitch shows Connected in the window when it worked. Later launches sign in by themselves.

### 3. Connect Spotify

1. Under Spotify connection, click Open the Spotify dashboard, and sign in with the Spotify account that plays your music.
2. Click Create app and fill it in:
   - App name and description: anything, such as `TCA`.
   - Redirect URIs: click Copy beside the redirect URL in TCA, paste it, and click Add. It is `http://127.0.0.1:8888/callback`.
   - Which API/SDKs: Web API.
3. Agree to the terms and click Save. Open the app's Settings to find the Client ID, and click View client secret.
4. Paste both into TCA and click Save Spotify app. Your browser opens a Spotify page. Click Agree.

![The Spotify connection form in TCA](docs/images/03-spotify-app.png)

Development mode is enough, because the app owner is the account that plays the music.

### 4. You're running

When Program says Running and Twitch and Spotify say Connected, TCA is answering in chat. Close Connections with its arrow. Leave the window open in the background while you stream.

![TCA running, with the now-playing card, song requests, and commands](docs/images/04-running.png)

- Now playing is the card for OBS. See [Song widget](#song-widget).
- Song requests lists the songs viewers asked for. See [Song requests](#song-requests) to create the channel points reward.
- Commands is where you add your own chat commands. See [Commands](#commands).

To try it, type `!song` in your chat while Spotify is playing.

### Updates

The window header shows the version. TCA checks GitHub releases when it starts and every 6 hours after that. When a newer release is out, the header says so, and Download update opens the release page. Nothing is downloaded or installed by itself.

## Saved files

The client secrets in `config.json`, the Twitch login in `.tio.tokens.json`, and the Spotify login in `.spotify_cache` are encrypted with Windows (DPAPI) for your Windows user. Files saved by an older version are encrypted the next time TCA starts. Those files only open on the same PC and Windows user. After moving the folder to another PC or user, paste the client secrets again and use Link on both accounts.

`tca.log` holds what TCA did, for when something goes wrong. It starts a new file at 1 MB and keeps the last 3 as `tca.log.1` to `tca.log.3`.

## Run from source

Instead of `TCA.exe`, you can run TCA with Python 3.13. In this folder:

```
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m tca
```

Then follow the [setup guide](#setup-guide) from step 2. Settings are saved in this folder.

## Permissions

Twitch scopes are read chat, write chat, and read and manage channel point redemptions for your own user. Managing redemptions lets TCA create the song request reward and refund requests that fail. Spotify scopes are the current track, the playback queue, private playlist names, and adding a song to the queue. After an update that adds a permission, use Link again on that account. Managing redemptions is new, so link Twitch again once after updating from 1.1.0 or earlier.

## Commands

Add a text command in the status window. The name starts with `!`, and the reply is what chat sees. Add command saves it, and it starts working on the next chat message. Remove deletes a command you added. `!song`, `!playlist`, and `!queue` are built in.

More options under the reply sets who can use the command, its own cooldown, and other names for it:

- Who can use it: Everyone, Subscribers, VIPs, Moderators, or Only me. Each level includes the ones above it, so Subscribers also lets VIPs, moderators, and you use it.
- Cooldown: seconds before the command can post again. Left empty, it uses the shared 10 seconds.
- Aliases: other names that run the same command, separated by spaces or commas, such as `!dc !disc`.

![Adding a !lurk command for subscribers, with a cooldown and aliases](docs/images/06-command-options.png)

A reply can use placeholders:

- `{user}` is the name of the viewer who used the command.
- `{target}` is the first name typed after the command, such as `!hug @friend`. Without one, it is the viewer.
- `{channel}` is your channel name.

Only a Twitch name is used for `{target}`. Other text a viewer types after the command is never copied into the reply.

`commands.json` is created the first time TCA runs and is not part of the repository, so your commands are not overwritten by an update. Editing it still works. The program picks up that change on the next chat message. `commands.example.json` shows the format.

```json
{
  "cooldown_seconds": 10,
  "!discord": "https://discord.gg/example",
  "!hug": { "reply": "{user} hugs {target}!", "aliases": ["!cuddle"] },
  "!so": { "reply": "Go follow {target} at https://twitch.tv/{target}", "permission": "moderator", "cooldown_seconds": 30 },
  "!song": { "handler": "spotify_song" },
  "!playlist": { "handler": "spotify_playlist" },
  "!queue": { "handler": "spotify_queue" }
}
```

A plain text value is sent as written. An object has a `reply` or a `handler`, and may add `permission` (`everyone`, `subscriber`, `vip`, `moderator`, or `broadcaster`), `cooldown_seconds`, and `aliases`. `spotify_song`, `spotify_playlist`, and `spotify_queue` are the built-in handlers. Each command waits 10 seconds before it can post again unless it has its own cooldown, so chat cannot make your account speak in a burst. A reply should be the answer itself, not another command.

Examples:

- `!song` → `Now playing: Artist - Title — https://open.spotify.com/track/...`
- `!playlist` → `Playlist: Name — https://open.spotify.com/playlist/...`
- `!queue` → `Queue: 1. Song - Artist [requested by viewer] | 2. Song - Artist [requested by viewer]`

If nothing is playing, Spotify is paused, or the music is an album, radio, or Liked Songs rather than a playlist, `!playlist` replies `Currently not listening to a playlist`. A private Spotify session can hide the track. Spotify's AI DJ sometimes has a playlist link and no name; the link is posted on its own.

Messages show up as you. There is no separate bot name.

## Song widget

While TCA is running it serves a now-playing card at `http://127.0.0.1:8756/`. The status window shows the same card. Copy puts that address on the clipboard so it can be pasted into OBS.

In OBS, add a Browser Source and paste `http://127.0.0.1:8756/`. A source about 520 by 200 leaves room for the rounded corners. Leave "Shutdown source when not visible" off, and leave TCA running. The page background is transparent. Other localhost browser sources stay separate because they use a different port. The address does not change between launches. If port 8756 is already taken, the status window says so.

The card shows the album picture on the left, then the song, the artist, and a progress bar. If Spotify's API does not report the song, the card uses the Spotify app playing on this PC. The card background is a blurred gradient taken from the album picture. `Requested by` is added when the current song is a viewer's request that has just started. An ad, a podcast, or nothing playing leaves the OBS source empty. The window then shows "Nothing is playing" in the same card.

## Song requests

Song requests use a channel points reward named `Spotify Song Request`. The viewer enters a Spotify song link, such as `https://open.spotify.com/track/...`. Channel points need Twitch Affiliate or Partner.

Let TCA create the reward. The Song requests card shows whether the reward exists. Type a cost in points and use Create reward. Save cost changes the cost later.

![The Song requests card offering to create the reward](docs/images/05-song-reward.png)
 Twitch only lets the app that created a reward refund it, so with a reward made by TCA:

- A request without a song link, or one Spotify cannot queue, is refunded, and chat is told the points were given back.
- A request that was queued is marked complete, so it leaves the Twitch reward queue.

A `Spotify Song Request` reward made on the Twitch dashboard still queues songs, but its points cannot be refunded. The card says so. To switch, delete that reward on Twitch, then use Create reward.

When someone redeems that reward, the song is added to Spotify's queue. The song already playing keeps going. Chat gets a short confirmation. The viewer's name is remembered with the song. The status window lists the requests still waiting, and Remove drops one from that list and from `!queue`. Spotify cannot delete a single queued song, so a removed request may still play. `!queue` posts the next 5 of those requests that are still waiting, with the song, artist, and viewer. Songs already playing or no longer in the Spotify queue are left out. Spotify has to be playing on some device, or there is no queue to add to. Adding to the queue needs Spotify Premium, because Spotify only lets Premium accounts control playback.

A Spotify link typed in chat is ignored. Other channel point rewards are ignored, even when their text contains a Spotify link. Only a redemption of the reward named `Spotify Song Request` is queued.

## Development

Install the tools for tests and builds, then run the checks:

```
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m ruff check --select F tca tests
.\.venv\Scripts\python.exe -m unittest discover -s tests
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm tca.spec
```

The last line builds `dist\TCA.exe`.

GitHub Actions runs the lint and the tests on Windows for every push and pull request. To release, set `__version__` in `tca/__init__.py`, commit, and push a matching tag such as `v1.2.0`. The release workflow checks that the tag and version match, runs the tests, builds `TCA.exe`, and attaches it to the GitHub release for that tag.
