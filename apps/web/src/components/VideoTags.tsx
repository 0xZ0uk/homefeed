import type { VideoTagOut } from "@homefeed/api-client";

import { Badge } from "#/components/ui/badge";

/**
 * The video's tags (e.g. "rust", "woodworking") as chips, most confident
 * first. Nothing is shown until the video has been tagged.
 */
export function VideoTags({ tags }: { tags: readonly VideoTagOut[] }) {
  if (tags.length === 0) return null;

  return (
    <ul aria-label="Tags" className="flex flex-wrap gap-2">
      {tags.map((tag) => (
        <li key={tag.slug}>
          <Badge variant="secondary" className="h-7 px-3 text-sm font-normal">
            {tag.label}
          </Badge>
        </li>
      ))}
    </ul>
  );
}
