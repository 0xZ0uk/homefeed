import { useSuspenseQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { formatFeedDate } from "#/lib/format";
import { feedHistoryQuery } from "#/server/feeds";

/** Links to recent feeds, newest first. */
export function FeedHistory() {
  const { data: feeds } = useSuspenseQuery(feedHistoryQuery);

  return (
    <section aria-labelledby="feed-history" className="flex flex-col gap-2">
      <h2
        id="feed-history"
        className="font-mono text-[0.7rem] tracking-[0.15em] text-muted-foreground uppercase"
      >
        Past feeds
      </h2>
      {feeds.length === 0 ? (
        <p className="text-sm text-muted-foreground">No feeds yet.</p>
      ) : (
        <ul className="flex flex-wrap gap-2 text-sm">
          {feeds.map((feed) => (
            <li
              key={feed.id}
              className="rounded-md border px-2.5 py-1 has-aria-[current=page]:border-foreground"
            >
              <Link
                to="/feed/$date"
                params={{ date: feed.date }}
                className="hover:underline aria-[current=page]:font-medium"
              >
                {formatFeedDate(feed.date)}
              </Link>{" "}
              <span className="text-muted-foreground">
                · {feed.item_count} {feed.item_count === 1 ? "video" : "videos"}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
