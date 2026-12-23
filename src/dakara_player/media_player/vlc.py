"""VLC media player."""

import json
import logging
import platform
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, ClassVar, cast

from dakara_base.config import Config
from dakara_base.exceptions import DakaraError
from dakara_base.safe_workers import safe
from packaging.version import Version, parse

from dakara_player.media_player.base import (
    InvalidStateError,
    MediaPlayer,
    MediaPlayerItemError,
    MediaPlayerItemIdle,
    MediaPlayerItemSong,
    MediaPlayerItemTransition,
    VersionNotFoundError,
    on_playing_this,
)
from dakara_player.mrl import mrl_to_path
from dakara_player.vlc.check import is_vlc_available
from dakara_player.window import BaseWindowManager, DummyWindowManager, WindowManager

if is_vlc_available():
    import vlc

else:
    from dakara_player.vlc import dummy_interface as vlc  # type: ignore

    vlc.display_module_warning()


METADATA_KEYS_COUNT = len(vlc.Meta.__dict__["_enum_names_"])
"""Number of metadata slots available."""

METADATA_MARKER_KEY = "set_by"
"""Key used to mark a metadata slot, so data can be stored in it.

Used as `{METADATA_MARKER_KEY: METADATA_MARKER_VALUE}`.
"""

METADATA_MARKER_VALUE = "dakara"
"""Value used to mark a metadata slot, so data can be stored in it.

Used as `{METADATA_MARKER_KEY: METADATA_MARKER_VALUE}`.
"""

IDLE_DURATION = 3600
"""Duration of the idle screen. The idle screen is looped."""


logger = logging.getLogger(__name__)


@dataclass(kw_only=True)
class MediaPlayerVlc(MediaPlayer):
    """Class to manipulate VLC.

    The class can be used as a context manager that closes VLC
    automatically on exit.

    Any exception in callbacks make the application to crash.
    """

    player_name: ClassVar[str] = "VLC"
    """Name of VLC."""

    media_parameters: list[str] = field(init=False)
    """Extra parameters passed to medias."""

    window: BaseWindowManager = field(init=False)
    """Window object where VLC can render in."""

    instance: vlc.Instance = field(init=False)
    """Instance of VLC."""

    player: vlc.MediaPlayer = field(init=False)
    """Instance of VLC player."""

    event_manager: vlc.EventManager = field(init=False)
    """Instance of VLC event manager."""

    vlc_callbacks: dict[vlc.EventType, Callable[[vlc.EventType], None]] = field(
        init=False, default_factory=dict
    )
    """Low level callbacks associated with VLC."""

    @staticmethod
    def is_available() -> bool:
        """Indicate if VLC is available.

        Returns:
            `True` if VLC is useable.
        """
        return is_vlc_available()

    def init_player(self, config: Config | dict[str, Any], tempdir: Path) -> None:
        """Initialize the objects of VLC.

        Actions performed in this method should not have any side effects
        (query file system, etc.).

        Args:
            config: Dictionary of configuration.
            tempdir: Path of the temporary directory.
        """
        # parameters
        config_vlc = config.get("vlc") or {}
        self.media_parameters = config_vlc.get("media_parameters") or []

        # window for VLC
        if config_vlc.get("use_default_window", False):
            window_manager_class: type[BaseWindowManager] = DummyWindowManager

        else:
            window_manager_class = WindowManager

        self.window = window_manager_class(
            title="Dakara Player VLC",
            fullscreen=self.fullscreen,
        )

        # VLC objects
        self.instance = get_instance(config_vlc.get("instance_parameters"))
        self.player = self.instance.media_player_new()
        self.event_manager = self.player.event_manager()

    def load_player(self) -> None:
        """Perform actions with side effects for VLC initialization."""
        # check VLC version
        self.check_version()

        # assign window to VLC
        self.window.open()
        self.set_window(self.window.get_id())

        # set VLC callbacks
        self.set_vlc_default_callbacks()

        # print VLC version
        logger.info("VLC %s", self.get_version_str())

    @on_playing_this(["song"], default_return=0)
    def get_timing(self) -> int:
        """Get VLC timing.

        Returns:
            Current song timing in seconds if a song is playing, or 0 when idle
            or during transition screen.
        """
        timing = self.player.get_time()

        # correct the way VLC handles when it hasn't started to play yet
        if timing == -1:
            timing = 0

        return timing // 1000

    @staticmethod
    def get_version() -> Version:
        """Get VLC version.

        VLC version given by the lib is on the form "x.y.z CodeName" in bytes.

        Returns:
            Parsed version of VLC.

        Raises:
            VersionNotFoundError: If the version cannot be parsed.
        """
        match = re.search(
            r"(\d+\.\d+\.\d+(?:\.\d+)*)", vlc.libvlc_get_version().decode()
        )
        if match:
            return parse(match.group(1))

        raise VersionNotFoundError("Unable to get VLC version")

    def check_version(self) -> None:
        """Check that VLC is at least version 3.

        Raises:
            VlcTooOldError: If VLC version is lower than 3.
        """
        version = self.get_version()

        if version.major < 3:
            raise VlcTooOldError("VLC is too old (version 3 and higher supported)")

        if version.minor == 0 and 13 <= version.micro <= 16:
            logger.warning(
                "This version of VLC is known to not work with Dakara player"
            )

    def set_vlc_default_callbacks(self) -> None:
        """Set VLC default callbacks."""
        self.set_vlc_callback(
            vlc.EventType.MediaPlayerEndReached, self.handle_end_reached
        )
        self.set_vlc_callback(
            vlc.EventType.MediaPlayerEncounteredError, self.handle_encountered_error
        )
        self.set_vlc_callback(vlc.EventType.MediaPlayerPlaying, self.handle_playing)
        self.set_vlc_callback(vlc.EventType.MediaPlayerPaused, self.handle_paused)

    def set_vlc_callback(
        self, event: vlc.EventType, callback: Callable[[vlc.EventType], None]
    ) -> None:
        """Assing an arbitrary callback to a VLC event.

        Callback is attached to the VLC event manager and added to the
        `vlc_callbacks` dictionary.

        Args:
            event: VLC event to attach the callback to, name of the callback in
                the `vlc_callbacks` attribute.
            callback: Function to assign.
        """
        self.vlc_callbacks[event] = callback
        self.event_manager.event_attach(event, callback)

    def is_playing(self) -> bool:
        """Query if VLC is playing something.

        Returns:
            `True` if VLC is playing something.
        """
        return self.player.get_state() == vlc.State.Playing

    def is_paused(self) -> bool:
        """Query if VLC is paused.

        Returns:
            True if VLC is paused.
        """
        return self.player.get_state() == vlc.State.Paused

    def is_playing_this(self, what: str) -> bool:
        """Query if VLC is playing the requested media type.

        Args:
            what: Tell if VLC current track is of the requested type, but not
                if it is actually playing it (it can be in pause).

        Returns:
            `True` if VLC is playing the requested type.
        """
        media = self.player.get_media()

        # if no media is in the player
        if not media:
            return False

        media_type: str = get_metadata(media)["type"]

        # if the idle screen is checked
        if what == "idle":
            return media_type == "idle"

        # if no playlist entry is supposed to play
        if self.entry is None or not self.entry.is_loaded():
            return False

        return media_type == what

    def play(self, what: str) -> None:
        """Request VLC to play something.

        Args:
            what: What media to play.

        Raises:
            ValueError: If the action to play is unknown.
        """
        if what == "idle":
            assert self.idle_item is not None
            media = get_idle_media(self.idle_item, self.media_parameters)

        elif what == "transition":
            assert self.entry is not None
            item_transition = cast(
                MediaPlayerItemTransition, self.entry.items["transition"]
            )
            media = get_transition_media(item_transition, self.media_parameters)

        elif what == "error":
            assert self.entry is not None
            item_error = cast(MediaPlayerItemError, self.entry.items["error"])
            media = get_error_media(item_error, self.media_parameters)

        elif what == "song":
            assert self.entry is not None

            # if an error has been reported (most likely, the media file
            # doesn't exist), play the error screen instead
            if self.entry.error_message:
                self.play("error")

                return

            item_song = cast(MediaPlayerItemSong, self.entry.items["song"])
            media = get_song_media(item_song, self.media_parameters)

        else:
            raise ValueError("Unexpected action to play: {}".format(what))

        self.player.set_media(media)
        self.player.play()

    @on_playing_this(["transition", "song", "error"])
    def pause(self) -> None:
        """Request VLC to pause.

        Can only work on transition screens or songs. Pausing should have no
        effect if VLC is already paused.
        """
        if self.is_paused():
            logger.debug("Player already in pause")
            return

        logger.info("Setting pause")
        self.player.pause()

    @on_playing_this(["transition", "song", "error"])
    def resume(self) -> None:
        """Request VLC to resume playing.

        Can only work on transition screens or songs. Resuming should have no
        effect if VLC is already playing.
        """
        if not self.is_paused():
            logger.debug("Player already playing")
            return

        logger.info("Resuming play")
        self.player.play()

    @on_playing_this(["song"])
    def restart(self) -> None:
        """Request to restart the current media.

        Can only work on songs.
        """
        logger.info("Restarting media")
        self.player.set_time(0)
        assert self.entry is not None
        self.callbacks["updated_timing"](self.entry.id, self.get_timing())

    @on_playing_this(["transition", "song", "error"])
    def skip(self, no_callback: bool = False) -> None:
        """Request to skip the current media.

        Can only work on transition screens or songs. VLC should continue
        playing, but media has to be considered already finished.

        Args:
            no_callback: If `True`, no callback to signal the song has finished
                will be executed.
        """
        assert self.entry is not None
        logger.info("Skipping '%s'", self.entry.title)
        if not no_callback:
            self.callbacks["finished"](self.entry.id)

        self.clear_playlist_entry()

    @on_playing_this(["song"])
    def rewind(self) -> None:
        """Request to rewind a few seconds the media.

        Can only work on songs. It cannot rewind before the beginning of the
        media. In that case, restart the song.
        """
        timing = int(
            self.player.get_time() - self.durations["rewind_fast_forward"] * 1000
        )

        if timing < 0:
            self.restart()
            return

        logger.info("Rewinding media")
        self.player.set_time(timing)
        assert self.entry is not None
        self.callbacks["updated_timing"](self.entry.id, self.get_timing())

    @on_playing_this(["song"])
    def fast_forward(self) -> None:
        """Request to fast forward a few seconds the media.

        Can only work on songs. It cannot advance passed the end of the media.
        In that case, skip the song.
        """
        timing = int(
            self.player.get_time() + self.durations["rewind_fast_forward"] * 1000
        )

        media = self.player.get_media()
        assert media is not None
        if timing > media.get_duration():
            self.skip()
            return

        logger.info("Fast forwarding media")
        self.player.set_time(timing)
        assert self.entry is not None
        self.callbacks["updated_timing"](self.entry.id, self.get_timing())

    def stop_player(self) -> None:
        """Request to stop VLC."""
        # stopping VLC
        logger.info("Stopping player")
        self.player.stop()
        logger.debug("Stopped player")

        # closing window
        self.window.close()

    @safe
    def handle_end_reached(self, event: vlc.EventType) -> None:
        """Callback called when a media ends.

        This happens when:
            - A transition screen ends, leading to playing the actual song;
            - A song ends normally, leading to calling the callback
                `callbacks["finished"]`;
            - An error screen ends, leading to calling the callback
                `callbacks["finished"]`;
            - An idle screen ends, leading to reloop it.

        A new thread is created in any case.

        Args:
            event: VLC event object.

        Raises:
            InvalidStateError: If the context of call of this callback is
                unexpected.
        """
        logger.debug("End reached callback called")

        # the transition screen has finished, request to play the song itself
        if self.is_playing_this("transition"):
            assert self.entry is not None
            logger.debug("Finished playing transition for '%s'", self.entry.title)
            thread = self.create_thread(target=self.play, args=("song",))
            thread.start()

            return

        # the song has finished, or the error screen has finished, so clean
        # memory and call the according callback
        if self.is_playing_this("song") or self.is_playing_this("error"):
            assert self.entry is not None
            playlist_entry_id = self.entry.id
            self.clear_playlist_entry()
            self.callbacks["finished"](playlist_entry_id)

            return

        # the idle screen has finished, simply restart it
        if self.is_playing_this("idle"):
            thread = self.create_thread(target=self.play, args=("idle",))
            thread.start()

            return

        # if no state can be determined, raise an error
        raise InvalidStateError("End reached on an undeterminated state")

    @safe
    def handle_encountered_error(self, event: vlc.EventType) -> None:
        """Callback called when error occurs

        There is no way to capture error message, so only a generic error
        message is provided. Request to play an error screen and report the
        error.

        Args:
            event: VLC event object.
        """
        logger.debug("Encountered error callback called")

        # the current song media has an error, log the error and play the error screen
        if self.is_playing_this("song"):
            assert self.entry is not None

            # this callback is supposed to be called only once per playlist entry
            if self.entry.error_message is not None:
                logger.debug(
                    "Callback discarded as an error was already captured for this "
                    "playlist entry"
                )

                return

            media = self.player.get_media()
            assert media is not None

            logger.error("Unable to play '%s'", mrl_to_path(media.get_mrl()))

            message = "Unable to play"

            self.entry.error_message = message
            self.generate_text("error")

            self.callbacks["error"](self.entry.id, message)

            self.play("error")

            return

        # do not assess other errors

    @safe
    def handle_playing(self, event: vlc.EventType) -> None:
        """Callback called when playing has started.

        This happens when:
            - The player resumes from pause;
            - A transition screen starts;
            - A song starts, leading to set the requested audio track to play;
            - An error screen starts;
            - An idle screen starts.

        Args:
            event: VLC event object.

        Raises:
            InvalidStateError: If the context of call of this callback is
                unexpected.
        """
        logger.debug("Playing callback called")
        media = self.player.get_media()
        assert media is not None

        # the media or the transition is resuming from pause
        # it is pretty hard to detect this case, as we do not have a previous
        # state in memory
        # we rely on a specific flag stored in the media metadata which is set
        # to True when the corresponding media starts
        if (
            self.is_playing_this("transition")
            or self.is_playing_this("song")
            or self.is_playing_this("error")
        ) and get_metadata(media)["started"]:
            assert self.entry is not None
            self.callbacks["resumed"](self.entry.id, self.get_timing())
            logger.debug("Resumed play")

            return

        # the transition screen starts to play
        if self.is_playing_this("transition"):
            assert self.entry is not None
            self.callbacks["started_transition"](self.entry.id)
            update_metadata(media, {"started": True})
            logger.info("Playing transition screen for '%s'", self.entry.title)

            return

        # the song starts to play
        if self.is_playing_this("song"):
            assert self.entry is not None
            self.callbacks["started_song"](self.entry.id)

            # set instrumental track if necessary
            if track_id_audio := get_metadata(media).get("track_id_audio"):
                logger.debug("Requesting to play audio track #%i", track_id_audio)
                self.player.audio_set_track(track_id_audio)

            update_metadata(media, {"started": True})
            logger.info(
                "Now playing '%s' (%s)",
                self.entry.title,
                mrl_to_path(
                    media.get_mrl()
                ),  # print what the player is currently playing
            )

            return

        # the error screen starts to play
        if self.is_playing_this("error"):
            assert self.entry is not None
            self.callbacks["started_error"](self.entry.id)
            update_metadata(media, {"started": True})
            logger.info("Playing error screen for '%s'", self.entry.title)

            return

        # the idle screen starts to play
        if self.is_playing_this("idle"):
            logger.debug("Playing idle screen")

            return

        raise InvalidStateError("Playing on an undeterminated state")

    @safe
    def handle_paused(self, event: vlc.EventType) -> None:
        """Callback called when pause is set.

        Args:
            event: VLC event object.
        """
        logger.debug("Paused callback called")

        # call paused callback
        assert self.entry is not None
        self.callbacks["paused"](self.entry.id, self.get_timing())

        logger.debug("Paused")

    def set_window(self, id: int | None) -> None:
        """Associate an existing window to VLC

        Args:
            id: ID of the window.

        Raises:
            NotImplementedError: If the current platform is not supported.
        """
        if id is None:
            logger.debug("Using VLC default window")
            return

        system = platform.system()

        if system == "Linux":
            logger.debug("Associating X window to VLC")
            self.player.set_xwindow(id)
            return

        if system == "Windows":
            logger.debug("Associating Win API window to VLC")
            self.player.set_hwnd(id)
            return

        raise NotImplementedError(
            "This operating system ({}) is not currently supported".format(system)
        )


def set_metadata(media: vlc.Media, metadata: dict[str, Any]) -> int:
    """Set metadata to media.

    Take the first free metadata slot to store value, or the first metadata
    slot to contain the metadata marker.

    The metadata is stored in the media and can be recovered from anywhere.

    Args:
        media: Media to set metadata in.
        metadata: JSON representable data. Must be a dictionary.

    Returns:
        Key where metadata are written.

    Raises:
        ValueError: If the media has no free metadata to use.
    """
    for key in range(METADATA_KEYS_COUNT):
        value = media.get_meta(key)
        if (
            value is None
            or f'"{METADATA_MARKER_KEY}": "{METADATA_MARKER_VALUE}"' in value
        ):
            media.set_meta(
                key,
                json.dumps({**metadata, METADATA_MARKER_KEY: METADATA_MARKER_VALUE}),
            )
            return key

    raise ValueError("This media has no spare metadata to use")


def get_metadata(media: vlc.Media) -> dict[str, Any]:
    """Get metadata from media.

    Take the first non free metadata slot that contains a valid JSON value with
    the metadata marker

    Args:
        media: Media to get metadata from.

    Returns:
        Dictionary of metadata.

    Raises:
        ValueError: If the media has no valid metadata.
    """
    for key in range(METADATA_KEYS_COUNT):
        # load metadata from media
        meta = media.get_meta(key)

        # continue if the slot is empty
        if meta is None:
            continue

        # try to convert the content of the slot
        try:
            value = json.loads(meta)
            assert type(value) is dict
            value.pop(METADATA_MARKER_KEY)
            return value

        except (
            json.JSONDecodeError,
            TypeError,
            KeyError,
            AssertionError,
        ):
            continue

    raise ValueError("This media has no set metadata")


def update_metadata(media: vlc.Media, metadata: dict[str, Any]) -> int:
    """Update existing metadata in media.

    Will find the first metadata slot already written by a previous
    `set_metadata`, and will update the metadata with the provided ones.

    Args:
        media: Media to update metadata in.
        metadata: JSON representable data. Must be a dictionary.

    Returns:
        Key where metadata are written.
    """
    try:
        metadata_current = get_metadata(media)

    except ValueError:
        metadata_current = {}

    return set_metadata(media, {**metadata_current, **metadata})


def get_instance(instance_parameters: list[str] | None = None) -> vlc.Instance:
    """Get a VLC instance with parameters.

    Args:
        instance_parameters: List of parameters. Must be in the form
            "--option=value".

    Returns:
        New instance.

    Raises:
        UnavailableInstanceError: If an instance cannot be obtained without
            parameters.
        UnexpectedInstanceParameterError: If unexpected parameters are
            passed.
    """
    # if no parameters are passed, the instance should never be None
    if not instance_parameters:
        instance = vlc.Instance()
        if instance is None:
            raise UnavailableInstanceError("Unable to get a VLC instance")

        return instance

    # if parameters are passed, an unexpected parameter makes the instance None
    instance = vlc.Instance(instance_parameters)
    if instance is None:
        raise UnexpectedInstanceParameterError("Unexpected VLC instance parameter")

    return instance


def get_transition_media(
    transition: MediaPlayerItemTransition, media_parameters: list[str]
) -> vlc.Media:
    """Create a transition media for VLC.

    Args:
        transition: Transition item that contains all data.
        media_parameters: Media parameters to pass to VLC. Must be in the form
            `option=value` (without the leading `--`).

    Returns:
        VLC media for the transition.
    """
    media = vlc.Media(
        transition.path.as_uri(),
        *media_parameters,
        f"image-duration={transition.duration}",
        f"sub-file={transition.subtitle_path}",
        "no-sub-autodetect-file",
    )
    set_metadata(media, {"type": "transition", "started": False})

    return media


def get_song_media(song: MediaPlayerItemSong, media_parameters: list[str]) -> vlc.Media:
    """Create a song media for VLC.

    Args:
        song: Song item that contains all data.
        media_parameters: Media parameters to pass to VLC. Must be in the form
            `option=value` (without the leading `--`).

    Returns:
        VLC media for the song.
    """
    media = vlc.Media(
        song.path.as_uri(),
        *media_parameters,
    )
    media.parse()
    set_metadata(media, {"type": "song", "started": False, "track_id_audio": None})

    # manage instrumental
    if song.instrumental_path is not None:
        set_instrumental_file(song, media)

    elif song.instrumental_track is not None:
        set_instrumental_track(song, media)

    return media


def get_error_media(
    error: MediaPlayerItemError, media_parameters: list[str]
) -> vlc.Media:
    """Create an error screen media for VLC.

    Args:
        error: Error item that contains all data.
        media_parameters: Media parameters to pass to VLC. Must be in the form
            `option=value` (without the leading `--`).

    Returns:
        VLC media for the transition.
    """
    media = vlc.Media(
        error.path.as_uri(),
        *media_parameters,
        f"image-duration={error.duration}",
        f"sub-file={error.subtitle_path}",
        "no-sub-autodetect-file",
    )
    set_metadata(media, {"type": "error", "started": False})

    return media


def set_instrumental_file(song: MediaPlayerItemSong, media: vlc.Media) -> None:
    """Add the instrumental file as a slave to the media and set the number of
    the instrumental track in the song.

    Note that for VLC the track number is not limited to audio tracks.

    Note some older versions of VLC (cannot find the version, the documentation
    states it has been valid since VLC 3.0.0) do not support to add slaves.

    Args:
        song: Song item that contains all data.
        vlc.Media: VLC media for the song.
    """
    assert song.instrumental_path is not None

    # get number of tracks of the media
    number_tracks = len(list(media.tracks_get()))

    try:
        # try to add the instrumental file
        media.slaves_add(
            vlc.MediaSlaveType.audio,
            4,  # highest priority
            song.instrumental_path.as_uri(),
        )

    except NameError:
        # otherwise fallback to default
        logger.error(
            "This version of VLC does not support slaves, cannot add "
            "instrumental file"
        )
        return

    update_metadata(media, {"track_id_audio": number_tracks})


def set_instrumental_track(song: MediaPlayerItemSong, media: vlc.Media) -> None:
    """Get the insrumental track number and set the number of the instrumental
    track in the song.

    Note that for VLC the track number is not limited to audio tracks.

    Args:
        song: Song item that contains all data.
        vlc.Media: VLC media for the song.
    """
    assert song.instrumental_track is not None

    # get audio track IDs
    track_id_audio_list = [
        item.id for item in media.tracks_get() if item.type == vlc.TrackType.audio
    ]

    audio_id = song.instrumental_track

    if len(track_id_audio_list) <= audio_id:
        logger.error("Unable to find requested instrumental track %i", audio_id)
        return

    track_id = track_id_audio_list[audio_id]
    logger.debug("Instrumental track is #%i for VLC", track_id)

    update_metadata(media, {"track_id_audio": track_id})


def get_idle_media(idle: MediaPlayerItemIdle, media_parameters: list[str]) -> vlc.Media:
    """Create an idle screen media for VLC.

    Args:
        idle: Idle item that contains all data.
        media_parameters: Media parameters to pass to VLC. Must be in the form
            `option=value` (without the leading `--`).

    Returns:
        VLC media for the idle screen.
    """
    media = vlc.Media(
        idle.path.as_uri(),
        *media_parameters,
        f"image-duration={IDLE_DURATION}",
        f"sub-file={idle.subtitle_path}",
        "no-sub-autodetect-file",
    )
    set_metadata(media, {"type": "idle"})

    return media


class VlcTooOldError(DakaraError):
    """Error raised if VLC is too old."""


class UnexpectedInstanceParameterError(DakaraError):
    """Error raised when passing incorrect parameters to  the VLC instance."""


class UnavailableInstanceError(DakaraError):
    """Error raised when a VLC instance cannot be obtained."""
