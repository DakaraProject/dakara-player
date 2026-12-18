"""Types coming from the server."""

from typing import TypedDict


class WorkAlternativeTitle(TypedDict):
    title: str


class WorkType(TypedDict):
    id: int
    name: str
    name_plural: str
    query_name: str
    icon_name: str


class Work(TypedDict):
    id: int
    title: str
    subtitle: str | None
    alternative_titles: list[WorkAlternativeTitle]
    work_type: WorkType


class WorkLink(TypedDict):
    id: int
    work: Work
    link_type: str
    link_type_number: int | None
    episodes: str | None


class Artist(TypedDict):
    id: int
    name: str


class Song(TypedDict):
    title: str
    duration: int
    artists: list[Artist]
    works: list[WorkLink]
    file_path: str
    instrumental_file: str
    instrumental_track: int


class User(TypedDict):
    id: int
    username: str


class PlaylistEntry(TypedDict):
    id: int
    song: Song
    date_created: str
    owner: User
    use_instrumental: bool
