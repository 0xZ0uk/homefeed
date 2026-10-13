import { useMutation, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";

import { Button } from "#/components/ui/button";

import {
  feedHistoryQuery,
  feedQuery,
  rebuildFeed,
  todayFeedQuery,
} from "#/server/feeds";

/**
 * Poll subscriptions and build a new feed for today. The feed normally
 * refreshes once a day on its own; this is for when that isn't enough.
 */
export function RefreshFeedButton({
  label = "Refresh feed",
}: {
  label?: string;
}) {
  const queryClient = useQueryClient();
  const refresh = useMutation({
    mutationFn: () => rebuildFeed(),
    onSuccess: async (feed) => {
      queryClient.setQueryData(todayFeedQuery.queryKey, feed);
      queryClient.setQueryData(feedQuery(feed.date).queryKey, feed);
      await queryClient.invalidateQueries({
        queryKey: feedHistoryQuery.queryKey,
      });
    },
  });

  return (
    <div className="flex items-center gap-3">
      <Button onClick={() => refresh.mutate()} disabled={refresh.isPending}>
        <RefreshCw
          data-icon="inline-start"
          className={refresh.isPending ? "animate-spin" : undefined}
        />
        {refresh.isPending ? "Refreshing…" : label}
      </Button>
      <p role="status" className="text-sm">
        {refresh.isError && (
          <span className="text-destructive">
            Couldn't refresh the feed. Try again later.
          </span>
        )}
      </p>
    </div>
  );
}
