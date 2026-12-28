# julklapp-server: the server behind a family's Kindle

A Kindle that was given away as a Christmas present shows the next departures from home, the weather,
and short messages from family and friends. This is its server. It draws those pages as pictures, and
it serves the phone pages on which the Kindle's owner types an address and the family writes.

The texts speak in the voice of Jana, who gives the present.

What it can do:

- departures for any address in Germany and Switzerland, from [Transitous](https://transitous.org/), and
  for Swiss ones also from the national service [opentransportdata.swiss](https://opentransportdata.swiss),
  if you have a key for it: delays and cancellations, and an honest word where only the timetable is known;
- the weather from [Open-Meteo](https://open-meteo.com/);
- setup on a phone through a QR code, with no account and no app;
- messages from anyone who has the link;
- signed answers and signed updates, so the Kindle trusts a key and not an address;
- stories, puzzles and pictures that are drawn in advance and work without any server.

It was made for a single Kindle and a single family, and is published because it uses Transitous, which
asks for that. Take from it what you like. There are no releases, and no promise to answer.

## Try it

You need Linux, [uv](https://docs.astral.sh/uv/) and `openssl`. No Kindle is needed:

```sh
tools/server.sh start                     # makes its keys first; http://127.0.0.1:8642
tools/server.sh kindle --lang en --out pages   # a pretend Kindle: registers, asks once, saves its pages
tools/server.sh check                     # tests, linters and type checks
tools/server.sh stop
```

`pages/starter.png` now shows what a new Kindle shows. Open the address that is printed on it, type an
address in Germany or Switzerland, and ask as the pretend Kindle again: now there are departures and
weather. The giver's page is <http://127.0.0.1:8642/admin>, with the user `admin` and the password in
`local/prototype-keys/admin-password`.

## What is where

| | |
|---|---|
| [`server/`](server/README.md) | the server, its tests, and how to put it on a host |
| [`CONTRACT.md`](CONTRACT.md) | what the Kindle sends, and what it gets |
| `tools/` | to run, check and build it on a laptop |
| `deployment/` | a systemd unit, for a host without containers |

**The app on the Kindle is not here.** It is a plugin for [KOReader](https://github.com/koreader/koreader)
on a jailbroken Kindle, with scripts that install it. Where a text here speaks of `kindle/`, of
`tools/release.sh` or of "the installer", it means that other half. `CONTRACT.md` is enough to write
another one: a device that can show a picture of 1264 x 1680 pixels and check a signature will do.

**The stories, puzzles and pictures are not here either.** They were chosen for one family.
[`server/content/README.md`](server/content/README.md) says how to write your own, and `tools/build.sh` draws them.

## License

The code is free software: you can redistribute it and change it under the terms of the
[GNU Affero General Public License](LICENSE), version 3 or any later version. It comes with no warranty.

These parts have licenses of their own:

| Part | License |
|---|---|
| `server/jana/fonts/Noto*.ttf` | SIL Open Font License 1.1, [text](server/jana/fonts/LICENSE-Noto.txt) |
| `server/jana/fonts/DejaVuSans.ttf` | Bitstream Vera license, [text](server/jana/fonts/LICENSE-DejaVu.txt) |

The departures and the weather are not part of this code. Who shows them has to name the services; the
help page does. Open-Meteo is free for use without profit, and its data is under CC BY 4.0. Transitous is
run by volunteers: please read [what they ask for](https://transitous.org/api/) before you use it.
opentransportdata.swiss has [terms of use](https://opentransportdata.swiss/en/terms-of-use/) too.
