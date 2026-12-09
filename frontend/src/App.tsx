import { lazy, Suspense } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useAuth } from "./auth";
import Layout from "./components/Layout";
import LoginPage from "./pages/LoginPage";
import ProjectsPage from "./pages/ProjectsPage";

/**
 * Seiten werden erst bei Bedarf geladen (kleineres Start-Bundle, schnellerer Start auf dem Handy).
 * Schlägt das Nachladen fehl, weil inzwischen eine neue Version installiert wurde, einmal neu laden.
 */
function page<T extends React.ComponentType>(load: () => Promise<{ default: T }>) {
  return lazy(() =>
    load().then((m) => {
      sessionStorage.removeItem("lh-chunk-reload");
      return m;
    }, (e) => {
      if (!sessionStorage.getItem("lh-chunk-reload")) {
        sessionStorage.setItem("lh-chunk-reload", "1");
        window.location.reload();
        return new Promise<{ default: T }>(() => {});
      }
      throw e;
    }),
  );
}
const ForgotPasswordPage = page(() => import("./pages/ForgotPasswordPage"));
const ResetPasswordPage = page(() => import("./pages/ResetPasswordPage"));
const AccountPage = page(() => import("./pages/AccountPage"));
const ProjectDetailPage = page(() => import("./pages/ProjectDetailPage"));
const DistributionPage = page(() => import("./pages/DistributionPage"));
const LegendPage = page(() => import("./pages/LegendPage"));
const ImportPage = page(() => import("./pages/ImportPage"));
const InspectionsPage = page(() => import("./pages/InspectionsPage"));
const DefectsPage = page(() => import("./pages/DefectsPage"));
const InspectionPage = page(() => import("./pages/InspectionPage"));
const UsersPage = page(() => import("./pages/admin/UsersPage"));
const CompanyPage = page(() => import("./pages/admin/CompanyPage"));
const CompaniesPage = page(() => import("./pages/admin/CompaniesPage"));
const AuditPage = page(() => import("./pages/admin/AuditPage"));
const DevicesPage = page(() => import("./pages/admin/DevicesPage"));
const CustomersPage = page(() => import("./pages/admin/CustomersPage"));

function RequireAuth({ children }: { children: JSX.Element }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <div className="center-screen">Lade …</div>;
  if (!user) return <Navigate to="/login" state={{ from: location.pathname + location.search }} replace />;
  return children;
}

function RequirePerm({ perm, children }: { perm: string; children: JSX.Element }) {
  const { can } = useAuth();
  return can(perm) ? children : <div className="alert alert-error">Keine Berechtigung für diese Seite.</div>;
}

export default function App() {
  return (
    <Suspense fallback={<div className="center-screen">Lade …</div>}>
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/passwort-vergessen" element={<ForgotPasswordPage />} />
      <Route path="/passwort-zuruecksetzen" element={<ResetPasswordPage />} />
      <Route
        element={
          <RequireAuth>
            <Layout />
          </RequireAuth>
        }
      >
        <Route index element={<ProjectsPage />} />
        <Route path="/konto" element={<AccountPage />} />
        <Route path="/projekte/:id" element={<ProjectDetailPage />} />
        <Route path="/verteilungen/:id" element={<DistributionPage />} />
        <Route path="/verteilungen/:id/legende" element={<LegendPage />} />
        <Route path="/projekte/:id/import" element={<ImportPage />} />
        <Route path="/verteilungen/:id/protokolle" element={<InspectionsPage />} />
        <Route path="/verteilungen/:id/maengel" element={<DefectsPage />} />
        <Route path="/protokolle/:id" element={<InspectionPage />} />
        <Route path="/verwaltung/nutzer" element={<RequirePerm perm="company.users"><UsersPage /></RequirePerm>} />
        <Route path="/verwaltung/firma" element={<RequirePerm perm="company.settings"><CompanyPage /></RequirePerm>} />
        <Route path="/verwaltung/kunden" element={<RequirePerm perm="customers.edit"><CustomersPage /></RequirePerm>} />
        <Route path="/verwaltung/messgeraete" element={<RequirePerm perm="devices.edit"><DevicesPage /></RequirePerm>} />
        <Route path="/verwaltung/audit" element={<RequirePerm perm="company.audit"><AuditPage /></RequirePerm>} />
        <Route path="/verwaltung/firmen" element={<RequirePerm perm="instance.admin"><CompaniesPage /></RequirePerm>} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
    </Suspense>
  );
}
