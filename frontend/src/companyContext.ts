import { useSearchParams } from "react-router-dom";
import { useAuth } from "./auth";

/** Firmen-ID, in deren Kontext Verwaltungsseiten arbeiten.
 *  Normale Nutzer: eigene Firma. Superadmin: ?firma=<id> (oder null = keine gewählt). */
export function useCompanyContext(): { companyId: string | null; query: string } {
  const { user } = useAuth();
  const [params] = useSearchParams();
  const companyId = user?.is_superadmin ? params.get("firma") : user?.company_id ?? null;
  return { companyId, query: user?.is_superadmin && companyId ? `company_id=${companyId}` : "" };
}
