import { Link, createFileRoute } from "@tanstack/react-router";

import { AppHeader } from "#/components/AppHeader";

/**
 * Placeholder so feed items can link here type-safely. The watch page (player,
 * rating prompt) is built in issue #14.
 */
export const Route = createFileRoute("/watch/$videoId")({
  head: () => ({ meta: [{ title: "Watch · Homefeed" }] }),
  component: Watch,
});

function Watch() {
  const { videoId } = Route.useParams();
  return (
    <main className="mx-auto flex max-w-3xl flex-col gap-6 p-8">
      <AppHeader />
      <p>
        The player isn't built yet (video <code>{videoId}</code>).{" "}
        <Link to="/" className="underline">
          Back to today's feed
        </Link>
        .
      </p>
    </main>
  );
}
