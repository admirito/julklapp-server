# Contract between the Kindle and the server

What the two halves of "Janas Julklapp" agree on: the app on the Kindle, which is a KOReader plugin,
and its small server. Whoever changes what is sent or what it means changes this
file too.

## 1. In short

The Kindle asks, the server answers; the server can never reach the Kindle. With each question, a
**poll**, the Kindle says how it is, and the answer names everything that it should show: pictures of
whole pages, messages, links, updates. Every answer is signed, and the Kindle believes nothing else.
So it does no harm when the address belongs to somebody else one day.

There are two pairs of keys. The **server key** signs the answers and lies on the server. The **master
key** signs new versions of the app and of the cards. It stays with the giver and never goes to a server.

Times are Unix seconds; a name that ends in `_s` is a duration in seconds. **R** is `/mnt/us/jana`, the
folder of the app on the Kindle.

## 2. Device-server protocol (v1)

The device trusts only signed answers.

| Endpoint | Auth | Purpose |
|---|---|---|
| `POST /v1/register` | HTTP Basic, admin | the installer tells the server about a Kindle (2.5) |
| `POST /v1/poll` | `Authorization: Bearer <token>` | state in, signed answer out |
| `GET /v1/picture/<sha256>` | the same | a page PNG by its hash; 404 if unknown |
| `GET /v1/file/<sha256>` | the same | a file of a release: an app, the index of the cards, or the picture of a card (2.5) |
| `GET /v1/time?d=<device>&n=<nonce>` | none | signed time, to repair a bad clock. The Kindle does not check the certificate here, since a wrong clock makes that fail; the signature and the nonce protect the answer |
| `GET`, `POST /`, `/s/<code>`, `/setup...` | setup code, then a cookie | the phone pages of the Kindle's owner (2.3) |
| `GET`, `POST /m/<link>` | the link | the family posts a message |
| `GET /help` | none | help page, DE and EN |
| `GET /admin`, `POST /admin/...` | HTTP Basic: `admin` and the `admin-password` file | the giver's page |
| `GET /health` | none | 200 and a small JSON while the server works, an error when not |

### 2.1 Poll request

```json
{"v": 1, "device": "d-3f9c2a7b1e4d", "nonce": "5f0c8e2a9b7d41c6a3e1f0d2b4c6a8e0",
 "app": 3, "pack": 2, "koreader": "v2026.07.1", "clock": 1797300000, "lang": "de",
 "main": "today", "power": {"source": "mains", "battery": 87}, "battery_interval_s": 1800, "showing": "page",
 "state": {"page": "online", "last_ok": 1797299880, "fails": 0, "bad_sigs": 0},
 "have": {"pages": ["9f2b...64 hex"], "messages": "a1b2c3d4"}, "read": ["m-7"], "box": false,
 "disk": {"var_kb": 52560, "us_kb": 5211040, "records_kb": 1480, "found": 0, "found_kb": 0, "came": 0},
 "home": {"crashes": 0, "failed": 0, "closed": false}}
```

- `device` is `d-` plus 12 hex, the token 32 hex; the server knows both from the installer (2.5).
  An unknown device or a wrong token gets 401.
- `nonce`: 16 random bytes in hex, new each time. So a nonce that comes twice means a Kindle that cannot
  write a new question, and the server calls it stuck (2.4). `clock`: the device's own time. `power.source`:
  `mains` or `battery`. `showing`: the screen in a word, such as `page`, `card`, `menu`, `message`,
  `setup` or `reading`. `state.page`: the phase: `setup`, `online`, `outage`, `long_outage` or
  `ended`. Both are only shown on `/admin`.
- `lang`: the language chosen on the Kindle; pages, messages from Jana and the owner's phone pages
  follow it. `battery_interval_s`: how often its timer wakes it on battery, as chosen in its Settings;
  0 means only when the power button is pressed. The phone page says with it when the Kindle wakes.
- `main`: the page that the owner wants first, as chosen in the Kindle's Settings: `transit`, `weather`,
  `today`, `mine` (own pictures) or the id of an offline dashboard (section 4). The server takes any word up to 40
  characters, so a new dashboard needs no change there. Missing until somebody chooses, and from an app before
  version 4: then the server keeps the last one it knows, at first `transit`. Ignored in mode `setup`.
- `app`, `pack`: version numbers (integers) of the app and the card pack on the Kindle. From app version 5 on,
  `pack` is 0 while a picture of the pack is missing (2.5).
  `refused_app` (optional): a version the Kindle rolled back (2.5).
- `have.pages`: hashes of every picture the device holds. `have.messages`: the `rev` of the message
  list it holds, `""` for none. `read`: ids of messages read on the Kindle, or of all of them when its
  owner has switched messages off. `box`: true while it has an unread message that it wrote itself
  (Jana's birthdays), so the pages need `room` for it.
- `disk`, from app version 7 on: how full the disks are, only for `/admin`. `var_kb` and `us_kb`: free KB in `/var`,
  64 MB of memory that the whole system of the Kindle shares, and on its storage. `found` and `found_kb`: how many files
  of the stock metrics service the app found in `/var` when it started, and removed; `came`: how many since then.
  `records_kb`: what that service still wants to send.
- `home`, from app version 7 on: how the stock Home is doing, which runs on behind the app, only for `/admin`. `crashes`: how
  often it has crashed since the app started. `failed`: how many of these came one after another although the app tried to
  prevent them; after ten it stops trying. `closed`: true when the stock system's screen about a critical error was there
  at the start of the app, and the app has closed it.

Only `v`, `device` and `nonce` are required; a missing or odd optional field never fails a poll. An
empty list may arrive as `{}`, since Lua has one kind of table for both.

### 2.2 Signed answer

`/v1/poll` and `/v1/time` answer with an envelope:
`{"payload": "<base64 of the payload bytes>", "sig": "<base64 of the DER signature>"}`.
The signature is ECDSA P-256 with SHA-256 over the exact payload bytes, so no canonical JSON is
needed. The device checks it with

```sh
openssl dgst -sha256 -verify R/keys/server-pub.pem -signature answer.sig answer.payload
```

Only exit code 0 with `Verified OK` passes. Then `v` must be 1, `type` must be `poll` for a poll
answer and `time` for a time answer, and `device` and `nonce` must equal the request. (`/v1/time`
signs for anyone, so without `type` its answer could be passed off as a poll answer.) Anything else
is a failed poll; a bad signature or nonce also adds 1 to `bad_sigs`.

```json
{"v": 1, "type": "poll", "device": "d-3f9c2a7b1e4d", "nonce": "5f0c8e2a9b7d41c6a3e1f0d2b4c6a8e0",
 "time": 1797300002, "mode": "online", "lang": "de",
 "pages": [{"kind": "transit", "name": "Abfahrten", "sha256": "9f2b...", "bytes": 73624,
            "stale_after_s": 90, "room": 300,
            "battery": {"sha256": "41aa...", "bytes": 61210, "stale_after_s": 10800, "room": 300}},
           {"kind": "weather", "name": "Wetter", "sha256": "77d0...", "bytes": 48120,
            "stale_after_s": 21600, "room": 300, "battery": {"...": "..."}}],
 "messages": {"rev": "a1b2c3d4",
              "list": [{"id": "m-7", "name": "Oma", "text": "Frohe Weihnachten!", "day": "2026-12-24"}]},
 "next_poll_s": 47, "support_until": 1829649600,
 "place": {"name": "Freiburg", "lat": 48.0, "lon": 7.85, "region": "DE-BW"},
 "setup_url": "http://127.0.0.1:8642/s/K7QP3MXD", "message_url": "http://127.0.0.1:8642/m/...",
 "help_url": "http://127.0.0.1:8642/help", "updates": {}}
```

| Field | Meaning |
|---|---|
| `time` | the server's clock; the Kindle sets its clock when it is more than 2 minutes off |
| `mode` | `setup`: `pages` holds the starter page. `online`: show `pages`. `offline`: no pages now (a pause by the giver, or nothing could be drawn); cards with the strip. `ended`: support is over; `pages` holds one farewell card |
| `pages` | `transit`, then `weather`; the other way round when `main` is `weather`. 8-bit gray PNG, exactly 1264x1680, portrait; the bottom 60 px stay white for the device's strip |
| `battery` | the same page in its battery layout: clock times instead of minutes. It may be the very same picture, as for the weather. It says nothing about the power button; the Kindle's sleeping screen does. Sent only to a poll from mains, so the device already holds the right picture for the sleep screen and for the moment the cable is pulled. A poll on battery gets the battery layout as the page itself |
| `stale_after_s` | from `time` until the picture is stale, by the device's own clock. That clock may be up to 2 minutes off, so for the departures with minutes the server adds how far it is ahead of its own; for a slow clock the number can be negative. On mains: the page until it is stale, then its `battery` picture until that is stale, then cards |
| `room` | white pixels left free above the strip for the device's message box: 300 while `box` is true or a message of the list is not in `read`, else 0 |
| `messages` | every message up to today, newest first, at most 100. `list` is missing when `have.messages` equals `rev`. The device replaces its list with this one (so a message the giver deletes goes away) and keeps only its read flags. It draws the messages itself |
| `next_poll_s` | when to poll again on mains: shortly before the next full minute (11 to 47) while `main` is `transit`, or while the Kindle asks every minute by itself; 300 for any other `main`; 10 in mode `setup`, while `showing` is `setup`, and while the phone page is open (then also on battery, while the Kindle is awake) |
| `lang` | the request's `lang`, echoed |
| `place` | where the Kindle stands, for the pages it makes itself: `name` of the town, `lat` and `lon` to two decimals (about a kilometer, not the address), `region` as the ISO 3166-2 code of the state or canton for the holidays, missing if unknown. In every answer after the first setup, also in mode `ended`; the device keeps the last one. When it changes, the owner has entered a new address |
| `support_until` | always 12:00 UTC of the last day, so the date is the same in every time zone |
| `setup_url` | holds the setup code; a new one after each save on the phone |
| `message_url` | the link the family uses to post messages; the device may show it as a QR code |
| `updates` | newer releases (2.5) |

Time payload: `{"v": 1, "type": "time", "device": "...", "nonce": "...", "time": 1797300002}`.

**An answer can take up to 15 seconds.** On mains the departures change with the clock. A poll that was told
to come for the next minute, and does, is answered so late that the board is on the screen when the minute
begins, and it is drawn for that minute. Any other poll is answered at once: one that comes early because
somebody has touched the Kindle, one after a longer wait, the first one after the cable went in, and every
poll on battery.

Pictures: the device fetches `/v1/picture/<sha256>` right after the answer, only for hashes it
does not hold, checks the sha256, and only then uses it. A bad or missing picture keeps the last
good answer. **The server takes the download of the last missing picture as "the Kindle has the
change"** and tells the phone page so.

Messages from Jana herself (a welcome after the first setup, a note 30 days before the end) come in
the same list, with ids such as `jana-welcome`.

### 2.3 Phone pages and messages

- Setup code: 8 characters from `23456789ABCDEFGHJKMNPQRSTUVWXYZ`, shown `K7QP-3MXD`. `/` has a field
  to type it, `/s/<code>` is the QR code's link. Either one gives the phone a cookie (30 days from
  its last use) and opens `/setup`. Each save makes a new code; the old one works until the Kindle
  has fetched the new one.
- `/setup`: the first time it asks one question, the address; everything else has a good default.
  Later it shows the live state of the Kindle and lists the settings: place and its name, stops
  and lines, the message link. Language, main page, battery and light are set on the Kindle. Support starts with the first setup and runs for a year and three weeks.
- `/m/<link>` (22 random URL-safe characters per device): name up to 40 characters, text up to
  200, a day from today to 90 days ahead and not after the end of support. Posted at once, with no
  approval; at most 40 per link in 24 hours.

### 2.4 The giver's page

`/admin` shows each Kindle with its last poll, its current pictures and its warnings, all messages, the
published updates, and the state of the data sources. A Kindle counts as stuck when the same question comes again, or
when one was written more than 5 minutes before it came: then our answers do not reach its screen.

The giver can pause, resume or end the online
part, set its last day, start over for a new owner, make new links after a leak, and delete messages.
A label, which only this page shows, tells several Kindles apart; each message names its Kindle by it.

### 2.5 Registration and updates

**Registration.** `kindle/install.sh` makes the Kindle's identity (`identity.lua`: the device id and
a random token), installs it, and then tells the server about it: `POST /v1/register`, HTTP Basic
`admin`, JSON `{"device": "d-3f9c2a7b1e4d", "token_sha256": "<64 hex>"}`. The hash is the sha256 of
the 32-character token string. Safe to repeat: every install sends it again, and a known device keeps
its settings. A later install keeps the identity that is already on the Kindle, unless the file is damaged.

**Releases.** There are two kinds, `app` and `cards`, each with its own version number, an integer that only
grows. The master key signs one file of each: the archive of the app, and the index of the cards.

1. `tools/release.sh app|cards` signs that file and describes it in `KIND-VERSION.json`:
   `{"kind": "app", "version": 3, "sha256": "...", "bytes": 61234, "sig": "<base64 DER>"}`. `sha256`, `bytes`
   and `sig` are those of the signed file.
2. `tools/server.sh publish FILE.json` gives it to the server, which only stores and serves it.
   Only step 1 needs the master key. With `--only d-3f9c2a7b1e4d` only that Kindle is offered it. Later the
   same file can be published for all: who is offered it is not part of what is signed.
3. An answer names the newest one the Kindle does not have yet:
   `"updates": {"app": {"version": 3, "sha256": "...", "bytes": 61234, "sig": "..."}, "cards": {...}}`.
   An entry is there only when its version is higher than the request's `app`, or `pack` for the cards, and
   never for the app version in `refused_app`.
4. The Kindle downloads `/v1/file/<sha256>` and checks the hash and the signature (with
   `R/keys/master-pub.pem`). A signature by the server key is not enough: unpacking an app as root is as
   powerful as running code.

**The app** is a tar with one folder, `app/`, the plugin. A file `RELEASE` in it has one line, `app 3`; it must
name the offered version, so an old archive cannot be passed off as a new one. The Kindle unpacks it next to
the old folder.

**The cards, from app version 5 on,** come one by one, so an update brings only what is new. The signed file is
`index.json` (section 4). It names every picture by its content: `<sha256>.png`. The app does this only on the
charger, and only with at least 300 MB free:

1. Download the index into `R/update/`. Besides hash and signature, the `version` in it must be the offered one.
2. For each name in it (`file` of every card, and `special`) that is not in `R/cards/`: check that it is 64 hex
   digits and `.png`, download `/v1/file/<the 64 digits>` into `R/update/`, check that its sha256 is its name, and
   only then move it into `R/cards/`. It cannot get in the way of the old pack there, since a name never means two
   things. One `curl` can load many.
3. When none is missing, `sync`, swap the index in `R/cards/` for the new one, and `sync` again. Without the first
   one, a power cut could leave a good index with empty pictures. The user store is FAT, so the new index is written
   beside the old one, the old one goes, and the new one gets its name. A start that finds only the new one takes it.
4. Read the new index, and delete every file in `R/cards/` that is neither `index.json` nor named in it. An open
   dashboard stays at its card. This deleting is done at every start of the app too, for what a break left behind; it
   spares what an index in `R/update/` names, so an unfinished update goes on after a start where it was.

Until step 3 the old cards stay complete. The app tries each kind of release at most once an hour, because with
the departures in front it asks every minute. Then it goes on with what is still missing. The first time needs no
special case: then everything is missing, about 770 files and 115 MB.

**A picture that is missing or broken, from app version 5 on.** The server offers only versions above
`pack`, so the app has to say that it lacks something:

- When it reads its index, it looks once whether all pictures are there. While one is missing, `pack` is 0, also for
  the app's own comparison. So the same version is offered again, and only the missing pictures are loaded. This works
  while a server offers the pack, so one that the installer brought has to be published too.
- Before a picture shows for the first time after a start, the app checks that its content still has the hash in its
  name. A damaged one is deleted, and so counts as missing. It never gets on the screen.
- A card with a missing picture is left out, together with all that `next` ties to it. After the last day nobody can
  send the picture again, and the other cards must go on without a gap.

**An app up to version 4** knows only `updates.pack`, an archive of the whole pack, which no server sends any more.
It ignores `updates.cards`, so it keeps the cards it has until it is updated itself.

**When they are used.** New cards at once. A new app waits for the next start of KOReader; a Kindle that always runs
starts itself again between 3 and 5 in the morning. `start.sh` swaps the folders, keeps the old one, and counts the
starts of the new version. The new version is accepted at its first good answer from the server; after three starts
without one, `start.sh` puts the old version back, and the Kindle reports the number as `refused_app`. To try again,
publish a higher version.

## 3. What the Kindle does with an answer

**What it shows.** Times count from the last good signed answer.

| Phase (`state.page`) | When | Screen |
|---|---|---|
| `setup` | `mode` is `setup` | the starter page, Today, then one offline card, in a circle; without Wi-Fi, or three days after the first answer since the welcome, the starter page comes last |
| `online` | at least one picture is not stale | the dashboards, Today, then one offline card, in a circle |
| `outage` | all stale, or `mode` is `offline` | Today, then one offline card, with a note at the bottom |
| `long_outage` | 7 days without a good answer | the same without the note |
| `ended` | `mode` is `ended`, or 7 days past `support_until` without an answer | the farewell page once, then Today and the cards for good |

**The main page** comes before the others, comes back when nobody has touched the Kindle for some
minutes, and is on the sleeping screen. Once the owner has chosen one in the Kindle's Settings
(`main`), the Kindle puts it first itself, whatever the order of `pages`. An offline dashboard as the
main page is open all the time, in every phase, with a new card every hour; the circle is then behind the
menu. When the chosen page is not there, the order of the table holds. A choice that needs no setup also
goes before the starter page. After the end of support only Today and the offline dashboards can be chosen.

**The offline card** in the circle is one card up to app version 4, also when it is a question. From version 5 on its
answer follows it there, and a card can have a day of its own (section 4).

Today is a page that the Kindle makes itself from the date and `place`; its weather comes straight from
a public service and does not touch the server.

On mains and awake a page is shown in its live layout until that is stale, then in its `battery`
layout. On battery, and on the sleeping screen, it is always the battery layout. The sleeping screen
shows it a little smaller, above words on how to wake the Kindle.

**When it asks.** On mains after `next_poll_s`, and at least every minute while the departures are in
front. On battery while awake after `battery_interval_s`,
unless `next_poll_s` is 10. Every 10 s while the Set up screen is open. In mode `setup` every 60 s once
nobody has touched it for 10 minutes. At once after a wake, a new Wi-Fi link, the cable in or out, and
"Read" on a message. After failures 1, 2, 5, 15 and 30 minutes later, then hourly. Never while a book or
the book list is open. In `long_outage` and `ended` at most once a day.

**Asleep,** it wakes every `battery_interval_s` for one poll, draws the sleeping screen again and
sleeps on, at the latest a minute after midnight, when the date on Today changes. After four refreshes
in a row without an answer it does so once an hour. In `long_outage` and `ended` too, but then it asks
the server at most once a day.

**Before anyone has chosen a language** it sets no timer at all, so it lasts in its box.

**When `mode` goes back to `setup`** ("Start over" on `/admin`), the Kindle forgets the language, the hints
of the first evening, the main page, the town and the messages, and starts again with its welcome. Own pictures and
books stay.

**After a save on the phone** the Set up screen closes as soon as an answer brings a new `setup_url`.

**The message box** shows one unread message: those of today first, else each in turn for a minute. It
lies in the `room` above the bottom strip, on every dashboard that has it, and on Today.

## 4. Dashboards and cards

The server draws every page in the device's language, with the time of its data in the place's time
zone. The departures with minutes are the exception: they carry the minute for which they are drawn, and
name the time of their data only when it is old.

| Kind | What | `stale_after_s` (battery layout) | `next_poll_s` on mains |
|---|---|---|---|
| `starter` | mode `setup`: "Merry Christmas!", three steps, the QR code of `setup_url`, the address and the code to type | 604800 | 10 |
| `transit` | departures of the chosen stops, minutes on mains, clock times on battery | 90 (10800) | 11 to 47 |
| `weather` | now, the next hours, the next days | 21600 (21600) | 300 |
| `farewell` | mode `ended` | 2592000 | 86400 |

The offline cards come from `server/content/`: one folder per dashboard, data only. `tools/build.sh` draws them
into a folder `cards/` (pictures and `index.json`), next to `icon.png` and the gift cards. The installer copies that
folder to `R/cards/`; later versions come as in 2.5. `index.json`:

```json
{"version": 5,
 "dashboards": [{"id": "mix", "name": {"de": "Janas Mischung", "en": "Jana's mix"}},
                {"id": "stories", "name": {"de": "Geschichten", "en": "Stories"}}],
 "special": {"farewell": {"de": "38ac....png", "en": "353e....png"}, "charge": {"de": "...", "en": "..."}},
 "cards": [
  {"id": "place-004-de", "dashboard": "mix", "lang": "de", "file": "b2fd....png", "next": null, "dates": []},
  {"id": "guess-005-de", "dashboard": "mix", "lang": "de", "file": "77c1....png", "next": "guess-005-de-2", "dates": []},
  {"id": "guess-005-de-2", "dashboard": "mix", "lang": "de", "file": "0a9e....png", "next": null, "dates": []},
  {"id": "tn-002-de", "dashboard": "mix", "lang": "de", "file": "c417....png", "next": null, "dates": ["12-31"]}]}
```

- `version`: an integer that grows with every change of the content.
- `dashboards`: in menu order. The first one, the mix, is what a Kindle shows until somebody picks another.
- `cards`: for each dashboard and language its cards in the order in which they show. They are already well mixed;
  the app does not shuffle. A card of the mix has a second entry in its own dashboard, with the same `id` and
  `file`. There are about 1500 entries, so an app should read them once and keep the lists.
- `lang`: `de` or `en`. Show those of the Kindle's language.
- `next`: the card that belongs behind this one, an answer or the next page of a story. It is the next entry.
- `dates`: the days of a card; most have none. A card has its day when today, written `YYYY-MM-DD`, **ends** with one
  of them: `12-31` comes every year, `2027-12-21` once. Feasts that move are listed for many years. An app up to
  version 4 does not look at them.

**What the app does with them from version 5 on.** Up to version 4 it remembers only the number of the place,
and when cards change by themselves it skips the answers.

- **Place.** Remember the place in each dashboard by the `id` of the card, and its number beside it. A new pack puts
  new cards in between, so the number alone would jump. Use the number only when the id is gone, such as after a
  change of language.
- **Question and answer.** Cards tied by `next` are one thing. The button that goes on shows `next` first, also in
  the circle with the dashboards, and only then leaves the card. The button that goes back leads from an answer to its
  question, and from a card to the beginning of the one before, so to a question and never to its answer. In the circle,
  who comes back soon finds the card they have just seen. A new one comes when they went on from the last one, or after
  an hour, but a question waits until its answer was seen. A dashboard that is opened begins at the question.
- **An answer comes only to somebody who turns the page from its question,** from version 6 on, and never by itself. When
  nobody has touched the Kindle for ten minutes, and whenever it falls asleep, the question comes back. A second press
  within a second, because the screen is slow, does not count on either of them: it would bring the answer to a question
  that nobody has read, or skip the answer. The question says in its picture that the answer follows, so the app adds
  no words.
- **By themselves** only cards change that are on the screen: an open dashboard, also while it sleeps. The others wait, so
  that none goes by unseen. After the usual time of a card comes the next one, and behind a question that is not its
  answer but the next card.
- **The day of a card.** On its day a card stands in front of every dashboard that has it, its own and the mix. It
  shows first whenever that dashboard comes up, also by itself. The button goes on from it to the saved place, which
  does not move because of it, and back again. It never stands between a question and its answer. The next change by
  itself brings the day card back, until midnight; in the circle it is the first card of its day. Two
  such cards stand behind each other, and by themselves they take turns. On all other days they are cards like the
  others. While the clock has lost the date no card has its day.
- **A sleeping screen behind which something else waits** gets a card that is complete without `next`, since no answer can
  follow there: the firmware's own, and ours when a card stands in for Today.

**An app up to version 4** can live with this pack when the installer brings it: it uses only `id`, `dashboard`,
`lang`, `file`, `next` and `special`, and the mix is its first dashboard too. But it keeps the promise under a
question, "Turn the page for the answer", only in an open offline dashboard. In the circle the button goes on to the
next page, and more than one in five cards of the mix is a question. So the present should not be wrapped with this
pack and an app before version 5.
