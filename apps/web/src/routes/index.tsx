import { useSuspenseQuery } from "@tanstack/react-query";
import { createFileRoute, redirect } from "@tanstack/react-router";

import { AppShell } from "#/components/AppShell";
import { DiscoveryCarousel } from "#/components/DiscoveryCarousel";
import { FeedError } from "#/components/FeedError";
import { FeedList } from "#/components/FeedList";
import { RefreshFeedButton } from "#/components/RefreshFeedButton";
import { formatFeedDate } from "#/lib/format";
import { discoveryVideosQuery } from "#/server/discover";
import { todayFeedQuery } from "#/server/feeds";
import { onboardingQuery } from "#/server/onboarding";

export const Route = createFileRoute("/")({
  loader: async ({ context: { queryClient } }) => {
    // A fresh install has nothing to show: set it up first. Only here, so other
    // pages stay reachable.
    const onboarding = await queryClient.fetchQuery(onboardingQuery);
    if (onboarding.needed) throw redirect({ to: "/welcome" });
    // Discovery is extra: it doesn't hold up or break the page (see
    // DiscoveryCarousel).
    await Promise.all([
      queryClient.ensureQueryData(todayFeedQuery),
      queryClient.prefetchQuery(discoveryVideosQuery),
    ]);
  },
  component: Home,
  errorComponent: FeedError,
});

function Home() {
  const { data: feed } = useSuspenseQuery(todayFeedQuery);

  return (
    <AppShell
      className="flex max-w-[110rem] flex-col gap-2"
      actions={
        feed && (
          <div className="mr-1 flex items-center gap-3">
            {/* On one line, and only where the masthead has room for it beside
                the queue and account buttons. */}
            <time
              dateTime={feed.date}
              className="hidden text-sm whitespace-nowrap text-muted-foreground 2xl:block"
            >
              {formatFeedDate(feed.date)}
            </time>
            <RefreshFeedButton variant="secondary" compact />
          </div>
        )
      }
    >
      <h1 className="sr-only">
        Today{feed && `, ${formatFeedDate(feed.date)}`}
      </h1>
      <DiscoveryCarousel />
      {feed ? (
        <>
          <h2 className="sr-only">Your feed</h2>
          <FeedList feed={feed} dismissible />
        </>
      ) : (
        <div className="mx-auto my-16 flex max-w-md flex-col items-center gap-3 text-center">
          <p className="text-lg font-medium">There's no feed for today yet.</p>
          <p className="text-muted-foreground">
            The feed is built once a day from your subscriptions. Build it now,
            or subscribe to channels on the Subscriptions page first.
          </p>
          <RefreshFeedButton label="Build today's feed" />
        </div>
      )}
    </AppShell>
  );
}
