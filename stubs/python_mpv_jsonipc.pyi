from typing import Any, Callable, type_check_only

@type_check_only
class MPV:
    mpv_version: str
    fullscreen: bool
    force_window: str
    input_default_bindings: bool
    osc: bool
    osd_level: int
    title: str
    demuxer_lavf_o: str
    image_display_duration: str
    time_pos: int | None
    playlist: list[dict[str, Any]]
    pause: bool
    sub_files: list[str]
    audio_files: list[str]
    audio: str | int
    end: str | int
    duration: int
    path: str
    track_list: list[dict[str, Any]]
    def __init__(
        self,
        start_mpv: bool = True,
        ipc_socket: str | None = None,
        mpv_location: str | None = None,
        log_handler: Callable[[str, str, str], None] | None = None,
        loglevel: str | None = None,
        quit_callback: Callable[..., None] | None = None,
        start_retries: int = 5,
        start_retry_delay_ms: int = 1000,
        diagnose_start_failures: bool = True,
    ) -> None: ...
    def terminate(self) -> None: ...
    def bind_event(
        self, name: str, function: Callable[[dict[str, Any]], None]
    ) -> None: ...
    def bind_property_observer(
        self, name: str, function: Callable[[str, bool], None]
    ) -> None: ...
    def play(self, path: str) -> None: ...

@type_check_only
class MPVError(BaseException):
    pass
