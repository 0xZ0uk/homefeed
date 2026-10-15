import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowDownUp, EllipsisVertical, EyeOff } from "lucide-react";
import { useState } from "react";

import { ActionStatusLine, useActionStatus } from "#/components/ActionStatus";
import {
  CardActions,
  RateButton,
  useFeedbackToggle,
  useLater,
} from "#/components/CardActions";
import { VideoCard } from "#/components/VideoCard";
import { Button } from "#/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "#/components/ui/dropdown-menu";
import {
  UNDONE_MESSAGE,
  ratedMessage,
  withRating,
  type ActionStatus,
} from "#/lib/card-actions";
import {
  DISMISS_GROUP_LABEL,
  DISMISS_REASONS,
  NOT_DISMISSED,
  dismissedMessage,
  restoredMessage,
  undismissedItems,
  withItemDismissal,
  withSavedDismissal,
} from "#/lib/dismiss";
import { withFeedback } from "#/lib/feedback";
import {
  FEED_SORTS,
  LENGTH_FILTERS,
  isFeedSort,
  matchesLength,
  sortFeedItems,
  type FeedSort,
  type LengthFilter,
} from "#/lib/feed-grid";
import { cn } from "#/lib/utils";
import {
  dismissItem,
  feedQuery,
  loadMoreFeed,
  todayFeedQuery,
  undismissItem,
  type Feed,
  type FeedItem,
} from "#/server/feeds";
import { ratingQuery, removeRating, saveRating } from "#/server/ratings";

/**
 * A feed as a fixed, ordered grid of video cards, with chips to narrow it by
 * length and a menu to sort it (ranked, the feed's own order, by default).
 * Every card links to its watch page, says why it's there (with its score
 * breakdown under "Details"), and has quick actions that steer the feed:
 * "More like this", "Less like this" and "Later"; a watched card can be rated
 * on the spot. What an action did is said in a status line hanging under the
 * chips, with an Undo. There is deliberately no infinite scroll: today's feed
 * ends in a "Show more" button that appends the next page of picks when
 * pressed.
 *
 * With `dismissible` (today's feed), each card's menu can dismiss it (with an
 * optional reason, under "Not for me"; the status line offers to restore it)
 * and dismissed items are hidden, and "Show more" is offered; otherwise items
 * are shown, marked dismissed, and the feed is fixed.
 */
export function FeedList({
  feed,
  dismissible = false,
}: {
  feed: Feed;
  dismissible?: boolean;
}) {
  // One "now" per render pass keeps every item's age consistent.
  const [now] = useState(() => new Date());
  const [filter, setFilter] = useState<LengthFilter>("all");
  const [sort, setSort] = useState<FeedSort>("ranked");
  const { status, announce, ref: statusRef } = useActionStatus();
  const actions = useFeedActions(feed, announce);
  const more = useShowMore(feed);

  if (feed.items.length === 0) {
    return (
      <p className="text-muted-foreground">
        This feed is empty: there were no new videos to pick from. Subscribe to
        more channels on the Subscriptions page, then refresh.
      </p>
    );
  }
  const shown = dismissible ? undismissedItems(feed.items) : feed.items;
  const items = sortFeedItems(
    shown.filter((item) => matchesLength(item.duration_seconds, filter)),
    sort,
  );
  return (
    <div className="flex flex-col gap-3">
      <div
        data-sticky-chips
        className="sticky top-14 z-30 -mx-1 flex items-center gap-3 bg-background px-1 py-3"
      >
        <div
          role="group"
          aria-label="Filter by length"
          className="flex min-w-0 flex-1 gap-3 overflow-x-auto"
        >
          {LENGTH_FILTERS.map(({ value, label }) => (
            <Button
              key={value}
              type="button"
              variant="secondary"
              aria-pressed={filter === value}
              onClick={() => setFilter(value)}
              className="shrink-0 rounded-lg px-3 aria-pressed:bg-primary aria-pressed:text-primary-foreground"
            >
              {label}
            </Button>
          ))}
        </div>
        <SortMenu sort={sort} onSort={setSort} />
        {/* Hangs under the bar, so it's in view wherever the page is scrolled to.
            Focus moves here when a card's control is gone, e.g. a dismissed card. */}
        <ActionStatusLine
          status={status}
          statusRef={statusRef}
          className="absolute top-full left-1 mt-1 max-w-[calc(100%-0.5rem)]"
        />
      </div>
      {items.length === 0 ? (
        <p className="py-16 text-center text-muted-foreground">
          {shown.length === 0
            ? "You've dismissed everything in this feed. Refresh it for new picks; dismissed videos won't come back."
            : "Nothing of that length in this feed."}
        </p>
      ) : (
        <ol
          aria-label="Feed"
          className="grid grid-cols-1 gap-x-4 gap-y-10 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4"
        >
          {items.map((item) => (
            <FeedCard
              key={item.id}
              item={item}
              now={now}
              actions={actions}
              announce={announce}
              dismissible={dismissible}
            />
          ))}
        </ol>
      )}
      {dismissible && <ShowMore more={more} />}
    </div>
  );
}

/**
 * Appending the next page of picks to a stored feed. `exhausted` is set when
 * a press added nothing, and lasts until the feed itself is replaced.
 */
function useShowMore(feed: Feed) {
  const queryClient = useQueryClient();
  const [exhaustedFeedId, setExhaustedFeedId] = useState<number | null>(null);
  const [added, setAdded] = useState(0);

  const mutation = useMutation({
    mutationFn: () => loadMoreFeed({ data: { feedId: feed.id } }),
    onSuccess: (next) => {
      const count = next.items.length - feed.items.length;
      setAdded(count);
      setExhaustedFeedId(count > 0 ? null : feed.id);
      queryClient.setQueryData(todayFeedQuery.queryKey, next);
      queryClient.setQueryData(feedQuery(feed.date).queryKey, next);
    },
  });

  return {
    load: () => mutation.mutate(),
    pending: mutation.isPending,
    failed: mutation.isError,
    exhausted: exhaustedFeedId === feed.id,
    added: mutation.isSuccess ? added : 0,
  };
}

/** The "Show more" button under the grid, with its outcome announced. */
function ShowMore({ more }: { more: ReturnType<typeof useShowMore> }) {
  return (
    <div className="flex flex-col items-center gap-3 pb-6">
      <p
        role="status"
        className={cn(
          "text-sm empty:sr-only",
          more.failed ? "text-destructive" : "text-muted-foreground",
        )}
      >
        {more.failed
          ? "Couldn't load more videos. Try again."
          : more.exhausted
            ? "That's everything for today. Refresh the feed for new picks."
            : more.added > 0
              ? `Added ${more.added} more ${more.added === 1 ? "video" : "videos"}.`
              : null}
      </p>
      {!more.exhausted && (
        <Button
          type="button"
          variant="secondary"
          disabled={more.pending}
          onClick={more.load}
          className="rounded-lg px-6"
        >
          {more.pending ? "Loading…" : "Show more"}
        </Button>
      )}
    </div>
  );
}

/** The sort menu at the end of the chips, naming the current sort. */
function SortMenu({
  sort,
  onSort,
}: {
  sort: FeedSort;
  onSort: (sort: FeedSort) => void;
}) {
  const current = FEED_SORTS.find(({ value }) => value === sort);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        render={<Button variant="ghost" className="shrink-0 rounded-lg px-3" />}
        aria-label={`Sort: ${current?.label}`}
      >
        <ArrowDownUp aria-hidden="true" />
        <span className="hidden sm:inline">{current?.label}</span>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-48 py-2">
        <DropdownMenuGroup>
          <DropdownMenuLabel className="px-3">Sort by</DropdownMenuLabel>
          <DropdownMenuRadioGroup
            value={sort}
            onValueChange={(value) => {
              if (isFeedSort(value)) onSort(value);
            }}
          >
            {FEED_SORTS.map(({ value, label }) => (
              <DropdownMenuRadioItem
                key={value}
                value={value}
                className="px-3 py-2"
              >
                {label}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

type Dismissal = Pick<FeedItem, "dismissed_at" | "dismiss_reason">;

/** The key every cached feed starts with (today's, and one by date). */
const FEED_KEY = ["feed"] as const;

/**
 * What the cards of a feed do to it, each shown at once, said in the status
 * line and undoable from it. A change first stops a reload of the feed on its
 * way from putting the older copy back over it; one that can't be saved is
 * taken back and says so, and the feed is loaded again, since a failed request
 * doesn't say whether it got there.
 *
 * - Dismissing an item hides it, and restoring it (the Undo) brings it back.
 *   Both move focus to the status line, since the item, and the focused control
 *   in it, is gone or back. They run in order, so a quick Undo can't overtake
 *   its dismissal, and what the server answers only settles the item's
 *   timestamp, never undoing what happened on screen in the meantime.
 * - "More like this" and "less like this" (see `useFeedbackToggle`) and
 *   ratings change the video wherever it is in the feed, as they are about the
 *   video, not the item.
 */
function useFeedActions(feed: Feed, announce: (status: ActionStatus) => void) {
  const queryClient = useQueryClient();

  /** Rewrites the feed wherever it is cached: as today's, and by its date. */
  function update(change: (old: Feed) => Feed) {
    const apply = (old: Feed | null | undefined) => (old ? change(old) : old);
    queryClient.setQueryData(todayFeedQuery.queryKey, apply);
    queryClient.setQueryData(feedQuery(feed.date).queryKey, apply);
  }
  const cancelReloads = () => queryClient.cancelQueries({ queryKey: FEED_KEY });
  const reload = () => queryClient.invalidateQueries({ queryKey: FEED_KEY });

  function restore(restoration: { item: FeedItem; dismissed: Dismissal }) {
    restoring.mutate(restoration);
  }

  const restoring = useMutation({
    scope: { id: "feed-item-dismissal" },
    mutationFn: ({ item }: { item: FeedItem; dismissed: Dismissal }) =>
      undismissItem({ data: { id: item.id } }),
    onMutate: async ({ item }) => {
      await cancelReloads();
      update((old) => withItemDismissal(old, item.id, NOT_DISMISSED));
      announce({
        ok: true,
        message: restoredMessage(item.title),
        focus: true,
      });
    },
    onSuccess: (saved) => update((old) => withSavedDismissal(old, saved)),
    onError: (_error, restoration) => {
      const { item, dismissed } = restoration;
      update((old) => withItemDismissal(old, item.id, dismissed));
      // The Undo is offered again: the card is hidden, with nothing else to press.
      announce({
        ok: false,
        message: `Couldn't restore “${item.title}”. Try again.`,
        undo: () => restore(restoration),
        focus: true,
      });
      reload();
    },
  });

  const dismissal = useMutation({
    scope: { id: "feed-item-dismissal" },
    mutationFn: ({ item, reason }: { item: FeedItem; reason: string | null }) =>
      dismissItem({ data: { id: item.id, reason } }),
    onMutate: async ({ item, reason }) => {
      await cancelReloads();
      const dismissed = {
        dismissed_at: new Date().toISOString(),
        dismiss_reason: reason,
      };
      update((old) => withItemDismissal(old, item.id, dismissed));
      announce({
        ok: true,
        message: dismissedMessage(item.title),
        focus: true,
        undo: () => restore({ item, dismissed }),
      });
    },
    onSuccess: (saved) => update((old) => withSavedDismissal(old, saved)),
    onError: (_error, { item }) => {
      update((old) =>
        withItemDismissal(old, item.id, {
          dismissed_at: item.dismissed_at,
          dismiss_reason: item.dismiss_reason,
        }),
      );
      announce({
        ok: false,
        message: `Couldn't dismiss “${item.title}”. Try again later.`,
        focus: true,
      });
      reload();
    },
  });

  const toggleFeedback = useFeedbackToggle({
    apply: async (videoId, signal) => {
      await cancelReloads();
      update((old) => {
        const items = withFeedback(old.items, videoId, signal);
        return items === old.items ? old : { ...old, items };
      });
    },
    reload,
    announce,
  });

  const ratingChange = useMutation({
    scope: { id: "video-rating" },
    mutationFn: ({ videoId, score }: RatingChange) =>
      score === null
        ? removeRating({ data: { videoId } }).then(() => null)
        : saveRating({ data: { videoId, score } }),
    onMutate: async ({ videoId, score }) => {
      await cancelReloads();
      update((old) => rated(old, videoId, score));
    },
    // The watch page shows the rating without asking for it again.
    onSuccess: (saved, { videoId }) =>
      queryClient.setQueryData(ratingQuery(videoId).queryKey, saved),
    onError: (_error, { videoId, title, before }) => {
      update((old) => rated(old, videoId, before));
      announce({
        ok: false,
        message: `Couldn't save your rating of “${title}”. Try again.`,
      });
      reload();
    },
  });

  function rate(item: FeedItem, score: number | null, undoing = false) {
    ratingChange.mutate({
      videoId: item.video_id,
      title: item.title,
      score,
      before: item.rating,
    });
    announce(
      undoing || score === null
        ? { ok: true, message: UNDONE_MESSAGE, focus: true }
        : {
            ok: true,
            message: ratedMessage(item.title, score),
            undo: () => rate({ ...item, rating: score }, item.rating, true),
          },
    );
  }

  return {
    dismiss: (item: FeedItem, reason: string | null) =>
      dismissal.mutate({ item, reason }),
    toggleFeedback,
    rate,
  };
}

interface RatingChange {
  videoId: string;
  title: string;
  /** The new rating; null takes it off. */
  score: number | null;
  /** The rating before, to go back to if saving fails. */
  before: number | null;
}

/** `feed` with the rating of a video set (null clears it) wherever it is. */
function rated(feed: Feed, videoId: string, score: number | null): Feed {
  const items = withRating(feed.items, videoId, score);
  return items === feed.items ? feed : { ...feed, items };
}

/**
 * One feed item as a card: its reason, chips and quick actions (see
 * `VideoCard`), a button to rate it once it's watched, and (in a feed that
 * can be dismissed from) a menu to dismiss it.
 */
function FeedCard({
  item,
  now,
  actions,
  announce,
  dismissible,
}: {
  item: FeedItem;
  now: Date;
  actions: ReturnType<typeof useFeedActions>;
  announce: (status: ActionStatus) => void;
  dismissible: boolean;
}) {
  const queue = useLater(item, announce);

  return (
    <VideoCard
      video={item}
      now={now}
      menu={
        dismissible && (
          <CardMenu
            title={item.title}
            onDismiss={(reason) => actions.dismiss(item, reason)}
          />
        )
      }
      rate={
        <RateButton
          title={item.title}
          rating={item.rating}
          onRate={(score) => actions.rate(item, score)}
        />
      }
      actions={
        <CardActions
          title={item.title}
          feedback={item.feedback}
          onFeedback={(pressed) => actions.toggleFeedback(item, pressed)}
          queue={queue}
        />
      }
    />
  );
}

/**
 * A card's "more actions" menu: the ways to dismiss it, grouped as "Not for
 * me", with or without a reason.
 */
function CardMenu({
  title,
  onDismiss,
}: {
  title: string;
  onDismiss: (reason: string | null) => void;
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        render={
          <Button
            variant="ghost"
            size="icon"
            className="relative z-10 -mt-1 -mr-2"
          />
        }
        aria-label={`More actions for ${title}`}
      >
        <EllipsisVertical className="size-5" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56 py-2">
        <DropdownMenuGroup>
          <DropdownMenuLabel className="px-3">
            {DISMISS_GROUP_LABEL}
          </DropdownMenuLabel>
          {DISMISS_REASONS.map((reason) => (
            <DropdownMenuItem
              key={reason}
              onClick={() => onDismiss(reason)}
              className="px-3 py-2"
            >
              <EyeOff />
              {reason}
            </DropdownMenuItem>
          ))}
          <DropdownMenuItem
            onClick={() => onDismiss(null)}
            className="px-3 py-2 pl-9.5 text-muted-foreground"
          >
            No reason
          </DropdownMenuItem>
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
