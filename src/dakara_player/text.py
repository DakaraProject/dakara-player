"""Generate text screens."""

import json
import logging
from dataclasses import dataclass, field
from importlib.resources import as_file, files
from pathlib import Path
from typing import Any, Sequence, cast

from dakara_base.exceptions import DakaraError
from jinja2 import (
    BaseLoader,
    ChoiceLoader,
    Environment,
    FileSystemLoader,
    PackageLoader,
)

from dakara_player.filters import filter_duration_hhmm, filter_duration_ss

ICON_MAP_FILE = "line-awesome.json"
"""Name of the icon map file."""

LINK_TYPE_NAMES = {
    "OP": "Opening",
    "ED": "Ending",
    "IN": "Insert song",
    "IS": "Image song",
}
"""Mapping between link type short and long versions."""

logger = logging.getLogger(__name__)


@dataclass
class TextGenerator:
    """Generator for text screens.

    It populates text contents that are used for idle, transition, or error
    screens. It uses Jinja under the hood, and can use templates from a custom
    directory, or from a fallback package.

    By instance, let's say you have the following directory structure:

    - `dakara_player.resources.templates` (package)
        - `idle.ass`
        - `error.ass`
        - `transition.ass`
    - `/directory/custom`
        - `transition.ass`

    and you use the following configuration:

    >>> from pathlib import Path
    >>> generator = TextGenerator(
    ...     package="dakara_player.resources.templates",
    ...     directory=Path("/directory/custom"),
    ...     filenames={
    ...         "idle": "idle.ass",
    ...         "transition": "transition.ass",
    ...     },
    ... )  # doctest: +SKIP

    you will have the following result:

    >>> generator.load()  # doctest: +SKIP
    >>> generator.get_text(
    ...     "idle",
    ...     {
    ...         "notes": [
    ...             "line1",
    ...             "line2",
    ...         ],
    ...     },
    ... )  # doctest: +SKIP
    '<content of ASS file>'
    """

    package: str
    """Package checked for text templates by default."""

    directory: Path = field(default_factory=Path)
    """Custom directory checked for text templates."""

    filenames: dict[str, str] = field(default_factory=dict)
    """Dictionary of text templates filenames. The key is the template name,
    the value the template file name.
    """

    environment: Environment | None = field(init=False, default=None)
    """Environment for Jinja2."""

    icon_map: dict[str, str] = field(init=False, default_factory=dict)
    """Map of icons. Keys are icon name, values are icon character."""

    def load(self) -> None:
        """Load the different parts of the class.

        Here are the actions with side effect.
        """
        # load icon mapping
        self.load_icon_map()

        # load templates
        self.load_templates()

    def load_icon_map(self) -> None:
        """Load the icon map."""
        with as_file(files("dakara_player.resources").joinpath(ICON_MAP_FILE)) as file:
            self.icon_map = json.loads(file.read_text())

    def load_templates(self) -> None:
        """Set up Jinja environment."""
        logger.debug("Loading text templates")

        # create loaders
        loaders = [
            FileSystemLoader(self.directory),
            PackageLoader(*separate_package_last_directory(self.package)),
        ]

        # create Jinja2 environment
        self.environment = Environment(loader=ChoiceLoader(loaders))

        # add filter for converting font icon name to character
        self.environment.filters["icon"] = self.convert_icon

        # add filter for work link type complete name
        self.environment.filters["link_type_name"] = self.convert_link_type_name

        # add filter for duration
        self.environment.filters["duration_hhmm"] = filter_duration_hhmm
        self.environment.filters["duration_ss"] = filter_duration_ss

        # check loaded templates
        for name, file_name in self.filenames.items():
            self.check_template(name, file_name)

    def get_environment_loaders(self) -> Sequence[BaseLoader]:
        """Return the different loaders used by Jinja.

        Returns:
            list: List of the different loaders.
        """
        assert self.environment is not None
        assert self.environment.loader is not None
        loader = cast(ChoiceLoader, self.environment.loader)
        return loader.loaders

    def check_template(self, template_name: str, file_name: str) -> None:
        """Check if a template is accessible either custom or default.

        Args:
            template_name: Name of the text template.
            file_name: Name of the text template file.

        Raises:
            TemplateNotFoundError: If the template can neither be found on
                custom loader, nor default loader.
        """
        loader_custom, loader_default = self.get_environment_loaders()

        if file_name in loader_custom.list_templates():
            logger.debug(
                "Loading custom %s text template file '%s'", template_name, file_name
            )
            return

        if file_name in loader_default.list_templates():
            logger.debug(
                "Loading default %s text template file '%s'", template_name, file_name
            )
            return

        raise TemplateNotFoundError(
            f"No {template_name} text template file found for '{file_name}'"
        )

    def convert_icon(self, name: str) -> str:
        """Convert the name of an icon to its code.

        Args:
            name: Name of the icon.

        Returns:
            Corresponding character.
        """
        if name is None:
            return ""

        return chr(int(self.icon_map.get(name, "0020"), 16))

    @staticmethod
    def convert_link_type_name(link_type: str) -> str:
        """Convert the short name of a link type to its long name.

        Args:
            link_type: Short name of the link type.

        Returns:
            Long name of the link type.
        """
        return LINK_TYPE_NAMES[link_type]

    def get_text(self, template_name: str, data: dict[str, Any]) -> str:
        """Generate the text for the desired template.

        Args:
            template_name: Name of the text template.
            data: Values to pass to the template.

        Returns:
            Generated text from the template with provided values.
        """
        assert self.environment is not None
        return self.environment.get_template(self.filenames[template_name]).render(
            **data
        )


def separate_package_last_directory(package: str) -> tuple[str, str]:
    """Separate last directory from package.

    Args:
        package: Package.

    Returns:
        A tuple containing:
        - Package without last directory.
        - Last directory.
    """
    *package_list, package_directory = package.split(".")
    return ".".join(package_list), package_directory


class TemplateNotFoundError(DakaraError, FileNotFoundError):
    """Error raised when a template cannot be found."""
