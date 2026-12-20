import { Link, Route, Routes } from "react-router-dom";
import { useApi } from "./api.js";
import { AccountMenu, AccountsProvider } from "./components/Account.jsx";
import Card from "./components/Card.jsx";
import DemoBanner from "./components/DemoBanner.jsx";
import { EmptyState, ErrorMessage, Loading } from "./components/States.jsx";
import { ViewerProvider, ViewingAs } from "./components/Viewer.jsx";
import GroupHub from "./pages/GroupHub.jsx";
import Home from "./pages/Home.jsx";
import EditOuting from "./pages/EditOuting.jsx";
import Join from "./pages/Join.jsx";
import NewOuting from "./pages/NewOuting.jsx";
import Requests from "./pages/Requests.jsx";
import OutingDetail from "./pages/OutingDetail.jsx";
import SettleUp from "./pages/SettleUp.jsx";
import SettleUpStatus from "./pages/SettleUpStatus.jsx";

// /api/config says which mode the app runs in. Viewing-as mode (the default):
// exactly the app as before. Accounts mode (X2): Sign in instead of "Who are
// you?", Sign out instead of Viewing as, and the /join/<token> page.
export default function App() {
  const config = useApi("/config");
  if (config.data?.accounts) {
    return <AccountsProvider config={config.data}
                             shell={(gate) => <Shell right={<AccountMenu />}>{gate ?? <Pages accounts />}</Shell>} />;
  }
  if (config.data) {
    return (
      <ViewerProvider>
        <Shell right={<ViewingAs />}><Pages /></Shell>
      </ViewerProvider>
    );
  }
  return (
    <Shell>
      {config.error ? <ErrorMessage message={config.error} onRetry={config.reload} /> : <Loading />}
    </Shell>
  );
}

function Shell({ right = null, children }) {
  return (
    <>
      <DemoBanner />
      <header className="app-bar">
        <div className="app-bar-inner row-between">
          <Link to="/" className="brand">Tabby</Link>
          <div className="bar-right">
            {right && <Link to="/requests" className="bar-link">Requests</Link>}
            {right}
          </div>
        </div>
      </header>
      <main className="page">{children}</main>
    </>
  );
}

function Pages({ accounts = false }) {
  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/groups/:id" element={<GroupHub />} />
      <Route path="/groups/:id/settle-up" element={<SettleUp />} />
      <Route path="/requests" element={<Requests />} />
      <Route path="/settle-ups/:id" element={<SettleUpStatus />} />
      <Route path="/outings/new" element={<NewOuting />} />
      <Route path="/outings/:id" element={<OutingDetail />} />
      <Route path="/outings/:id/edit" element={<EditOuting />} />
      {accounts && <Route path="/join/:token" element={<Join />} />}
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}

function NotFound() {
  return (
    <Card>
      <EmptyState emoji="🧭" text="This page doesn't exist.">
        <Link to="/" className="btn btn-primary">Go to your groups</Link>
      </EmptyState>
    </Card>
  );
}
