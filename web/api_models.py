from typing import Any, Literal

from pydantic import BaseModel


class MediaAuthor(BaseModel):
    name: str
    href: str
    avatar: str | None = None


class MediaItem(BaseModel):
    id: str
    kind: Literal['photo', 'video', 'link']
    image: str
    thumbnailUrl: str | None = None
    alt: str
    width: int | None = None
    height: int | None = None
    author: MediaAuthor | None = None
    tags: list[str]
    publishedAt: str
    sourceUrl: str | None = None
    gameCodes: list[str] = []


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
    source: Literal['community', 'hoyolab'] = 'community'
    gameCode: str | None = None
    gameName: str | None = None


class PlayerCharacter(BaseModel):
    name: str
    href: str | None = None
    portrait: str | None = None
    description: str | None = None
    primary: bool | None = None
    catalogId: str | None = None
    gameCode: str | None = None
    gameName: str | None = None
    birthMonth: int | None = None
    birthDay: int | None = None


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


class Tag(BaseModel):
    id: int
    name: str
    aliases: list[str] = []
    characterIds: list[str] = []


class Game(BaseModel):
    code: str
    name: str


class CharacterOwner(BaseModel):
    id: int
    name: str
    href: str


class Character(BaseModel):
    id: int
    name: str
    catalogId: str | None = None
    gameCode: str | None = None
    gameName: str | None = None
    birthMonth: int | None = None
    birthDay: int | None = None
    birthDate: str | None = None
    photo: str | None = None
    description: str | None = None
    isPrimary: bool
    position: str | None = None
    affiliations: list[str] = []
    owner: CharacterOwner
    wikiUrl: str | None = None
    tags: list[Tag] = []
    media: list[MediaItem] | None = None


class NewsMediaItem(BaseModel):
    url: str
    width: int
    height: int


class NewsDetails(NewsItem):
    content: str
    coverImage: str | None = None
    coverAlt: str | None = None
    tags: list[str] = []
    media: list[NewsMediaItem] = []


class CatalogMetadata(BaseModel):
    id: str
    name: str


class TierListCatalogCharacter(BaseModel):
    id: str
    name: str
    game: str
    birthMonth: int | None = None
    birthDay: int | None = None
    region: CatalogMetadata
    element: CatalogMetadata
    gender: CatalogMetadata
    rarity: int | None = None
    release: int | None = None
    image: str
    availability: str = 'playable'
    affiliations: list[CatalogMetadata] = []


class CanonicalCharacterOwner(CharacterOwner):
    characterId: int
    characterHref: str
    roleName: str
    isPrimary: bool


class CanonicalCharacter(TierListCatalogCharacter):
    owners: list[CanonicalCharacterOwner] = []
    tags: list[Tag] = []
    media: list[MediaItem] = []


class TierListPreviewRow(BaseModel):
    tier: str
    characters: list[TierListCatalogCharacter]


class TierListSummary(BaseModel):
    id: int
    title: str
    authorNote: str | None = None
    owner: CharacterOwner
    games: list[str]
    rankedCount: int
    totalCount: int
    updatedAt: str
    href: str
    previewRows: list[TierListPreviewRow] = []


class TierListEntry(BaseModel):
    characterId: str
    tier: str
    position: int
    character: TierListCatalogCharacter | None = None


class TierList(TierListSummary):
    entries: list[TierListEntry]
    tierDescriptions: dict[str, str]


class CalendarEvent(BaseModel):
    id: str
    kind: Literal['event', 'banner', 'stream', 'activity', 'player_birthday', 'character_birthday']
    title: str
    start: str
    end: str
    gameCode: str | None = None
    gameName: str | None = None
    description: str | None = None
    href: str | None = None
    playerSlug: str | None = None
    characterSlug: str | None = None
    image: str | None = None
    cycleSummary: str | None = None
    details: dict[str, Any] | None = None


class LoreGame(BaseModel):
    key: str
    name: str
    title: str
    description: str
    entryCount: int


class LoreEntry(BaseModel):
    game: str
    date: str
    title: str
    text: str
    source: int
    sourceUrl: str


class LorePage(BaseModel):
    games: list[LoreGame]
    selectedGame: str
    selectedGameName: str
    entries: list[LoreEntry]


class CloudWord(BaseModel):
    text: str
    count: int
    x: float
    y: float
    size: float
    tone: int


class GraphEdge(BaseModel):
    source: str
    target: str
    count: int
    score: float
    strength: float


class GraphRelated(BaseModel):
    word: str
    count: int
    score: float


class GraphNode(BaseModel):
    word: str
    count: int
    x: float
    y: float
    radius: float
    font_size: float
    community: int
    related: list[GraphRelated]


class GraphCommunity(BaseModel):
    id: int
    label: str


class InsightMap(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    communities: list[GraphCommunity]


class InsightsPeriod(BaseModel):
    messages: int
    words: int
    authors: int
    first_date: str | None = None
    last_date: str | None = None
    date_range: str
    cloud: list[CloudWord]
    map: InsightMap


class InsightsPage(BaseModel):
    source_name: str
    years: list[str]
    selected_period: str
    insights: InsightsPeriod


class CommandItem(BaseModel):
    usage: str
    description: str


class CommandGroup(BaseModel):
    name: str
    description: str
    admin: bool = False
    commands: list[CommandItem]


class PublicStats(BaseModel):
    users: int
    characters: int
    tags: int
    media: int


class SearchResult(BaseModel):
    kind: Literal['media', 'player', 'character', 'tag', 'news', 'tierlist']
    id: str
    title: str
    subtitle: str | None = None
    href: str


class SearchResponse(BaseModel):
    query: str
    groups: dict[str, list[SearchResult]]
