/** Properties list: data table on desktop and cards on narrow screens. */
import { Archive, CheckCircle2, Pencil, ShieldCheck, ShieldOff } from "lucide-react";
import { formatArea, formatBhk, formatPriceShort, relativeTime, statusLabel, toneFor } from "../../../lib/format";
import type { PropertyListItem, PropertyOptions } from "../../../lib/types";
import { Badge, Button, Card, ProgressBar } from "../../ui";
import { channelMeta } from "../inbox-utils";
import { pricePerSqft, propertyTitle, propertyTypeLabel, qualityColor, transactionLabel } from "./property-utils";

function RowActions({
  item,
  verifying,
  onEdit,
  onVerify,
  onArchive,
}: {
  item: PropertyListItem;
  verifying: boolean;
  onEdit: (item: PropertyListItem) => void;
  onVerify: (item: PropertyListItem) => void;
  onArchive: (item: PropertyListItem) => void;
}) {
  const name = propertyTitle(item);
  return (
    <div className="row" style={{ gap: 2, justifyContent: "flex-end" }}>
      <Button
        variant="ghost"
        size="sm"
        iconOnly
        icon={item.verified ? <ShieldOff size={14} /> : <ShieldCheck size={14} />}
        loading={verifying}
        onClick={() => onVerify(item)}
        aria-label={item.verified ? `Mark ${name} unverified` : `Verify ${name}`}
        title={item.verified ? "Mark unverified" : "Mark verified"}
      />
      <Button
        variant="ghost"
        size="sm"
        iconOnly
        icon={<Pencil size={14} />}
        onClick={() => onEdit(item)}
        aria-label={`Edit ${name}`}
        title="Edit property"
      />
      <Button
        variant="ghost"
        size="sm"
        iconOnly
        icon={<Archive size={14} />}
        onClick={() => onArchive(item)}
        aria-label={`Archive ${name}`}
        title="Archive property"
      />
    </div>
  );
}

function SourceCell({ item }: { item: PropertyListItem }) {
  const channel = channelMeta(item.source_channel);
  const ChannelIcon = channel.icon;
  return (
    <>
      <div className="cell-main truncate" style={{ maxWidth: 160 }}>
        {item.source_contact_name || "—"}
      </div>
      <div className="cell-sub row" style={{ gap: 4 }}>
        <ChannelIcon size={11} aria-hidden /> {item.source_channel ? channel.label : "Manual entry"}
      </div>
    </>
  );
}

function QualityCell({ item }: { item: PropertyListItem }) {
  if (item.quality_score === null || item.quality_score === undefined) {
    return <span className="small muted">—</span>;
  }
  return (
    <div style={{ minWidth: 74 }}>
      <div className="row" style={{ gap: 6 }}>
        <div style={{ width: 44 }}>
          <ProgressBar value={item.quality_score} tone={qualityColor(item.quality_score)} />
        </div>
        <span className="xs num">{Math.round(item.quality_score)}</span>
      </div>
    </div>
  );
}

export function PropertiesTable({
  items,
  narrow,
  options,
  verifyingId,
  onOpen,
  onEdit,
  onVerify,
  onArchive,
}: {
  items: PropertyListItem[];
  narrow: boolean;
  options: PropertyOptions | null;
  verifyingId: number | null;
  onOpen: (id: number) => void;
  onEdit: (item: PropertyListItem) => void;
  onVerify: (item: PropertyListItem) => void;
  onArchive: (item: PropertyListItem) => void;
}) {
  if (narrow) {
    return (
      <div style={{ display: "grid", gap: 10 }}>
        {items.map((item) => {
          const ppsf = pricePerSqft(item);
          const channel = channelMeta(item.source_channel);
          const ChannelIcon = channel.icon;
          return (
            <Card key={item.id} className="card-pad">
              <div
                role="button"
                tabIndex={0}
                onClick={() => onOpen(item.id)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    onOpen(item.id);
                  }
                }}
                aria-label={`Open ${propertyTitle(item)}`}
                style={{
                  display: "block",
                  width: "100%",
                  textAlign: "left",
                  padding: 0,
                  cursor: "pointer",
                }}
              >
                <div className="row-between" style={{ alignItems: "flex-start", gap: 10 }}>
                  <div className="row" style={{ gap: 9, alignItems: "center", minWidth: 0 }}>
                    {item.cover_photo_url ? (
                      <img src={item.cover_photo_url} alt="" className="property-thumb" style={{ width: 38, height: 38 }} loading="lazy" />
                    ) : null}
                    <div style={{ minWidth: 0 }}>
                      <div className="strong truncate">{propertyTitle(item)}</div>
                      <div className="xs muted truncate">
                        {item.code || `#${item.id}`} · {item.locality || "No locality"}
                        {item.pincode ? ` · ${item.pincode}` : ""}
                        {item.photo_count > 0 ? ` · ${item.photo_count} photo${item.photo_count === 1 ? "" : "s"}` : ""}
                      </div>
                    </div>
                  </div>
                  <div className="row" style={{ gap: 5, flex: "none" }}>
                    {item.verified ? (
                      <CheckCircle2 size={15} style={{ color: "var(--success)" }} aria-label="Verified" />
                    ) : null}
                    <Badge tone={toneFor(item.status) || "muted"}>{statusLabel(item.status)}</Badge>
                  </div>
                </div>
                <div className="row wrap" style={{ gap: 8, marginTop: 8 }}>
                  <Badge tone="blue">{transactionLabel(item.transaction_type)}</Badge>
                  <span className="small">{propertyTypeLabel(item.property_type, options)}</span>
                  <span className="small strong num">{formatPriceShort(item.price_inr)}</span>
                  {ppsf ? <span className="xs muted">₹{ppsf.toLocaleString("en-IN")}/sq ft</span> : null}
                </div>
                <div className="row wrap" style={{ gap: 10, marginTop: 6 }}>
                  <span className="small muted">
                    {formatArea(item.area_sqft, item.area_input_value, item.area_input_unit)} · {formatBhk(item.bhk)}
                  </span>
                  <span className="xs muted row" style={{ gap: 4 }}>
                    <ChannelIcon size={11} aria-hidden /> {item.source_contact_name || channel.label}
                  </span>
                  <span className="xs muted">Updated {relativeTime(item.updated_at)}</span>
                </div>
                <div className="row" style={{ gap: 6, marginTop: 8 }}>
                  <div className="xs muted nowrap">Quality</div>
                  <div style={{ flex: 1, maxWidth: 120 }}>
                    <ProgressBar value={item.quality_score ?? 0} tone={qualityColor(item.quality_score)} />
                  </div>
                  <span className="xs num">{item.quality_score === null ? "—" : Math.round(item.quality_score)}</span>
                </div>
              </div>
              <div className="row" style={{ gap: 4, marginTop: 8, justifyContent: "flex-end", borderTop: "1px solid var(--border)", paddingTop: 8 }}>
                <Button
                  variant="ghost"
                  size="sm"
                  icon={item.verified ? <ShieldOff size={14} /> : <ShieldCheck size={14} />}
                  loading={verifyingId === item.id}
                  onClick={() => onVerify(item)}
                >
                  {item.verified ? "Unverify" : "Verify"}
                </Button>
                <Button variant="ghost" size="sm" icon={<Pencil size={14} />} onClick={() => onEdit(item)}>
                  Edit
                </Button>
                <Button variant="ghost" size="sm" icon={<Archive size={14} />} onClick={() => onArchive(item)}>
                  Archive
                </Button>
              </div>
            </Card>
          );
        })}
      </div>
    );
  }

  return (
    <div className="table-wrap">
      <table className="data">
        <thead>
          <tr>
            <th scope="col">Property</th>
            <th scope="col">Type</th>
            <th scope="col">Size</th>
            <th scope="col">Price</th>
            <th scope="col">Source</th>
            <th scope="col">Status</th>
            <th scope="col">Quality</th>
            <th scope="col">Updated</th>
            <th scope="col" aria-label="Actions" />
          </tr>
        </thead>
        <tbody>
          {items.map((item) => {
            const ppsf = pricePerSqft(item);
            return (
              <tr
                key={item.id}
                className="clickable"
                onClick={() => onOpen(item.id)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    onOpen(item.id);
                  }
                }}
                tabIndex={0}
                aria-label={`Open ${propertyTitle(item)}`}
              >
                <td>
                  <div className="row" style={{ gap: 10, alignItems: "center" }}>
                    {item.cover_photo_url ? (
                      <img src={item.cover_photo_url} alt="" className="property-thumb" loading="lazy" />
                    ) : null}
                    <div style={{ minWidth: 0 }}>
                      <div className="cell-main truncate" style={{ maxWidth: 280 }}>
                        {propertyTitle(item)}
                      </div>
                      <div className="cell-sub">
                        {item.code || `#${item.id}`}
                        {item.locality ? ` · ${item.locality}` : ""}
                        {item.pincode ? ` · ${item.pincode}` : ""}
                        {item.photo_count > 0 ? ` · ${item.photo_count} photo${item.photo_count === 1 ? "" : "s"}` : ""}
                      </div>
                    </div>
                  </div>
                </td>
                <td>
                  <div className="cell-main">{transactionLabel(item.transaction_type)}</div>
                  <div className="cell-sub">{propertyTypeLabel(item.property_type, options)}</div>
                </td>
                <td>
                  <div className="cell-main num">{formatArea(item.area_sqft)}</div>
                  <div className="cell-sub">{formatBhk(item.bhk)}</div>
                </td>
                <td>
                  <div className="cell-main num">{formatPriceShort(item.price_inr)}</div>
                  <div className="cell-sub">{ppsf ? `₹${ppsf.toLocaleString("en-IN")}/sq ft` : "—"}</div>
                </td>
                <td>
                  <SourceCell item={item} />
                </td>
                <td>
                  <div className="row" style={{ gap: 5 }}>
                    <Badge tone={toneFor(item.status) || "muted"}>{statusLabel(item.status)}</Badge>
                    {item.verified ? (
                      <CheckCircle2 size={14} style={{ color: "var(--success)" }} aria-label="Verified" />
                    ) : null}
                  </div>
                </td>
                <td>
                  <QualityCell item={item} />
                </td>
                <td>
                  <span className="cell-sub nowrap">{relativeTime(item.updated_at)}</span>
                </td>
                <td onClick={(event) => event.stopPropagation()} onKeyDown={(event) => event.stopPropagation()}>
                  <RowActions item={item} verifying={verifyingId === item.id} onEdit={onEdit} onVerify={onVerify} onArchive={onArchive} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
