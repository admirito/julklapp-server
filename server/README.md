# The server

It draws the pages of a Kindle that was a Christmas present, serves the phone pages of its owner
(setup, messages, help) and the page of the giver, and hands out signed updates. One Python process,
one SQLite file, no other service. What it agrees on with the app on the Kindle is in
[`../CONTRACT.md`](../CONTRACT.md), sections 2 to 4.

## Run and check

You need [uv](https://docs.astral.sh/uv/) and `openssl`. The commands run in the folder above this
one.

| Task | Command |
|---|---|
| Start, stop, look | `tools/server.sh start`, `stop`, `status`, `log` |
| All tests, linters and type checks | `tools/server.sh check` (less than a minute, no network) |
| A pretend Kindle | `tools/server.sh kindle [--battery] [--lang en] [--out DIR]` |
| The card pack, icon and gift cards | `tools/build.sh [OUTDIR]` |
| Make the keys and the admin password | `tools/keys.sh [DIR]`; `start` does it by itself |
| Offer an update | `tools/server.sh publish FILE.json`, with the JSON file from `tools/release.sh` (CONTRACT.md 2.5). To one Kindle only: `--only` and its id |

Data, keys and logs go into the folder `local/`, which git ignores. Settings are environment
variables; `tools/server.sh` also reads them from `local/server.env`:

| Variable | Meaning |
|---|---|
| `JANA_PUBLIC_URL` | how phones and the Kindle reach the server; over HTTPS it is also the contact that the data services get with each request |
| `JANA_CONTACT`, `JANA_GIVER` | the e-mail address for questions, and the giver's first name (may stay empty). The help page shows the address as a picture, so that programs which collect addresses do not find it |
| `JANA_SOURCE_URL` | where the code is published, for a link on the help page (may stay empty). Transitous wants its users to publish their code |
| `JANA_VAR`, `JANA_KEYS` | the data folder and the folder with `server-key.pem`, `admin-password` and, if you have one, `swiss-key` ("Departures in Switzerland" below) |

A second server needs its own `JANA_VAR` and `--port`.

## Where things are

| File in `jana/` | Job |
|---|---|
| `protocol.py` | a poll comes in, a signed answer goes out; registration |
| `minute.py` | keeps a Kindle on its charger in step with the clock |
| `pictures.py` | which pages a Kindle gets, kept in memory |
| `addresses.py` | which of the found addresses is the one that somebody typed, or what is near it |
| `departures.py` | which service tells the departures: the Swiss one in Switzerland, else Transitous |
| `stops.py` | which stops the departure board shows: the nearest, or what the owner ticked |
| `board.py`, `outlook.py` | what the departure board and the weather page say, in words |
| `drawing/` | how it looks: `board_page`, `weather_page`, `jana_cards`, `icons`; `cards` and `typeset` for the offline cards |
| `sources/` | the data: `transitous.py`, `opentransportdata.py` (Swiss departures), `timetable.py` (what these two share, such as how stops are named), `swisstopo.py` (Swiss addresses), `open_meteo.py`, and the cache in `fetch.py` |
| `regions.py` | the codes of states and cantons, for the holidays on the Kindle |
| `live.py` | whether a change has reached the Kindle, for the phone page |
| `messages.py` | the messages of family and friends, and the two from Jana |
| `releases.py` | published releases of the app and the offline cards |
| `store.py`, `models.py` | the database and the records in it |
| `web/` | `http` (requests, routes), `kindle`, `owner`, `family`, `giver`; `templates/`, `static/` |
| `texts.py` | every text, German and English side by side |
| `pack.py`, `puzzles.py` | turns [`content/`](content/README.md) into the offline card pack |

**Another data source:** write a module with a `NAME` and the three functions of `transitous.py`,
`find_addresses`, `find_towns` and `departures` (everything that leaves around an address), and name
it in `sources/__init__.py`. Nothing stored depends on the source: a ticked stop is kept as its name and
position, and its lines by name. So the names have to be those that `timetable.py` makes.

**Departures in Switzerland** come from [opentransportdata.swiss](https://opentransportdata.swiss),
the national service, when there is a key for it: a file `swiss-key` in the keys folder, with
nothing else in it. A new file counts at once; with systemd after a restart, since it hands out
copies. The key is free; you get one for "OJP 2.0" in the [API
manager](https://api-manager.opentransportdata.swiss) of the service. It allows 50 requests a minute
and 20,000 a day. `departures.py` has the rule: an address in Switzerland, by its canton, or by its
time zone where the canton is not known, goes to this service. Transitous serves all others, and it
steps in whenever the Swiss service has no key, does not answer, refuses, or finds nothing. The
board names the one that answered, as the terms of both ask.

Both have the same timetable and nearly the same delays, and name the stops alike, so a ticked stop is the
same at both. Transitous names some trains differently: "9" for the S9, "75" for the IR75, "1" for the
RE1. While it stands in, such a line can show although the owner has hidden it.

What to expect of the Swiss service; how it is asked stands in `opentransportdata.py`:

- It knows the next 24 hours. A bus on Monday, seen from Saturday, comes from Transitous.
- Its answers are large and not compressed: in the rush hour 4 MB at Zurich's main station and 0.4 MB in a
  small town, in half a second to two seconds.
- More than 50 stops are too many for one request, as when the phone page looks for "stops farther away" in
  a city. Then Transitous answers, and `/admin` has a last error that says so.
- Sometimes one trip breaks the service: each request that would have it in the answer gets an error 500,
  until the trip is over. Then Transitous stands in.

**What to know about the answers of Transitous,** handled in `transitous.py` and `timetable.py`: a live time
five or more minutes before the timetable is nearly always a mistake, so the timetable counts
instead. A train in two halves, or in two timetables, is listed twice; it runs as long as one entry
has a live time, and the later time is right. What is cancelled is also marked as closed for
boarding.

**How an address is found.** Transitous knows both countries, but it gives the same street in every
town nearby, and it misses many homes that are named after a farm or hamlet, as is common in the
Swiss countryside. swisstopo has the official Swiss addresses. `addresses.py` compares what both find with
the typed words: the typed town counts most, spellings ("Str.", "Av.", "Hbf", umlauts) and
typing mistakes do not matter. What is not found gives the nearest thing in the same town and the
town itself, with a word that it is not exactly that. Each rule there is for a real place, so try
real ones after a change: large cities, villages, stations.

swisstopo is asked only when the address can be in Switzerland: never with a German postcode, and
not when Transitous knows such a town only in Germany. It is asked when the town is in both
countries, and when Transitous does not know it. It gets the typed text and nothing else. Its terms
ask for the source, which stands below the results and on the help page. The typed text is in no
link, because those go into the phone's history, and some browsers tell each one to a service that
then comes to see the page without a login. The log names such a visitor: `no login: ...`.

**How far the board looks for stops.** 500 m, then 1200 m (a walk of 20 minutes), then 3 km, until
something leaves within a day. Once the owner has ticked stops, it looks farther only when there is
nothing at all, so a ticked stop keeps its next bus. Departures more than six days ahead do not
count: some stops in the mountains have a bus only in summer.

**How the board keeps the time.** On the charger the answer comes just before a full minute, and the
board is drawn for the minute that begins. `minute.py` tells the Kindle to ask about ten seconds
earlier, reads new departures meanwhile, and holds the answer back for the rest. So the time on top
and "in 3 min" change with the clock on the wall. Who comes at another time, after a button or the
cable, is answered at once. On battery a board has to last for up to an hour: it shows clock times,
and on top when its data came.

The Kindle's own clock may be up to two minutes off; only then does the Kindle set it. It tells its
time with each question, so the server can say in that clock how long the minutes hold.

**The load on the services.** The Swiss one is asked once a minute for each Kindle on its charger,
day and night: 1440 requests a day, and at most a few dozen more, for the names of stops and where
an answer was cut off too early. Transitous gets one request per place every minute from 6 to 9,
every two minutes for the rest of the day, and every five minutes from 23 to 5 and while nothing
leaves within half an hour. That is at most about 700 a day while a Kindle is on its charger, and
850 at a remote place that has to look farther out. `_pause_min` in `transitous.py` decides.
Transitous hears of delays once a minute itself. Its terms speak of heavy use from 720 a day on, for
requests that cost it more than this one. The service is run by volunteers. It wants users to
publish their code, to name a contact, and to link to its sources, which the help page does.

## How it behaves when something fails

- A source that does not answer: the last data stays in use, and the next try is a minute later. After
  3 minutes the board says how old the delays are. Departures older than 10 minutes are shown as clock
  times, until the last known one has left (about 90 minutes in a city); the weather lasts 6 hours.
  Then the page is left out, and with no page at all the Kindle shows its offline cards. Both come
  back by themselves.
- The Swiss timetable service does not answer, or refuses: the board goes on with its last answer for one
  minute, then with Transitous. When both are down, the newest answer of the two stays in use, as above.
- A source that is slow: nobody waits for it longer than 3 seconds while there is older data, or another
  source. The answer still comes in, for the next board.
- An answer does not reach the Kindle: 90 seconds after the last one it shows clock times in place of
  the minutes, until it hears from the server again.
- An address search is slow or down during the setup: after 5 seconds the other one has to do. When
  that does not find the address, the phone says that a part does not answer right now, and offers
  the town, so the Kindle has the weather, and the departures around the town's center until the
  address is entered.
- Nothing leaves around the address: the phone says so right after it is chosen, and how to change
  it. The Kindle shows the weather, with a line at the bottom that says why. It has such a line too
  while the timetable service is down.
- The server restarts: pages are drawn again at the next poll. Settings, messages and phone logins
  are in the database.
- The server is gone: the Kindle goes on by itself (CONTRACT.md 3).

## Put it on a host

There are two ways. With systemd: the unit `jana.service` under `deployment/`, which says what it
expects; steps 4 and 5 below hold there too. Or as a container, as described here. The container
speaks plain HTTP to its own host; a reverse proxy there does HTTPS.

1. Copy this folder to the host. Next to `compose.yaml`, make `data/keys/` with `server-key.pem` and
   `admin-password`, as `tools/keys.sh` made them, and with your `swiss-key` if you have one. The Kindle trusts only this server key. The
   **master key**, which signs updates, never goes to a host. The folder must belong to user 1000:
   `chown -R 1000:1000 data`.
2. Write the settings into a file `.env` there:

   ```
   JANA_PUBLIC_URL=https://jana.example.org
   JANA_CONTACT=giver@example.org
   JANA_GIVER=Karl
   JANA_SOURCE_URL=https://example.org/jana
   ```

3. `docker compose up -d --build`. It listens on `127.0.0.1:8642`.
4. The proxy, here for Caddy, which also redirects plain HTTP to HTTPS:

   ```
   jana.example.org {
       reverse_proxy 127.0.0.1:8642
   }
   ```

   The proxy must keep the `Host` header (Caddy does) and allow TLS 1.2. Setup codes and message
   links are part of the address, so leave the proxy's access log off.
5. Install the app on the Kindle with this address. The installer registers the Kindle here
   (CONTRACT.md 2.5).

**Watch:** `GET /health` answers 200 while the server works and 503 when not. Then `broken` names
the reason: `key`, when answers cannot be signed, or `data`, when the hourly copy of the database
has failed for two hours, such as on a full disk. In every answer, `sources_down` names a data
source that has failed for an hour, `silent_kindles` counts those without a word for two days, and
`stuck_kindles` those whose questions come but to whom no answer gets through (CONTRACT.md 2.4). These say
nothing about the server itself, so they never make it a 503: a restart of the server would not help.
`/admin` shows each Kindle, its last contact and its warnings. With more than one, give each a label there:
the messages and the questions before "Start over" then say which one is meant. Its owner never sees it.

**A new owner:** "Start over" on `/admin` forgets the address, the settings, all messages and phone
logins. The Kindle notices and greets like on the first day.

**Back up:** copy `data/`. `data/backups/` holds a consistent copy of the database for each weekday,
renewed every hour, so a plain file copy is enough: it is at most an hour behind. Keep it in a safe
place and never in a repository: it holds the server's private key, the admin password, an address,
and everybody's messages. To go back, stop the server and put a copy in place of `data/server.db`.
It must belong to the user that the server runs as: `chown --reference=data data/server.db`. When
that file is lost while there are copies, the server does not start, so that a new empty database
never replaces them.

**Publish an update there:** run `publish` at home, then copy what it put into `releases/` of the
data folder there into `data/releases/` on the host: first the files that are named by their hash,
then the JSON files. They must be readable for the user that the server runs as; `/admin` lists what
it offers, and to whom. A release for one Kindle only has its JSON file in a folder with the id of that Kindle, which
goes along. A server from before these folders existed does not look into them and offers it to nobody, so update the
server first. The pictures of the offline cards need about 120 MB there.

**The end:** the online part ends by itself on the last day shown on `/admin`. Keep the server for a
few more weeks, so the Kindle hears the goodbye, then remove the container, its folder and the name.
