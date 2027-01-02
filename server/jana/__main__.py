"""The server's command line; run it inside `server/` with `uv run python -m jana`."""

import argparse
import datetime
import logging
import os
import pathlib
import threading
import time

from jana import pack, releases, store
from jana.web import family, giver, http, kindle, owner

#: Importing a module of pages puts its routes in place.
PAGES = (family, giver, kindle, owner)

log = logging.getLogger("jana")


def _copy_the_data() -> None:
    try:
        store.back_up(datetime.date.today())
    except Exception:
        log.exception("the copy of the database failed")


def _look_after_the_data() -> None:
    """Copy the database every hour, so that any backup of the folder holds a good copy."""
    while True:
        time.sleep(3600)
        _copy_the_data()


def main() -> None:
    """Run one command."""
    parser = argparse.ArgumentParser(prog="jana", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run the server")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8642)
    build = commands.add_parser("build", help="draw the card pack, the icon and the gift card")
    build.add_argument("outdir", type=pathlib.Path)
    publish = commands.add_parser("publish", help="offer a signed release to the Kindles")
    publish.add_argument("release", type=pathlib.Path, help="its JSON file")
    publish.add_argument("--only", metavar="ID", help="the only Kindle to offer it to, by its id")
    args = parser.parse_args()

    os.umask(0o077)  # the database holds an address and the family's messages
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.command == "serve":
        store.init()
        _copy_the_data()
        threading.Thread(target=_look_after_the_data, daemon=True).start()
        http.serve(args.host, args.port)
    elif args.command == "build":
        print(pack.build(args.outdir))
    else:
        release = releases.publish(args.release, args.only)
        print(f"published {release.kind} {release.version} for {release.only or 'every Kindle'}")


if __name__ == "__main__":
    main()
