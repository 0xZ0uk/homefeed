import type { TagDetail } from "@homefeed/api-client";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Button } from "#/components/ui/button";
import { WeightSlider } from "#/components/WeightSlider";
import {
  editTopic,
  subscribeToTag,
  topicsQuery,
  unsubscribeFromTag,
} from "#/server/topics";

/**
 * The tag page's subscription: a Subscribe button that makes the tag a topic
 * (weight +0.5), then the weight slider and an Unsubscribe button. Videos with
 * the tag rank higher in the home feed by the weight, more for confident tags.
 */
export function SubscribeTag({ detail }: { detail: TagDetail }) {
  const { tag, topic } = detail;
  const queryClient = useQueryClient();
  // The sidebar lists subscribed tags from the topics, and this page's tag
  // from its own query.
  const refresh = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["tag", tag.slug] }),
      queryClient.invalidateQueries({ queryKey: topicsQuery.queryKey }),
    ]);
  const subscribe = useMutation({
    mutationFn: () => subscribeToTag({ data: { slug: tag.slug } }),
    onSettled: refresh,
  });
  const unsubscribe = useMutation({
    mutationFn: () => unsubscribeFromTag({ data: { slug: tag.slug } }),
    onSettled: refresh,
  });
  const update = useMutation({
    mutationFn: (weight: number) =>
      editTopic({ data: { id: topic?.id ?? 0, weight } }),
    onSettled: refresh,
  });
  // The slider's position while dragging; saved when let go.
  const [weight, setWeight] = useState(topic?.weight ?? 0);
  const [savedWeight, setSavedWeight] = useState(topic?.weight ?? 0);
  if ((topic?.weight ?? 0) !== savedWeight) {
    // The stored weight changed (saved here or elsewhere): follow it.
    setSavedWeight(topic?.weight ?? 0);
    setWeight(topic?.weight ?? 0);
  }
  const busy = subscribe.isPending || unsubscribe.isPending || update.isPending;
  const failed =
    subscribe.isError ||
    unsubscribe.isError ||
    update.isError ||
    subscribe.data?.ok === false ||
    update.data?.ok === false;

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        {topic ? (
          <>
            <Button
              type="button"
              variant="secondary"
              size="lg"
              disabled={busy}
              onClick={() => unsubscribe.mutate()}
              className="rounded-full px-4"
            >
              {unsubscribe.isPending ? "Unsubscribing…" : "Unsubscribe"}
            </Button>
            <WeightSlider
              id="tag-weight"
              label="Weight"
              value={weight}
              disabled={unsubscribe.isPending}
              onChange={setWeight}
              onCommit={(value) => {
                if (value !== topic.weight && !update.isPending) {
                  update.mutate(value);
                }
              }}
            />
          </>
        ) : (
          <Button
            type="button"
            size="lg"
            disabled={busy}
            onClick={() => subscribe.mutate()}
            className="rounded-full px-4"
          >
            {subscribe.isPending ? "Subscribing…" : "Subscribe"}
          </Button>
        )}
      </div>
      {failed && (
        <p role="alert" className="text-sm text-destructive">
          {subscribe.data?.ok === false
            ? subscribe.data.message
            : update.data?.ok === false
              ? update.data.message
              : "Couldn't save that change. Try again."}
        </p>
      )}
    </div>
  );
}
