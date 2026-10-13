"""Specific tags for videos (`rust`, `woodworking`, `f1`) and their canonical vocabulary.

A tag has a slug, its normalized and unique key (`slugify`: lowercase words joined by
hyphens, accents dropped, `c++` as `c-plus-plus`), and a label to show. Other spellings
map to a tag through `tag_aliases`, so variants of one idea share a tag.

`resolve_tag(session, text)` turns any spelling into its canonical tag, in this order:

1. a tag whose slug is the text's slug;
2. an alias with that slug;
3. a tag or alias spelled the same apart from hyphens (`wood-working` is
   `woodworking`, `node-js` is `nodejs`); the new spelling is recorded as an alias;
4. when an embedder is passed, the existing tag whose embedding is most similar to the
   text's, if the cosine similarity reaches the threshold (`TAG_MERGE_THRESHOLD`,
   0.92 by default); the spelling is recorded as an alias, as in 3;
5. otherwise, a new tag labelled with the text (and embedded, if there is an embedder).

Aliases are checked before embeddings, so an alias made by hand (source 'user') always
wins over a similarity match.

Every tag stores the embedding of its label and the model that made it (the same model
as videos and topics). A tag without one (made before embeddings existed, or while the
embedder failed) just doesn't take part in step 4; `refresh_tag_embeddings` gives it one,
and re-embeds all after an `EMBEDDING_MODEL` change (the worker calls it).

Videos link to tags in `video_tags`, with a source: `llm` (proposed by the tagger in
homefeed_core.llm_tags, with the model's confidence and the prompt version) or `manual`
(added by hand, confidence 1). `set_llm_tags` replaces a video's LLM links on each
retagging and leaves manual links alone. A link with `removed_at` set is a tombstone,
removed by hand (`remove_video_tag`): retagging never brings it back, and readers
(`get_video_tags`) skip it. `add_manual_tag` adds a tag by hand, clearing a tombstone.
"""

import logging
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, cast

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from homefeed_core.embeddings import Embedding, EmbeddingProvider, serialize_embedding
from homefeed_core.gateway.events import format_timestamp

logger = logging.getLogger(__name__)

# Longer proposals are sentences, not tags.
LABEL_MAX_LENGTH = 50

# Cosine similarity from which a proposed tag is another spelling of an existing one.
# Conservative: a wrong merge hides a distinction, a missed one only leaves a duplicate
# for the user to merge by hand. Measured with bge-small-en-v1.5 on short labels:
# plurals and spelling variants score 0.93+ ("formula 1" / "formula one" 0.96), but
# related, distinct tags reach 0.90 ("nba" / "basketball"), and abbreviations often
# score lower than that ("js" / "javascript" 0.87), so those are left to the prompt's
# list of existing tags and to merges by hand.
DEFAULT_MERGE_THRESHOLD = 0.92

TagSource = Literal["llm", "manual"]


@dataclass(frozen=True)
class Tag:
    id: int
    slug: str
    label: str


@dataclass(frozen=True)
class ProposedTag:
    """A tag as proposed for a video (by the LLM, or typed by hand), before resolution."""

    label: str
    confidence: float  # 0 to 1


@dataclass(frozen=True)
class VideoTag:
    """A tag on a video."""

    tag_id: int
    slug: str
    label: str
    source: TagSource
    confidence: float  # 1 for manual tags


def slugify(value: str) -> str:
    """The slug of a tag spelling: lowercase, accents dropped, words joined by hyphens
    ("Dovetail Joints" -> "dovetail-joints", "Pokémon" -> "pokemon", "C++" ->
    "c-plus-plus"). Empty when nothing is left (e.g. only punctuation)."""
    value = unicodedata.normalize("NFKD", value.strip().lstrip("#"))
    # Only Latin diacritics: other combining marks (e.g. kana voicing) change the letter.
    value = unicodedata.normalize("NFC", re.sub("[̀-ͯ]", "", value)).casefold()
    value = re.sub("['’]", "", value)  # "women's" -> "womens"
    value = value.replace("&", " and ").replace("+", " plus ").replace("#", " sharp ")
    return re.sub(r"[\W_]+", "-", value).strip("-")


def clean_label(value: str) -> str:
    """How a proposed spelling is shown: whitespace collapsed, a leading "#" dropped."""
    return " ".join(value.strip().lstrip("#").split())


def is_usable(value: str) -> bool:
    """Whether `value` can be a tag: it has a slug and isn't over-long."""
    label = clean_label(value)
    return bool(slugify(label)) and len(label) <= LABEL_MAX_LENGTH


def get_tag(session: Session, slug: str) -> Tag | None:
    """The tag with this exact slug, or None."""
    row = session.execute(
        text("SELECT id, slug, label FROM tags WHERE slug = :slug"), {"slug": slug}
    ).one_or_none()
    return None if row is None else Tag(*row)


def find_tag(session: Session, value: str) -> Tag | None:
    """The existing tag `value` resolves to by slug, alias or spelling (steps 1 to 3 of
    `resolve_tag`), without writing anything; None when it would be a new tag or needs an
    embedding to decide."""
    tag, _ = _match(session, slugify(clean_label(value)))
    return tag


def resolve_tag(
    session: Session,
    value: str,
    *,
    embedder: EmbeddingProvider | None = None,
    threshold: float = DEFAULT_MERGE_THRESHOLD,
    embedding: Embedding | None = None,
    now: datetime | None = None,
) -> Tag | None:
    """The canonical tag for a spelling, found or created (see the module docstring).
    None when `value` isn't usable as a tag (`is_usable`).

    With an `embedder`, spellings without a slug or alias match are embedded and matched
    by similarity (`threshold`), and a new tag is stored with its embedding. `embedding`
    is the vector of the cleaned label when the caller has embedded it already (in a
    batch, see `set_llm_tags`). If embedding fails, the tag is resolved without it."""
    if not is_usable(value):
        return None
    label = clean_label(value)
    slug = slugify(label)
    tag, needs_alias = _match(session, slug)
    if tag is None and embedder is not None:
        if embedding is None:
            embedding = _embed_labels(embedder, [label])[0]
        if embedding is not None:
            tag = _match_embedding(session, embedder, embedding, threshold)
            needs_alias = tag is not None
    if tag is not None:
        if needs_alias:
            _add_alias(session, slug, tag, now=now)
        return tag
    row = session.execute(
        text(
            """
            INSERT INTO tags (slug, label, embedding, embedding_model, created_at, updated_at)
            VALUES (:slug, :label, :embedding, :model, :now, :now)
            RETURNING id
            """
        ),
        {
            "slug": slug,
            "label": label,
            "embedding": None if embedding is None else serialize_embedding(embedding),
            "model": None if embedding is None or embedder is None else embedder.model,
            "now": format_timestamp(now or datetime.now(UTC)),
        },
    ).one()
    return Tag(row[0], slug, label)


def _match(session: Session, slug: str) -> tuple[Tag | None, bool]:
    """(existing tag for `slug` by slug, alias or spelling, whether `slug` should become
    an alias of it)."""
    if not slug:
        return None, False
    tag = get_tag(session, slug)
    if tag is not None:
        return tag, False
    row = session.execute(
        text(
            """
            SELECT t.id, t.slug, t.label FROM tag_aliases AS a JOIN tags AS t ON t.id = a.tag_id
            WHERE a.alias = :slug
            """
        ),
        {"slug": slug},
    ).one_or_none()
    if row is not None:
        return Tag(*row), False
    # Spelled the same apart from hyphens. The oldest tag wins if several do.
    row = session.execute(
        text(
            """
            SELECT id, slug, label FROM tags WHERE replace(slug, '-', '') = :compact
            UNION ALL
            SELECT t.id, t.slug, t.label FROM tag_aliases AS a JOIN tags AS t ON t.id = a.tag_id
            WHERE replace(a.alias, '-', '') = :compact
            ORDER BY id LIMIT 1
            """
        ),
        {"compact": slug.replace("-", "")},
    ).one_or_none()
    if row is not None:
        return Tag(*row), True
    return None, False


def _match_embedding(
    session: Session, embedder: EmbeddingProvider, embedding: Embedding, threshold: float
) -> Tag | None:
    """The tag embedded by `embedder`'s model most similar to `embedding`, if it reaches
    `threshold`. Tags without an embedding, or with one of another model, are skipped."""
    row = session.execute(
        text(
            """
            SELECT id, slug, label, 1.0 - vec_distance_cosine(embedding, :embedding) AS similarity
            FROM tags WHERE embedding_model = :model AND embedding IS NOT NULL
            ORDER BY similarity DESC, id LIMIT 1
            """
        ),
        {"embedding": serialize_embedding(embedding), "model": embedder.model},
    ).one_or_none()
    if row is None or row.similarity < threshold:
        return None
    return Tag(row.id, row.slug, row.label)


def _embed_labels(embedder: EmbeddingProvider, labels: Sequence[str]) -> list[Embedding | None]:
    """One embedding per label in a single call, or Nones if the embedder fails (tags
    then work without embeddings until `refresh_tag_embeddings`)."""
    if not labels:
        return []
    try:
        vectors = embedder.embed(labels)
    except Exception:
        logger.exception("Could not embed %d tag labels; resolving without embeddings", len(labels))
        return [None] * len(labels)
    return list(vectors)


def refresh_tag_embeddings(session: Session, embedder: EmbeddingProvider) -> list[int]:
    """Embed the labels of tags without an embedding from `embedder`'s model: new ones
    made without an embedder, and all after an `EMBEDDING_MODEL` change. Returns the ids
    of the tags embedded."""
    rows = session.execute(
        text(
            """
            SELECT id, label FROM tags
            WHERE embedding IS NULL OR embedding_model IS NOT :model ORDER BY id
            """
        ),
        {"model": embedder.model},
    ).all()
    if not rows:
        return []
    vectors = embedder.embed([label for _, label in rows])
    session.execute(
        text("UPDATE tags SET embedding = :embedding, embedding_model = :model WHERE id = :id"),
        [
            {"id": tag_id, "embedding": serialize_embedding(vector), "model": embedder.model}
            for (tag_id, _), vector in zip(rows, vectors, strict=True)
        ],
    )
    return [tag_id for tag_id, _ in rows]


def top_tag_labels(session: Session, limit: int) -> list[str]:
    """The labels of the `limit` tags on the most videos (removed links don't count),
    alphabetical so the same set always reads the same."""
    rows = session.execute(
        text(
            """
            SELECT t.label FROM tags AS t JOIN video_tags AS vt ON vt.tag_id = t.id
            WHERE vt.removed_at IS NULL
            GROUP BY t.id ORDER BY count(*) DESC, t.id LIMIT :limit
            """
        ),
        {"limit": limit},
    )
    return sorted((label for (label,) in rows), key=lambda label: (label.casefold(), label))


def _add_alias(session: Session, alias: str, tag: Tag, *, now: datetime | None = None) -> None:
    """Record `alias` (a slug) as another spelling of `tag`, found automatically."""
    session.execute(
        text(
            """
            INSERT INTO tag_aliases (alias, tag_id, source, created_at)
            VALUES (:alias, :tag_id, 'auto', :now)
            ON CONFLICT (alias) DO NOTHING
            """
        ),
        {"alias": alias, "tag_id": tag.id, "now": format_timestamp(now or datetime.now(UTC))},
    )


def set_llm_tags(
    session: Session,
    video_id: str,
    proposals: Sequence[ProposedTag],
    *,
    prompt_version: int,
    embedder: EmbeddingProvider | None = None,
    threshold: float = DEFAULT_MERGE_THRESHOLD,
    now: datetime | None = None,
) -> list[Tag]:
    """Make `proposals` the LLM tags of `video_id`, resolving each to its canonical tag.

    LLM links the proposals no longer include are dropped. Manual links and tombstones
    are kept as they are: a proposal for a tag the user added or removed by hand changes
    nothing. Proposals resolving to the same tag keep the highest confidence. Returns
    the resolved tags, most confident first.

    With an `embedder`, the proposals that need an embedding to resolve are embedded
    together in one call (see `resolve_tag`).
    """
    timestamp = format_timestamp(now or datetime.now(UTC))
    confidences: dict[int, float] = {}
    resolved: dict[int, Tag] = {}
    ranked = sorted(proposals, key=lambda p: -p.confidence)
    embeddings: dict[str, Embedding | None] = {}
    if embedder is not None:
        unmatched = list(
            dict.fromkeys(
                clean_label(p.label)
                for p in ranked
                if is_usable(p.label) and find_tag(session, p.label) is None
            )
        )
        embeddings = dict(zip(unmatched, _embed_labels(embedder, unmatched), strict=True))
    for proposal in ranked:
        label = clean_label(proposal.label)
        tag = resolve_tag(
            session,
            proposal.label,
            # Without a vector (the batch failed) a proposal is resolved without
            # embeddings rather than embedded again one by one.
            embedder=embedder if embeddings.get(label) is not None else None,
            threshold=threshold,
            embedding=embeddings.get(label),
            now=now,
        )
        if tag is None or tag.id in resolved:
            continue
        resolved[tag.id] = tag
        confidences[tag.id] = min(1.0, max(0.0, proposal.confidence))
    session.execute(
        text(
            """
            DELETE FROM video_tags
            WHERE video_id = :video_id AND source = 'llm' AND removed_at IS NULL
              AND tag_id NOT IN :tag_ids
            """
        ).bindparams(bindparam("tag_ids", expanding=True)),
        # An empty IN list would match nothing; -1 is no tag id.
        {"video_id": video_id, "tag_ids": list(resolved) or [-1]},
    )
    for tag_id, confidence in confidences.items():
        session.execute(
            text(
                """
                INSERT INTO video_tags (video_id, tag_id, source, confidence, prompt_version,
                                        tagged_at)
                VALUES (:video_id, :tag_id, 'llm', :confidence, :version, :now)
                ON CONFLICT (video_id, tag_id) DO UPDATE SET
                    confidence = excluded.confidence,
                    prompt_version = excluded.prompt_version,
                    tagged_at = excluded.tagged_at
                WHERE video_tags.source = 'llm' AND video_tags.removed_at IS NULL
                """
            ),
            {
                "video_id": video_id,
                "tag_id": tag_id,
                "confidence": confidence,
                "version": prompt_version,
                "now": timestamp,
            },
        )
    return list(resolved.values())


def get_video_tags(session: Session, video_ids: Iterable[str]) -> dict[str, list[VideoTag]]:
    """The tags of each video, most confident first (manual tags count as 1), without
    removed ones. Videos without tags are left out."""
    ids = list(dict.fromkeys(video_ids))
    if not ids:
        return {}
    rows = session.execute(
        text(
            """
            SELECT vt.video_id, t.id, t.slug, t.label, vt.source, vt.confidence
            FROM video_tags AS vt JOIN tags AS t ON t.id = vt.tag_id
            WHERE vt.video_id IN :ids AND vt.removed_at IS NULL
            ORDER BY vt.video_id, vt.confidence DESC, t.label
            """
        ).bindparams(bindparam("ids", expanding=True)),
        {"ids": ids},
    )
    result: dict[str, list[VideoTag]] = {}
    for video_id, tag_id, slug, label, source, confidence in rows:
        result.setdefault(video_id, []).append(
            VideoTag(tag_id, slug, label, cast(TagSource, source), confidence)
        )
    return result


DEFAULT_TAG_LIMIT = 50
MAX_TAG_LIMIT = 200
TAG_QUERY_MAX_LENGTH = 100

DEFAULT_TAG_VIDEOS_LIMIT = 24
MAX_TAG_VIDEOS_LIMIT = 100


@dataclass(frozen=True)
class TagSummary:
    """A tag with how many videos carry it."""

    id: int
    slug: str
    label: str
    video_count: int  # videos with a live (not removed) link, from any source


@dataclass(frozen=True)
class TagVideo:
    """A video carrying a tag, with what a video card shows."""

    video_id: str
    title: str
    duration_seconds: int | None
    published_at: str | None  # ISO 8601 UTC
    thumbnail_url: str | None
    view_count: int | None
    channel_id: str
    channel_title: str
    channel_thumbnail_url: str | None
    watched: bool  # played or rated, as in the feed's `FeedItem.watched`


def resolve_slug(session: Session, slug: str) -> Tag | None:
    """The canonical tag for a slug that may be an alias (`rust-lang` -> `rust`), or None
    when it is neither a tag nor an alias. Unlike `resolve_tag`, writes nothing."""
    tag = get_tag(session, slug)
    if tag is not None:
        return tag
    row = session.execute(
        text(
            """
            SELECT t.id, t.slug, t.label
            FROM tag_aliases AS a JOIN tags AS t ON t.id = a.tag_id
            WHERE a.alias = :slug
            """
        ),
        {"slug": slug},
    ).one_or_none()
    return None if row is None else Tag(*row)


def list_tags(
    session: Session,
    query: str | None = None,
    *,
    limit: int = DEFAULT_TAG_LIMIT,
    offset: int = 0,
) -> list[TagSummary]:
    """Tags carried by at least one video, most videos first (then by label), each with
    its video count. With `query`, only tags whose slug or an alias contains the query's
    slug (`Dovetail Joints` finds `dovetail-joints`); tags no video carries are left out."""
    needle = slugify(query or "")
    rows = session.execute(
        text(
            """
            SELECT t.id, t.slug, t.label, count(*) AS n
            FROM tags AS t JOIN video_tags AS vt ON vt.tag_id = t.id
            WHERE vt.removed_at IS NULL
              AND (:needle = '' OR instr(t.slug, :needle) > 0
                   OR EXISTS (SELECT 1 FROM tag_aliases AS a
                              WHERE a.tag_id = t.id AND instr(a.alias, :needle) > 0))
            GROUP BY t.id
            ORDER BY n DESC, t.label, t.id
            LIMIT :limit OFFSET :offset
            """
        ),
        {"needle": needle, "limit": limit, "offset": offset},
    )
    return [TagSummary(*row) for row in rows]


def count_tag_videos(session: Session, tag_id: int) -> int:
    """How many videos carry the tag (not counting removed links)."""
    return session.execute(
        text("SELECT count(*) FROM video_tags WHERE tag_id = :tag_id AND removed_at IS NULL"),
        {"tag_id": tag_id},
    ).scalar_one()


def list_tag_videos(
    session: Session,
    tag_id: int,
    *,
    limit: int = DEFAULT_TAG_VIDEOS_LIMIT,
    offset: int = 0,
) -> list[TagVideo]:
    """The videos carrying the tag from any source, newest published first (videos with no
    publish date last), without removed links."""
    rows = session.execute(
        text(
            """
            SELECT v.id, v.title, v.duration_seconds, v.published_at, v.thumbnail_url,
                   v.view_count, c.id, c.title, c.thumbnail_url,
                   EXISTS (SELECT 1 FROM ratings AS r WHERE r.video_id = v.id)
                   OR EXISTS (
                       SELECT 1 FROM watch_events AS w
                       WHERE w.video_id = v.id AND w.event_type = 'play'
                   )
            FROM video_tags AS vt
            JOIN videos AS v ON v.id = vt.video_id
            JOIN channels AS c ON c.id = v.channel_id
            WHERE vt.tag_id = :tag_id AND vt.removed_at IS NULL
            ORDER BY v.published_at IS NULL, v.published_at DESC, v.id
            LIMIT :limit OFFSET :offset
            """
        ),
        {"tag_id": tag_id, "limit": limit, "offset": offset},
    )
    return [
        TagVideo(
            video_id=row[0],
            title=row[1],
            duration_seconds=row[2],
            published_at=row[3],
            thumbnail_url=row[4],
            view_count=row[5],
            channel_id=row[6],
            channel_title=row[7],
            channel_thumbnail_url=row[8],
            watched=bool(row[9]),
        )
        for row in rows
    ]


def add_manual_tag(
    session: Session, video_id: str, value: str, *, now: datetime | None = None
) -> Tag | None:
    """Tag `video_id` by hand with `value`, resolved like an LLM proposal (`resolve_tag`).

    The link is `manual` with confidence 1, whatever it was before: an LLM link becomes
    manual (so retagging keeps it) and a tombstone is cleared. None when `value` isn't
    usable as a tag. The video must exist.
    """
    tag = resolve_tag(session, value, now=now)
    if tag is None:
        return None
    session.execute(
        text(
            """
            INSERT INTO video_tags (video_id, tag_id, source, confidence, prompt_version,
                                    tagged_at, removed_at)
            VALUES (:video_id, :tag_id, 'manual', 1, NULL, :now, NULL)
            ON CONFLICT (video_id, tag_id) DO UPDATE SET
                source = 'manual',
                confidence = 1,
                prompt_version = NULL,
                tagged_at = excluded.tagged_at,
                removed_at = NULL
            """
        ),
        {"video_id": video_id, "tag_id": tag.id, "now": format_timestamp(now or datetime.now(UTC))},
    )
    return tag


def remove_video_tag(
    session: Session, video_id: str, slug: str, *, now: datetime | None = None
) -> bool:
    """Remove the tag with this slug from `video_id` by hand, leaving a tombstone so that
    retagging never adds it back (manual links are tombstoned too). False when the video
    has no such tag, or it was already removed."""
    result = session.execute(
        text(
            """
            UPDATE video_tags SET removed_at = :now
            WHERE video_id = :video_id AND removed_at IS NULL
              AND tag_id = (SELECT id FROM tags WHERE slug = :slug)
            """
        ),
        {"video_id": video_id, "slug": slug, "now": format_timestamp(now or datetime.now(UTC))},
    )
    return result.rowcount > 0  # type: ignore[attr-defined]


@dataclass(frozen=True)
class TagSuggestion:
    slug: str
    label: str
    video_count: int  # videos currently carrying the tag


def suggest_tags(session: Session, query: str, *, limit: int = 8) -> list[TagSuggestion]:
    """Existing tags to offer while typing `query`: those whose slug or an alias contains
    the query's slug, prefix matches first, then the most used. Without a query, the most
    used tags."""
    slug = slugify(clean_label(query))
    escaped = slug.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    rows = session.execute(
        text(
            """
            SELECT t.slug, t.label,
                   (SELECT count(*) FROM video_tags AS vt
                    WHERE vt.tag_id = t.id AND vt.removed_at IS NULL) AS video_count
            FROM tags AS t
            WHERE :slug = ''
               OR t.slug LIKE '%' || :escaped || '%' ESCAPE '\\'
               OR EXISTS (SELECT 1 FROM tag_aliases AS a
                          WHERE a.tag_id = t.id AND a.alias LIKE '%' || :escaped || '%' ESCAPE '\\')
            ORDER BY t.slug LIKE :escaped || '%' ESCAPE '\\' DESC, video_count DESC, t.slug
            LIMIT :limit
            """
        ),
        {"slug": slug, "escaped": escaped, "limit": limit},
    )
    return [TagSuggestion(*row) for row in rows]
