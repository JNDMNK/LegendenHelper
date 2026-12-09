import { useQuery } from "@tanstack/react-query";
import { api } from "./api";

export interface Device {
  id: string;
  manufacturer: string;
  model: string;
  serial_number: string;
  calibrated_until: string | null;
  calibration_due: boolean;
  note: string;
  active: boolean;
}

export interface DeviceList {
  items: Device[];
  can_edit: boolean;
}

export function useDevices(companyId: string | null | undefined) {
  return useQuery({
    queryKey: ["devices", companyId],
    queryFn: () => api<DeviceList>(`/api/companies/${companyId}/devices`),
    enabled: !!companyId,
  });
}

/** „Fabrikat Typ (Nr. 123)“ */
export function deviceLabel(d: Device): string {
  return `${d.manufacturer} ${d.model}${d.serial_number ? ` (Nr. ${d.serial_number})` : ""}`;
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const [y, m, d] = iso.slice(0, 10).split("-");
  return `${d}.${m}.${y}`;
}
