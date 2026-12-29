
import asyncio
import json
import os

from winsdk.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager
)

ROOT = os.environ.get("PCDASHBOARD_ROOT", os.path.dirname(os.path.abspath(__file__)))
ARTWORK = os.path.join(ROOT, "album_art.jpg")
TEMP_ARTWORK = os.path.join(ROOT, "album_art.tmp")
ARTWORK_META = os.path.join(ROOT, "album_art.meta")

async def get_spotify():

    result = {
        "title": "",
        "artist": "",
        "album": "",
        "status": "NO MUSIC",
        "available": False,
        "artwork": False,
        "artwork_updated": False
    }

    try:
        manager = await (
            GlobalSystemMediaTransportControlsSessionManager
            .request_async()
        )

        sessions = manager.get_sessions()
        spotify_session = None

        for session in sessions:
            app_id = session.source_app_user_model_id

            if "spotify" in app_id.lower():
                spotify_session = session
                break

        if spotify_session is None:
            return result

        properties = await (
            spotify_session.try_get_media_properties_async()
        )

        playback = spotify_session.get_playback_info()

        result["title"] = properties.title or "Unknown title"
        result["artist"] = properties.artist or "Unknown artist"
        result["album"] = properties.album_title or "Unknown album"
        result["status"] = playback.playback_status.name
        result["available"] = True

        # Only fetch and write artwork when the track identity changes.
        # This prevents rewriting the same album image every polling cycle.
        track_key = "|".join([
            result["title"], result["artist"], result["album"]
        ])
        previous_key = ""
        try:
            with open(ARTWORK_META, "r", encoding="utf-8") as meta_file:
                previous_key = meta_file.read()
        except OSError:
            pass

        if os.path.isfile(ARTWORK) and previous_key == track_key:
            result["artwork"] = True
        else:
            thumbnail = properties.thumbnail
            if thumbnail:
                stream = await thumbnail.open_read_async()
                from winsdk.windows.storage.streams import DataReader
                reader = DataReader(stream.get_input_stream_at(0))
                await reader.load_async(stream.size)
                data = bytearray(stream.size)
                reader.read_bytes(data)
                reader.close()
                stream.close()

                # Avoid an SSD write if the downloaded bytes match the existing image.
                existing = b""
                try:
                    with open(ARTWORK, "rb") as image_file:
                        existing = image_file.read()
                except OSError:
                    pass

                if data != existing:
                    with open(TEMP_ARTWORK, "wb") as image_file:
                        image_file.write(data)
                    os.replace(TEMP_ARTWORK, ARTWORK)
                    result["artwork_updated"] = True

                with open(ARTWORK_META, "w", encoding="utf-8") as meta_file:
                    meta_file.write(track_key)
                result["artwork"] = True

    except Exception as error:
        result["error"] = str(error)

    return result


async def main():
    data = await get_spotify()
    print(json.dumps(data, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
