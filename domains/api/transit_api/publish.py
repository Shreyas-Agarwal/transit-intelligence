"""Writes the public site's data set (ADR 0020): chosen API responses, as files.

The app is asked in-process and each body is written as received, so nothing the
routes do is repeated here.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import gzip
import hashlib
import json
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlencode

from pydantic import BaseModel, ConfigDict, ValidationError
from starlette.types import Message, Scope

from .main import app

FORMAT = 2
MAX_MB = 70.0


class PublishError(Exception):
    """Something that stops the export, worded for the operator."""


class Pair(BaseModel):
    model_config = ConfigDict(extra="forbid")

    old: dt.date
    new: dt.date
    # Left out, the newest publication covering the date is read, as in the API.
    old_timetable: str | None = None
    new_timetable: str | None = None
    # Shown beside the pair on the site.
    label: str | None = None

    def query(self) -> dict[str, str]:
        return self.model_dump(mode="json", exclude_none=True, exclude={"label"})

    def path(self, city: str) -> str:
        def side(date: dt.date, timetable: str | None) -> str:
            return f"{date}@{timetable}" if timetable else f"{date}"

        old = side(self.old, self.old_timetable)
        return f"{city}/compare/{old}__{side(self.new, self.new_timetable)}.json"


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # City ids, as `/api/cities` lists them. The first is the site's default. Each city has the
    # same dates and pairs, which every one of them must have a view of.
    cities: list[str]
    dates: list[dt.date]
    pairs: list[Pair]
    # Shown beside a date on the site.
    labels: dict[dt.date, str] = {}


def request(path: str, params: dict[str, str] | None = None) -> bytes:
    """The body the API answers a GET with, uncompressed."""
    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": urlencode(params or {}).encode(),
        "headers": [],
        "server": ("publish", 80),
        "client": ("publish", 0),
    }
    status = 0
    body = bytearray()

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]
        elif message["type"] == "http.response.body":
            body.extend(message.get("body", b""))

    asyncio.run(app(scope, receive, send))
    if status != 200:
        asked = f"{path}?{urlencode(params or {})}"
        raise PublishError(f"{asked} answered {status}: {body.decode(errors='replace')}")
    return bytes(body)


def _compact(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def build(config: Config) -> dict[str, bytes]:
    """Every file of the data set, by its path under the output directory."""
    if len(set(config.cities)) != len(config.cities) or not config.cities:
        raise PublishError("Cities must be listed once each, and there must be one")
    dates = {str(date) for date in config.dates}
    labels = {str(date): label for date, label in config.labels.items()}
    if unlisted := sorted(labels.keys() - dates):
        raise PublishError(f"Labels for dates that are not listed: {', '.join(unlisted)}")

    files: dict[str, bytes] = {}
    cities = []
    for city in config.cities:
        for date in sorted(set(config.dates)):
            files[f"{city}/run/{date}.json"] = request(
                "/api/vehicles", {"city": city, "date": str(date)}
            )
        # In the configured order: the site opens on the first pair.
        for pair in config.pairs:
            if pair.path(city) in files:
                raise PublishError(f"A pair is listed twice: {pair.path(city)}")
            files[pair.path(city)] = request("/api/compare", {"city": city, **pair.query()})
        cities.append(
            {
                "id": city,
                "dates": sorted(dates),
                "labels": labels,
                "pairs": [
                    {**pair.model_dump(mode="json", exclude_none=True), "file": pair.path(city)}
                    for pair in config.pairs
                ],
            }
        )

    listed = {
        path: {"bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}
        for path, body in files.items()
    }
    files["index.json"] = _compact(
        {
            "format": FORMAT,
            "cities": cities,
            "timetables": json.loads(request("/api/timetables")),
            "files": listed,
            "hash": hashlib.sha256(_compact(listed)).hexdigest(),
        }
    )
    return files


def size_table(files: dict[str, bytes]) -> str:
    rows = [(path, len(body), len(gzip.compress(body))) for path, body in files.items()]
    rows.append(("total", sum(r[1] for r in rows), sum(r[2] for r in rows)))
    width = max(len(path) for path, _, _ in rows)
    lines = [f"{'file':{width}}  {'bytes':>12}  {'gzipped':>12}"]
    lines += [f"{path:{width}}  {raw:>12,}  {packed:>12,}" for path, raw, packed in rows]
    return "\n".join(lines)


def _earlier_folders(out: Path) -> set[str]:
    """The folders an earlier export wrote: its cities, or the `run` and `compare` of format 1."""
    try:
        index = json.loads((out / "index.json").read_bytes())
        return {city["id"] for city in index["cities"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {"run", "compare"}


def write(files: dict[str, bytes], out: Path) -> None:
    """Replaces what an earlier export left, and nothing else."""
    if out.is_dir() and any(out.iterdir()) and not (out / "index.json").is_file():
        raise PublishError(f"{out} holds something other than an export; not touching it")
    now = {path.split("/")[0] for path in files if "/" in path}
    for folder in _earlier_folders(out) | now:
        shutil.rmtree(out / folder, ignore_errors=True)
    for path, body in files.items():
        target = out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export the public site's data set (ADR 0020).")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-mb", type=float, default=MAX_MB, help="raw size limit, in 10^6 B")
    args = parser.parse_args(argv)

    try:
        files = build(Config.model_validate_json(args.config.read_text()))
        print(size_table(files))
        total = sum(len(body) for body in files.values())
        if total > args.max_mb * 1e6:
            raise PublishError(
                f"{total / 1e6:.1f} MB is over the {args.max_mb:g} MB limit; nothing written"
            )
        write(files, args.out)
    except (OSError, ValidationError, PublishError) as error:
        print(f"publish: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
