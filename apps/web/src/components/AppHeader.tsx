import { Link, type LinkProps } from "@tanstack/react-router";

import { LogoutButton } from "#/components/LogoutButton";

const NAV: { to: LinkProps["to"]; label: string; exact?: boolean }[] = [
  { to: "/", label: "Today", exact: true },
  { to: "/queue", label: "Queue" },
  { to: "/search", label: "Search" },
  { to: "/history", label: "History" },
  { to: "/playlists", label: "Playlists" },
  { to: "/curation", label: "Curation" },
  { to: "/discover", label: "Discover" },
  { to: "/insights", label: "Insights" },
  { to: "/models", label: "Models" },
  { to: "/settings", label: "Settings" },
  { to: "/status", label: "Status" },
];

/** Site title and the links every page needs: home, queue, search, history,
 * playlists, curation, discover, insights, models, settings, status and log out. */
export function AppHeader({ title = "Homefeed" }: { title?: string }) {
  return (
    <header className="flex flex-col gap-3 border-b pb-3">
      <div className="flex items-center justify-between gap-4">
        <h1 className="flex items-center gap-2">
          <span
            aria-hidden="true"
            className="bg-brand px-1.5 py-0.5 font-mono text-[0.65rem] font-bold tracking-widest text-brand-foreground"
          >
            HF
          </span>
          <span className="text-sm font-semibold tracking-[0.3em] uppercase">
            {title}
          </span>
        </h1>
        <LogoutButton />
      </div>
      <nav
        aria-label="Main"
        className="-mx-1 flex gap-x-1 gap-y-1 overflow-x-auto font-mono sm:flex-wrap sm:overflow-visible text-[0.7rem] tracking-[0.15em] uppercase"
      >
        {NAV.map(({ to, label, exact }) => (
          <Link
            key={label}
            to={to}
            activeOptions={{ exact }}
            className="shrink-0 border border-transparent px-1.5 py-0.5 text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring aria-[current=page]:border-foreground aria-[current=page]:text-foreground"
          >
            {label}
          </Link>
        ))}
      </nav>
    </header>
  );
}
