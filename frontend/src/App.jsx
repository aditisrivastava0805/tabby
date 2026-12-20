import { Link, Route, Routes } from "react-router-dom";
import Card from "./components/Card.jsx";
import DemoBanner from "./components/DemoBanner.jsx";
import { EmptyState } from "./components/States.jsx";
import { ViewerProvider, ViewingAs } from "./components/Viewer.jsx";
import GroupHub from "./pages/GroupHub.jsx";
import Home from "./pages/Home.jsx";
import EditOuting from "./pages/EditOuting.jsx";
import NewOuting from "./pages/NewOuting.jsx";
import OutingDetail from "./pages/OutingDetail.jsx";
import SettleUp from "./pages/SettleUp.jsx";
import SettleUpStatus from "./pages/SettleUpStatus.jsx";

export default function App() {
  return (
    <ViewerProvider>
      <DemoBanner />
      <header className="app-bar">
        <div className="app-bar-inner row-between">
          <Link to="/" className="brand">Tabby</Link>
          <ViewingAs />
        </div>
      </header>
      <main className="page">
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/groups/:id" element={<GroupHub />} />
          <Route path="/groups/:id/settle-up" element={<SettleUp />} />
          <Route path="/settle-ups/:id" element={<SettleUpStatus />} />
          <Route path="/outings/new" element={<NewOuting />} />
          <Route path="/outings/:id" element={<OutingDetail />} />
          <Route path="/outings/:id/edit" element={<EditOuting />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
    </ViewerProvider>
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
