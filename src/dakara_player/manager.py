"""Manage the player."""

import logging
from dataclasses import dataclass

from dakara_player.font import FontLoader
from dakara_player.media_player.base import MediaPlayer
from dakara_player.server_types import PlaylistEntryType
from dakara_player.web_client import HTTPClientDakara, WebSocketClientDakara

logger = logging.getLogger("dakara_manager")


@dataclass
class DakaraManager:
    """Manager for the Dakara player.

    This object is a high-level manager for the Dakara player. It controls the
    different elements of the project with simple commands.
    """

    font_loader: FontLoader
    """Object for font installation/deinstallation."""

    media_player: MediaPlayer
    """Interface to the media player."""

    client_http: HTTPClientDakara
    """Client for the Dakara server for the HTTP protocol."""

    client_websocket: WebSocketClientDakara
    """Client for the Dakara server for the Websocket protocol."""

    def __post_init__(self) -> None:
        # set player callbacks
        self.media_player.set_callback(
            "started_transition", self.handle_started_transition
        )
        self.media_player.set_callback("started_song", self.handle_started_song)
        self.media_player.set_callback("started_error", self.handle_started_error)
        self.media_player.set_callback("could_not_play", self.handle_could_not_play)
        self.media_player.set_callback("finished", self.handle_finished)
        self.media_player.set_callback("paused", self.handle_paused)
        self.media_player.set_callback("resumed", self.handle_resumed)
        self.media_player.set_callback("error", self.handle_error)
        self.media_player.set_callback("updated_timing", self.handle_updated_timing)

        # set dakara server websocket callbacks
        self.client_websocket.set_callback("idle", self.play_idle_screen)
        self.client_websocket.set_callback("playlist_entry", self.play_playlist_entry)
        self.client_websocket.set_callback("command", self.do_command)
        self.client_websocket.set_callback("connection_lost", self.play_idle_screen)

    def handle_error(self, playlist_entry_id: int, message: str) -> None:
        """Callback when a media player error occurs.

        Args:
            playlist_entry_id: Playlist entry ID.
            message: Text describing the error.
        """
        self.client_http.post_player_error(playlist_entry_id, message)

    def handle_finished(self, playlist_entry_id: int) -> None:
        """Callback when a playlist entry finishes.

        Args:
            playlist_entry_id: Playlist entry ID.
        """
        self.client_http.put_status_finished(playlist_entry_id)

    def handle_started_transition(self, playlist_entry_id: int) -> None:
        """Callback when the transition screen of a playlist entry starts.

        Args:
            playlist_entry_id: Playlist entry ID.
        """
        self.client_http.put_status_started_transition(playlist_entry_id)

    def handle_started_song(self, playlist_entry_id: int) -> None:
        """Callback when the song of a playlist entry starts.

        Args:
            playlist_entry_id: Playlist entry ID.
        """
        self.client_http.put_status_started_song(playlist_entry_id)

    def handle_started_error(self, playlist_entry_id: int) -> None:
        """Callback when the error screen of a playlist entry starts.

        Args:
            playlist_entry_id: Playlist entry ID.
            message: Text describing the error.
        """
        self.client_http.put_status_started_error(playlist_entry_id)

    def handle_could_not_play(self, playlist_entry_id: int) -> None:
        """Callback when a playlist entry could not play.

        Args:
            playlist_entry_id: Playlist entry ID.
        """
        self.client_http.put_status_could_not_play(playlist_entry_id)

    def handle_paused(self, playlist_entry_id: int, timing: int) -> None:
        """Callback when the player is paused.

        Args:
            playlist_entry_id: Playlist entry ID.
            timing: Position of the player in seconds.
        """
        self.client_http.put_status_paused(playlist_entry_id, timing)

    def handle_resumed(self, playlist_entry_id: int, timing: int) -> None:
        """Callback when the player resumed playing.

        Args:
            playlist_entry_id: Playlist entry ID.
            timing: Position of the player in seconds.
        """
        self.client_http.put_status_resumed(playlist_entry_id, timing)

    def handle_updated_timing(self, playlist_entry_id: int, timing: int) -> None:
        """Callback when the player updated its timing.

        Args:
            playlist_entry_id: Playlist entry ID.
            timing: Position of the player in seconds.
        """
        self.client_http.put_status_update_timing(playlist_entry_id, timing)

    def play_playlist_entry(self, playlist_entry: PlaylistEntryType) -> None:
        """Play the requested playlist entry.

        Args:
            playlist_entry: Dictionary of the playlist entry.
        """
        self.media_player.set_playlist_entry(playlist_entry)

    def play_idle_screen(self) -> None:
        """Play the idle screen."""
        # skip currently playing file if any
        self.media_player.skip(no_callback=True)

        self.media_player.play("idle")

    def do_command(self, command: str) -> None:
        """Execute a player command.

        Args:
            command: Name of the command to execute.

        Raises:
            AssertError: If the command is not known.
        """
        assert command in (
            "pause",
            "resume",
            "restart",
            "skip",
            "rewind",
            "fast_forward",
        ), "Unknown command requested: '{}'".format(command)

        getattr(self.media_player, command)()
