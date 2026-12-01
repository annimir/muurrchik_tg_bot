from typing import Literal

from pydantic import BaseModel


class MediaAuthor(BaseModel):
    name: str
    href: str
    avatar: str | None = None


class MediaItem(BaseModel):
    id: str
    kind: Literal['photo', 'video', 'link']
    image: str
    alt: str
    author: MediaAuthor | None = None
    tags: list[str]
    publishedAt: str
    sourceUrl: str | None = None


class MediaPage(BaseModel):
    items: list[MediaItem]
    page: int
    pages: int
    total: int


class NewsItem(BaseModel):
    id: str
    title: str
    description: str
    publishedAt: str
    href: str | None = None
    authorSlug: str | None = None


class PlayerCharacter(BaseModel):
    name: str
    href: str | None = None
    portrait: str | None = None
    description: str | None = None
    primary: bool | None = None


class PlayerSummary(BaseModel):
    slug: str
    name: str
    avatar: str | None = None
    role: str | None = None
    games: list[str] | None = None
    characters: list[PlayerCharacter]


class PlayerTierlist(BaseModel):
    title: str
    game: str | None = None
    href: str | None = None


class PlayerProfile(PlayerSummary):
    bio: str | None = None
    birthday: str | None = None
    tierlists: list[PlayerTierlist]
    media: list[MediaItem]
    news: list[NewsItem]
