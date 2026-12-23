"""HTTP and WebSocket clients for the Dakara server."""

import logging
from dataclasses import dataclass
from typing import Any

from dakara_base.http_client import HTTPClient, authenticated
from dakara_base.utils import truncate_message
from dakara_base.websocket_client import WebSocketClient

logger = logging.getLogger(__name__)


@dataclass
class HTTPClientDakara(HTTPClient):
    """HTTP client connected to the Dakara server.

    Example of use:

    >>> http_client = HTTPClientDakara(
    ...     {
    ...         "address": "www.example.com",
    ...         "port": 8080,
    ...         "login": "player",
    ...         "password": "pass"
    ...     },
    ...     endpoint_prefix="api/",
    ...     mute_raise=True,
    ... )
    >>> http_client.authenticate()  # doctest: +SKIP
    """

    @authenticated
    def post_player_error(self, playlist_entry_id: int, message: str) -> None:
        """Report an error to the server.

        Args:
            playlist_entry_id: ID of the playlist entry. Must not be `None`.
            message: Error message.

        Raises:
            AssertError: If `playlist_entry_id` is `None`.
        """
        assert playlist_entry_id is not None, "Entry with ID None is invalid"

        logger.debug(
            "Telling the server that playlist entry %i cannot be played",
            playlist_entry_id,
        )

        self.post(
            endpoint="playlist/player/errors/",
            data={
                "playlist_entry_id": playlist_entry_id,
                "error_message": truncate_message(message, 255),
            },
            message_on_error="Unable to send player error to server",
        )

    @authenticated
    def put_status_finished(self, playlist_entry_id: int) -> None:
        """Report that a playlist entry has finished.

        Args:
            playlist_entry_id: ID of the playlist entry. Must not be `None`.

        Raises:
            AssertError: If `playlist_entry_id` is `None`.
        """
        assert playlist_entry_id is not None, "Entry with ID None is invalid"

        logger.debug(
            "Telling the server that playlist entry %i is finished", playlist_entry_id
        )

        self.put(
            endpoint="playlist/player/status/",
            data={"event": "finished", "playlist_entry_id": playlist_entry_id},
            message_on_error="Unable to report that a playlist entry has finished",
        )

    @authenticated
    def put_status_started_transition(self, playlist_entry_id: int) -> None:
        """Report that the transition of a playlist entry has started.

        Args:
            playlist_entry_id: ID of the playlist entry. Must not be `None`.

        Raises:
            AssertError: If `playlist_entry_id` is `None`.
        """
        assert playlist_entry_id is not None, "Entry with ID None is invalid"

        logger.debug(
            "Telling the server that the transition screen of playlist entry %i "
            "has started",
            playlist_entry_id,
        )

        self.put(
            endpoint="playlist/player/status/",
            data={
                "event": "started_transition",
                "playlist_entry_id": playlist_entry_id,
            },
            message_on_error=(
                "Unable to report that the transition screen of a playlist "
                "entry has started"
            ),
        )

    @authenticated
    def put_status_started_song(self, playlist_entry_id: int) -> None:
        """Report that the song of a playlist entry has started.

        Args:
            playlist_entry_id: ID of the playlist entry. Must not be `None`.

        Raises:
            AssertError: If `playlist_entry_id` is `None`.
        """
        assert playlist_entry_id is not None, "Entry with ID None is invalid"

        logger.debug(
            "Telling the server that the song of playlist entry %i has started",
            playlist_entry_id,
        )

        self.put(
            endpoint="playlist/player/status/",
            data={"event": "started_song", "playlist_entry_id": playlist_entry_id},
            message_on_error=(
                "Unable to report that the song of a playlist entry has started"
            ),
        )

    @authenticated
    def put_status_started_error(self, playlist_entry_id: int) -> None:
        """Report that the error screen of a playlist entry has started.

        Args:
            playlist_entry_id: ID of the playlist entry. Must not be `None`.

        Raises:
            AssertError: If `playlist_entry_id` is `None`.
        """
        assert playlist_entry_id is not None, "Entry with ID None is invalid"

        logger.debug(
            "Telling the server that the error screen of playlist entry %i has "
            "started",
            playlist_entry_id,
        )

        self.put(
            endpoint="playlist/player/status/",
            data={
                "event": "started_error",
                "playlist_entry_id": playlist_entry_id,
            },
            message_on_error=(
                "Unable to report that the error screen of a playlist entry "
                "has started"
            ),
        )

    @authenticated
    def put_status_could_not_play(self, playlist_entry_id: int) -> None:
        """Report that a playlist entry could not play.

        Args:
            playlist_entry_id: ID of the playlist entry. Must not be `None`.

        Raises:
            AssertError: If `playlist_entry_id` is `None`.
        """
        assert playlist_entry_id is not None, "Entry with ID None is invalid"

        logger.debug(
            "Telling the server that the playlist entry %i could not play",
            playlist_entry_id,
        )

        self.put(
            endpoint="playlist/player/status/",
            data={"event": "could_not_play", "playlist_entry_id": playlist_entry_id},
            message_on_error="Unable to report that playlist entry could not play",
        )

    @authenticated
    def put_status_paused(self, playlist_entry_id: int, timing: int) -> None:
        """Report that the player is paused.

        Args:
            playlist_entry_id: ID of the playlist entry. Must not be `None`.
            timing: Progress of the player in seconds.

        Raises:
            AssertError: If `playlist_entry_id` is `None`.
        """
        assert playlist_entry_id is not None, "Entry with ID None is invalid"

        logger.debug("Telling the server that the player is paused")

        self.put(
            endpoint="playlist/player/status/",
            data={
                "event": "paused",
                "playlist_entry_id": playlist_entry_id,
                "timing": timing,
            },
            message_on_error="Unable to report that the player is paused",
        )

    @authenticated
    def put_status_resumed(self, playlist_entry_id: int, timing: int) -> None:
        """Report that the player resumed playing.

        Args:
            playlist_entry_id: ID of the playlist entry. Must not be `None`.
            timing: Progress of the player in seconds.

        Raises:
            AssertError: If `playlist_entry_id` is `None`.
        """
        assert playlist_entry_id is not None, "Entry with ID None is invalid"

        logger.debug("Telling the server that the player resumed playing")

        self.put(
            endpoint="playlist/player/status/",
            data={
                "event": "resumed",
                "playlist_entry_id": playlist_entry_id,
                "timing": timing,
            },
            message_on_error="Unable to report that the player resumed playing",
        )

    @authenticated
    def put_status_update_timing(self, playlist_entry_id: int, timing: int) -> None:
        """Report that the player updated its timing.

        Args:
            playlist_entry_id: ID of the playlist entry. Must not be `None`.
            timing: Progress of the player in seconds.

        Raises:
            AssertError: If `playlist_entry_id` is `None`.
        """
        assert playlist_entry_id is not None, "Entry with ID None is invalid"

        logger.debug("Telling the server that the player updated its timing")

        self.put(
            endpoint="playlist/player/status/",
            data={
                "event": "updated_timing",
                "playlist_entry_id": playlist_entry_id,
                "timing": timing,
            },
            message_on_error="Unable to report that the player updated its timing",
        )


@dataclass
class WebSocketClientDakara(WebSocketClient):
    """WebSocket client connected to the Dakara server.

    Example of use; first we create a HTTP client:

    >>> config = {
    ...     "address": "www.example.com",
    ...     "port": 8080,
    ...     "login": "player",
    ...     "password": "pass"
    ... }
    >>> http_client = HTTPClientDakara(
    ...     config,
    ...     endpoint_prefix="api/",
    ... )

    We use it to authenticate and get a token:

    >>> http_client.authenticate()  # doctest: +SKIP
    >>> header = http_client.get_token_header()  # doctest: +SKIP

    We use this token to create a WebSocket client:

    >>> from threading import Event
    >>> from queue import Queue
    >>> stop = Event()
    >>> errors = Queue()
    >>> ws_client = WebSocketClientDakara(
    ...     stop,
    ...     errors,
    ...     config,
    ...     endpoint="ws/playlist",
    ...     header=header
    ... )  # doctest: +SKIP
    >>> ws_client.run()  # doctest: +SKIP
    """

    def set_default_callbacks(self) -> None:
        """Set all the default callbacks."""
        self.set_callback("idle", lambda: None)
        self.set_callback("playlist_entry", lambda playlist_entry: None)
        self.set_callback("command", lambda command: None)
        self.set_callback("connection_lost", lambda: None)

    def on_connected(self) -> None:
        """Callback when the connection is open."""
        self.send_ready()

    def on_connection_lost(self) -> None:
        """Callback when the connection is lost."""
        self.callbacks["connection_lost"]()

    def receive_idle(self, content: dict[str, Any]) -> None:
        """Receive idle order.

        Args:
            content: Dictionary of the event
        """
        logger.debug("Received idle order")
        self.callbacks["idle"]()

    def receive_playlist_entry(self, content: dict[str, str | int]) -> None:
        """Receive new playlist entry.

        Args:
            content: Dictionary of the event
        """
        logger.debug("Received new playlist entry %i order", content["id"])
        self.callbacks["playlist_entry"](content)

    def receive_command(self, content: dict[str, str]) -> None:
        """Receive a command.

        Args:
            content: Dictionary of the event
        """
        command = content["command"]
        logger.debug("Received command %s order", command)
        self.callbacks["command"](command)

    def send_ready(self) -> None:
        """Tell the server that the player is ready."""
        logger.debug("Telling the server that the player is ready")
        self.send("ready")
