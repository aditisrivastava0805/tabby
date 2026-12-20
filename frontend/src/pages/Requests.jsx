// Requests to you (P5, decision 181): the payment requests that reached you,
// the in-app stand-in for the mock inbox in product mode. Each row opens the
// settle-up's status page, where Mark paid lives; this page has no actions.

import { Link } from "react-router-dom";
import { useApi } from "../api.js";
import Avatar from "../components/Avatar.jsx";
import Card from "../components/Card.jsx";
import { EmptyState, ErrorMessage, Loading } from "../components/States.jsx";
import { WhoAreYou, useViewer } from "../components/Viewer.jsx";
import { requestWords } from "../requests.js";

export default function Requests() {
  const { people, viewer } = useViewer();
  if (people.loading) return <Loading label="Loading…" />;
  if (people.error) return <ErrorMessage message={people.error} onRetry={people.reload} />;
  if (!viewer) return <WhoAreYou />;
  return <RequestList viewer={viewer} />;
}

function RequestList({ viewer }) {
  const requests = useApi(`/people/${viewer.id}/requests`);
  return (
    <div className="stack">
      <h1 className="display">Requests to you</h1>
      {requests.loading && <Loading label="Loading your requests…" />}
      {requests.error && <ErrorMessage message={requests.error} onRetry={requests.reload} />}
      {requests.data?.length === 0 && (
        <Card><EmptyState emoji="📭" text="No one has asked you to pay yet." /></Card>
      )}
      {requests.data?.length > 0 && (
        <Card>
          <ul className="lines">
            {requests.data.map((r) => (
              <li key={`${r.settle_up_id}-${r.position}`} className="line request-line">
                <Avatar name={r.payee.name} />
                <span className="line-name">
                  <Link className="row-link" to={`/settle-ups/${r.settle_up_id}`}>{requestWords(r)}</Link>
                </span>
                {r.paid && <span className="badge badge-settled">Paid</span>}
                <span className="row-chevron muted" aria-hidden="true">›</span>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}
