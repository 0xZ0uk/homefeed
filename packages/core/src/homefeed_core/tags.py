"""Specific tags for videos (`rust`, `woodworking`, `f1`) and their canonical vocabulary.

A tag has a slug, its normalized and unique key (`slugify`: lowercase words joined by
hyphens, accents dropped, `c++` as `c-plus-plus`), and a label to show. Other spellings
map to a tag through `tag_aliases`, so variants of one idea share a tag.

`resolve_tag(session, text)` turns any spelling into its canonical tag, in this order:

1. a tag whose slug is the text's slug;
2. an alias with that slug;
3. a tag or alias spelled the same apart from hyphens (`wood-working` is
   `woodworking`, `node-js` is `nodejs`); the new spelling is recorded as an alias;
4. otherwise, a new tag labelled with the text.

Later steps (e.g. matching tag embeddings) slot in before 4, and should record the
proposed spelling as an alias the same way (`_add_alias`).

Videos link to tags in `video_tags`, with a source: `llm` (proposed by the tagger in
homefeed_core.llm_tags, with the model's confidence and the prompt version) or `manual`
(added by hand, confidence 1). `set_llm_tags` replaces a video's LLM links on each
retagging and leaves manual links alone. A link with `removed_at` set is a tombstone,
removed by hand (`remove_video_tag`): retagging never brings it back, and readers
(`get_video_tags`) skip it. `add_manual_tag` adds a tag by hand, clearing a tombstone.
"""

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, cast

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from homefeed_core.gateway.events import format_timestamp

# Longer proposals are sentences, not tags.
LABEL_MAX_LENGTH = 50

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
    """The existing tag `value` resolves to (steps 1 to 3 of `resolve_tag`), without
    writing anything; None when it would be a new tag."""
    tag, _ = _match(session, slugify(clean_label(value)))
    return tag


def resolve_tag(session: Session, value: str, *, now: datetime | None = None) -> Tag | None:
    """The canonical tag for a spelling, found or created (see the module docstring).
    None when `value` isn't usable as a tag (`is_usable`)."""
    if not is_usable(value):
        return None
    label = clean_label(value)
    slug = slugify(label)
    tag, needs_alias = _match(session, slug)
    if tag is not None:
        if needs_alias:
            _add_alias(session, slug, tag, now=now)
        return tag
    row = session.execute(
        text(
            """
            INSERT INTO tags (slug, label, created_at, updated_at)
            VALUES (:slug, :label, :now, :now)
            RETURNING id
            """
        ),
        {"slug": slug, "label": label, "now": format_timestamp(now or datetime.now(UTC))},
    ).one()
    return Tag(row[0], slug, label)


def _match(session: Session, slug: str) -> tuple[Tag | None, bool]:
    """(existing tag for `slug`, whether `slug` should become an alias of it)."""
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
    now: datetime | None = None,
) -> list[Tag]:
    """Make `proposals` the LLM tags of `video_id`, resolving each to its canonical tag.

    LLM links the proposals no longer include are dropped. Manual links and tombstones
    are kept as they are: a proposal for a tag the user added or removed by hand changes
    nothing. Proposals resolving to the same tag keep the highest confidence. Returns
    the resolved tags, most confident first.
    """
    timestamp = format_timestamp(now or datetime.now(UTC))
    confidences: dict[int, float] = {}
    resolved: dict[int, Tag] = {}
    for proposal in sorted(proposals, key=lambda p: -p.confidence):
        tag = resolve_tag(session, proposal.label, now=now)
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
