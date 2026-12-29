"""Download session transcripts from psp.cz into <RAW_DIR>/<session>/.

Settings come from .env (see .env.example).

Usage:
    uv run -m snemovna.download 1    # only session 1
    uv run -m snemovna.download      # all sessions
"""

import os
import re
import sys
import time
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).parent.parent
DRAFT_MARK = "Neprošlo jazykovou korekturou"
DATE_MARK = 'class="date"'
ATTEMPTS = 3


class DownloadService:
    """Keeps a local copy of the psp.cz session transcripts."""

    def __init__(self, base_url: str, raw_dir: Path, pause_seconds: float) -> None:
        self.base_url = base_url
        self.raw_dir = raw_dir
        self.pause_seconds = pause_seconds

    @classmethod
    def from_env(cls) -> "DownloadService":
        """Create the service from environment variables."""
        return cls(
            base_url=os.environ["PSP_URL"],
            raw_dir=PROJECT_DIR / os.environ["RAW_DIR"],
            pause_seconds=float(os.environ["DOWNLOAD_PAUSE_SECONDS"]),
        )

    def list_sessions(self) -> list[str]:
        """Return the session numbers psp.cz offers, e.g. ["001", "002"]."""
        html = decode(self._fetch("index.htm"))
        return sorted(set(re.findall(r"(\d{3})schuz/index\.htm", html)))

    def download_session(self, session: str) -> int:
        """Download new and changed pages. Return how many transcript pages were fetched."""
        overview = decode(self._save(session, "index.htm"))
        listed_pages: set[str] = set()
        for day in sorted(set(re.findall(r'href="(\d+-\d+\.html)', overview))):
            day_html = decode(self._save(session, day))
            listed_pages.update(re.findall(r'href="(s\d+\.htm)', day_html))

        # Every page links to the next one, so we follow the links to the end.
        fetched = 0
        page: str | None = f"s{session}001.htm"
        while page:
            path = self.raw_dir / session / page
            html = decode(path.read_bytes()) if path.exists() else ""
            # The last page may have a new successor.
            if not is_final(html) or not next_page(html):
                html = decode(self._save(session, page))
                fetched += 1
            page = next_page(html)

        missing = [p for p in sorted(listed_pages) if not (self.raw_dir / session / p).exists()]
        if missing:
            raise RuntimeError(f"pages listed in the overview are missing: {missing}")
        return fetched

    def download_all(self) -> list[str]:
        """Download every session. Return the sessions that failed."""
        failed = []
        for session in self.list_sessions():
            try:
                print(f"{session}: {self.download_session(session)} pages downloaded", flush=True)
            except (OSError, RuntimeError) as error:
                print(f"{session}: FAILED, {error}", flush=True)
                failed.append(session)
        return failed

    def _save(self, session: str, name: str) -> bytes:
        """Download one file of a session, unchanged, and return its content."""
        content = self._fetch(f"{session}schuz/{name}")
        path = self.raw_dir / session / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return content

    def _fetch(self, path: str) -> bytes:
        """Download one file, with a pause before each attempt."""
        for attempt in range(1, ATTEMPTS + 1):
            time.sleep(self.pause_seconds * attempt)
            try:
                with urllib.request.urlopen(f"{self.base_url}/{path}", timeout=30) as response:
                    return response.read()
            except OSError:
                if attempt == ATTEMPTS:
                    raise
        raise AssertionError("unreachable")


def decode(content: bytes) -> str:
    return content.decode("windows-1250", errors="replace")


def is_published(html: str) -> bool:
    """During a session, some pages exist before their text. They have no date yet."""
    return DATE_MARK in html


def is_final(html: str) -> bool:
    return is_published(html) and DRAFT_MARK not in html


def next_page(html: str) -> str | None:
    """Return the file name behind the "Další" link, or None on the last page."""
    match = re.search(r'href="(s\d+\.htm)" class="next"', html)
    return match[1] if match else None


def main() -> None:
    load_dotenv(PROJECT_DIR / ".env")
    service = DownloadService.from_env()

    if len(sys.argv) > 1:
        session = sys.argv[1].zfill(3)
        print(f"{session}: {service.download_session(session)} pages downloaded")
    elif failed := service.download_all():
        sys.exit(f"Failed sessions: {', '.join(failed)}. Run again to retry.")


if __name__ == "__main__":
    main()
