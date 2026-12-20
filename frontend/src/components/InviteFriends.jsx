// Accounts mode (X2 part 2): a member makes an invite link (POST
// /api/groups/<id>/invites, valid for a week) and copies it with decision
// 131's helper. Each tap of Invite friends makes a new link; old ones keep
// working until they expire.

import { useState } from "react";
import { api } from "../api.js";
import { expiryWords, inviteLink } from "../accounts.js";
import { copyText } from "../clipboard.js";
import Button from "./Button.jsx";
import Card from "./Card.jsx";
import { ErrorMessage, Toast } from "./States.jsx";

export default function InviteFriends({ groupId, groupName }) {
  const [invite, setInvite] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [copied, setCopied] = useState(false);
  const [manual, setManual] = useState(false);

  const create = async () => {
    setBusy(true);
    setError(null);
    try {
      setInvite(await api(`/groups/${groupId}/invites`, { method: "POST" }));
    } catch (e) {
      setError(e.message);
    }
    setBusy(false);
  };
  const link = invite && inviteLink(invite.path);
  const copy = async () => {
    setManual(false);
    if (await copyText(link)) setCopied(true);
    else setManual(true);
  };

  if (!invite) {
    return (
      <div className="invite-friends">
        <Button variant="text" onClick={create} disabled={busy}>
          {busy ? "Making a link…" : "+ Invite friends"}
        </Button>
        {error && <ErrorMessage message={error} onRetry={create} />}
      </div>
    );
  }
  return (
    <Card className="invite-friends">
      <h2 className="heading">Invite friends to {groupName}</h2>
      <label className="field">
        <span className="field-label">Invite link</span>
        <input className="input invite-link" readOnly value={link} onFocus={(e) => e.target.select()} />
      </label>
      <p className="field-helper">
        Anyone with this link can join after signing in. It works until {expiryWords(invite.expires_at)}.
      </p>
      {manual && <p className="field-helper" role="alert">Your browser wouldn't copy it. Select the link and copy it.</p>}
      <div className="actions">
        <Button variant="text" onClick={() => { setInvite(null); setManual(false); }}>Done</Button>
        <Button variant="secondary" onClick={copy}>Copy link</Button>
      </div>
      {copied && <Toast message="Copied! Send it to your friends." onDone={() => setCopied(false)} />}
    </Card>
  );
}
