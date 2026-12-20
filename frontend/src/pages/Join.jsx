// Accounts mode (X2 part 2): an invite link, /join/<token>. Sign in comes
// first (Account.jsx shows it at this same URL), then this page names the
// group and offers Join.

import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, useApi } from "../api.js";
import { expiryWords, peopleWords } from "../accounts.js";
import Button from "../components/Button.jsx";
import Card from "../components/Card.jsx";
import { EmptyState, ErrorMessage, Loading } from "../components/States.jsx";
import { useViewer } from "../components/Viewer.jsx";

export const INVALID_INVITE = "This invite link isn't valid or has expired.";

export default function Join() {
  const { token } = useParams();
  const navigate = useNavigate();
  const { people } = useViewer();
  const info = useApi(`/invites/${encodeURIComponent(token)}`);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  if (info.loading) return <Loading label="Opening the invite…" />;
  if (info.error === INVALID_INVITE) {
    return (
      <Card>
        <EmptyState emoji="🔗" text={`${INVALID_INVITE} Ask someone in the group for a new link.`}>
          <Link to="/" className="btn btn-primary">Go to your groups</Link>
        </EmptyState>
      </Card>
    );
  }
  if (info.error) return <ErrorMessage message={info.error} onRetry={info.reload} />;

  const { group, member_count: count, expires_at: expires, already_member: member } = info.data;
  if (member) {
    return (
      <Card>
        <EmptyState emoji="👋" text={`You're already in ${group.name}.`}>
          <Link to={`/groups/${group.id}`} className="btn btn-primary">Open {group.name}</Link>
        </EmptyState>
      </Card>
    );
  }

  const join = async () => {
    setBusy(true);
    setError(null);
    try {
      await api(`/invites/${encodeURIComponent(token)}/accept`, { method: "POST" });
      people.reload();   // the new group's people are now ones you can see
      navigate(`/groups/${group.id}`);
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  };

  return (
    <div className="stack">
      <h1 className="display">Join {group.name}?</h1>
      <Card>
        <p>You were invited to <strong>{group.name}</strong> ({peopleWords(count)} so far).
          Once you join, you'll see its outings and balances, and you can add outings too.</p>
        <p className="muted small">This link works until {expiryWords(expires)}.</p>
        {error && <ErrorMessage message={error} />}
        <div className="actions">
          <Link to="/" className="btn btn-text">Not now</Link>
          <Button onClick={join} disabled={busy}>{busy ? "Joining…" : `Join ${group.name}`}</Button>
        </div>
      </Card>
    </div>
  );
}
