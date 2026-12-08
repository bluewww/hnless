# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Command line entry point: `hnless [feed | item id | HN URL]`."""

from __future__ import annotations

import argparse
import logging
from collections.abc import Sequence
from pathlib import Path

from hnless import __version__
from hnless.config import config_path, dump_default_config, load_config, state_dir
from hnless.models import Feed
from hnless.ui.commands import FEEDS, parse_item_reference, parse_user_reference


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hnless",
        description="Hacker News in your terminal, with vim key bindings.",
        epilog="Inside the app press ? for help, : for commands, :q to quit.",
    )
    parser.add_argument(
        "target",
        nargs="?",
        help="a feed (top, new, best, ask, show, jobs), an item id, or a news.ycombinator.com URL",
    )
    parser.add_argument("-u", "--user", metavar="NAME", help="open a user's profile")
    parser.add_argument("-s", "--search", metavar="QUERY", help="search Hacker News")
    parser.add_argument(
        "-c", "--config", type=Path, metavar="FILE", help=f"config file (default: {config_path()})"
    )
    parser.add_argument(
        "--dump-config", action="store_true", help="print a fully commented default config"
    )
    parser.add_argument(
        "--no-state", action="store_true", help="don't read or save login and read history"
    )
    parser.add_argument("--log", type=Path, metavar="FILE", help="write debug logs to FILE")
    parser.add_argument("-V", "--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def resolve_start(args: argparse.Namespace) -> tuple[Feed, int | None, str | None, str | None]:
    """Turn the arguments into (feed, item, user, search). Raises ValueError."""
    feed, item, user = Feed.TOP, None, args.user
    target: str | None = args.target
    if target:
        if target.lower() in FEEDS:
            feed = FEEDS[target.lower()]
        elif (item := parse_item_reference(target)) is None:
            if "user?id=" in target:
                user = parse_user_reference(target)
            else:
                raise ValueError(f"not a feed, item id or HN URL: {target!r}")
    return feed, item, user, args.search


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.dump_config:
        print(dump_default_config(), end="")
        return 0
    try:
        feed, item, user, search = resolve_start(args)
    except ValueError as error:
        parser.error(str(error))
    if args.log:
        logging.basicConfig(
            filename=args.log,
            level=logging.DEBUG,
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )

    # Import late so --help and --dump-config start fast.
    from hnless.services import Services
    from hnless.ui.app import HackerNewsApp, Start

    config, warnings = load_config(args.config)
    services = Services.create(state_dir=None if args.no_state else state_dir())
    app = HackerNewsApp(services, config, start=Start(feed, item, user, search), warnings=warnings)
    app.run(mouse=config.mouse)
    return app.return_code or 0
