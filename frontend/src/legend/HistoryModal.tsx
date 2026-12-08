import { useInfiniteQuery } from "@tanstack/react-query";
import { api, formatDateTime } from "../api";
import Modal from "../components/Modal";
import { ACTION_LABELS, ENTITY_LABELS, FIELD_LABELS, HistoryEntry } from "./types";

const PAGE = 50;

function fmt(v: unknown): string {
  if (v === true) return "ja";
  if (v === false) return "nein";
  if (v === null || v === undefined || v === "") return "–";
  if (Array.isArray(v)) return v.join(", ");
  return String(v);
}

export default function HistoryModal({
  distributionId,
  entityId,
  label,
  onClose,
}: {
  distributionId: string;
  entityId?: string;
  label?: string;
  onClose: () => void;
}) {
  const q = useInfiniteQuery({
    queryKey: ["legend-history", distributionId, entityId ?? ""],
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      api<HistoryEntry[]>(
        `/api/distributions/${distributionId}/history?limit=${PAGE}&offset=${pageParam}` +
          (entityId ? `&entity_id=${encodeURIComponent(entityId)}` : ""),
      ),
    getNextPageParam: (last, all) => (last.length === PAGE ? all.length * PAGE : undefined),
    gcTime: 0,
  });
  const rows = q.data?.pages.flat() ?? [];

  return (
    <Modal title={entityId ? `Verlauf: ${label || "Zeile"}` : "Änderungsverlauf der Legende"} onClose={onClose} wide>
      {q.isLoading && <p>Lade …</p>}
      {q.error && <div className="alert alert-error">{(q.error as Error).message}</div>}
      {!q.isLoading && rows.length === 0 && <p className="muted">Noch keine Änderungen.</p>}
      <ol className="history-list">
        {rows.map((h) => {
          const changes = Object.entries(h.changes ?? {});
          return (
            <li key={h.id}>
              <div className="history-meta">
                <span>{formatDateTime(h.created_at)}</span>
                <span className="muted">{h.user_email || "System"}</span>
              </div>
              <div>
                <strong>{ENTITY_LABELS[h.entity_type] ?? h.entity_type}</strong> {h.entity_label && <>„{h.entity_label}“ </>}
                {ACTION_LABELS[h.action] ?? h.action}
              </div>
              {changes.length > 0 && (
                <ul className="history-changes">
                  {changes.map(([field, [oldV, newV]]) => (
                    <li key={field}>
                      <span className="muted">{FIELD_LABELS[field] ?? field}:</span>{" "}
                      {h.action === "create" || h.action === "duplicate" ? (
                        fmt(newV)
                      ) : h.action === "delete" ? (
                        <del>{fmt(oldV)}</del>
                      ) : (
                        <>
                          <del>{fmt(oldV)}</del> → <ins>{fmt(newV)}</ins>
                        </>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          );
        })}
      </ol>
      {q.hasNextPage && (
        <button className="btn" disabled={q.isFetchingNextPage} onClick={() => void q.fetchNextPage()}>
          Ältere Einträge laden
        </button>
      )}
    </Modal>
  );
}
