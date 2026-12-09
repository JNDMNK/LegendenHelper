import { useQuery } from "@tanstack/react-query";
import { api } from "./api";

export interface Customer {
  id: string;
  name: string;
  customer_number: string;
  street: string;
  zip_code: string;
  city: string;
  contact: string;
  phone: string;
  email: string;
  note: string;
  project_count: number;
}

export interface CustomerList {
  items: Customer[];
  can_edit: boolean;
}

export function useCustomers(companyId: string | null | undefined, enabled = true) {
  return useQuery({
    queryKey: ["customers", companyId],
    queryFn: () => api<CustomerList>(`/api/companies/${companyId}/customers`),
    enabled: !!companyId && enabled,
  });
}

export function customerAddress(c: Pick<Customer, "street" | "zip_code" | "city">): string {
  return [c.street, [c.zip_code, c.city].filter(Boolean).join(" ")].filter(Boolean).join(", ");
}

/** Suche über Name, Kunden-Nr., Ort und Ansprechpartner (Groß-/Kleinschreibung egal). */
export function matchCustomer(c: Customer, q: string): boolean {
  const t = q.trim().toLowerCase();
  if (!t) return true;
  return [c.name, c.customer_number, c.city, c.contact].some((x) => x.toLowerCase().includes(t));
}
