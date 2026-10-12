import {
  useQueryErrorResetBoundary,
  useSuspenseQuery,
} from "@tanstack/react-query";
import {
  Link,
  createFileRoute,
  notFound,
  useRouter,
  type ErrorComponentProps,
} from "@tanstack/react-router";
import { useEffect, type ReactNode } from "react";

import { AppHeader } from "#/components/AppHeader";
import { VideoPlayer } from "#/components/VideoPlayer";
import { formatDuration } from "#/lib/format";
import { isVideoId } from "#/lib/ids";
import { videoQuery } from "#/server/videos";

/**
 * The watch page: the player, then title, channel and description. It never
 * autoplays and suggests nothing when the video ends.
 *
 * #15 hooks in here: `VideoPlayer` reports `ended` and `close` (leaving the
 * page) with the position through `onWatchEvent`, and its `ref` exposes the
 * current position.
 */
export const Route = createFileRoute("/watch/$videoId")({
  loader: async ({ params, context: { queryClient } }) => {
    if (!isVideoId(params.videoId)) throw notFound();
    const video = await queryClient.ensureQueryData(videoQuery(params.videoId));
    if (!video) throw notFound();
    return { title: video.title };
  },
  head: ({ loaderData }) => ({
    meta: [
      {
        title: loaderData
          ? `${loaderData.title} · Homefeed`
          : "Watch · Homefeed",
      },
    ],
  }),
  component: Watch,
  errorComponent: WatchError,
  notFoundComponent: () => (
    <WatchShell>
      <p>
        This video doesn't exist or can't be watched. <BackToFeed />
      </p>
    </WatchShell>
  ),
});

function Watch() {
  const { videoId } = Route.useParams();
  const { data: video } = useSuspenseQuery(videoQuery(videoId));
  if (!video) return null; // the loader already threw notFound

  return (
    <WatchShell>
      <VideoPlayer videoId={video.id} poster={video.thumbnail_url} />
      <article className="flex flex-col gap-3">
        <h2 className="text-2xl font-semibold">{video.title}</h2>
        <p className="text-gray-700">
          {video.channel_title}
          {video.channel_handle && (
            <span className="text-gray-500"> {video.channel_handle}</span>
          )}
          {video.duration_seconds != null && (
            <span className="text-gray-500">
              {" · "}
              {formatDuration(video.duration_seconds)}
            </span>
          )}
        </p>
        {video.is_stale && (
          <p className="text-sm text-gray-500">
            YouTube couldn't be reached; showing saved details.
          </p>
        )}
        {video.description && (
          <p className="whitespace-pre-line break-words text-gray-800">
            {video.description}
          </p>
        )}
      </article>
    </WatchShell>
  );
}

function WatchShell({ children }: { children: ReactNode }) {
  return (
    <main className="mx-auto flex max-w-4xl flex-col gap-6 p-8">
      <AppHeader />
      {children}
    </main>
  );
}

function BackToFeed() {
  return (
    <Link to="/" className="underline">
      Back to today's feed
    </Link>
  );
}

function WatchError({ error }: ErrorComponentProps) {
  const router = useRouter();
  const queryErrorResetBoundary = useQueryErrorResetBoundary();

  useEffect(() => {
    queryErrorResetBoundary.reset();
  }, [queryErrorResetBoundary]);

  return (
    <WatchShell>
      <div role="alert" className="flex flex-col items-start gap-3">
        <p>
          Couldn't load this video
          {error instanceof Error && error.message ? `: ${error.message}` : ""}.
        </p>
        <button
          type="button"
          onClick={() => void router.invalidate()}
          className="underline"
        >
          Try again
        </button>
        <BackToFeed />
      </div>
    </WatchShell>
  );
}
