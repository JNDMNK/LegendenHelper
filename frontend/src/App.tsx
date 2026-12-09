import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useAuth } from "./auth";
import Layout from "./components/Layout";
import LoginPage from "./pages/LoginPage";
import ForgotPasswordPage from "./pages/ForgotPasswordPage";
import ResetPasswordPage from "./pages/ResetPasswordPage";
import ProjectsPage from "./pages/ProjectsPage";
import AccountPage from "./pages/AccountPage";
import ProjectDetailPage from "./pages/ProjectDetailPage";
import DistributionPage from "./pages/DistributionPage";
import LegendPage from "./pages/LegendPage";
import ImportPage from "./pages/ImportPage";
import InspectionsPage from "./pages/InspectionsPage";
import InspectionPage from "./pages/InspectionPage";
import UsersPage from "./pages/admin/UsersPage";
import CompanyPage from "./pages/admin/CompanyPage";
import CompaniesPage from "./pages/admin/CompaniesPage";
import AuditPage from "./pages/admin/AuditPage";
import DevicesPage from "./pages/admin/DevicesPage";
import CustomersPage from "./pages/admin/CustomersPage";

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
  );
}
