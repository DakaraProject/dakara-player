"""mpv media player."""

import logging
import re
from abc import ABC
from dataclasses import dataclass, field
from pathlib import Path
from pprint import pformat
from typing import Any, Type

import python_mpv_jsonipc as mpv
from dakara_base.config import Config
from dakara_base.exceptions import DakaraError
from dakara_base.safe_workers import safe
from packaging.version import Version, parse

from dakara_player.media_player.base import (
    InvalidStateError,
    MediaPlayer,
    MediaPlayerItemIdle,
    MediaPlayerItemSong,
    MediaPlayerItemTransition,
    VersionNotFoundError,
    on_playing_this,
)
from dakara_player.mpv.check import is_mpv_available

SUBTITLE_EXTENSIONS = [
    ".ass",
    ".ssa",
]
"""Known common extensions."""

MPV_ERROR_LEVELS = {
    "fatal": logging.CRITICAL,
    "error": logging.ERROR,
    "warn": logging.WARNING,
    "info": logging.INFO,
    "debug": logging.DEBUG,
}
"""Mapping of error levels."""

logger = logging.getLogger(__name__)
mpv_logger = logging.getLogger("mpv")


@dataclass(kw_only=True)
class MediaPlayerMpv(MediaPlayer, ABC):
    """Abstract class to manipulate mpv.

    This class contains the minimum static methods to detect mpv availability
    and installed version. It can be used to instanciate the correct version
    with the static method `from_version`.
    """

    player_name = "mpv"

    @staticmethod
    def is_available() -> bool:
        """Indicate if mpv is available.

        Returns:
            bool: `True` if mpv is useable.
        """
        return is_mpv_available()

    @staticmethod
    def get_version() -> Version:
        """Get media player version.

        mpv versions are in the form "vMAJOR.MINOR.PATCH" for releases, older
        versions (<0.37) do not include a 'v' before the version, post releases
        are detected as any valid base version followed by "+BUILD" or "-BUILD"
        where BUILD is whatever build information was included in the string.

        Returns:
            packaging.version.Version: Parsed version of mpv.

        Raises:
            VersionNotFoundError: If unable to parse version.
        """
        player = mpv.MPV()
        match = re.search(
            r"mpv v?(\d+\.\d+\.\d+)([+-]\w+)?",
            player.mpv_version,
        )
        player.terminate()

        if match:
            if match.group(2):
                return parse(match.group(1) + "-post")

            return parse(match.group(1))

        raise VersionNotFoundError("Unable to get mpv version")

    @staticmethod
    def get_class_from_version(version: Version) -> "Type[MediaPlayerMpv]":
        """Get the mpv media player class according to installed version.

        Args:
            version (packaging.version.Version): Arbitrary mpv version to use.

        Returns:
            MediaPlayerMpv: Will return the class adapted to the version of mpv:

                - `MediaPlayerMpvPost0340` if mpv newer than 0.34.0;
                - `MediaPlayerMpvPost0330` if mpv newer than 0.33.0;
                - `MediaPlayerMpvOld` as default.

        Raises:
            MpvTooOldError: if MPV version is lower than 0.28.0
        """
        if version >= Version("0.34.0"):
            logger.debug("Using post 0.34.0 API of mpv")
            return MediaPlayerMpvPost0340

        if version >= Version("0.33.0"):
            logger.debug("Using post 0.33.0 API of mpv")
            return MediaPlayerMpvPost0330

        if version < Version("0.28.0"):
            raise MpvTooOldError(
                f"MPV is too old ({version=}, version 0.28.0 and higher supported)"
            )

        logger.debug("Using old API of mpv")
        return MediaPlayerMpvOld

    @staticmethod
    def from_version(*args, **kwargs) -> "MediaPlayerMpv":
        """Instanciate the right mpv media player class.

        Returns:
            MediaPlayer: Instance of the mpv media player for the correct
            version of mpv.
        """
        try:
            config = kwargs.get("config") or args[2]
            version = Version(config["mpv"]["force_version"])

        except (KeyError, IndexError):
            version = MediaPlayerMpv.get_version()

        return MediaPlayerMpv.get_class_from_version(version)(*args, **kwargs)


@dataclass(kw_only=True)
class MediaPlayerMpvOld(MediaPlayerMpv):
    """Class to manipulate old mpv versions (< 0.33.0).

    The class can be used as a context manager that closes mpv
    automatically on exit.

    Any exception in callbacks make the application to crash.

    Args:
        stop (threading.Event): Stop event that notify to stop the entire
            program when set.
        errors (queue.Queue): Error queue to communicate the exception to the
            main thread.
        config (dict): Dictionary of configuration.
        tempdir (pathlib.Path): Path of the temporary directory.

    Attributes:
        stop (threading.Event): Stop event that notify to stop the entire
            program when set.
        errors (queue.Queue): Error queue to communicate the exception to the
            main thread.
        player_name (str): Name of mpv.
        fullscreen (bool): If `True`, mpv will be fullscreen.
        kara_folder_path (pathlib.Path): Path to the karaoke folder.
        playlist_entry (dict): Playlist entyr object.
        callbacks (dict): High level callbacks associated with the media
            player.
        warn_long_exit (bool): If `True`, display a warning message if the media
            player takes too long to stop.
        durations (dict of int): Duration of the different screens in seconds.
        text_paths (dict of pathlib.Path): Path of the different text screens.
        text_generator (dakara_player.text_generator.TextGenerator): Text
            generator instance.
        background_loader
        (dakara_player.background_loader.BackgroundLoader): Background
            loader instance.
        player (mpv.MPV): Instance of mpv.
        player_data (dict): Extra data of the player.
    """

    player: mpv.MPV = field(init=False)
    player_data: dict[str, Any] = field(init=False, default_factory=dict)

    def init_player(self, config: Config | dict, tempdir: Path) -> None:
        """Initialize the objects of mpv.

        Actions performed in this method should not have any side effects
        (query file system, etc.).

        Args:
            config (dict): Dictionary of configuration.
            tempdir (pathlib.Path): Path of the temporary directory.
        """
        # set mpv player options and logging
        loglevel = config.get("loglevel", "info")
        self.player = mpv.MPV(log_handler=self.handle_log_messages, loglevel=loglevel)
        self.set_player_from_dict(config.get("mpv"))

        # player objects
        self.player_data["skip"] = False

    def load_player(self) -> None:
        """Perform actions with side effects for mpv initialization."""
        # set mpv callbacks
        self.set_mpv_default_callbacks()

        # set mpv fullscreen
        self.player.fullscreen = self.fullscreen

        # log mpv version
        logger.info("mpv %s", self.get_version_str())

        # set mpv as a single non-interactive window
        self.player.force_window = "immediate"
        self.player.input_default_bindings = False
        self.player.osc = False
        self.player.osd_level = 0

        # set window title
        self.player.title = "Dakara player mpv"

        # handle image transitions as videos
        self.player.demuxer_lavf_o = "loop=1"
        # used for idle/transitions screens
        self.player.image_display_duration = "inf"

    @on_playing_this(["song"], default_return=0)
    def get_timing(self) -> int:
        """Get mpv timing.

        Returns:
            int: Current song timing in seconds if a song is playing, or 0 when
                idle or during transition screen.
        """
        timing = self.player.time_pos or 0

        return int(timing)

    def set_mpv_default_callbacks(self) -> None:
        """Set mpv default callbacks."""
        self.player.bind_event("end-file", self.handle_end_file)
        self.player.bind_event("start-file", self.handle_start_file)
        self.player.bind_event("pause", self.handle_pause)
        self.player.bind_event("unpause", self.handle_unpause)

    def is_playing(self) -> bool:
        """Query if mpv is playing something.

        Returns:
            bool: `True` if mpv is playing something.

        Raises:
            AssertError: If too many intries are present in the mpv internal
                playlist.
        """
        # query if the player is currently playing
        if self.is_paused():
            return False

        playlist = self.player.playlist

        if len(playlist) == 0:
            return False

        assert len(playlist) == 1, "Too many entries in mpv internal playlist"

        media = playlist[0]
        return media.get("playing", False)

    def is_paused(self) -> bool:
        """Query if mpv is paused.

        Returns:
            bool: `True` if mpv is paused.
        """
        return self.player.pause

    def is_playing_this(self, what: str) -> bool:
        """Query if mpv is playing the requested media type.

        It is pretty difficult to get what mpv is/was playing, as it does not
        have a media object, but only a path to the current media file (that
        disappears when the said file ends), and a playlist that contains the
        path of the latest media file (that disappears when another file is set
        to play). We can only rely on the playlist path, and this is pretty
        weak. I don't have any better solution for now.

        Args:
            what (str): Tell if mpv current track is of the requested type, but
                not if it is actually playing it (it can be in pause).

        Returns:
            bool: `True` if mpv is playing the requested type.

        Raises:
            AssertError: If too many entries are present in the mpv internal
                playlist.
        """
        playlist = self.player.playlist

        if len(playlist) == 0:
            return False

        assert len(playlist) == 1, "Too many entries in mpv internal playlist"

        media_raw = playlist[0].get("filename")

        if media_raw is None:
            return False

        media_path = Path(media_raw)

        if what == "idle":
            assert self.idle_item is not None
            return media_path == self.idle_item.path

        # if no playlist entry is set
        if self.entry is None or not self.entry.is_loaded():
            return False

        return media_path == self.entry.items[what].path

    def set_player_from_dict(
        self, data: dict[str, str | list[str] | int] | None
    ) -> None:
        """Set player attributes from a dictionary.

        Args:
            data (dict): Attributes to pass. If `play` is among them, then it
                is passed as an argument to the `play` method instead.
        """
        logger.debug("Setting player with\n%s", pformat(data, width=1, indent=1))

        if not data:
            return

        # call the play method if `play` is in data dictionary
        if play_data := data.pop("play", None):
            assert type(play_data) is str
            self.player.play(play_data)

        # set other values
        for key, value in data.items():
            try:
                setattr(self.player, key, value)

            except mpv.MPVError as error:
                logger.error(
                    "Unable to set mpv player key '%s' to value '%s': %s",
                    key,
                    value,
                    error,
                )
                continue

    def play(self, what: str) -> None:
        """Request mpv to play something.

        Args:
            what (str): What media to play.

        Raises:
            ValueError: If the action to play is unknown.
        """
        # reset player
        self.player.sub_files = []
        self.player.audio_files = []
        self.player.audio = "auto"
        self.player.pause = False
        self.player.end = "none"

        data: dict[str, str | list[str] | int]
        if what == "idle":
            # if already idle, do nothing
            if self.is_playing_this("idle"):
                return

            assert self.idle_item is not None
            data = get_idle_data(self.idle_item)  # type: ignore

        elif what == "transition":
            assert self.entry is not None
            item = self.entry.items["transition"]
            assert type(item) is MediaPlayerItemTransition
            data = get_transition_data(item)  # type: ignore

        elif what == "song":
            assert self.entry is not None
            item = self.entry.items["song"]
            assert type(item) is MediaPlayerItemSong
            data = get_song_data(item)

        else:
            raise ValueError("Unexpected action to play: {}".format(what))

        self.set_player_from_dict(data)

    @on_playing_this(["transition", "song"])
    def pause(self) -> None:
        """Request mpv to pause or unpause.

        Can only work on transition screens or songs. Pausing should have no
        effect if mpv is already paused.
        """
        if self.is_paused():
            logger.debug("Player already in pause")
            return

        logger.info("Setting pause")
        self.player.pause = True

    @on_playing_this(["transition", "song"])
    def resume(self) -> None:
        """Request mpv to resume playing.

        Can only work on transition screens or songs. Resuming should have no
        effect if mpv is already playing.
        """
        if not self.is_paused():
            logger.debug("Player already playing")
            return

        logger.info("Resuming play")
        self.player.pause = False

    @on_playing_this(["song"])
    def restart(self) -> None:
        """Request to restart the current media.

        Can only work on songs.
        """
        logger.info("Restarting media")
        self.player.time_pos = 0
        assert self.entry is not None
        self.callbacks["updated_timing"](self.entry.id, self.get_timing())

    @on_playing_this(["transition", "song"])
    def skip(self, no_callback: bool = False) -> None:
        """Request to skip the current media.

        Can only work on transition screens or songs. mpv should
        continue playing, but media has to be considered already finished.

        Args:
            no_callback (bool): If `True`, no callback to signal the song has
                finished will be executed.
        """
        assert self.entry is not None
        logger.info("Skipping '%s'", self.entry.title)
        self.player_data["skip"] = True
        if not no_callback:
            self.callbacks["finished"](self.entry.id)

        self.clear_playlist_entry()

    @on_playing_this(["song"])
    def rewind(self) -> None:
        """Request to rewind a few seconds the media.

        Can only work on songs. It cannot rewind before the beginning of the
        media. In that case, restart the song.
        """
        assert self.player.time_pos is not None
        timing = self.player.time_pos - self.durations["rewind_fast_forward"]

        if timing < 0:
            self.restart()
            return

        logger.info("Rewinding media")
        self.player.time_pos = timing
        assert self.entry is not None
        self.callbacks["updated_timing"](self.entry.id, self.get_timing())

    @on_playing_this(["song"])
    def fast_forward(self) -> None:
        """Request to fast forward a few seconds the media.

        Can only work on songs. It cannot advance passed the end of the media.
        In that case, skip the song.
        """
        assert self.player.time_pos is not None
        timing = self.player.time_pos + self.durations["rewind_fast_forward"]

        if timing > self.player.duration:
            self.skip()
            return

        logger.info("Fast forwarding media")
        self.player.time_pos = timing
        assert self.entry is not None
        self.callbacks["updated_timing"](self.entry.id, self.get_timing())

    def stop_player(self) -> None:
        """Request to stop mpv."""
        logger.info("Stopping player")
        self.player.terminate()
        logger.debug("Stopped player")

    def set_playlist_entry_player(self, playlist_entry: dict) -> None:
        """Prepare player for new playlist entry.

        Args:
            playlist_entry (dict): Playlist entry object.
        """
        # if the player is playing the idle screen, mark to skip it
        if self.is_playing_this("idle"):
            self.player_data["skip"] = True

    @safe
    def handle_end_file(self, event: dict) -> None:
        """Callback called when a media ends.

        This happens when:
            - A transition screen ends, leading to playing the actual song;
            - A song ends normally, leading to calling the callback
                `callbacks["finished"]`;
            - A song ends because it has been skipped, this case is ignored.

        Args:
            event (dict): Mpv event.

        Raises:
            InvalidStateError: If the context of call of this callback is
                unexpected.
        """
        logger.debug("File end callback called")

        # only handle when a file naturally ends (i.e. is not skipped)
        # i know this strategy is risky but it is the only way for this version
        # of mpv
        if self.player_data["skip"]:
            self.player_data["skip"] = False
            logger.debug("File has been skipped")

            return

        # the transition screen has finished, request to play the song itself
        if self.is_playing_this("transition"):
            assert self.entry is not None
            logger.debug("Finished playing transition for '%s'", self.entry.title)
            self.play("song")

            return

        # the song has finished, so clean memory and call the according callback
        if self.is_playing_this("song"):
            assert self.entry is not None
            playlist_entry_id = self.entry.id
            self.clear_playlist_entry()
            self.callbacks["finished"](playlist_entry_id)

            return

        # if no state can be determined, raise an error
        raise InvalidStateError("End file on an undeterminated state")

    @safe
    def handle_log_messages(self, loglevel: str, component: str, message: str) -> None:
        """Callback called when a log message occurs.

        Direct the message to the logger for Dakara Player. If the level is
        "fatal" or higher, call the callback `callbacks["error"]` and skip the
        media.

        Args:
            loglevel (str): Level of the log message.
            component (str): Component of mpv that generated the message.
            message (str): Actual log message.
        """
        logger.debug("Log message callback called")
        intlevel = MPV_ERROR_LEVELS.get(loglevel, logging.NOTSET)

        # use a proper logger for mpv logs
        mpv_logger.log(intlevel, "%s: %s", component, message)

        # handle all errors here
        if intlevel == logging.CRITICAL:
            if self.is_playing_this("song"):
                assert self.entry is not None
                logger.error("Unable to play '%s'", self.player.path)
                self.callbacks["error"](
                    self.entry.id,
                    "Unable to play current song: {}".format(message),
                )
                self.skip()

    @safe
    def handle_start_file(self, event: dict) -> None:
        """Callback called when a media starts.

        This happens when:
            - A transition screen starts;
            - A song starts;
            - A idle screen starts.

        Args:
            event (dict): Mpv event.

        Raises:
            InvalidStateError: If the context of call of this callback is
                unexpected.
        """
        logger.debug("Start file callback called")

        # the transition screen starts to play
        if self.is_playing_this("transition"):
            assert self.entry is not None
            self.callbacks["started_transition"](self.entry.id)
            logger.info("Playing transition screen for '%s'", self.entry.title)

            return

        # the song starts to play
        if self.is_playing_this("song"):
            assert self.entry is not None
            self.callbacks["started_song"](self.entry.id)
            logger.info(
                "Now playing '%s' (%s)",
                self.entry.title,
                self.player.path,  # print what the player is currently playing
            )

            return

        # the idle screen starts to play
        if self.is_playing_this("idle"):
            logger.debug("Playing idle screen")

            return

        raise InvalidStateError("Start file on an undeterminated state")

    def get_track_id_audio_list(self) -> list[int]:
        """Get ID of audio tracks for the current media.

        Note this function is only available for debug purposes.

        Returns:
            list of int: ID of audio tracks in the media.
        """
        audio = [
            item["id"] for item in self.player.track_list if item["type"] == "audio"
        ]

        return audio

    @safe
    def handle_pause(self, event: dict) -> None:
        """Callback called when paused.

        Args:
            event (dict): Mpv event.
        """
        logger.debug("Pause callback called")

        # call paused callback
        assert self.entry is not None
        self.callbacks["paused"](self.entry.id, self.get_timing())

        logger.debug("Paused")

    @safe
    def handle_unpause(self, event: dict) -> None:
        """Callback called when unpaused.

        If the player is skipping a song, do not handle this event.

        Args:
            event (dict): Mpv event.
        """
        logger.debug("Unpause callback called")

        if self.player_data["skip"]:
            return

        assert self.entry is not None
        self.callbacks["resumed"](self.entry.id, self.get_timing())

        logger.debug("Resumed play")


@dataclass(kw_only=True)
class MediaPlayerMpvPost0330(MediaPlayerMpvOld):
    """Class to manipulate newer mpv versions (>= 0.33.0).

    The class can be used as a context manager that closes mpv
    automatically on exit.

    Any exception in callbacks make the application to crash.

    Args:
        stop (threading.Event): Stop event that notify to stop the entire
            program when set.
        errors (queue.Queue): Error queue to communicate the exception to the
            main thread.
        config (dict): Dictionary of configuration.
        tempdir (pathlib.Path): Path of the temporary directory.

    Attributes:
        stop (threading.Event): Stop event that notify to stop the entire
            program when set.
        errors (queue.Queue): Error queue to communicate the exception to the
            main thread.
        player_name (str): Name of mpv.
        fullscreen (bool): If `True`, mpv will be fullscreen.
        kara_folder_path (pathlib.Path): Path to the karaoke folder.
        playlist_entry (dict): Playlist entyr object.
        callbacks (dict): High level callbacks associated with the media
            player.
        warn_long_exit (bool): If `True`, display a warning message if the media
            player takes too long to stop.
        durations (dict of int): Duration of the different screens in seconds.
        text_paths (dict of pathlib.Path): Path of the different text screens.
        text_generator (dakara_player.text_generator.TextGenerator): Text
            generator instance.
        background_loader
        (dakara_player.background_loader.BackgroundLoader): Background
            loader instance.
        player (mpv.MPV): Instance of mpv.
        player_data (dict): Extra data of the player. This attribute is not
            used by the post 0.33.0 methods.
    """

    def is_playing(self) -> bool:
        """Query if mpv is playing something.

        Returns:
            bool: `True` if mpv is playing something.
        """
        # query if the player is currently playing
        if self.is_paused():
            return False

        current_entries = [e for e in self.player.playlist if e.get("playing")]
        return bool(len(current_entries))

    def was_playing_this(self, what: str, id: int) -> bool:
        """Query if mpv was playing the requested internal playlist ID.

        Args:
            what (str): Type of the track.
            id (int): ID of the track in mpv internal playlist.

        Returns:
            bool: `True` if mpv was playing the requested track.

        Raises:
            AssertError: If zero or more than one entries correspond to the
                provided ID.
        """
        # extract entry from playlist
        entries = [e for e in self.player.playlist if e["id"] == id]

        assert len(entries) < 2, "There are more than one media that was playing"
        assert len(entries) > 0, "No media was playing"

        return self.is_playing_this(what, entries[0]["filename"])

    def is_playing_this(
        self, what: str, current_media_path: Path | None = None
    ) -> bool:
        """Query if mpv is playing the requested media type.

        Args:
            what (str): Tell if mpv current track is of the requested type, but
                not if it is actually playing it (it can be in pause).
            current_media_path (pathlib.Path): Optional current media path.

        Returns:
            bool: `True` if mpv is playing the requested type.
        """
        media_raw = current_media_path or self.player.path

        if media_raw is None:
            return False

        media_path = Path(media_raw)

        if what == "idle":
            assert self.idle_item is not None
            return media_path == self.idle_item.path

        # if no playlist entry is set
        if self.entry is None or not self.entry.is_loaded():
            return False

        return media_path == self.entry.items[what].path

    @safe
    def handle_end_file(self, event: dict) -> None:
        """Callback called when a media ends.

        This happens when:
            - A transition screen ends, leading to playing the actual song;
            - A song ends normally, leading to calling the callback
                `callbacks["finished"]`;
            - A song ends because it has been skipped, this case is ignored.

        Args:
            event (dict): Mpv event.

        Raises:
            InvalidStateError: If the context of call of this callback is
                unexpected.
        """
        logger.debug("File end callback called")
        id = event["playlist_entry_id"]

        # only handle when a file naturally ends
        # we additionnaly check the skip flag as sometimes the reason is not correct
        if event["reason"] != "eof" or self.player_data["skip"]:
            self.player_data["skip"] = False
            logger.debug("File has been skipped")

            return

        # the transition screen has finished, request to play the song itself
        if self.was_playing_this("transition", id):
            assert self.entry is not None
            logger.debug("Finished playing transition for '%s'", self.entry.title)
            self.play("song")

            return

        # the song has finished, so clean memory and call the according callback
        if self.was_playing_this("song", id):
            assert self.entry is not None
            playlist_entry_id = self.entry.id
            self.clear_playlist_entry()
            self.callbacks["finished"](playlist_entry_id)

            return

        # if no state can be determined, raise an error
        raise InvalidStateError("End file on an undeterminated state")


@dataclass(kw_only=True)
class MediaPlayerMpvPost0340(MediaPlayerMpvPost0330):
    """Class to manipulate newer mpv versions (>= 0.34.0).

    The class can be used as a context manager that closes mpv
    automatically on exit.

    Any exception in callbacks make the application to crash.

    Args:
        stop (threading.Event): Stop event that notify to stop the entire
            program when set.
        errors (queue.Queue): Error queue to communicate the exception to the
            main thread.
        config (dict): Dictionary of configuration.
        tempdir (pathlib.Path): Path of the temporary directory.

    Attributes:
        stop (threading.Event): Stop event that notify to stop the entire
            program when set.
        errors (queue.Queue): Error queue to communicate the exception to the
            main thread.
        player_name (str): Name of mpv.
        fullscreen (bool): If `True`, mpv will be fullscreen.
        kara_folder_path (pathlib.Path): Path to the karaoke folder.
        playlist_entry (dict): Playlist entyr object.
        callbacks (dict): High level callbacks associated with the media
            player.
        warn_long_exit (bool): If `True`, display a warning message if the media
            player takes too long to stop.
        durations (dict of int): Duration of the different screens in seconds.
        text_paths (dict of pathlib.Path): Path of the different text screens.
        text_generator (dakara_player.text_generator.TextGenerator): Text
            generator instance.
        background_loader
        (dakara_player.background_loader.BackgroundLoader): Background
            loader instance.
        player (mpv.MPV): Instance of mpv.
        player_data (dict): Extra data of the player. Used to store if the
            player is initializing.
    """

    def set_mpv_default_callbacks(self) -> None:
        """Set mpv default callbacks.

        Some callbacks are binded to a property change, but mpv will call them
        immediately. To prevent inappropriate callbacks to be called, we have
        to register an initializing state in memory, that will be unregistered
        as soon as possible (just after calling `load`).
        """
        # binding properties
        self.player_data["initializing"] = True
        self.player.bind_property_observer("pause", self.handle_pause)

        # binding events
        self.player.bind_event("end-file", self.handle_end_file)
        self.player.bind_event("start-file", self.handle_start_file)

    def is_initializing(self) -> bool:
        """Tell if mpv is initializing.

        This function is used to prevent execution of property observer
        callbacks just after their binding.

        Returns:
            bool: `True` if initializing.
        """
        return self.player_data.get("initializing", False)

    def load_player(self) -> None:
        super().load_player()

        # ensure initialization is done
        self.player_data["initializing"] = False

    @safe
    def handle_pause(self, name: str, paused: bool) -> None:
        """Callback called when paused or unpaused.

        Args:
            name (str): Name of the property that changed. Should be `"pause"`.
            paused (bool): `True` if paused, `False` otherwise.
        """
        assert name == "pause"

        logger.debug("Pause callback called")

        # invalidate call if initializing
        if self.is_initializing():
            logger.debug("Pause callback ignored at initialization")

            return

        if paused:
            # call paused callback
            assert self.entry is not None
            self.callbacks["paused"](self.entry.id, self.get_timing())

            logger.debug("Paused")

            return

        if self.player_data["skip"]:
            return

        assert self.entry is not None
        self.callbacks["resumed"](self.entry.id, self.get_timing())

        logger.debug("Resumed play")


def get_transition_data(
    transition: MediaPlayerItemTransition,
) -> dict[str, str | list[str]]:
    """Create transition data for Mpv.

    Args:
        transition (MediaPlayerItemTransition): Transition item that contains
            all data.

    Returns:
        dict: Mpv data for the transition.
    """
    return {
        "play": str(transition.path),
        "sub_files": [str(transition.subtitle_path)],
        "end": str(transition.duration),
    }


def get_song_data(
    song: MediaPlayerItemSong,
) -> dict[str, str | list[str] | int]:
    """Create song data for Mpv.

    Args:
        song (MediaPlayerItemSong): Song item that contains all data.

    Returns:
        dict: Mpv data for the song.
    """
    data: dict[str, str | list[str] | int] = {
        "play": str(song.path),
    }

    # manually set the subtitles as a workaround for the matching of
    # mpv being too permissive
    for subtitle_extension in SUBTITLE_EXTENSIONS:
        path_subtitle = song.path.with_suffix(subtitle_extension)
        if path_subtitle.exists():
            data["sub_files"] = [str(path_subtitle)]
            break

    # manage instrumental
    if song.instrumental_path is not None:
        data["audio_files"] = [str(song.instrumental_path)]

    elif song.instrumental_track is not None:
        # mpv uses different index for each track, so we can safely request the
        # second audio track
        data["audio"] = song.instrumental_track + 1

    return data


def get_idle_data(
    idle: MediaPlayerItemIdle,
) -> dict[str, str | list[str]]:
    """Create idle data for Mpv.

    Args:
        idle (MediaPlayerItemIdle): Idle item that contains all data.

    Returns:
        dict: Mpv data for idle screen.
    """
    return {
        "play": str(idle.path),
        "sub_files": [str(idle.subtitle_path)],
    }


class MpvTooOldError(DakaraError):
    """Error raised if MPV is too old."""
