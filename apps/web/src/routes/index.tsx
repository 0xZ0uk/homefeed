import { useSuspenseQuery } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";

import { AppHeader } from "#/components/AppHeader";
import { DisplayToggles } from "#/components/DisplayToggles";
import { FeedError } from "#/components/FeedError";
import { FeedHistory } from "#/components/FeedHistory";
import { FeedShelf } from "#/components/FeedShelf";
import { RefreshFeedButton } from "#/components/RefreshFeedButton";
import { formatFeedDate } from "#/lib/format";
import { displayPrefsQuery } from "#/server/display";
import { feedHistoryQuery, todayFeedQuery } from "#/server/feeds";

export const Route = createFileRoute("/")({
  loader: ({ context: { queryClient } }) =>
    Promise.all([
      queryClient.ensureQueryData(todayFeedQuery),
      queryClient.ensureQueryData(feedHistoryQuery),
      queryClient.ensureQueryData(displayPrefsQuery),
    ]),
  component: Home,
  errorComponent: FeedError,
});

function Home() {
  const { data: feed } = useSuspenseQuery(todayFeedQuery);
  const { data: display } = useSuspenseQuery(displayPrefsQuery);

  return (
    <div className="min-h-svh bg-shelf p-2 sm:p-6">
      <main className="mx-auto flex max-w-7xl flex-col gap-8 rounded-xl border bg-background p-4 sm:p-8">
        <AppHeader />
        <div className="flex flex-col items-center gap-1 text-center">
          <h2 className="text-sm font-semibold tracking-[0.3em] uppercase">
            Today
            {feed && (
              <span className="text-muted-foreground">
                {" "}
                · {formatFeedDate(feed.date)}
              </span>
            )}
          </h2>
          {feed && (
            <p className="font-mono text-xs text-muted-foreground">
              {feed.items.length} {feed.items.length === 1 ? "video" : "videos"}
              , picked for you
            </p>
          )}
        </div>
        {feed ? (
          <FeedShelf feed={feed} display={display} />
        ) : (
          <div className="mx-auto flex max-w-md flex-col items-center gap-3 rounded-lg border border-dashed p-8 text-center">
            <p className="font-medium">There's no feed for today yet.</p>
            <p className="text-muted-foreground">
              The feed is built once a day from your subscriptions. Build it
              now, or subscribe to channels on the curation page first.
            </p>
            <RefreshFeedButton label="Build today's feed" />
          </div>
        )}
        <footer className="flex flex-col gap-6 border-t pt-4">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <DisplayToggles />
            {feed && <RefreshFeedButton />}
          </div>
          <FeedHistory />
        </footer>
      </main>
    </div>
  );
}
