// Group hub: a header (members, the viewer's balance, Settle up) above four
// tabs kept in the URL (decision 105): Outings (open outings, the fewest
// payments that would settle them, everyone's balance, settled outings;
// decisions 49, 50), History (past settle-ups), Insights (X1) and Activity
// (S-D, decision 136).
// Every amount comes from the API; this page only formats and orders them.

import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useApi } from "../api.js";
import Avatar, { AvatarStack } from "../components/Avatar.jsx";
import BalanceBadge from "../components/BalanceBadge.jsx";
import Celebration, { markCelebrated, prefersReducedMotion } from "../components/Celebration.jsx";
import Button from "../components/Button.jsx";
import Card from "../components/Card.jsx";
import ActivityPanel from "../components/ActivityPanel.jsx";
import InsightsPanel from "../components/InsightsPanel.jsx";
import InviteFriends from "../components/InviteFriends.jsx";
import MarkPaid from "../components/MarkPaid.jsx";
import Money from "../components/Money.jsx";
import { EmptyState, ErrorMessage, Loading, Toast } from "../components/States.jsx";
import CopySummary from "../components/CopySummary.jsx";
import Tabs, { TabPanel } from "../components/Tabs.jsx";
import { NotMemberNote, useViewer } from "../components/Viewer.jsx";
import { allSquareKey, justAllSquare, outingStatusBadge, paymentsWords } from "../settleup.js";
import { HUB_TABS, searchForTab, tabFromSearch } from "../hubTabs.js";
import { balanceWords, isMember, paymentWords } from "../viewer.js";

export default function GroupHub() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { viewerId, accounts } = useViewer();
  const [search, setSearch] = useSearchParams();
  const tab = tabFromSearch(search);
  // A tab mounts on its first visit and then stays (hidden), so going back to
  // Insights doesn't fetch it again.
  const [visited, setVisited] = useState(() => new Set([tab]));
  if (!visited.has(tab)) setVisited(new Set([...visited, tab]));
  const group = useApi(`/groups/${encodeURIComponent(id)}`);
  const balances = useApi(`/groups/${encodeURIComponent(id)}/balances`);
  const back = <Link className="back-link" to="/">← Your groups</Link>;
  // S-C: after deleting an outing, its detail page sends us here with its title.
  const location = useLocation();
  const [deleted, setDeleted] = useState(location.state?.deleted ?? null);

  // S-A: when a mark made on this page leaves nothing owed, the decision 94
  // confetti, once (remembered per tab like the settle-up celebration).
  const previous = useRef(null);
  const [celebration, setCelebration] = useState(null);
  const b0 = balances.data;
  useEffect(() => {
    if (!b0) return;
    if (justAllSquare(previous.current, b0) && markCelebrated(allSquareKey(b0))) {
      setCelebration(prefersReducedMotion() ? "static" : "burst");
    }
    previous.current = b0;
  }, [b0]);

  const error = group.error || balances.error;
  if (error) {
    return (
      <div className="stack">
        {back}
        {error === "No such group" ? (
          <Card>
            <EmptyState emoji="🧭" text="We couldn't find that group.">
              <Button onClick={() => navigate("/")}>See your groups</Button>
            </EmptyState>
          </Card>
        ) : (
          <ErrorMessage message={error} onRetry={() => { group.reload(); balances.reload(); }} />
        )}
      </div>
    );
  }
  if (!group.data || !balances.data) {
    return <div className="stack">{back}<Loading label="Loading the group…" /></div>;
  }

  const g = group.data;
  // S-A's payment progress fields, empty if absent (an older API's answer).
  const b = { requests_sent_count: 0, paid_count: 0, unpaid_payments: [], ...balances.data };
  // Decision 104: only members can change the group; everyone can read it.
  const member = isMember(g.members, viewerId);
  // Pushes a history entry, so back/forward move between tabs (decision 105).
  const select = (key) => setSearch(searchForTab(key));
  const panel = (key, content) => visited.has(key) && (
    <TabPanel idBase="hub" tabKey={key} selected={tab}>{content}</TabPanel>
  );

  return (
    <div className="stack">
      {back}
      {celebration === "burst" && <Celebration onDone={() => setCelebration("finished")} />}
      <HubHeader g={g} b={b} viewerId={viewerId} member={member}
                 onSettle={() => navigate(`/groups/${g.id}/settle-up`)} />
      {!member && <NotMemberNote />}
      {/* X2 part 2: in accounts mode friends join by link. */}
      {accounts && member && <InviteFriends groupId={g.id} groupName={g.name} />}
      {b.unfinished_settle_up && <SettlingCard settleUp={b.unfinished_settle_up} member={member} />}

      {deleted && <Toast message={`Deleted ${deleted}`} onDone={() => {
        setDeleted(null);
        navigate({ search: location.search }, { replace: true, state: null });
      }} />}
      <Tabs tabs={HUB_TABS} selected={tab} onSelect={select} idBase="hub" label={`${g.name} sections`} />
      {panel("outings", (
        <OutingsTab g={g} b={b} viewerId={viewerId} member={member}
                    celebration={celebration} onPaidChanged={balances.reload}
                    onAdd={() => navigate("/outings/new", { state: { groupId: g.id } })} />
      ))}
      {panel("history", <HistoryTab settleUps={b.settle_ups.filter((s) => s.state === "completed")} />)}
      {panel("insights", <InsightsPanel groupId={g.id} outingCount={g.outings.length} />)}
      {panel("activity", <ActivityPanel groupId={g.id} active={tab === "activity"} />)}
    </div>
  );
}

/** Above the tabs: who's in the group, where the viewer stands, and Settle up. */
function HubHeader({ g, b, viewerId, member, onSettle }) {
  const me = b.people.find((p) => p.id === viewerId);
  const open = b.unsettled_outing_count;
  const count = b.payments.length;
  const separately = b.payments_if_settled_separately_count;
  const canSettle = member && open > 0;
  return (
    <header className="page-header hub-header">
      <div className="stack-tight">
        <h1 className="display">{g.name}</h1>
        <AvatarStack people={g.members} />
        {open > 0 && (
          <>
            <p className="hub-balance">
              {me && <strong>{capitalize(balanceWords(me.balance_cents, true))}</strong>}
              {me && " · "}{open} open {open === 1 ? "outing" : "outings"}
            </p>
            {count > 0 && (
              <p className="muted small">
                {count} {count === 1 ? "payment settles" : "payments settle"} everything
                {separately > count && ` (instead of ${separately})`}
              </p>
            )}
            {/* Decision 111: earlier requests still unpaid aren't hidden by new outings. */}
            {b.unpaid_payments.length > 0 && (
              <p className="muted small">{paymentsWords(b.requests_sent_count, b.paid_count).title}</p>
            )}
            {/* S-C (decision 130): the open outings and the preview, as text. */}
            <CopySummary path={`/groups/${g.id}/summary`} />
          </>
        )}
      </div>
      {canSettle && (
        <div className="stack-tight hub-settle">
          <Button variant="secondary" onClick={onSettle}
                  disabled={Boolean(b.unfinished_settle_up)}>Settle up</Button>
          {b.unfinished_settle_up && (
            <p className="muted small">Once the settle-up below has finished.</p>
          )}
        </div>
      )}
    </header>
  );
}

function capitalize(text) {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Open outings, what settling them would take, then the settled ones. */
function OutingsTab({ g, b, viewerId, member, celebration, onPaidChanged, onAdd }) {
  const open = g.outings.filter((o) => o.status === "open");
  const settled = g.outings.filter((o) => o.status !== "open");
  const me = b.people.find((p) => p.id === viewerId);
  // You first, then everyone else by name (the API already sorts by name).
  const people = me ? [me, ...b.people.filter((p) => p !== me)] : b.people;
  return (
    <>
      {member && (
        <div className="tab-actions">
          <Button onClick={onAdd}>Add an outing</Button>
        </div>
      )}

      {g.outings.length === 0 ? (
        <Card>
          <EmptyState emoji="🍣" text="No outings yet. Add your first one!" />
        </Card>
      ) : open.length === 0 ? (
        // Only once nothing is still being sent (decision 81), and "All square"
        // only if no requests went out (decision 87).
        !b.unfinished_settle_up && (
          <NothingOpen b={b} viewerId={viewerId} celebration={celebration} onChanged={onPaidChanged} />
        )
      ) : (
        <>
          <h2 className="heading">Open outings</h2>
          <OutingList outings={open} />
          <SettlePreview balances={b} viewerId={viewerId} />
          <h2 className="heading section-title">Everyone's balance</h2>
          <Card>
            <ul className="lines">
              {people.map((p) => (
                <li key={p.id} className="line">
                  <Avatar name={p.name} />
                  <span className="line-name balance-who">
                    <span className="person-name">
                      {p.name}{p.id === viewerId && <span className="muted small"> (you)</span>}
                    </span>
                    <span className="muted small">
                      share <Money cents={p.share_cents} /> · paid <Money cents={p.paid_cents} />
                    </span>
                  </span>
                  <BalanceBadge cents={p.balance_cents} you={p.id === viewerId} />
                </li>
              ))}
            </ul>
          </Card>
        </>
      )}

      {settled.length > 0 && (
        <>
          <h2 className="heading section-title">Settled outings</h2>
          <OutingList outings={settled} />
        </>
      )}
    </>
  );
}

function OutingList({ outings }) {
  return (
    <Card>
      <ul className="lines">
        {outings.map((o) => {
          const badge = outingStatusBadge(o.status);
          return (
            <li key={o.id}>
              <Link className="line line-link" to={`/outings/${o.id}`}>
                <span className="line-name">
                  {o.title}
                  {o.date && <span className="muted small"> · {o.date}</span>}
                </span>
                {badge && <span className={`badge badge-${badge.tone}`}>{badge.label}</span>}
                <Money cents={o.total_cents} />
              </Link>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

function HistoryTab({ settleUps }) {
  if (settleUps.length === 0) {
    return (
      <Card>
        <EmptyState emoji="📜" text="No settle-ups yet. Finished ones will show up here." />
      </Card>
    );
  }
  return <PastSettleUps settleUps={settleUps} />;
}

/** Every outing is in a finished settle-up. Requests sent isn't money paid:
 *  "Waiting on payments · 4 of 6 paid" with the ones still open, until each is
 *  marked paid, then "All square" (decisions 87, 109). Counts only, no money. */
function NothingOpen({ b, viewerId, celebration, onChanged }) {
  const words = paymentsWords(b.requests_sent_count, b.paid_count);
  const square = b.paid_count >= b.requests_sent_count;
  return (
    <Card className="stack-tight">
      <EmptyState emoji={square ? "🎉" : "📨"} text={
        <span className={celebration === "static" ? "celebrate-pop" : ""}>{words.title}</span>
      }>
        <p className="muted">{words.text}</p>
      </EmptyState>
      {b.unpaid_payments.length > 0 && (
        <ul className="lines">
          {b.unpaid_payments.map((p) => (
            <li key={`${p.settle_up_id}-${p.position}`} className="line payment-line">
              <Avatar name={p.payer.name} />
              <span className="line-name">
                <Link className="tap-link" to={`/settle-ups/${p.settle_up_id}`}>{paymentWords(p, viewerId)}</Link>
              </span>
              <Money cents={p.amount_cents} />
              <MarkPaid settleUpId={p.settle_up_id} payment={p} viewerId={viewerId}
                        onChanged={onChanged} />
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

/** A settle-up that hasn't finished: still sending, or stopped and waiting for Resume. */
function SettlingCard({ settleUp, member }) {
  const sending = settleUp.state === "sending";
  return (
    <Card className="stack-tight">
      <div className="row-between">
        <h2 className="heading">{sending ? "Sending requests…" : "Sending stopped"}</h2>
        <span className={`badge badge-${sending ? "sending" : "failed"}`}>
          {sending && <span className="pulse-dot" aria-hidden="true" />}
          {sending ? "Sending" : "Needs Resume"}
        </span>
      </div>
      <p className="muted">
        {sending
          ? `Asking everyone for their share: ${settleUp.payment_count} ${settleUp.payment_count === 1 ? "request" : "requests"}.`
          : "Some requests haven't been confirmed yet. Resume finishes sending, and nobody is asked twice."}
      </p>
      {/* Secondary: "Add an outing" is this page's one primary button (DESIGN.md). */}
      <Link className="btn btn-secondary" to={`/settle-ups/${settleUp.id}`}>
        {sending || !member ? "Watch it send" : "Resume"}
      </Link>
    </Card>
  );
}

function PastSettleUps({ settleUps }) {
  return (
    <>
      <Card>
        <ul className="lines">
          {settleUps.map((s) => (
            <li key={s.id}>
              <Link className="line line-link" to={`/settle-ups/${s.id}`}>
                <span className="line-name">
                  {s.seeded ? "Sample settle-up" : "Requests sent"}
                  <span className="muted small">
                    {" · "}{new Date(s.completed_at).toLocaleDateString(undefined, { month: "short", day: "numeric" })}
                  </span>
                </span>
                {s.seeded && <span className="badge badge-settled">sample</span>}
                <span className="muted small">
                  {s.payment_count} {s.payment_count === 1 ? "request" : "requests"}
                  {!s.seeded && s.payment_count > 0 && ` · ${s.paid_count} paid`}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      </Card>
    </>
  );
}

function SettlePreview({ balances: b, viewerId }) {
  const count = b.payments.length;
  const separately = b.payments_if_settled_separately_count;
  return (
    <Card className="next-step">
      <h2 className="heading">If you settled up now</h2>
      {count === 0 ? (
        <p>These outings even out 🎉 Settling up just marks them settled.</p>
      ) : (
        <>
          <p className="muted">
            {count} {count === 1 ? "payment" : "payments"} settle everything
            {separately > count && ` (instead of ${separately} if each outing were settled on its own)`}.
          </p>
          <ul className="lines">
            {b.payments.map((p) => (
              <li key={`${p.payer.id}-${p.payee.id}`} className="line">
                <Avatar name={p.payer.name} />
                <span className="line-name">{paymentWords(p, viewerId)}</span>
                <Money cents={p.amount_cents} />
              </li>
            ))}
          </ul>
          <p className="muted small">
            Shares are rounded once across all these outings, so they can differ by a cent
            from each outing's own totals.
          </p>
        </>
      )}
    </Card>
  );
}
