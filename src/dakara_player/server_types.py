"""Types coming from the server."""

from typing import NotRequired, TypedDict


class WorkAlternativeTitleType(TypedDict):
    title: str


class WorkTypeType(TypedDict):
    id: int
    name: NotRequired[str]
    name_plural: NotRequired[str]
    query_name: str
    icon_name: NotRequired[str]


class WorkType(TypedDict):
    id: int
    title: str
    subtitle: str | None
    alternative_titles: list[WorkAlternativeTitleType]
    work_type: WorkTypeType


class SongWorkLinkType(TypedDict):
    id: int
    work: WorkType
    link_type: str
    link_type_number: int | None
    episodes: str | None


class ArtistType(TypedDict):
    id: int
    name: str


class SongType(TypedDict):
    title: str
    duration: int
    artists: list[ArtistType]
    works: list[SongWorkLinkType]
    file_path: str
    instrumental_file: str
    instrumental_track: int


class UserType(TypedDict):
    id: int
    username: str


class PlaylistEntryType(TypedDict):
    id: int
    song: SongType
    date_created: str
    owner: UserType
    use_instrumental: bool
