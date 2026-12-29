/** Modal used from the Inbox: save an inbound photo/document to a chosen property. */
import { useState } from "react";
import { Building2, ImagePlus, SearchX } from "lucide-react";
import { api } from "../../../lib/api";
import { useAsync, useDebouncedValue } from "../../../lib/hooks";
import { formatPriceShort } from "../../../lib/format";
import type { PropertyListItem } from "../../../lib/types";
import {
  Button,
  EmptyState,
  ErrorState,
  LoadingBlock,
  Modal,
  SearchInput,
  useToast,
} from "../../ui";
import { errorMessage } from "../../ui-core/helpers";
import { propertyTitle, transactionLabel } from "../properties/property-utils";

export function SaveMediaToPropertyModal({
  messageId,
  previewUrl,
  isImage = true,
  onClose,
  onAttached,
}: {
  messageId: number;
  previewUrl?: string;
  isImage?: boolean;
  onClose: () => void;
  onAttached: (propertyId: number) => void;
}) {
  const toast = useToast();
  const [query, setQuery] = useState("");
  const debounced = useDebouncedValue(query, 250);
  const [busyId, setBusyId] = useState<number | null>(null);

  const list = useAsync(
    () =>
      api.properties.list(
        debounced.trim()
          ? { q: debounced.trim(), page_size: 12, sort: "-updated_at" }
          : { page_size: 12, sort: "-updated_at" },
      ),
    [debounced],
  );
  const items: PropertyListItem[] = list.data?.items ?? [];

  const attach = async (property: PropertyListItem) => {
    setBusyId(property.id);
    try {
      const result = await api.properties.attachMessages(property.id, [messageId]);
      if (result.added.length > 0) {
        toast.success(`Saved to ${property.code || propertyTitle(property)}`);
      } else if (result.duplicates.length > 0) {
        toast.info("This attachment is already on that property — linked, not duplicated.");
      } else if (result.errors.length > 0) {
        toast.error(result.errors[0].message);
      }
      onAttached(property.id);
      if (result.errors.length === 0) onClose();
    } catch (error) {
      toast.error(errorMessage(error, "Could not save this attachment to the property"));
    } finally {
      setBusyId(null);
    }
  };

  return (
    <Modal
      open
      onClose={busyId !== null ? () => undefined : onClose}
      title="Save to a property"
      sub="Choose the listing this photo or document belongs to. A copy is added to its gallery and the Inbox original is kept."
      footer={
        <>
          <span className="small muted" style={{ marginRight: "auto" }}>
            Tip: search by property code, title or locality.
          </span>
          <Button variant="outline" size="sm" onClick={onClose} disabled={busyId !== null}>
            Cancel
          </Button>
        </>
      }
    >
      <div className="row" style={{ gap: 10, alignItems: "flex-start", marginBottom: 12 }}>
        {previewUrl && isImage ? (
          <img
            src={previewUrl}
            alt="Attachment preview"
            style={{
              width: 104,
              height: 78,
              objectFit: "cover",
              borderRadius: 9,
              border: "1px solid var(--border)",
              flex: "none",
            }}
          />
        ) : (
          <div className="property-thumb-placeholder" style={{ width: 72, height: 56 }}>
            <ImagePlus size={18} />
          </div>
        )}
        <div style={{ minWidth: 0 }}>
          <SearchInput
            value={query}
            onChange={setQuery}
            placeholder="Search property code, title, locality…"
          />
        </div>
      </div>

      {list.loading && !list.data ? (
        <LoadingBlock label="Loading properties…" />
      ) : list.error ? (
        <ErrorState message={list.error} onRetry={list.reload} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={query.trim() ? SearchX : Building2}
          title={query.trim() ? "No properties match" : "No properties yet"}
          description={
            query.trim()
              ? "Try a different code, title or locality."
              : "Add a property first, then save inbound photos to its gallery."
          }
        />
      ) : (
        <div style={{ display: "grid", gap: 6 }}>
          {items.map((item) => (
            <button
              key={item.id}
              type="button"
              className="property-pick-row"
              disabled={busyId !== null}
              onClick={() => void attach(item)}
            >
              {item.cover_photo_url ? (
                <img src={item.cover_photo_url} alt="" className="property-thumb" style={{ width: 38, height: 38 }} />
              ) : (
                <div className="property-thumb-placeholder" style={{ width: 38, height: 38 }}>
                  <Building2 size={15} />
                </div>
              )}
              <div style={{ minWidth: 0, flex: 1 }}>
                <div className="small strong truncate">{propertyTitle(item)}</div>
                <div className="xs muted truncate">
                  {item.code || `#${item.id}`} · {item.locality || "No locality"} ·{" "}
                  {transactionLabel(item.transaction_type)} · {formatPriceShort(item.price_inr)}
                </div>
              </div>
              {busyId === item.id ? (
                <span className="spinner" style={{ width: 13, height: 13 }} />
              ) : (
                <ImagePlus size={15} style={{ color: "var(--brand)", flex: "none" }} />
              )}
            </button>
          ))}
        </div>
      )}
    </Modal>
  );
}
