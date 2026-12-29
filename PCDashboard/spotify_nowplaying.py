import asyncio
import hashlib
import json
import os
import sys
import threading

from winsdk.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager,
)
from winsdk.windows.storage.streams import DataReader

ROOT = os.environ.get("PCDASHBOARD_ROOT", os.path.dirname(os.path.abspath(__file__)))
ARTWORK = os.path.join(ROOT, "album_art.jpg")
TEMP_ARTWORK = os.path.join(ROOT, "album_art.tmp")
ARTWORK_META = os.path.join(ROOT, "album_art.meta")
TEMP_META = os.path.join(ROOT, "album_art.meta.tmp")


def _atomic_write_bytes(path: str, temp_path: str, data: bytes | bytearray) -> None:
    with open(temp_path, "wb") as handle:
        handle.write(data)
    os.replace(temp_path, path)


def _atomic_write_text(path: str, temp_path: str, text: str) -> None:
    with open(temp_path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    os.replace(temp_path, path)


class SpotifyTracker:
    """Stateful GSMTC poller that keeps runtime and cache in memory."""

    def __init__(self) -> None:
        self._manager = None
        self._last_track_key: str | None = None
        self._last_art_hash: str | None = None
        self._last_art_exists = False
        self._load_disk_cache()

    def _load_disk_cache(self) -> None:
        try:
            with open(ARTWORK_META, "r", encoding="utf-8") as meta_file:
                self._last_track_key = meta_file.read()
        except OSError:
            self._last_track_key = None

        try:
            if os.path.isfile(ARTWORK):
                with open(ARTWORK, "rb") as image_file:
                    self._last_art_hash = hashlib.sha256(image_file.read()).hexdigest()
                self._last_art_exists = True
        except OSError:
            self._last_art_hash = None
            self._last_art_exists = False

    async def _get_manager(self):
        if self._manager is None:
            self._manager = await GlobalSystemMediaTransportControlsSessionManager.request_async()
        return self._manager

    async def poll(self) -> dict:
        result = {
            "title": "",
            "artist": "",
            "album": "",
            "status": "NO MUSIC",
            "available": False,
            "artwork": False,
            "artwork_updated": False,
        }

        try:
            manager = await self._get_manager()
            sessions = manager.get_sessions()
            spotify_session = None

            for session in sessions:
                app_id = session.source_app_user_model_id
                if app_id and "spotify" in app_id.lower():
                    spotify_session = session
                    break

            if spotify_session is None:
                return result

            properties = await spotify_session.try_get_media_properties_async()
            playback = spotify_session.get_playback_info()

            if properties is None:
                return result

            result["title"] = properties.title or "Unknown title"
            result["artist"] = properties.artist or "Unknown artist"
            result["album"] = properties.album_title or "Unknown album"
            result["status"] = playback.playback_status.name if playback else "UNKNOWN"
            result["available"] = True

            track_key = "|".join([result["title"], result["artist"], result["album"]])
            art_file_present = os.path.isfile(ARTWORK)

            # Fast path: track unchanged and artwork state matches memory cache.
            if track_key == self._last_track_key and (art_file_present or not self._last_art_exists):
                result["artwork"] = art_file_present
                return result

            # Track changed (or cached artwork file disappeared): inspect thumbnail.
            thumbnail = properties.thumbnail
            if thumbnail is None:
                if self._last_track_key != track_key:
                    self._last_track_key = track_key
                result["artwork"] = False
                return result

            stream = await thumbnail.open_read_async()
            reader = DataReader(stream.get_input_stream_at(0))
            try:
                size = stream.size
                await reader.load_async(size)
                data = bytearray(size)
                reader.read_bytes(data)
            finally:
                reader.close()
                stream.close()

            new_hash = hashlib.sha256(data).hexdigest()

            # Write artwork only when image bytes actually changed (or file missing).
            if (not art_file_present) or (new_hash != self._last_art_hash):
                _atomic_write_bytes(ARTWORK, TEMP_ARTWORK, data)
                self._last_art_hash = new_hash
                self._last_art_exists = True
                result["artwork_updated"] = True

            # Write metadata only when track identity actually changed.
            if track_key != self._last_track_key:
                _atomic_write_text(ARTWORK_META, TEMP_META, track_key)
                self._last_track_key = track_key

            result["artwork"] = True

        except Exception as error:
            # Force re-acquisition on next poll in case WinRT session manager invalidated.
            self._manager = None
            result["error"] = str(error)

        return result


def _configure_stdio() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    except Exception:
        pass


def _stdin_reader(loop: asyncio.AbstractEventLoop, cmd_queue: asyncio.Queue) -> None:
    try:
        for line in sys.stdin:
            loop.call_soon_threadsafe(cmd_queue.put_nowait, line.strip().lower())
    finally:
        loop.call_soon_threadsafe(cmd_queue.put_nowait, "quit")


async def run_serve() -> None:
    tracker = SpotifyTracker()
    loop = asyncio.get_running_loop()
    cmd_queue: asyncio.Queue[str] = asyncio.Queue()

    reader_thread = threading.Thread(target=_stdin_reader, args=(loop, cmd_queue), daemon=True)
    reader_thread.start()

    while True:
        cmd = await cmd_queue.get()
        if cmd in ("quit", "exit", "stop"):
            break
        data = await tracker.poll()
        sys.stdout.write(json.dumps(data, ensure_ascii=True) + "\n")
        sys.stdout.flush()


async def run_once() -> None:
    tracker = SpotifyTracker()
    data = await tracker.poll()
    sys.stdout.write(json.dumps(data, ensure_ascii=True) + "\n")
    sys.stdout.flush()


def main() -> None:
    _configure_stdio()
    if "--serve" in sys.argv[1:]:
        asyncio.run(run_serve())
    else:
        asyncio.run(run_once())


if __name__ == "__main__":
    main()
