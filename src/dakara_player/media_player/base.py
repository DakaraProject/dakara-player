"""Base objects for media players."""

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from functools import wraps
from pathlib import Path
from threading import Timer
from typing import Any, Callable, ClassVar

from dakara_base.config import Config
from dakara_base.directory import directories
from dakara_base.exceptions import DakaraError
from dakara_base.safe_workers import Worker
from packaging.version import Version

from dakara_player.background import BackgroundLoader
from dakara_player.server_types import PlaylistEntryType
from dakara_player.text import TextGenerator
from dakara_player.version import __version__

TRANSITION_BG_NAME = "transition.png"
"""Name of the transition screen background file."""

TRANSITION_TEXT_NAME = "transition.ass"
"""Name of the transition screen subtitle file."""

TRANSITION_DURATION = 5
"""Duration of the transition screen."""

ERROR_BG_NAME = "error.png"
"""Name of the error screen background file."""

ERROR_TEXT_NAME = "error.ass"
"""Name of the error screen subtitle file."""

ERROR_DURATION = 5
"""Duration of the error screen."""

IDLE_BG_NAME = "idle.png"
"""Name of the idle screen background file."""

IDLE_TEXT_NAME = "idle.ass"
"""Name of the idle screen subtitle file."""

PLAYER_CLOSING_DURATION = 3
"""Duration in seconds after which the player is considered to be too slow to
close.
"""

REWIND_FAST_FORWARD_DURATION = 10
"""Default duration for rewind and fast-forward."""


logger = logging.getLogger(__name__)


@dataclass(kw_only=True)
class MediaPlayer(Worker, ABC):
    """Abstract class to manipulate a media player.

    The class can be used as a context manager that closes the media player
    automatically on exit.
    """

    player_name: ClassVar[str | None] = None
    """Name of the media player."""

    config: Config | dict[str, Any]
    """Player configuration."""

    tempdir: Path
    """Temporary directory where to store generated files."""

    warn_long_exit: bool = True
    """If `True`, display a warning message if the media player takes too long
    to close.
    """

    fullscreen: bool = field(init=False)
    """If `True`, the media player will be fullscreen."""

    kara_folder_path: Path = field(init=False)
    """Path to the karaoke folder."""

    entry: "MediaPlayerEntry | None" = field(init=False, default=None)
    """Entry object."""

    idle_item: "MediaPlayerItemIdle | None" = field(init=False, default=None)
    """Idle item object."""

    callbacks: dict[str, Callable[..., None]] = field(init=False, default_factory=dict)
    """High level callbacks associated with the media player."""

    durations: dict[str, int] = field(init=False)
    """Duration of the different screens in seconds."""

    text_paths: dict[str, Path] = field(init=False)
    """Path of the different text screens."""

    text_generator: TextGenerator = field(init=False)
    """Text generator instance."""

    background_loader: BackgroundLoader = field(init=False)
    """Background loader instance."""

    @staticmethod
    @abstractmethod
    def is_available() -> bool:
        """Indicate if the implementation is available.

        Must be overriden.

        Returns:
            `True` if the media player is useable.
        """
        raise NotImplementedError

    def init_worker(self) -> None:
        """Initialize the base objects of the media player.

        Actions performed in this method should not have any side effects
        (query file system, etc.).

        Args:
            config: Dictionary of configuration.
            tempdir: Path of the temporary directory.
            warn_long_exit: If `True`, the class will display a warning message
                if the media player takes too long to stop.
        """
        self.check_is_available()

        # karaoke parameters
        self.fullscreen = self.config.get("fullscreen", False)
        self.kara_folder_path = Path(self.config.get("kara_folder", ""))

        # set durations
        config_durations = self.config.get("durations") or {}
        self.durations = {
            "transition": config_durations.get(
                "transition_duration", TRANSITION_DURATION
            ),
            "error": config_durations.get("error_duration", ERROR_DURATION),
            "rewind_fast_forward": config_durations.get(
                "rewind_fast_forward_duration", REWIND_FAST_FORWARD_DURATION
            ),
        }

        # set text paths
        self.text_paths = {
            "idle": self.tempdir / IDLE_TEXT_NAME,
            "transition": self.tempdir / TRANSITION_TEXT_NAME,
            "error": self.tempdir / ERROR_TEXT_NAME,
        }

        # set text generator
        config_texts = self.config.get("templates") or {}
        self.text_generator = TextGenerator(
            package="dakara_player.resources.templates",
            directory=directories.user_data_path / "player" / "templates",
            filenames={
                "transition": config_texts.get(
                    "transition_template_name", TRANSITION_TEXT_NAME
                ),
                "error": config_texts.get("error_template_name", ERROR_TEXT_NAME),
                "idle": config_texts.get("idle_template_name", IDLE_TEXT_NAME),
            },
        )

        # set background loader
        config_backgrounds = self.config.get("backgrounds") or {}
        self.background_loader = BackgroundLoader(
            destination=self.tempdir,
            package="dakara_player.resources.backgrounds",
            directory=directories.user_data_path / "player" / "backgrounds",
            filenames={
                "transition": config_backgrounds.get(
                    "transition_background_name", TRANSITION_BG_NAME
                ),
                "error": config_backgrounds.get("error_background_name", ERROR_BG_NAME),
                "idle": config_backgrounds.get("idle_background_name", IDLE_BG_NAME),
            },
        )

        # set default callbacks
        self.set_default_callbacks()

        # call specialized constructor
        self.init_player(self.config, self.tempdir)

    def init_player(self, config: Config | dict[str, Any], tempdir: Path) -> None:
        """Initialize the objects of the specific media player.

        Actions performed in this method should not have any side effects
        (query file system, etc.).

        Can be overriden.

        Args:
            config: Dictionary of configuration.
            tempdir: Path of the temporary directory.
        """

    def load(self) -> None:
        """Perform base actions with side effects for media player initialization."""
        # check kara folder
        self.check_kara_folder_path()

        # load text generator
        self.text_generator.load()

        # load backgrounds
        self.background_loader.load()

        # generate idle item
        self.generate_text("idle")
        self.idle_item = get_idle(self.background_loader.backgrounds, self.text_paths)

        # load player-specific elements
        self.load_player()

    def load_player(self) -> None:
        """Perform actions with side effects for specialized media player
        initialization.

        Can be overriden.
        """

    @abstractmethod
    def get_timing(self) -> int:
        """Get media player timing.

        Must be overriden.

        Returns:
            Current song timing in seconds if a song is playing, or 0 when idle
            or during transition screen.
        """
        raise NotImplementedError

    @staticmethod
    @abstractmethod
    def get_version() -> Version:
        """Get media player version.

        Must be overriden.

        Returns:
            Parsed version of the media player.
        """
        raise NotImplementedError

    @classmethod
    def get_version_str(cls) -> str:
        """Get media player formatted version.

        Returns:
            Formatted version of the media player. If the version cannot be
            obtained, display `unknown version`.
        """
        try:
            return str(cls.get_version())

        except VersionNotFoundError:
            return "unknown version"

    @abstractmethod
    def is_playing(self) -> bool:
        """Query if the media player is playing something.

        Must be overriden.

        Returns:
            `True` if the media player is playing something.
        """
        raise NotImplementedError

    @abstractmethod
    def is_paused(self) -> bool:
        """Query if the media player is paused.

        Must be overriden.

        Returns:
            `True` if the media player is paused.
        """
        raise NotImplementedError

    @abstractmethod
    def is_playing_this(self, what: str) -> bool:
        """Query if the media player is playing the requested media type.

        Must be overriden.

        Args:
            what: Tell if the media player current track is of the requested
                type, but not if it is actually playing it (it can be in pause).

        Returns:
            `True` if the media player is playing the requested type.
        """
        raise NotImplementedError

    @abstractmethod
    def play(self, what: str) -> None:
        """Request the media player to play something.

        Must be overriden.

        Args:
            What media to play.
        """
        raise NotImplementedError

    @abstractmethod
    def pause(self) -> None:
        """Request the media player to pause.

        Can only work on transition screens or songs. Pausing should have no
        effect if the media player is already paused.

        Must be overriden.
        """
        raise NotImplementedError

    @abstractmethod
    def resume(self) -> None:
        """Request the media player to resume playing.

        Can only work on transition screens or songs. Resuming should have no
        effect if the media player is already playing.

        Must be overriden.
        """
        raise NotImplementedError

    @abstractmethod
    def restart(self) -> None:
        """Request to restart the current media.

        Can only work on songs.

        Must be overriden.
        """
        raise NotImplementedError

    @abstractmethod
    def skip(self, no_callback: bool = False) -> None:
        """Request to skip the current media.

        Can only work on transition screens or songs. The media player should
        continue playing, but media has to be considered already finished.

        Args:
            no_callback: If `True`, no callback to signal the song has finished
                will be executed.

        Must be overriden.
        """
        raise NotImplementedError

    @abstractmethod
    def rewind(self) -> None:
        """Request to rewind a few seconds the media.

        Can only work on songs. It cannot rewind before the beginning of the media.

        Must be overriden.
        """
        raise NotImplementedError

    @abstractmethod
    def fast_forward(self) -> None:
        """Request to fast forward a few seconds the media.

        Can only work on songs. It cannot advance passed the end of the media.

        Must be overriden.
        """
        raise NotImplementedError

    @abstractmethod
    def stop_player(self) -> None:
        """Request to stop the media player.

        Must be overriden.
        """
        raise NotImplementedError

    def set_playlist_entry(
        self, playlist_entry: PlaylistEntryType, autoplay: bool = True
    ) -> None:
        """Prepare playlist entry base data to be played.

        Prepare all media objects, subtitles, etc. for being played, for the
        transition screen and the song.

        Check if the song file exists, otherwise consider the song cannot be
        played.

        Args:
            playlist_entry: Playlist entry object.
            autoplay: If `True`, start playback immediately, skipping the
                transition screen if its duration is zero.
        """
        entry = MediaPlayerEntry(self.kara_folder_path, playlist_entry)
        entry.load(self.background_loader.backgrounds, self.durations, self.text_paths)

        self.entry = entry
        skip_transition = self.durations["transition"] == 0
        if not skip_transition:
            self.generate_text("transition")

        self.set_playlist_entry_player(playlist_entry)

        if autoplay:
            if skip_transition:
                # The server needs this event to mark the entry as playing.
                self.callbacks["started_transition"](entry.id)
            else:
                self.play("transition")

        # generate error screen text and notify server immediately if needed
        if entry.error_message:
            self.generate_text("error")
            self.callbacks["error"](entry.id, entry.error_message)

        if autoplay and skip_transition:
            self.play("error" if entry.error_message else "song")

    def set_playlist_entry_player(self, playlist_entry: PlaylistEntryType) -> None:
        """Prepare player for new playlist entry.

        Args:
            playlist_entry: Playlist entry object.
        """

    def clear_playlist_entry(self) -> None:
        """Clean playlist entry base data."""
        logger.debug("Clearing internal memory")
        self.entry = None

    def set_callback(self, name: str, callback: Callable[..., None]) -> None:
        """Set callback to the media player.

        Args:
            name: Name of the callback.
            callback: Callback.
        """
        self.callbacks[name] = callback

    def check_kara_folder_path(self) -> None:
        """Check if the karaoke folder exists."""
        if not self.kara_folder_path.exists():
            raise KaraFolderNotFound(
                'Karaoke folder "{}" does not exist'.format(self.kara_folder_path)
            )

    def check_is_available(self) -> None:
        """Check if the media player is installed and useable."""
        # check the target player is available
        if not self.is_available():
            raise MediaPlayerNotAvailableError(
                "{} is not available".format(self.player_name)
            )

    def set_default_callbacks(self) -> None:
        """Set dummy callbacks that have to be defined externally."""
        self.set_callback("started_transition", lambda playlist_entry_id: None)
        self.set_callback("started_song", lambda playlist_entry_id: None)
        self.set_callback("finished", lambda playlist_entry_id: None)
        self.set_callback("paused", lambda playlist_entry_id, timing: None)
        self.set_callback("resumed", lambda playlist_entry_id, timing: None)
        self.set_callback("error", lambda playlist_entry_id, message: None)
        self.set_callback("updated_timing", lambda playlist_entry_id, timing: None)

    def exit_worker(self, *args: Any, **kwargs: Any) -> None:
        """Exit the worker.

        If `warn_long_exit` was `True` during initialization, send a warning
        after `PLAYER_CLOSING_DURATION` seconds if the worker is not closed
        yet.
        """
        if self.warn_long_exit:
            # send a warning within if the player has not stopped already
            timer_stop_player_too_long = Timer(
                PLAYER_CLOSING_DURATION, self.warn_stop_player_too_long
            )
            timer_stop_player_too_long.start()

        # stop player
        self.stop_player()

        if self.warn_long_exit:
            # clear the warning
            timer_stop_player_too_long.cancel()

    @classmethod
    def warn_stop_player_too_long(cls) -> None:
        """Notify the user that the player takes too long to stop."""
        logger.warning("{} takes too long to stop".format(cls.player_name))

    def generate_text(self, what: str, **kwargs: Any) -> Path:
        """Generate text screens for the requested action.

        Args:
            what: What text screen to generate.
            kwargs: Extra arguments passed to the different text screens. For
                transition screen, accepts the `fade_in` boolean, which is
                `True` by default. If `False`, the transition screen will have
                no fade in effect.

        Returns:
            Path of the text screen.

        Raises:
            ValueError: If the type of screen to generate is unknown.
        """
        if what == "idle":
            text = self.text_generator.get_text(
                "idle",
                {
                    "notes": [
                        "{} {}".format(self.player_name, self.get_version_str()),
                        "Dakara player {}".format(__version__),
                    ]
                },
            )

        elif what == "transition":
            assert self.entry is not None
            text = self.text_generator.get_text(
                "transition",
                {
                    "playlist_entry": self.entry.playlist_entry,
                    "fade_in": kwargs.get("fade_in", True),
                },
            )

        elif what == "error":
            assert self.entry is not None
            text = self.text_generator.get_text(
                "error",
                {
                    "playlist_entry": self.entry.playlist_entry,
                    "message": self.entry.error_message,
                },
            )

        else:
            raise ValueError("Unexpected action to generate text for: {}".format(what))

        self.text_paths[what].write_text(text, encoding="utf-8")

        return self.text_paths[what]


def on_playing_this(
    what_list: list[str], default_return: Any = None
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator for methods that necessitate the player to be playing
    something specifically.

    Args:
        what_list: List of possible states.
        default_return: Value to return if the state is different. Default to
        `None`.
    """

    def decorator(function: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(function)
        def wrap(self: Any, *args: Any, **kwargs: Any) -> Any:
            for what in what_list:
                if self.is_playing_this(what):
                    break

            else:
                return default_return

            return function(self, *args, **kwargs)

        return wrap

    return decorator


@dataclass
class MediaPlayerItem:
    """Media item. Anything the player is supposed to play."""

    path: Path
    """Absolute path of the file to play."""


@dataclass
class MediaPlayerItemTransition(MediaPlayerItem):
    """Media item for transitions."""

    subtitle_path: Path
    """Absolute path of the screen text file."""

    duration: int
    """Duration of the transition."""


@dataclass
class MediaPlayerItemSong(MediaPlayerItem):
    """Media item for songs."""

    instrumental_track: int | None = None
    """If provided, number of the audio track to use for instrumental
    version.
    """

    instrumental_path: Path | None = None
    """If provided, absolute path to the audio file to use for instrumental
    version.
    """


@dataclass
class MediaPlayerItemError(MediaPlayerItem):
    """Media item for error screen."""

    subtitle_path: Path
    """Absolute path of the screen text file."""

    duration: int
    """Duration of the error screen."""


@dataclass
class MediaPlayerEntry:
    """Player-agnostic representation of items to play associated with a playlist entry.

    This class concentrates all the logic of manipulating media files, so as to
    let media player implementations only focus on their own logic.
    """

    kara_folder_path: Path
    """Absolute path to the karaoke directory."""

    playlist_entry: PlaylistEntryType
    """Playlist entry as received from the server."""

    items: dict[str, MediaPlayerItem] = field(init=False, default_factory=dict)
    """Items associated with the playlist entry."""

    error_message: str | None = field(init=False, default=None)
    """Error message if any error has been encountered."""

    def load(
        self,
        backgrounds: dict[str, Path],
        durations: dict[str, int],
        text_paths: dict[str, Path],
    ) -> None:
        """Populate items, which may cause side-effects, and check if the song
        exists.

        Args:
            backgrounds: Background file absolute paths.
            durations: Durations.
            text_paths: Text screen file absolute paths.
        """
        # populate items
        self.items = {
            "transition": self.get_transition(backgrounds, durations, text_paths),
            "song": self.get_song(),
            "error": self.get_error(backgrounds, durations, text_paths),
        }

        # check song exists
        song_path = self.items["song"].path
        if not song_path.is_file():
            logger.error("File not found '%s'", song_path)
            self.error_message = "File not found"

    @property
    def id(self) -> int:
        """int: Shorthand to playlist entry ID."""
        return self.playlist_entry["id"]

    @property
    def title(self) -> str:
        """str: Shorthand to playlist entry song title."""
        return self.playlist_entry["song"]["title"]

    def is_loaded(self) -> bool:
        """Indicate if the `load` method was called."""
        return len(self.items.keys()) != 0

    def get_transition(
        self,
        backgrounds: dict[str, Path],
        durations: dict[str, int],
        text_paths: dict[str, Path],
    ) -> MediaPlayerItemTransition:
        """Create a transition item.

        Args:
            backgrounds: Background file absolute paths.
            durations: Durations.
            text_paths: Text screen file absolute paths.

        Returns:
            Transition item.
        """
        transition = MediaPlayerItemTransition(
            path=backgrounds["transition"],
            subtitle_path=text_paths["transition"],
            duration=durations["transition"],
        )

        logger.debug(
            "Setting up transition screen for '%s' (%s)", self.title, transition.path
        )

        return transition

    def get_song(self) -> MediaPlayerItemSong:
        """Create a song item.

        Take care of instrumental version.

        Returns:
            Song item.
        """
        song = MediaPlayerItemSong(
            path=self.kara_folder_path / self.playlist_entry["song"]["file_path"]
        )
        logger.info("Setting up '%s' (%s)", self.title, song.path)

        self.set_instrumental(song)

        return song

    def set_instrumental(self, song: MediaPlayerItemSong) -> None:
        """Set instrumental track or file in media.

        If the playlist entry requires the instrumental version, first look for
        the instrumental file, then for the instrumental track.

        Args:
            song: Song tiem to modify.
        """
        if self.playlist_entry["use_instrumental"]:
            logger.info("Requesting instrumental version for '%s'", self.title)

            # use instrumental file
            if instrumental_file_path := self.get_instrumental_file_path(song):
                song.instrumental_path = instrumental_file_path
                return

            # use instrumental track
            if instrumental_track_id := self.get_instrumental_track_id():
                song.instrumental_track = instrumental_track_id
                return

            # display a warning if nothing worked out
            logger.warning("No instrumental version available for '%s'", self.title)

    def get_instrumental_file_path(self, song: MediaPlayerItemSong) -> Path | None:
        """Retreive the instrumental file of a song.

        Args:
            song: Song item.

        Returns:
            Absolute path to the audio file, provided that the song has an
            insrumental file and that this file exists.
        """
        # attempt to add instrumental file
        if audio_file := self.playlist_entry["song"]["instrumental_file"]:
            # get absolute path from song file path
            audio_path = song.path.parent / audio_file

            logger.info(
                "Requesting to play instrumental file '%s'",
                audio_path,
            )

            if not audio_path.exists():
                logger.error(
                    "Unable to find requested instrumental file '%s'", audio_path
                )
                return None

            return audio_path

        return None

    def get_instrumental_track_id(self) -> int | None:
        """Retreive the instrumental track of a song.

        Returns:
            Audio track number of the instrumental track, provided that the
            song has one.
        """
        # attempt to add instrumental track
        if audio_id := self.playlist_entry["song"]["instrumental_track"]:
            logger.info("Requesting to play instrumental track %i", audio_id)

            return audio_id

        return None

    def get_error(
        self,
        backgrounds: dict[str, Path],
        durations: dict[str, int],
        text_paths: dict[str, Path],
    ) -> MediaPlayerItemError:
        """Create an error screen item.

        Args:
            backgrounds: Background file absolute paths.
            durations: Durations.
            text_paths: Text screen file absolute paths.

        Returns:
            Error screen item.
        """
        error = MediaPlayerItemError(
            path=backgrounds["error"],
            subtitle_path=text_paths["error"],
            duration=durations["error"],
        )

        logger.debug("Setting up error screen for '%s' (%s)", self.title, error.path)

        return error


@dataclass
class MediaPlayerItemIdle(MediaPlayerItem):
    """Media item for idle screen."""

    subtitle_path: Path
    """Absolute path of the screen text file."""


def get_idle(
    backgrounds: dict[str, Path],
    text_paths: dict[str, Path],
) -> MediaPlayerItemIdle:
    """Create an idle item.

    Args:
        backgrounds: Background file absolute paths.
        text_paths: Text screen file absolute paths.

    Returns:
        Idle item.
    """
    return MediaPlayerItemIdle(
        path=backgrounds["idle"],
        subtitle_path=text_paths["idle"],
    )


class KaraFolderNotFound(DakaraError):
    """Error raised when the kara folder cannot be found."""


class MediaPlayerNotAvailableError(DakaraError):
    """Error raised when trying to use a target player that cannot be found."""


class InvalidStateError(RuntimeError):
    """Error raised when the state of the player is invalid."""


class VersionNotFoundError(Exception):
    """Error raised when the version of the player cannot be found."""
