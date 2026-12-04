/** Property detail drawer with duplicate merge, matches and source links. */
import { useId, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  Archive,
  ExternalLink,
  GitMerge,
  MapPin,
  MessageSquare,
  Pencil,
  RefreshCw,
  Shield,
  ShieldCheck,
} from "lucide-react";
import { api } from "../../../lib/api";
import { useAsync } from "../../../lib/hooks";
import {
  formatArea,
  formatBhk,
  formatDate,
  formatDateTime,
  formatINR,
  formatPriceShort,
  relativeTime,
  scoreTone,
  statusLabel,
  titleCase,
  toneFor,
} from "../../../lib/format";
import type { PropertyDetail, PropertyMini } from "../../../lib/types";
import {
  Badge,
  Button,
  Drawer,
  EmptyState,
  ErrorState,
  KV,
  LoadingBlock,
  Modal,
  ProgressBar,
  ScoreRing,
  useToast,
} from "../../ui";
import { confidencePercent, errorMessage, roleTone } from "../inbox-utils";
import {
  matchBudgetLabel,
  parsePropertyMatch,
  pricePerSqft,
  propertyTitle,
  qualityColor,
  transactionLabel,
  type PropertyMatchView,
} from "./property-utils";

type MergeCandidate = {
  id: number;
  code: string | null;
  title: string | null;
  transaction_type: string | null;
  locality: string | null;
  price_inr: number | null;
};

function toMergeCandidate(source: {
  id: number;
  code: string | null;
  title: string | null;
  transaction_type?: string | null;
  locality?: string | null;
  price_inr?: number | null;
}): MergeCandidate {
  return {
    id: source.id,
    code: source.code,
    title: source.title,
    transaction_type: source.transaction_type ?? null,
    locality: source.locality ?? null,
    price_inr: source.price_inr ?? null,
  };
}

export function MergeModal({
  detail,
  onClose,
  onMerged,
}: {
  detail: PropertyDetail;
  onClose: () => void;
  onMerged: (masterId: number) => void;
}) {
  const toast = useToast();
  const groupName = useId();
  const candidates: PropertyMini[] = detail.duplicate_candidates ?? [];
  const participants: MergeCandidate[] = [
    toMergeCandidate(detail),
    ...candidates.map((candidate) => toMergeCandidate(candidate)),
  ];
  const [masterId, setMasterId] = useState<number>(detail.id);
  const [busy, setBusy] = useState(false);
  const mergeIds = participants.map((item) => item.id).filter((id) => id !== masterId);

  const submit = async () => {
    if (mergeIds.length === 0) return;
    setBusy(true);
    try {
      const result = await api.properties.merge(masterId, mergeIds);
      toast.success(result.message || "Properties merged");
      onMerged(result.master_id || masterId);
      onClose();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      closeOnBackdrop={!busy}
      title="Merge duplicate properties"
      sub="Choose the record to keep as the master; every other record is merged into it."
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button variant="primary" icon={<GitMerge size={14} />} onClick={() => void submit()} loading={busy}>
            Merge {mergeIds.length} {mergeIds.length === 1 ? "record" : "records"}
          </Button>
        </>
      }
    >
      <div style={{ display: "grid", gap: 8 }} role="radiogroup" aria-label="Master property">
        {participants.map((participant) => (
          <label
            key={participant.id}
            className="card card-pad row"
            style={{
              cursor: "pointer",
              gap: 10,
              borderColor: masterId === participant.id ? "var(--brand)" : undefined,
              alignItems: "flex-start",
            }}
          >
            <input
              type="radio"
              name={groupName}
              checked={masterId === participant.id}
              onChange={() => setMasterId(participant.id)}
              style={{ marginTop: 3 }}
            />
            <div style={{ minWidth: 0, flex: 1 }}>
              <div className="small strong truncate">
                {propertyTitle(participant)} {participant.id === detail.id ? <span className="muted">· this property</span> : null}
              </div>
              <div className="xs muted">
                {participant.code || `#${participant.id}`} · {transactionLabel(participant.transaction_type)} ·{" "}
                {participant.locality || "Locality not set"} · {formatPriceShort(participant.price_inr)}
              </div>
            </div>
            {participant.id === detail.id ? <Badge tone="brand">Current</Badge> : <Badge tone="amber">Candidate</Badge>}
          </label>
        ))}
      </div>
      <div className="hint mt-4">
        Merging is audited and cannot be undone from this screen. The other {mergeIds.length} record(s) will be folded
        into <strong>#{masterId}</strong>.
      </div>
    </Modal>
  );
}

function MatchRow({ match }: { match: PropertyMatchView }) {
  return (
    <div className="list-row">
      <div style={{ minWidth: 0, flex: 1 }}>
        <div className="row wrap" style={{ gap: 6 }}>
          <Badge tone={scoreTone(match.score) || "muted"}>{match.score === null ? "—" : Math.round(match.score)} score</Badge>
          <span className="small strong">
            {titleCase(match.intent || "Buyer")} requirement
            {match.requirementId ? ` #${match.requirementId}` : ""}
          </span>
        </div>
        <div className="xs muted" style={{ marginTop: 2 }}>
          {match.localities.length > 0 ? match.localities.join(", ") : "Any locality"} · {matchBudgetLabel(match)}
          {match.bhk.length > 0 ? ` · ${match.bhk.join("/")} BHK` : ""}
        </div>
      </div>
      {match.requirementId ? (
        <Link className="btn btn-ghost btn-sm" to={`/requirements?requirement=${match.requirementId}`} style={{ textDecoration: "none" }}>
          View
        </Link>
      ) : null}
    </div>
  );
}

export function PropertyDrawer({
  propertyId,
  onClose,
  onEdit,
  onArchive,
  onRequestMerge,
  onChanged,
}: {
  propertyId: number;
  onClose: () => void;
  onEdit: (detail: PropertyDetail) => void;
  onArchive: (detail: PropertyDetail) => void;
  onRequestMerge: (detail: PropertyDetail) => void;
  onChanged: () => void;
}) {
  const toast = useToast();
  const navigate = useNavigate();
  const [tick, setTick] = useState(0);
  const [verifyBusy, setVerifyBusy] = useState(false);
  const [sourceBusy, setSourceBusy] = useState(false);

  const detail = useAsync(() => api.properties.get(propertyId), [propertyId, tick]);
  const matches = useAsync(() => api.properties.matches(propertyId, 8), [propertyId, tick]);
  const property = detail.data;

  const reload = () => setTick((value) => value + 1);

  const toggleVerify = async () => {
    if (!property) return;
    const next = !property.verified;
    setVerifyBusy(true);
    try {
      await api.properties.verify(property.id, next);
      toast.success(next ? "Property marked as verified" : "Property marked as unverified");
      reload();
      onChanged();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setVerifyBusy(false);
    }
  };

  const openSourceConversation = async () => {
    if (!property?.source_message_id) return;
    setSourceBusy(true);
    try {
      const message = await api.inbox.message(property.source_message_id);
      onClose();
      navigate(`/inbox/${message.conversation_id}`);
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setSourceBusy(false);
    }
  };

  const matchRows = Array.isArray(matches.data) ? matches.data.map(parsePropertyMatch) : [];
  const media = property?.media ?? [];
  const photoMedia = media.filter(
    (item) => (item.mime_type || "").startsWith("image/") || item.kind === "photo" || item.kind === "image",
  );
  const photoFallbacks = (property?.photos ?? [])
    .map((photo) => ({ url: photo.url || "", caption: photo.caption || "" }))
    .filter((photo) => photo.url);
  const photoItems =
    photoMedia.length > 0
      ? photoMedia.map((item) => ({ url: api.media.url(item.path), caption: item.caption || "Property photo" }))
      : photoFallbacks.map((item) => ({ url: item.url, caption: item.caption || "Property photo" }));
  const documentMedia = media.filter((item) => !photoMedia.includes(item));
  const ppsf = property ? pricePerSqft(property) : null;
  const confidence = confidencePercent(property?.confidence ?? null);
  const latitude = property?.latitude ?? null;
  const longitude = property?.longitude ?? null;

  return (
    <>
      <Drawer
        open
        onClose={onClose}
        title={property ? propertyTitle(property) : `Property #${propertyId}`}
        sub={
          property ? (
            <span className="row wrap" style={{ gap: 6 }}>
              <span className="mono">{property.code || `#${property.id}`}</span>
              <span>·</span>
              <span>{transactionLabel(property.transaction_type)}</span>
              <span>·</span>
              <span>{property.locality || "Locality not set"}</span>
            </span>
          ) : (
            "Loading property…"
          )
        }
      >
        {detail.loading && !property ? (
          <LoadingBlock label="Loading property…" />
        ) : detail.error && !property ? (
          <ErrorState message={detail.error} onRetry={detail.reload} />
        ) : property ? (
          <>
            <div className="row wrap" style={{ gap: 6, marginBottom: 12 }}>
              <Badge tone={toneFor(property.status) || "muted"}>{statusLabel(property.status)}</Badge>
              {property.verified ? (
                <Badge tone="green">
                  <ShieldCheck size={11} /> Verified
                </Badge>
              ) : (
                <Badge tone="muted">Unverified</Badge>
              )}
              {property.duplicate_of_id ? <Badge tone="red">Merged into #{property.duplicate_of_id}</Badge> : null}
              {property.source_label ? <Badge tone="blue">{property.source_label}</Badge> : null}
              <span className="xs muted" style={{ marginLeft: "auto" }}>
                Updated {relativeTime(property.updated_at)}
              </span>
            </div>

            <div className="row wrap" style={{ gap: 6, marginBottom: 14 }}>
              <Button variant="primary" size="sm" icon={<Pencil size={13} />} onClick={() => onEdit(property)}>
                Edit
              </Button>
              <Button
                variant="outline"
                size="sm"
                icon={property.verified ? <Shield size={13} /> : <ShieldCheck size={13} />}
                onClick={() => void toggleVerify()}
                loading={verifyBusy}
              >
                {property.verified ? "Unverify" : "Verify"}
              </Button>
              <Button variant="danger" size="sm" icon={<Archive size={13} />} onClick={() => onArchive(property)}>
                Archive
              </Button>
              {property.source_message_id ? (
                <Button
                  variant="outline"
                  size="sm"
                  icon={<MessageSquare size={13} />}
                  onClick={() => void openSourceConversation()}
                  loading={sourceBusy}
                >
                  Source conversation
                </Button>
              ) : null}
            </div>

            <div className="section-title" style={{ marginTop: 0 }}>
              Overview
            </div>
            <KV
              label="Price"
              value={
                <span>
                  {formatINR(property.price_inr)} <span className="muted small">({formatPriceShort(property.price_inr)})</span>
                </span>
              }
            />
            <KV label="Price per sq ft" value={ppsf ? `₹${ppsf.toLocaleString("en-IN")}` : "—"} />
            <KV label="Deposit" value={formatINR(property.deposit_inr)} />
            <KV label="Maintenance" value={formatINR(property.maintenance_inr)} />
            <KV
              label="Negotiable"
              value={property.price_negotiable === null ? "—" : property.price_negotiable ? "Yes" : "No"}
            />
            {property.brokerage ? <KV label="Brokerage" value={property.brokerage} /> : null}
            {property.price_notes ? <KV label="Price notes" value={property.price_notes} /> : null}

            <div className="section-title">Configuration</div>
            <KV label="BHK" value={formatBhk(property.bhk)} />
            <KV label="Area" value={formatArea(property.area_sqft, property.area_input_value, property.area_input_unit)} />
            <KV label="Bathrooms / balconies" value={`${property.bathrooms ?? "—"} / ${property.balconies ?? "—"}`} />
            <KV
              label="Floor"
              value={
                property.floor_no === null && property.floor_text === null
                  ? "—"
                  : `${property.floor_text || property.floor_no}${property.total_floors ? ` of ${property.total_floors}` : ""}`
              }
            />
            <KV label="Furnishing" value={property.furnishing ? titleCase(property.furnishing) : "—"} />
            <KV label="Age" value={property.age_years !== null ? `${property.age_years} years` : "—"} />
            <KV label="Parking" value={property.parking || "—"} />
            <KV label="Facing" value={property.facing || "—"} />
            <KV label="Ownership" value={property.ownership_type ? titleCase(property.ownership_type) : "—"} />
            <KV label="Availability" value={property.availability ? titleCase(property.availability) : "—"} />
            {property.possession_date ? <KV label="Possession" value={formatDate(property.possession_date)} /> : null}

            <div className="section-title">Location</div>
            <KV label="City" value={property.city || "—"} />
            <KV label="Locality" value={property.locality || "—"} />
            <KV label="Pincode" value={property.pincode || "—"} />
            <KV label="Address" value={property.address || "—"} />
            <KV label="Landmark" value={property.landmark || "—"} />
            {latitude !== null && longitude !== null ? (
              <div style={{ marginTop: 6 }}>
                <a
                  className="btn btn-outline btn-sm"
                  href={`https://www.openstreetmap.org/?mlat=${latitude}&mlon=${longitude}#map=17/${latitude}/${longitude}`}
                  target="_blank"
                  rel="noreferrer"
                  style={{ textDecoration: "none" }}
                >
                  <MapPin size={13} /> Open map <ExternalLink size={11} />
                </a>
              </div>
            ) : null}

            <div className="section-title">Legal &amp; land</div>
            <KV label="RERA ID" value={property.rera_id || "—"} mono />
            <KV label="Survey number" value={property.survey_number || "—"} />
            <KV label="CTS number" value={property.cts_number || "—"} />
            <KV label="Khata number" value={property.khata_number || "—"} />
            <KV label="Land use" value={property.land_use || "—"} />
            <KV label="Title clear" value={property.title_clear === null ? "—" : property.title_clear ? "Yes" : "No"} />
            {property.legal_notes ? <KV label="Legal notes" value={property.legal_notes} /> : null}

            <div className="section-title">Amenities</div>
            {(property.amenities ?? []).length === 0 ? (
              <div className="small muted">No amenities recorded.</div>
            ) : (
              <div className="reason-list">
                {(property.amenities ?? []).map((amenity) => (
                  <span key={amenity} className="reason-tag">
                    {amenity}
                  </span>
                ))}
              </div>
            )}

            <div className="section-title">Description</div>
            <div className="small" style={{ whiteSpace: "pre-wrap" }}>
              {property.description || <span className="muted">No description provided.</span>}
            </div>

            <div className="section-title">Photos</div>
            {photoItems.length === 0 && documentMedia.length === 0 ? (
              <div className="small muted">No photos or documents uploaded yet.</div>
            ) : (
              <>
                {photoItems.length > 0 ? (
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gap: 8 }}>
                    {photoItems.map((photo) => (
                      <a key={photo.url} href={photo.url} target="_blank" rel="noreferrer" title={photo.caption}>
                        <img
                          src={photo.url}
                          alt={photo.caption}
                          loading="lazy"
                          style={{ width: "100%", height: 110, objectFit: "cover", borderRadius: 8, display: "block" }}
                        />
                      </a>
                    ))}
                  </div>
                ) : null}
                {documentMedia.length > 0 ? (
                  <div className="list-tight" style={{ marginTop: 8 }}>
                    {documentMedia.map((document) => (
                      <div key={document.id} className="list-row">
                        <a href={api.media.url(document.path)} target="_blank" rel="noreferrer" className="small">
                          {document.caption || document.mime_type || "Open document"}
                        </a>
                      </div>
                    ))}
                  </div>
                ) : null}
              </>
            )}

            <div className="section-title">Source &amp; AI</div>
            <KV label="Source channel" value={property.source_channel ? titleCase(property.source_channel) : "—"} />
            <KV label="Source contact" value={property.source_contact_name || "—"} />
            <KV
              label="Source message"
              value={property.source_message_id ? `#${property.source_message_id}` : "—"}
              mono
            />
            <KV
              label="AI confidence"
              value={
                confidence === null ? (
                  "—"
                ) : (
                  <span className="row" style={{ gap: 6, justifyContent: "flex-end" }}>
                    <span style={{ width: 64 }}>
                      <ProgressBar value={confidence} tone={qualityColor(confidence)} />
                    </span>
                    <span>{confidence}%</span>
                  </span>
                )
              }
            />
            <KV
              label="Quality score"
              value={
                property.quality_score === null ? (
                  "—"
                ) : (
                  <span className="row" style={{ gap: 6, justifyContent: "flex-end" }}>
                    <span style={{ width: 64 }}>
                      <ProgressBar value={property.quality_score} tone={qualityColor(property.quality_score)} />
                    </span>
                    <span>{Math.round(property.quality_score)}/100</span>
                  </span>
                )
              }
            />
            <KV label="Last seen" value={formatDateTime(property.last_seen_at)} />
            <KV label="Created" value={formatDateTime(property.created_at)} />

            <div className="section-title">Data issues</div>
            {(property.issues ?? []).length === 0 ? (
              <div className="small muted">No validation issues found.</div>
            ) : (
              <div
                className="card card-pad"
                style={{
                  borderColor: "color-mix(in srgb, var(--warn) 40%, var(--border))",
                  background: "var(--warn-soft)",
                }}
              >
                {(property.issues ?? []).map((issue, index) => (
                  <div key={`${issue}-${index}`} className="row" style={{ gap: 6, alignItems: "flex-start", padding: "3px 0" }}>
                    <AlertTriangle size={13} style={{ color: "var(--warn)", marginTop: 2, flex: "none" }} aria-hidden />
                    <span className="small">{issue}</span>
                  </div>
                ))}
              </div>
            )}

            <div className="row-between" style={{ marginTop: 18 }}>
              <div className="section-title" style={{ margin: 0 }}>
                Duplicate candidates
              </div>
              {(property.duplicate_candidates?.length ?? 0) > 0 ? (
                <Button
                  variant="outline"
                  size="sm"
                  icon={<GitMerge size={13} />}
                  onClick={() => onRequestMerge(property)}
                >
                  Merge
                </Button>
              ) : null}
            </div>
            {(property.duplicate_candidates?.length ?? 0) === 0 ? (
              <div className="small muted" style={{ marginTop: 6 }}>
                No duplicate candidates found for this property.
              </div>
            ) : (
              <div className="list-tight" style={{ marginTop: 6 }}>
                {(property.duplicate_candidates ?? []).map((candidate) => (
                  <div key={candidate.id} className="list-row">
                    <div style={{ minWidth: 0, flex: 1 }}>
                      <Link to={`/properties?property=${candidate.id}`} className="small strong truncate" style={{ display: "block" }}>
                        {propertyTitle(candidate)}
                      </Link>
                      <div className="xs muted">
                        {candidate.code || `#${candidate.id}`} · {transactionLabel(candidate.transaction_type)} ·{" "}
                        {candidate.locality || "—"} · {formatPriceShort(candidate.price_inr)}
                      </div>
                    </div>
                    <Badge tone="amber">Duplicate</Badge>
                  </div>
                ))}
              </div>
            )}

            <div className="row-between" style={{ marginTop: 18 }}>
              <div className="section-title" style={{ margin: 0 }}>
                Matches
              </div>
              <Button
                variant="ghost"
                size="sm"
                icon={<RefreshCw size={13} />}
                onClick={matches.reload}
                loading={matches.loading}
              >
                Refresh
              </Button>
            </div>
            {matches.loading && matchRows.length === 0 ? (
              <LoadingBlock label="Loading matches…" />
            ) : matches.error ? (
              <ErrorState message={matches.error} onRetry={matches.reload} />
            ) : matchRows.length === 0 ? (
              <EmptyState
                title="No matches yet"
                description="Matches appear once buyer requirements are in the system and scoring runs."
              />
            ) : (
              <div className="list-tight">
                {matchRows.map((match, index) => (
                  <MatchRow key={match.id ?? `${match.requirementId}-${index}`} match={match} />
                ))}
              </div>
            )}

            <div className="row" style={{ justifyContent: "flex-end", marginTop: 18 }}>
              <Button variant="outline" onClick={onClose}>
                Close
              </Button>
            </div>
          </>
        ) : null}
      </Drawer>
    </>
  );
}
