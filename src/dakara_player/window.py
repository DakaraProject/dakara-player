"""Manage a window."""

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from threading import Event, Thread
from typing import Any, ClassVar, Self, Type

try:
    import tkinter

except ImportError:
    tkinter = None  # type: ignore


logger = logging.getLogger(__name__)


@dataclass
class BaseWindowManager(ABC):
    """Abstract class for window manager."""

    GREETINGS: ClassVar[str] = "Abstract window manager selected"
    """Message displayed when creating the class."""

    title: str = "No title"
    """Title of the window."""

    fullscreen: bool = False
    """If `True`, the window is fullscreen."""

    disabled: bool = False
    """If `True`, no window are displayed."""

    @staticmethod
    @abstractmethod
    def is_available() -> bool:
        """Tell if this window manager can be initialized.

        Returns:
            `True` if the window managen can be initialized.


        Raises:
            WindowManagerNotAvailableError: If no window manager is available.
        """
        raise NotImplementedError

    def __post_init__(self) -> None:
        if not self.is_available():
            raise WindowManagerNotAvailableError(
                "This window manager cannot be initialized"
            )

        logger.debug(self.GREETINGS)

    def __enter__(self) -> Self:
        self.open()
        return self

    def __exit__(self, *args: Any, **kwargs: Any) -> None:
        self.close()

    @abstractmethod
    def open(self) -> None:
        """Open the window."""
        raise NotImplementedError

    @abstractmethod
    def close(self) -> None:
        """Close the window."""
        raise NotImplementedError

    @abstractmethod
    def get_id(self) -> int | None:
        """Get window ID.

        Retuns:
            ID of the window. `None` if there are no windows.
        """
        raise NotImplementedError


@dataclass
class DummyWindowManager(BaseWindowManager):
    """Dummy window manager.

    It never creates a window and is always available.
    """

    GREETINGS: ClassVar[str] = "Dummy window manager selected"
    """Message displayed when creating the class."""

    @staticmethod
    def is_available() -> bool:
        """Tell if this window manager can be initialized.

        Returns:
            `True` if the window managen can be initialized.
        """
        return True

    def open(self) -> None:
        """Open the window."""

    def close(self) -> None:
        """Close the window."""

    def get_id(self) -> int | None:
        """Get window ID.

        Retuns:
            The ID is always `None`.
        """
        return None


@dataclass
class TkWindowManager(BaseWindowManager):
    """Tkinter window manager.

    Uses the Python default GUI library Tkinter.

    The window is created in a separate thread and checks every
    `ACTUALIZE_INTERVAL` if it has to close (using an event set by the `close`
    method). This indirect approach works well, even if the window doesn't
    close immediately at shutdown. A more direct approach was tried using
    `generate_event`, but this messes up the destruction order and leads to a
    crash of the interpreter. Using `quit` instead of `destroy` as a workaround
    was problematic for tests, as the method doesn't cleanup after itself,
    making impossible to close a second window.

    See:
        https://stackoverflow.com/q/66529633/4584444
    """

    GREETINGS: ClassVar[str] = "Tk window selected"
    """Message displayed when creating the class."""

    ACTUALIZE_INTERVAL = 1000
    """Interval between two checks if the window has to close."""

    window_thread: Thread = field(init=False)
    """Thread for the window."""

    stop: Event = field(init=False, default_factory=Event)
    """If set, destroy the window."""

    ready: Event = field(init=False, default_factory=Event)
    """Set when the window is ready to be used."""

    id: int | None = None
    """ID of the window."""

    @staticmethod
    def is_available() -> bool:
        """Tell if this window manager can be initialized.

        Returns:
            `True` if the window managen can be initialized.
        """
        return tkinter is not None

    def __post_init__(self) -> None:
        super().__post_init__()
        self.window_thread = Thread(target=self.create_window)

    def create_window(self) -> None:
        """Create the window.

        Must be called in its own thread.
        """

        class TkWindow(tkinter.Tk):
            """Custom Tk window."""

            def __init__(
                self,
                stop: Event,
                title: str,
                fullscreen: bool,
                *args: Any,
                **kwargs: Any,
            ) -> None:
                super().__init__(*args, **kwargs)
                self.stop: Event = stop
                self.title(title)
                self.configure(width=1024, height=576, bg="black", cursor="none")
                self.resizable(True, True)
                self.attributes("-fullscreen", fullscreen)
                self.after(TkWindowManager.ACTUALIZE_INTERVAL, self.actualize)

            def actualize(self) -> None:
                """Check if the window has to be closed periodically."""
                if self.stop.is_set():
                    self.destroy()
                    return

                self.after(TkWindowManager.ACTUALIZE_INTERVAL, self.actualize)

        logger.debug("Creating Tk window thread")
        window = TkWindow(self.stop, self.title, self.fullscreen)
        self.id = window.winfo_id()

        # allow to not draw the window for testing purposes
        if self.disabled:
            window.withdraw()

        self.ready.set()
        window.mainloop()

    def open(self) -> None:
        """Open the window."""
        logger.debug("Creating Tk window")
        self.window_thread.start()

    def close(self) -> None:
        """Close the window."""
        self.ready.wait()
        logger.debug("Closing Tk window")
        self.stop.set()
        self.window_thread.join()

    def get_id(self) -> int | None:
        """Get window ID.

        Retuns:
            ID of the window.
        """
        self.ready.wait()
        logger.debug("Getting Tk window ID")
        return self.id


def get_window_manager_class() -> Type[BaseWindowManager]:
    """Give an available window manager class.

    Returns:
        Tries to return `TkWindowManager`, fallbacks to
        `DummyWindowManager`.
    """
    if TkWindowManager.is_available():
        return TkWindowManager

    return DummyWindowManager


WindowManager: Type[BaseWindowManager] = get_window_manager_class()
"""Available window manager class."""


class WindowManagerNotAvailableError(Exception):
    """Error when initializing an unavailable window manager."""
