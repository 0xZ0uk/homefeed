import {
  useMutation,
  useQueryClient,
  useSuspenseQuery,
} from "@tanstack/react-query";

import type { DisplayPrefs } from "#/lib/display";
import { displayPrefsQuery, saveDisplayPrefs } from "#/server/display";

const TOGGLES: { key: keyof DisplayPrefs; label: string }[] = [
  { key: "textOnly", label: "Text only" },
  { key: "thumbnails", label: "Thumbnails" },
  { key: "viewCounts", label: "View counts" },
];

/**
 * Text-only mode, and showing thumbnails and view counts; remembered in this
 * browser. Text-only mode hides every image, so it turns the thumbnails
 * toggle off (and disables it) while on.
 */
export function DisplayToggles() {
  const queryClient = useQueryClient();
  const { data: prefs } = useSuspenseQuery(displayPrefsQuery);
  const save = useMutation({
    mutationFn: (next: DisplayPrefs) => saveDisplayPrefs({ data: next }),
    onMutate: (next) => {
      const previous = prefs;
      queryClient.setQueryData(displayPrefsQuery.queryKey, next);
      return { previous };
    },
    onError: (_error, _next, context) => {
      if (context) {
        queryClient.setQueryData(displayPrefsQuery.queryKey, context.previous);
      }
    },
  });

  return (
    <fieldset className="flex flex-wrap items-center gap-4 font-mono text-[0.7rem] tracking-[0.15em] text-muted-foreground uppercase">
      <legend className="sr-only">Display</legend>
      {TOGGLES.map(({ key, label }) => {
        const disabled = key === "thumbnails" && prefs.textOnly;
        return (
          <label
            key={key}
            className="flex cursor-pointer items-center gap-1.5 hover:text-foreground has-checked:text-foreground has-disabled:cursor-default has-disabled:text-muted-foreground/50"
          >
            <input
              type="checkbox"
              className="size-3.5 accent-brand"
              checked={prefs[key] && !disabled}
              disabled={disabled}
              onChange={(event) =>
                save.mutate({ ...prefs, [key]: event.target.checked })
              }
            />
            {label}
          </label>
        );
      })}
    </fieldset>
  );
}
