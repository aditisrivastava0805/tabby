// "Viewing as" (decisions 48, 77): who the app shows balances for. Not login.

import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { useApi } from "../api.js";
import { NOT_MEMBER_NOTE, readViewerId, writeViewerId } from "../viewer.js";
import Avatar from "./Avatar.jsx";
import Button from "./Button.jsx";
import Card from "./Card.jsx";
import { PeoplePicker } from "./PersonChip.jsx";
import { ErrorMessage, Loading } from "./States.jsx";

// Accounts mode (X2 part 2) provides the same shape from Account.jsx, with
// accounts: true and the signed-in person as the viewer.
export const ViewerContext = createContext(null);

/** Shown instead of Add outing, Settle up, Approve or Resume to someone who
 *  isn't in the group (decision 104). Reading stays open to everyone. In
 *  accounts mode a non-member gets the group's not-found page instead, so
 *  there is no note to show. */
export function NotMemberNote() {
  if (useContext(ViewerContext)?.accounts) return null;
  return (
    <Card className="next-step">
      <p className="muted" role="note">👀 {NOT_MEMBER_NOTE}</p>
    </Card>
  );
}

export function ViewerProvider({ children }) {
  const people = useApi("/people");
  const [viewerId, setViewerId] = useState(readViewerId);
  const choose = useCallback((id) => {
    writeViewerId(id);
    setViewerId(id);
  }, []);
  // A remembered id that no longer exists (e.g. after --reset) counts as nobody.
  const viewer = people.data?.find((p) => p.id === viewerId) ?? null;
  const value = { people, viewer, viewerId: viewer?.id ?? null, choose, accounts: false };
  return <ViewerContext.Provider value={value}>{children}</ViewerContext.Provider>;
}

export function useViewer() {
  return useContext(ViewerContext);
}

/** "Who are you?": shown on Home until someone is picked. */
export function WhoAreYou() {
  const { people, choose } = useViewer();
  return (
    <Card>
      <h2 className="heading">Who are you?</h2>
      <p className="muted">Pick yourself to see your groups and balances.</p>
      {people.loading && <Loading label="Loading people…" />}
      {people.error && <ErrorMessage message={people.error} onRetry={people.reload} />}
      {people.data && (
        <PeoplePicker people={people.data} selected={null} multiple={false}
                      onChange={choose} label="Who are you?" />
      )}
      <p className="muted small">This is a demo picker, not a login: anyone can pick any name.</p>
    </Card>
  );
}

/** Top-bar switcher: "Viewing as [avatar] Alex ▾". */
export function ViewingAs() {
  const { people, viewer, choose } = useViewer();
  const [open, setOpen] = useState(false);
  const box = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const close = (e) => {
      if (e.type === "keydown" ? e.key === "Escape" : !box.current?.contains(e.target)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  if (!viewer) return null;
  return (
    <div className="viewer" ref={box}>
      <button type="button" className="viewer-button" aria-expanded={open} aria-haspopup="true"
              onClick={() => setOpen((o) => !o)}>
        <span className="muted small viewer-label">Viewing as</span>
        <Avatar name={viewer.name} />
        <span className="viewer-name">{viewer.name}</span>
        <span aria-hidden="true">▾</span>
      </button>
      {open && people.data && (
        <Card className="viewer-menu">
          <p className="small">Switch to</p>
          <PeoplePicker people={people.data} selected={viewer.id} multiple={false}
                        label="Viewing as"
                        onChange={(id) => { choose(id); setOpen(false); }} />
          <Button variant="text" onClick={() => { choose(null); setOpen(false); }}>
            Forget me
          </Button>
        </Card>
      )}
    </div>
  );
}
