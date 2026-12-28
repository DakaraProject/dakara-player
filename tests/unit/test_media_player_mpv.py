from contextlib import ExitStack
from pathlib import Path
from queue import Queue
from threading import Event
from unittest import TestCase
from unittest.mock import MagicMock, call, patch

from packaging.version import Version

try:
    import python_mpv_jsonipc as mpv

except ImportError:
    mpv = None

from dakara_player.media_player.base import (
    InvalidStateError,
    MediaPlayerEntry,
    MediaPlayerNotAvailableError,
    VersionNotFoundError,
)
from dakara_player.media_player.mpv import (
    MediaPlayerMpv,
    MediaPlayerMpvOld,
    MediaPlayerMpvPost0330,
    MediaPlayerMpvPost0340,
    MpvTooOldError,
    get_idle_data,
    get_song_data,
    get_transition_data,
)
from tests.utils import assert_no_errors, get_temp_dir


class MediaPlayerMpvTestCase(TestCase):
    """Test the static methods of the abstract MediaPlayerMpv class."""

    @patch("dakara_player.media_player.mpv.mpv.MPV")
    def test_get_version_opensuse_postrelease(self, mocked_mpv_class):
        """Test to get the version from an openSUSE mpv build."""
        # mock the version of mpv
        mocked_mpv_class.return_value.mpv_version = (
            "mpv 0.32.0+git.20200402T120653.5824ac7d36"
        )

        # call the method
        version = MediaPlayerMpvOld.get_version()

        # assert the result
        self.assertEqual(version.base_version, "0.32.0")
        self.assertTrue(version.is_postrelease)

    @patch("dakara_player.media_player.mpv.mpv.MPV")
    def test_get_version_old(self, mocked_mpv_class):
        """Test to get the version from a release build of mpv <0.37."""
        # mock the version of mpv
        mocked_mpv_class.return_value.mpv_version = "mpv 0.32.0"

        # call the method
        version = MediaPlayerMpvOld.get_version()

        # assert the result
        self.assertEqual(version.base_version, "0.32.0")
        self.assertFalse(version.is_postrelease)

    @patch("dakara_player.media_player.mpv.mpv.MPV")
    def test_get_version_meson(self, mocked_mpv_class):
        """Test to get the version from a release build of mpv >=0.37."""
        # mock the version of mpv
        mocked_mpv_class.return_value.mpv_version = "mpv v0.37.0"

        # call the method
        version = MediaPlayerMpv.get_version()

        # assert the result
        self.assertEqual(version.base_version, "0.37.0")
        self.assertFalse(version.is_postrelease)

    @patch("dakara_player.media_player.mpv.mpv.MPV")
    def test_get_version_meson_git(self, mocked_mpv_class):
        """Test to get the version from a vcs build of mpv."""
        # mock the version of mpv
        mocked_mpv_class.return_value.mpv_version = "mpv v0.37.0-364-g2cc3bc12db"

        # call the method
        version = MediaPlayerMpv.get_version()

        # assert the result
        self.assertEqual(version.base_version, "0.37.0")
        self.assertTrue(version.is_postrelease)

    @patch("dakara_player.media_player.mpv.mpv.MPV")
    def test_get_version_not_found(self, mocked_mpv_class):
        """Test to get the mpv version when it is not available."""
        # mock the version of mpv
        mocked_mpv_class.return_value.mpv_version = "none"

        # call the method
        with self.assertRaisesRegex(VersionNotFoundError, "Unable to get mpv version"):
            MediaPlayerMpvOld.get_version()

    def test_get_class_from_version(self):
        """Test to get media player for various versions of mpv."""
        versions = [
            ("0.28.0", MediaPlayerMpvOld),
            ("0.33.0", MediaPlayerMpvPost0330),
            ("0.34.0", MediaPlayerMpvPost0340),
        ]

        for version, media_player_class in versions:
            self.assertIs(
                MediaPlayerMpv.get_class_from_version(Version(version)),
                media_player_class,
            )

    def test_raise_old_version(self):
        """Test to check that MpvTooOldError is raised on old versions of mpv."""
        version = "0.27.0"

        with self.assertRaises(MpvTooOldError):
            MediaPlayerMpv.get_class_from_version(Version(version))

    @patch.object(MediaPlayerMpv, "get_version")
    @patch.object(MediaPlayerMpv, "get_class_from_version")
    def test_from_version_config(
        self, mocked_get_class_from_version, mocked_get_version
    ):
        """Test to get version from config."""
        MediaPlayerMpv.from_version(
            None, None, {"mpv": {"force_version": "0.28.0"}}, None
        )

        mocked_get_class_from_version.assert_called_with(Version("0.28.0"))
        mocked_get_version.assert_not_called()

    @patch.object(MediaPlayerMpv, "get_version")
    @patch.object(MediaPlayerMpv, "get_class_from_version")
    def test_from_version_player(
        self, mocked_get_class_from_version, mocked_get_version
    ):
        """Test to get version from player."""
        mocked_get_version.return_value = Version("0.27.0")

        MediaPlayerMpv.from_version(None, None, {"mpv": {}}, None)

        mocked_get_class_from_version.assert_called_with(Version("0.27.0"))
        mocked_get_version.assert_called_with()

    @patch.object(MediaPlayerMpv, "get_version")
    @patch.object(MediaPlayerMpv, "get_class_from_version")
    def test_instanciate(self, mocked_get_class_from_version, mocked_get_version):
        """Test to instanciate media player mpv class."""
        mocked_get_class_from_version.return_value = MagicMock()

        MediaPlayerMpv.from_version(None, None, {}, "tmp")
        mocked_get_class_from_version.return_value.assert_called_with(
            None, None, {}, "tmp"
        )


class MediaPlayerMpvModelTestCase(TestCase):
    """Test the mpv player class unitary."""

    mpv_player_class = None

    def setUp(self):
        # create playlist entry ID
        self.id = 42

        # create playlist entry file path
        self.song_file_path = get_temp_dir() / "file"
        self.subtitle_file_path = get_temp_dir() / "file_sub"

        # create plàylist entry
        self.playlist_entry = {
            "id": self.id,
            "song": {
                "title": "Song title",
                "file_path": "file",
                "instrumental_file": None,
                "instrumental_track": None,
            },
            "owner": "me",
            "use_instrumental": False,
        }

        self.entry = MediaPlayerEntry(get_temp_dir(), self.playlist_entry)

    def get_instance(
        self,
        config=None,
    ):
        """Get a heavily mocked instance of the desired subclass of MediaPlayerMpv.

        Args:
            config (dict): Configuration passed to the constructor.

        Returns:
            tuple: Contains the following elements:
                MediaPlayerMpv: Instance;
                tuple: Contains the mocked objects:
                    unittest.mock.MagicMock: MPV object.
                    unittest.mock.MagicMock: BackgroundLoader object.
                    unittest.mock.MagicMock: TextGenerator object.
                tuple: Contains the mocked classes:
                    unittest.mock.MagicMock: MPV class.
                    unittest.mock.MagicMock: BackgroundLoader class.
                    unittest.mock.MagicMock: TextGenerator class.
        """
        config = config or {"kara_folder": get_temp_dir()}

        with ExitStack() as stack:
            mocked_instance_class = stack.enter_context(
                patch("dakara_player.media_player.mpv.mpv.MPV")
            )

            mocked_background_loader_class = stack.enter_context(
                patch("dakara_player.media_player.base.BackgroundLoader")
            )

            mocked_text_generator_class = stack.enter_context(
                patch("dakara_player.media_player.base.TextGenerator")
            )

            return (
                self.mpv_player_class(
                    Event(), Queue(), config=config, tempdir=Path("temp")
                ),
                (
                    mocked_instance_class.return_value,
                    mocked_background_loader_class.return_value,
                    mocked_text_generator_class.return_value,
                ),
                (
                    mocked_instance_class,
                    mocked_background_loader_class,
                    mocked_text_generator_class,
                ),
            )

    def set_playlist_entry(self, mpv_player, started=True, exists=True):
        """Set a playlist entry and make the player play it.

        Args:
            mpv_player (MediaPlayerMpv): Instance of the mpv player.
            started (bool): If True, make the player play the song.
        """
        mpv_player.entry = self.entry
        with patch.object(Path, "is_file", return_value=exists, autospec=True):
            mpv_player.entry.load(
                {
                    "error": get_temp_dir() / "error.png",
                    "transition": get_temp_dir() / "transition.png",
                    "idle": get_temp_dir() / "idle.png",
                },
                {
                    "error": 5,
                    "transition": 2,
                },
                {
                    "error": get_temp_dir() / "error.ass",
                    "transition": get_temp_dir() / "transition.ass",
                },
            )

        # set media has started
        if started:
            mpv_player.player.path = str(self.song_file_path)
            mpv_player.player.playlist = [
                {
                    "id": 1,
                    "filename": str(self.song_file_path),
                    "current": True,
                    "playing": True,
                }
            ]
            mpv_player.player.pause = False


class MediaPlayerMpvOldTestCase(MediaPlayerMpvModelTestCase):
    """Test the old mpv player class unitary."""

    mpv_player_class = MediaPlayerMpvOld

    def get_player_without_transition(self):
        player, (mpv, backgrounds, _), _ = self.get_instance(
            {"kara_folder": get_temp_dir(), "durations": {"transition_duration": 0}}
        )
        backgrounds.backgrounds = {
            "transition": get_temp_dir() / "transition.png",
            "error": get_temp_dir() / "error.png",
        }
        events = MagicMock()
        events.attach_mock(mpv.play, "play")
        player.set_callback("started_transition", events.started_transition)
        player.set_callback("error", events.error)
        return player, events

    @patch.object(Path, "is_file", return_value=True)
    def test_zero_transition(self, mocked_is_file):
        """Notify the server before starting the song without a transition."""
        player, events = self.get_player_without_transition()
        with patch.object(player, "generate_text") as generate_text:
            player.set_playlist_entry(self.playlist_entry)

        generate_text.assert_not_called()
        self.assertEqual(
            events.mock_calls,
            [call.started_transition(self.id), call.play(str(self.song_file_path))],
        )

    @patch.object(Path, "is_file", return_value=False)
    def test_zero_transition_missing_file(self, mocked_is_file):
        """Prepare the error screen before starting it directly."""
        player, events = self.get_player_without_transition()
        with patch.object(player, "generate_text", events.generate_text):
            player.set_playlist_entry(self.playlist_entry)

        self.assertEqual(
            events.mock_calls,
            [
                call.started_transition(self.id),
                call.generate_text("error"),
                call.error(self.id, "File not found"),
                call.play(str(get_temp_dir() / "error.png")),
            ],
        )

    @patch.object(Path, "is_file", return_value=True)
    def test_zero_transition_no_autoplay(self, mocked_is_file):
        """Preparing an entry must not report or start playback."""
        player, events = self.get_player_without_transition()
        with patch.object(player, "generate_text") as generate_text:
            player.set_playlist_entry(self.playlist_entry, autoplay=False)

        generate_text.assert_not_called()
        self.assertEqual(events.mock_calls, [])

    @patch.object(MediaPlayerMpv, "is_available", return_value=False, autospec=True)
    def test_init_unavailable(self, mocked_is_available):
        """Test when mpv is not available."""
        with self.assertRaisesRegex(
            MediaPlayerNotAvailableError, "mpv is not available"
        ):
            MediaPlayerMpvOld(Event(), Queue(), config={}, tempdir=Path("temp"))

    @patch.object(MediaPlayerMpvOld, "is_playing_this")
    def test_get_timing(self, mocked_is_playing_this):
        """Test to get timing."""
        mpv_player, (mocked_player, _, _), _ = self.get_instance()
        mocked_player.time_pos = 42.42
        mocked_is_playing_this.side_effect = lambda what: what == "song"

        self.assertEqual(mpv_player.get_timing(), 42)

    @patch.object(MediaPlayerMpvOld, "is_playing_this")
    def test_get_timing_idle(self, mocked_is_playing_this):
        """Test to get timing when idle."""
        mpv_player, (mocked_player, _, _), _ = self.get_instance()
        mocked_player.time_pos = 42.42
        mocked_is_playing_this.side_effect = lambda what: what == "idle"

        self.assertEqual(mpv_player.get_timing(), 0)

    @patch.object(MediaPlayerMpvOld, "is_playing_this")
    def test_get_timing_transition(self, mocked_is_playing_this):
        """Test to get timing when in transition."""
        mpv_player, (mocked_player, _, _), _ = self.get_instance()
        mocked_player.time_pos = 42.42
        mocked_is_playing_this.side_effect = lambda what: what == "transition"

        self.assertEqual(mpv_player.get_timing(), 0)

    @patch.object(MediaPlayerMpvOld, "get_version")
    def test_load_player(self, mocked_get_version):
        """Test to load the instance."""
        # create mock
        mocked_get_version.return_value = "0.32.0"

        # create instance
        mpv_player, _, _ = self.get_instance()

        # call the method
        with self.assertLogs("dakara_player.media_player.mpv", "DEBUG") as logger:
            mpv_player.load_player()

        # assert the calls
        mocked_get_version.assert_called_with()

        # assert the logs
        self.assertListEqual(
            logger.output, ["INFO:dakara_player.media_player.mpv:mpv 0.32.0"]
        )

    @patch.object(MediaPlayerMpvOld, "is_playing_this")
    def test_restart_transition(self, mocked_is_playing_this):
        """Test to restart on transition screen."""
        mpv_player, (mocked_instance, _, _), _ = self.get_instance()
        player = mocked_instance.media_player_new.return_value

        # mock
        mocked_is_playing_this.side_effect = lambda what: what == "transition"
        player.time_pos = 42

        # call method
        mpv_player.restart()

        # assert call
        self.assertEqual(player.time_pos, 42)

    @patch.object(MediaPlayerMpvOld, "is_playing_this")
    @patch.object(MediaPlayerMpvOld, "clear_playlist_entry")
    def test_skip_idle(self, mocked_clear_playlist_entry, mocked_is_playing_this):
        """Test to skip on idle screen."""
        mpv_player, (mocked_instance, _, _), _ = self.get_instance()

        # mock
        mocked_is_playing_this.side_effect = lambda what: what == "idle"

        # call method
        mpv_player.skip(True)

        # assert call
        mpv_player.clear_playlist_entry.assert_not_called()

    @patch.object(MediaPlayerMpvOld, "is_playing_this")
    def test_rewind_transition(self, mocked_is_playing_this):
        """Test to rewind on transition screen."""
        mpv_player, (mocked_instance, _, _), _ = self.get_instance()
        player = mocked_instance.media_player_new.return_value

        # mock
        mocked_is_playing_this.side_effect = lambda what: what == "transition"
        player.time_pos = 42

        # call method
        mpv_player.rewind()

        # assert call
        self.assertEqual(player.time_pos, 42)

    @patch.object(MediaPlayerMpvOld, "is_playing_this")
    def test_fast_forward_transition(self, mocked_is_playing_this):
        """Test to advance on transition screen."""
        mpv_player, (mocked_instance, _, _), _ = self.get_instance()
        player = mocked_instance.media_player_new.return_value

        # mock
        mocked_is_playing_this.side_effect = lambda what: what == "transition"
        player.time_pos = 42

        # call method
        mpv_player.fast_forward()

        # assert call
        self.assertEqual(player.time_pos, 42)

    @patch.object(MediaPlayerMpvOld, "clear_playlist_entry")
    @patch.object(MediaPlayerMpvOld, "play")
    def test_handle_end_file_transition(self, mocked_play, mocked_clear_playlist_entry):
        """Test end file callback for after a transition."""
        # create instance
        mpv_player, (mocked_player, _, _), _ = self.get_instance()
        mpv_player.set_callback("finished", MagicMock())
        self.set_playlist_entry(mpv_player)
        mocked_player.playlist[0]["filename"] = str(get_temp_dir() / "transition.png")

        # call the method
        with self.assertLogs("dakara_player.media_player.mpv", "DEBUG") as logger:
            mpv_player.handle_end_file({"event": "end-file"})

        assert_no_errors(mpv_player)

        # assert effect on logs
        self.assertListEqual(
            logger.output,
            [
                "DEBUG:dakara_player.media_player.mpv:File end callback called",
                "DEBUG:dakara_player.media_player.mpv:Finished playing transition for "
                "'Song title'",
            ],
        )

        # assert the call
        mocked_play.assert_called_with("song")
        mocked_clear_playlist_entry.assert_not_called()
        mpv_player.callbacks["finished"].assert_not_called()

    @patch.object(MediaPlayerMpvOld, "clear_playlist_entry")
    @patch.object(MediaPlayerMpvOld, "play")
    def test_handle_end_file_song(self, mocked_play, mocked_clear_playlist_entry):
        """Test end file callback for after a song."""
        # create instance
        mpv_player, _, _ = self.get_instance()
        mpv_player.set_callback("finished", MagicMock())
        self.set_playlist_entry(mpv_player)

        # call the method
        with self.assertLogs("dakara_player.media_player.mpv", "DEBUG") as logger:
            mpv_player.handle_end_file({"event": "end-file"})

        assert_no_errors(mpv_player)

        # assert effect on logs
        self.assertListEqual(
            logger.output,
            ["DEBUG:dakara_player.media_player.mpv:File end callback called"],
        )

        # assert the call
        mocked_play.assert_not_called()
        mocked_clear_playlist_entry.assert_called_with()
        mpv_player.callbacks["finished"].assert_called_with(self.playlist_entry["id"])

    @patch.object(MediaPlayerMpvOld, "clear_playlist_entry")
    @patch.object(MediaPlayerMpvOld, "play")
    def test_handle_end_file_other(self, mocked_play, mocked_clear_playlist_entry):
        """Test end file callback for unknown state."""
        # create instance
        mpv_player, (mocked_player, _, _), _ = self.get_instance()
        mpv_player.set_callback("finished", MagicMock())
        self.set_playlist_entry(mpv_player)
        mocked_player.playlist[0]["filename"] = str(get_temp_dir() / "other")

        self.assertFalse(mpv_player.stop.is_set())

        # call the method
        with self.assertLogs("dakara_player.media_player.mpv", "DEBUG"):
            mpv_player.handle_end_file({"event": "end-file"})

        self.assertTrue(mpv_player.stop.is_set())
        exception_class, exception, _ = mpv_player.errors.get()
        self.assertIs(exception_class, InvalidStateError)
        self.assertIn("End file on an undeterminated state", str(exception))

        # assert the call
        mocked_play.assert_not_called()
        mocked_clear_playlist_entry.assert_not_called()
        mpv_player.callbacks["finished"].assert_not_called()

    @patch.object(MediaPlayerMpvOld, "play", autospec=True)
    @patch.object(MediaPlayerMpvOld, "generate_text", autospec=True)
    def test_handle_log_messages(self, mocked_generate_text, mocked_play):
        """Test log message callback."""
        # create instance
        mpv_player, _, _ = self.get_instance()
        self.set_playlist_entry(mpv_player)

        # mock the call
        mpv_player.set_callback("error", MagicMock())

        # pre-asserts
        self.assertIsNone(mpv_player.entry.error_message)

        # call the method
        with (
            self.assertLogs("dakara_player.media_player.mpv", "DEBUG") as logger,
            self.assertLogs("mpv", "DEBUG") as logger_mpv,
        ):
            mpv_player.handle_log_messages("fatal", "mpv.component", "error message")

        # post-asserts
        self.assertEqual(
            mpv_player.entry.error_message, "Unable to play: error message"
        )

        assert_no_errors(mpv_player)

        # assert effect on logs
        self.assertListEqual(
            logger.output,
            [
                "DEBUG:dakara_player.media_player.mpv:Log message callback called",
                "ERROR:dakara_player.media_player.mpv:Unable to play '{}'".format(
                    get_temp_dir() / self.song_file_path
                ),
            ],
        )
        self.assertListEqual(
            logger_mpv.output, ["CRITICAL:mpv:mpv.component: error message"]
        )

        # assert the callbacks
        mpv_player.callbacks["error"].assert_called_with(
            42, "Unable to play: error message"
        )

        # assert the call
        mocked_generate_text.assert_called_with(mpv_player, "error")
        mocked_play.assert_called_with(mpv_player, "error")

    @patch.object(MediaPlayerMpvOld, "play", autospec=True)
    @patch.object(MediaPlayerMpvOld, "generate_text", autospec=True)
    def test_handle_log_messages_fatar_twice(self, mocked_generate_text, mocked_play):
        """Test log message callback."""
        # create instance
        mpv_player, _, _ = self.get_instance()
        self.set_playlist_entry(mpv_player)

        # mock the call
        mpv_player.set_callback("error", MagicMock())

        # call the method once
        with (
            self.assertLogs("dakara_player.media_player.mpv", "DEBUG"),
            self.assertLogs("mpv", "DEBUG"),
        ):
            mpv_player.handle_log_messages("fatal", "mpv.component", "error message")

        # post-asserts
        self.assertEqual(
            mpv_player.entry.error_message, "Unable to play: error message"
        )

        # reset mocks
        mocked_generate_text.reset_mock()
        mocked_play.reset_mock()
        mpv_player.callbacks["error"].reset_mock()

        # call the method a second time
        with (
            self.assertLogs("dakara_player.media_player.mpv", "DEBUG") as logger,
            self.assertLogs("mpv", "DEBUG"),
        ):
            mpv_player.handle_log_messages("fatal", "mpv.component", "another message")

        # post-asserts
        self.assertEqual(
            mpv_player.entry.error_message, "Unable to play: error message"
        )

        assert_no_errors(mpv_player)

        # assert effect on logs
        self.assertListEqual(
            logger.output,
            [
                "DEBUG:dakara_player.media_player.mpv:Log message callback called",
                "DEBUG:dakara_player.media_player.mpv:Callback discarded as an "
                "error was already captured for this playlist entry",
            ],
        )

        # assert the callbacks
        mpv_player.callbacks["error"].assert_not_called()

        # assert the call
        mocked_generate_text.assert_not_called()
        mocked_play.assert_not_called()

    @patch.object(MediaPlayerMpvOld, "is_playing_this")
    def test_handle_start_file_transition(self, mocked_is_playing_this):
        """Test start file callback for a transition screen."""
        # create instance
        mpv_player, (mocked_player, _, _), _ = self.get_instance()
        mpv_player.set_callback("started_transition", MagicMock())
        mpv_player.set_callback("started_song", MagicMock())
        mpv_player.set_callback("started_error", MagicMock())
        self.set_playlist_entry(mpv_player)

        # create mocks
        mocked_is_playing_this.side_effect = lambda what: what == "transition"

        # call the method
        with self.assertLogs("dakara_player.media_player.mpv", "DEBUG") as logger:
            mpv_player.handle_start_file({})

        assert_no_errors(mpv_player)

        # assert effect on logs
        self.assertListEqual(
            logger.output,
            [
                "DEBUG:dakara_player.media_player.mpv:Start file callback called",
                "INFO:dakara_player.media_player.mpv:Playing transition screen for "
                "'Song title'",
            ],
        )

        # assert the call
        mpv_player.callbacks["started_transition"].assert_called_with(
            self.playlist_entry["id"]
        )
        mpv_player.callbacks["started_song"].assert_not_called()
        mpv_player.callbacks["started_error"].assert_not_called()

    @patch.object(MediaPlayerMpvOld, "is_playing_this")
    def test_handle_start_file_song(self, mocked_is_playing_this):
        """Test start file callback for a song."""
        # create instance
        mpv_player, (mocked_player, _, _), _ = self.get_instance()
        mpv_player.set_callback("started_transition", MagicMock())
        mpv_player.set_callback("started_song", MagicMock())
        mpv_player.set_callback("started_error", MagicMock())
        self.set_playlist_entry(mpv_player)

        # create mocks
        mocked_is_playing_this.side_effect = lambda what: what == "song"

        # call the method
        with self.assertLogs("dakara_player.media_player.mpv", "DEBUG") as logger:
            mpv_player.handle_start_file({})

        assert_no_errors(mpv_player)

        # assert effect on logs
        self.assertListEqual(
            logger.output,
            [
                "DEBUG:dakara_player.media_player.mpv:Start file callback called",
                "INFO:dakara_player.media_player.mpv:Now playing 'Song title' "
                "({})".format(get_temp_dir() / self.song_file_path),
            ],
        )

        # assert the call
        mpv_player.callbacks["started_transition"].assert_not_called()
        mpv_player.callbacks["started_song"].assert_called_with(
            self.playlist_entry["id"]
        )
        mpv_player.callbacks["started_error"].assert_not_called()

    @patch.object(MediaPlayerMpvOld, "is_playing_this")
    def test_handle_start_file_error(self, mocked_is_playing_this):
        """Test start file callback for an error screen."""
        # create instance
        mpv_player, (mocked_player, _, _), _ = self.get_instance()
        mpv_player.set_callback("started_transition", MagicMock())
        mpv_player.set_callback("started_song", MagicMock())
        mpv_player.set_callback("started_error", MagicMock())
        self.set_playlist_entry(mpv_player)
        mpv_player.entry.error_message = "error message"

        # create mocks
        mocked_is_playing_this.side_effect = lambda what: what == "error"

        # call the method
        with self.assertLogs("dakara_player.media_player.mpv", "DEBUG") as logger:
            mpv_player.handle_start_file({})

        assert_no_errors(mpv_player)

        # assert effect on logs
        self.assertListEqual(
            logger.output,
            [
                "DEBUG:dakara_player.media_player.mpv:Start file callback called",
                "INFO:dakara_player.media_player.mpv:Playing error screen for "
                "'Song title'",
            ],
        )

        # assert the call
        mpv_player.callbacks["started_transition"].assert_not_called()
        mpv_player.callbacks["started_song"].assert_not_called()
        mpv_player.callbacks["started_error"].assert_called_with(
            self.playlist_entry["id"]
        )

    @patch.object(MediaPlayerMpvOld, "is_playing_this")
    def test_handle_start_file_idle(self, mocked_is_playing_this):
        """Test start file callback for a idle."""
        # create instance
        mpv_player, (mocked_player, _, _), _ = self.get_instance()
        mpv_player.set_callback("started_transition", MagicMock())
        mpv_player.set_callback("started_song", MagicMock())
        self.set_playlist_entry(mpv_player)

        # create mocks
        mocked_is_playing_this.side_effect = lambda what: what == "idle"

        # call the method
        with self.assertLogs("dakara_player.media_player.mpv", "DEBUG") as logger:
            mpv_player.handle_start_file({})

        assert_no_errors(mpv_player)

        # assert effect on logs
        self.assertListEqual(
            logger.output,
            [
                "DEBUG:dakara_player.media_player.mpv:Start file callback called",
                "DEBUG:dakara_player.media_player.mpv:Playing idle screen",
            ],
        )

        # assert the call
        mpv_player.callbacks["started_transition"].assert_not_called()
        mpv_player.callbacks["started_song"].assert_not_called()

    @patch.object(MediaPlayerMpvOld, "is_playing_this")
    def test_handle_start_file_unknown(self, mocked_is_playing_this):
        """Test start file callback for an unknown state."""
        # create instance
        mpv_player, (mocked_player, _, _), _ = self.get_instance()
        mpv_player.set_callback("started_transition", MagicMock())
        mpv_player.set_callback("started_song", MagicMock())
        self.set_playlist_entry(mpv_player)

        # create mocks
        mocked_is_playing_this.return_value = False

        self.assertFalse(mpv_player.stop.is_set())

        # call the method
        mpv_player.handle_start_file({})

        self.assertTrue(mpv_player.stop.is_set())
        exception_class, exception, _ = mpv_player.errors.get()
        self.assertIs(exception_class, InvalidStateError)
        self.assertIn("Start file on an undeterminated state", str(exception))

        # assert the call
        mpv_player.callbacks["started_transition"].assert_not_called()
        mpv_player.callbacks["started_song"].assert_not_called()

    @patch.object(MediaPlayerMpvOld, "get_timing")
    def test_handle_pause(self, mocked_get_timing):
        """Test pause callback."""
        # create instance
        mpv_player, _, _ = self.get_instance()
        mpv_player.set_callback("paused", MagicMock())
        self.set_playlist_entry(mpv_player)

        # create the mocks
        mocked_get_timing.return_value = 42

        # call the method
        with self.assertLogs("dakara_player.media_player.mpv", "DEBUG") as logger:
            mpv_player.handle_pause({})

        assert_no_errors(mpv_player)

        # assert effect on logs
        self.assertListEqual(
            logger.output,
            [
                "DEBUG:dakara_player.media_player.mpv:Pause callback called",
                "DEBUG:dakara_player.media_player.mpv:Paused",
            ],
        )

        # assert the call
        mpv_player.callbacks["paused"].assert_called_with(self.playlist_entry["id"], 42)
        mocked_get_timing.assert_called_with()

    @patch.object(MediaPlayerMpvOld, "get_timing")
    def test_handle_resumed(self, mocked_get_timing):
        """Test unpause callback."""
        # create instance
        mpv_player, _, _ = self.get_instance()
        mpv_player.set_callback("resumed", MagicMock())
        self.set_playlist_entry(mpv_player)

        # create the mocks
        mocked_get_timing.return_value = 42

        # call the method
        with self.assertLogs("dakara_player.media_player.mpv", "DEBUG") as logger:
            mpv_player.handle_unpause({})

        assert_no_errors(mpv_player)

        # assert effect on logs
        self.assertListEqual(
            logger.output,
            [
                "DEBUG:dakara_player.media_player.mpv:Unpause callback called",
                "DEBUG:dakara_player.media_player.mpv:Resumed play",
            ],
        )

        # assert the call
        mpv_player.callbacks["resumed"].assert_called_with(
            self.playlist_entry["id"], 42
        )
        mocked_get_timing.assert_called_with()

    def test_init(self):
        """Test to initialize mpv player with custom config."""
        mpv_player, (mocked_player, _, _), _ = self.get_instance(
            {"mpv": {"key1": "value1"}}
        )
        self.assertEqual(mocked_player.key1, "value1")

    def test_play_invalid(self):
        """Test to play invalid action."""
        mpv_player, _, _ = self.get_instance()

        with self.assertRaisesRegex(ValueError, "Unexpected action to play: none"):
            mpv_player.play("none")

        mpv_player.player.play.assert_not_called()

    @patch("dakara_player.media_player.mpv.setattr")
    def test_set_player_from_dict(self, mocked_setattr):
        """Test to set properties"""
        mpv_player, (mocked_player, _, _), _ = self.get_instance()

        with self.assertLogs("dakara_player.media_player.mpv", "DEBUG") as logger:
            mpv_player.set_player_from_dict({"play": "foo", "bar": "baz"})

        self.assertListEqual(
            logger.output,
            [
                "DEBUG:dakara_player.media_player.mpv:Setting player "
                "with\n{'bar': 'baz',\n 'play': 'foo'}",
            ],
        )

        mocked_player.play.assert_called_with("foo")
        mocked_setattr.assert_called_with(mocked_player, "bar", "baz")

    @patch("dakara_player.media_player.mpv.setattr", side_effect=mpv.MPVError("error"))
    def test_set_player_from_dict_error(self, mocked_setattr):
        """Test to set properties"""
        mpv_player, (mocked_player, _, _), _ = self.get_instance()

        with self.assertLogs("dakara_player.media_player.mpv", "DEBUG") as logger:
            mpv_player.set_player_from_dict({"bar": "baz"})

        self.assertListEqual(
            logger.output,
            [
                "DEBUG:dakara_player.media_player.mpv:Setting player "
                "with\n{'bar': 'baz'}",
                "ERROR:dakara_player.media_player.mpv:Unable to set mpv player "
                "key 'bar' to value 'baz': error",
            ],
        )


class MediaPlayerMpvPost0330TestCase(MediaPlayerMpvModelTestCase):
    """Test the post 0.33.0 mpv player class unitary."""

    mpv_player_class = MediaPlayerMpvPost0330

    @patch.object(MediaPlayerMpvPost0330, "clear_playlist_entry")
    @patch.object(MediaPlayerMpvPost0330, "play")
    def test_handle_end_file_transition(self, mocked_play, mocked_clear_playlist_entry):
        """Test end file callback for after a transition screen."""
        # create instance
        mpv_player, (mocked_player, _, _), _ = self.get_instance()
        mpv_player.set_callback("finished", MagicMock())
        self.set_playlist_entry(mpv_player)
        mocked_player.playlist[0]["filename"] = str(get_temp_dir() / "transition.png")

        # call the method
        with self.assertLogs("dakara_player.media_player.mpv", "DEBUG") as logger:
            mpv_player.handle_end_file(
                {"event": "end-file", "reason": "eof", "playlist_entry_id": 1}
            )

        assert_no_errors(mpv_player)

        # assert effect on logs
        self.assertListEqual(
            logger.output,
            [
                "DEBUG:dakara_player.media_player.mpv:File end callback called",
                "DEBUG:dakara_player.media_player.mpv:Finished playing transition "
                "for 'Song title'",
            ],
        )

        # assert the call
        mocked_play.assert_called_with("song")
        mocked_clear_playlist_entry.assert_not_called()
        mpv_player.callbacks["finished"].assert_not_called()

    @patch.object(MediaPlayerMpvPost0330, "clear_playlist_entry")
    @patch.object(MediaPlayerMpvPost0330, "play")
    def test_handle_end_file_song(self, mocked_play, mocked_clear_playlist_entry):
        """Test end file callback for after a song."""
        # create instance
        mpv_player, (mocked_player, _, _), _ = self.get_instance()
        mpv_player.set_callback("finished", MagicMock())
        self.set_playlist_entry(mpv_player)

        # call the method
        with self.assertLogs("dakara_player.media_player.mpv", "DEBUG") as logger:
            mpv_player.handle_end_file(
                {"event": "end-file", "reason": "eof", "playlist_entry_id": 1}
            )

        assert_no_errors(mpv_player)

        # assert effect on logs
        self.assertListEqual(
            logger.output,
            ["DEBUG:dakara_player.media_player.mpv:File end callback called"],
        )

        # assert the call
        mocked_play.assert_not_called()
        mocked_clear_playlist_entry.assert_called_with()
        mpv_player.callbacks["finished"].assert_called_with(self.playlist_entry["id"])

    @patch.object(MediaPlayerMpvPost0330, "clear_playlist_entry")
    @patch.object(MediaPlayerMpvPost0330, "play")
    def test_handle_end_file_error(self, mocked_play, mocked_clear_playlist_entry):
        """Test end file callback for after an error screen."""
        # create instance
        mpv_player, (mocked_player, _, _), _ = self.get_instance()
        mpv_player.set_callback("finished", MagicMock())
        self.set_playlist_entry(mpv_player)

        # call the method
        with self.assertLogs("dakara_player.media_player.mpv", "DEBUG") as logger:
            mpv_player.handle_end_file(
                {"event": "end-file", "reason": "eof", "playlist_entry_id": 1}
            )

        assert_no_errors(mpv_player)

        # assert effect on logs
        self.assertListEqual(
            logger.output,
            ["DEBUG:dakara_player.media_player.mpv:File end callback called"],
        )

        # assert the call
        mocked_play.assert_not_called()
        mocked_clear_playlist_entry.assert_called_with()
        mpv_player.callbacks["finished"].assert_called_with(self.playlist_entry["id"])

    @patch.object(MediaPlayerMpvPost0330, "clear_playlist_entry")
    @patch.object(MediaPlayerMpvPost0330, "play")
    def test_handle_end_file_other(self, mocked_play, mocked_clear_playlist_entry):
        """Test end file callback for unknown state."""
        # create instance
        mpv_player, (mocked_player, _, _), _ = self.get_instance()
        mpv_player.set_callback("finished", MagicMock())
        self.set_playlist_entry(mpv_player)
        mocked_player.playlist[0]["filename"] = str(get_temp_dir() / "other")

        self.assertFalse(mpv_player.stop.is_set())

        # call the method
        with self.assertLogs("dakara_player.media_player.mpv", "DEBUG"):
            mpv_player.handle_end_file(
                {"event": "end-file", "reason": "eof", "playlist_entry_id": 1}
            )

        self.assertTrue(mpv_player.stop.is_set())
        exception_class, exception, _ = mpv_player.errors.get()
        self.assertIs(exception_class, InvalidStateError)
        self.assertIn("End file on an undeterminated state", str(exception))

        # assert the call
        mocked_play.assert_not_called()
        mocked_clear_playlist_entry.assert_not_called()
        mpv_player.callbacks["finished"].assert_not_called()


class MediaPlayerMpvPost0340TestCase(MediaPlayerMpvModelTestCase):
    """Test the post 0.34.0 mpv player class unitary."""

    mpv_player_class = MediaPlayerMpvPost0340

    @patch.object(MediaPlayerMpvPost0340, "get_version")
    def test_load_player(self, mocked_get_version):
        """Test to load the instance."""
        # create mock
        mocked_get_version.return_value = "0.34.0"

        # create instance
        mpv_player, _, _ = self.get_instance()

        # pre assert
        self.assertFalse(mpv_player.player_data.get("initializing", False))

        # call the method
        with self.assertLogs("dakara_player.media_player.mpv", "DEBUG") as logger:
            mpv_player.load_player()

        # assert outcome
        self.assertFalse(mpv_player.player_data.get("initializing", False))

        # assert the calls
        mocked_get_version.assert_called_with()

        # assert the logs
        self.assertListEqual(
            logger.output, ["INFO:dakara_player.media_player.mpv:mpv 0.34.0"]
        )

    @patch.object(MediaPlayerMpvPost0340, "get_timing")
    def test_handle_pause(self, mocked_get_timing):
        """Test pause callback."""
        # create instance
        mpv_player, _, _ = self.get_instance()
        mpv_player.set_callback("paused", MagicMock())
        self.set_playlist_entry(mpv_player)

        # create the mocks
        mocked_get_timing.return_value = 42

        # call the method
        with self.assertLogs("dakara_player.media_player.mpv", "DEBUG") as logger:
            mpv_player.handle_pause("pause", True)

        assert_no_errors(mpv_player)

        # assert effect on logs
        self.assertListEqual(
            logger.output,
            [
                "DEBUG:dakara_player.media_player.mpv:Pause callback called",
                "DEBUG:dakara_player.media_player.mpv:Paused",
            ],
        )

        # assert the call
        mpv_player.callbacks["paused"].assert_called_with(self.playlist_entry["id"], 42)
        mocked_get_timing.assert_called_with()

    @patch.object(MediaPlayerMpvPost0340, "get_timing")
    def test_handle_resumed(self, mocked_get_timing):
        """Test unpause callback."""
        # create instance
        mpv_player, _, _ = self.get_instance()
        mpv_player.set_callback("resumed", MagicMock())
        self.set_playlist_entry(mpv_player)

        # create the mocks
        mocked_get_timing.return_value = 42

        # call the method
        with self.assertLogs("dakara_player.media_player.mpv", "DEBUG") as logger:
            mpv_player.handle_pause("pause", False)

        assert_no_errors(mpv_player)

        # assert effect on logs
        self.assertListEqual(
            logger.output,
            [
                "DEBUG:dakara_player.media_player.mpv:Pause callback called",
                "DEBUG:dakara_player.media_player.mpv:Resumed play",
            ],
        )

        # assert the call
        mpv_player.callbacks["resumed"].assert_called_with(
            self.playlist_entry["id"], 42
        )
        mocked_get_timing.assert_called_with()


class TestMediaPlayerEntryMpv:
    def test_get_transition_data(self, media_player_entry):
        """Test to get a transition."""
        transition = get_transition_data(media_player_entry.items["transition"])

        assert transition == {
            "play": str(get_temp_dir() / "transition.png"),
            "sub_files": [str(get_temp_dir() / "transition.ass")],
            "end": "10",
        }

    def test_get_song_data(self, media_player_entry, mocker):
        """Test to get a song."""
        # mock to find a subtitle under the same stem
        mocker.patch.object(Path, "exists", return_value=True, autospec=True)

        song = get_song_data(media_player_entry.items["song"])

        assert song == {
            "play": str(get_temp_dir() / "file.mkv"),
            "sub_files": [str(get_temp_dir() / "file.ass")],
        }

    def test_get_song_data_no_subtitle(self, media_player_entry, mocker):
        """Test to get a song."""
        # mock to find no subtitles under the same stem
        mocker.patch.object(Path, "exists", return_value=False, autospec=True)

        song = get_song_data(media_player_entry.items["song"])

        assert song == {
            "play": str(get_temp_dir() / "file.mkv"),
        }

    def test_get_song_data_instrumental_file(
        self, media_player_entry_instrumental_file, mocker
    ):
        """Test to get a song with instrumental file."""
        mocker.patch.object(Path, "exists", return_value=True, autospec=True)

        song = get_song_data(media_player_entry_instrumental_file.items["song"])

        assert song == {
            "play": str(get_temp_dir() / "file.mkv"),
            "sub_files": [str(get_temp_dir() / "file.ass")],
            "audio_files": [str(get_temp_dir() / "file.mka")],
        }

    def test_get_song_data_instrumental_track(
        self, media_player_entry_instrumental_track, mocker
    ):
        """Test to get a song with instrumental track."""
        mocker.patch.object(Path, "exists", return_value=True, autospec=True)

        song = get_song_data(media_player_entry_instrumental_track.items["song"])

        assert song == {
            "play": str(get_temp_dir() / "file.mkv"),
            "sub_files": [str(get_temp_dir() / "file.ass")],
            "audio": 2,
        }


def test_get_idle_data(idle):
    """Test to get idle screen data."""
    data = get_idle_data(idle)

    assert data == {
        "play": str(get_temp_dir() / "idle.png"),
        "sub_files": [str(get_temp_dir() / "idle.ass")],
    }
