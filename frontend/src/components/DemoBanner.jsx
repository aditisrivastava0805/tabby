import { useApi } from "../api.js";

export const DEMO_BANNER_TEXT = "Demo: data resets every night. Payments are mock; nothing is sent.";

/** P4: a strip above the top bar when the app runs as a public demo
 *  (`/api/config` says `public_demo`). Nothing while loading or on an error:
 *  the banner is a note, never something a page waits for. */
export default function DemoBanner() {
  const config = useApi("/config");
  if (!config.data?.public_demo) return null;
  return (
    <div className="demo-banner small" role="note">
      {DEMO_BANNER_TEXT}
    </div>
  );
}
