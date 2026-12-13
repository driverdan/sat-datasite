"""Command-line entry point: ``sat-datasite web|ingest|ingest-health``."""

from __future__ import annotations

import argparse
import logging
import sys


def _cmd_web(args: argparse.Namespace) -> int:
    import uvicorn

    from .config import get_settings, validate_settings

    settings = get_settings()
    validate_settings(settings, role="web")
    uvicorn.run(
        "sat_datasite.web.app:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        proxy_headers=True,
    )
    return 0


def _cmd_ingest(args: argparse.Namespace) -> int:
    from .config import get_settings, validate_settings
    from .ingest import Ingestor

    settings = get_settings()
    validate_settings(settings, role="ingest")
    ingestor = Ingestor(settings)
    if args.once:
        ingestor.run_once()
    else:
        ingestor.run_forever()
    return 0


def _cmd_ingest_health(args: argparse.Namespace) -> int:
    from .config import get_settings
    from .ingest import ingest_health

    ok, message = ingest_health(get_settings())
    print(message)
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sat-datasite", description="Web viewer for GOES imagery decoded by SatDump."
    )
    parser.add_argument("--log-level", default="INFO", help="logging level (default INFO)")
    sub = parser.add_subparsers(dest="command", required=True)

    web = sub.add_parser("web", help="run the web server")
    web.set_defaults(func=_cmd_web)

    ingest = sub.add_parser("ingest", help="run the ingest worker")
    ingest.add_argument("--once", action="store_true", help="run passes until idle, then exit")
    ingest.set_defaults(func=_cmd_ingest)

    health = sub.add_parser("ingest-health", help="exit 0 if the ingest worker is healthy")
    health.set_defaults(func=_cmd_ingest_health)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    try:
        return args.func(args)
    except SystemExit:
        raise
    except Exception as exc:  # pragma: no cover - top-level guard
        from .config import ConfigError

        if isinstance(exc, ConfigError):
            print(f"configuration error: {exc}", file=sys.stderr)
            return 2
        raise


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
