/** Property photo gallery: upload, cover, captions, remove and "Add from Inbox". */
import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  Camera,
  Check,
  ExternalLink,
  FileText,
  Image as ImageIcon,
  ImagePlus,
  MessageSquare,
  Star,
  Trash2,
  Upload,
} from "lucide-react";
import { api } from "../../../lib/api";
import { useAsync } from "../../../lib/hooks";
import { formatDateTime, relativeTime } from "../../../lib/format";
import type { PropertyDetail, PropertyMedia } from "../../../lib/types";
import { Badge, Button, EmptyState, ErrorState, LoadingBlock, Modal, useToast } from "../../ui";
import { errorMessage, formatBytes } from "../../ui-core/helpers";

/* ------------------------------------------------------------------ helpers */

export function isPropertyPhoto(item: PropertyMedia): boolean {
  return item.kind === "photo" || (item.mime_type || "").startsWith("image/");
}

export function propertyPhotoSrc(item: PropertyMedia): string {
  return item.url || api.media.url(item.path);
}

export function mediaSourceLabel(item: PropertyMedia): string {
  switch ((item.source || "").toLowerCase()) {
    case "manual":
      return "Uploaded";
    case "meta":
    case "whatsapp":
      return item.auto_attached ? "Auto-added from WhatsApp" : "Saved from WhatsApp";
    case "simulator":
      return item.auto_attached ? "Auto-added from Test console" : "Saved from Test console";
    case "twilio":
      return item.auto_attached ? "Auto-added from Twilio" : "Saved from Twilio";
    default:
      return item.auto_attached ? "Auto-added from Inbox" : "Saved from Inbox";
  }
}

function SourceLine({ item }: { item: PropertyMedia }) {
  return (
    <span className="xs muted">
      {mediaSourceLabel(item)}
      {item.source_contact_name ? ` · ${item.source_contact_name}` : ""}
      {item.created_at ? ` · ${relativeTime(item.created_at)}` : ""}
    </span>
  );
}

/* ---------------------------------------------------------- photo lightbox */

function MediaViewerModal({
  property,
  media,
  onClose,
  onChanged,
}: {
  property: PropertyDetail;
  media: PropertyMedia;
  onClose: () => void;
  onChanged: () => void;
}) {
  const toast = useToast();
  const photo = isPropertyPhoto(media);
  const src = propertyPhotoSrc(media);
  const [caption, setCaption] = useState(media.caption || "");
  const [busy, setBusy] = useState<"caption" | "cover" | "delete" | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const dirty = (caption.trim() || null) !== (media.caption || null);

  const saveCaption = async () => {
    setBusy("caption");
    try {
      await api.properties.updateMedia(property.id, media.id, { caption: caption.trim() || null });
      toast.success("Caption saved");
      onChanged();
      onClose();
    } catch (error) {
      toast.error(errorMessage(error, "Could not save the caption"));
    } finally {
      setBusy(null);
    }
  };

  const makeCover = async () => {
    setBusy("cover");
    try {
      await api.properties.updateMedia(property.id, media.id, { is_cover: true });
      toast.success("Cover photo updated");
      onChanged();
      onClose();
    } catch (error) {
      toast.error(errorMessage(error, "Could not set the cover photo"));
    } finally {
      setBusy(null);
    }
  };

  const remove = async () => {
    if (!confirmDelete) {
      setConfirmDelete(true);
      return;
    }
    setBusy("delete");
    try {
      const result = await api.properties.deleteMedia(property.id, media.id);
      toast.success(result.message || "Removed from property");
      onChanged();
      onClose();
    } catch (error) {
      toast.error(errorMessage(error, "Could not remove this item"));
      setBusy(null);
      setConfirmDelete(false);
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      wide
      title={media.caption || media.original_name || (photo ? "Property photo" : "Property document")}
      sub={
        <span className="row wrap" style={{ gap: 6 }}>
          <span>{mediaSourceLabel(media)}</span>
          {media.is_cover && photo ? <Badge tone="green">Cover photo</Badge> : null}
        </span>
      }
      footer={
        <>
          <Button
            variant={confirmDelete ? "danger" : "outline"}
            size="sm"
            icon={<Trash2 size={13} />}
            loading={busy === "delete"}
            onClick={() => void remove()}
            style={{ marginRight: "auto" }}
          >
            {confirmDelete ? "Confirm remove" : "Remove from property"}
          </Button>
          {media.conversation_id ? (
            <Link
              to={`/inbox/${media.conversation_id}`}
              className="btn btn-ghost btn-sm"
              onClick={onClose}
              style={{ textDecoration: "none" }}
            >
              <MessageSquare size={13} /> Open conversation
            </Link>
          ) : null}
          <Button variant="outline" size="sm" onClick={onClose} disabled={busy !== null}>
            Close
          </Button>
          {photo && !media.is_cover ? (
            <Button
              variant="outline"
              size="sm"
              icon={<Star size={13} />}
              loading={busy === "cover"}
              onClick={() => void makeCover()}
              disabled={busy !== null}
            >
              Set as cover
            </Button>
          ) : null}
          <Button
            variant="primary"
            size="sm"
            icon={<Check size={13} />}
            loading={busy === "caption"}
            disabled={!dirty || busy !== null}
            onClick={() => void saveCaption()}
          >
            Save caption
          </Button>
        </>
      }
    >
      {photo ? (
        <div style={{ textAlign: "center", marginBottom: 14 }}>
          <img
            src={src}
            alt={media.caption || media.original_name || "Property photo"}
            style={{
              maxWidth: "100%",
              maxHeight: "52vh",
              borderRadius: 12,
              objectFit: "contain",
              background: "var(--surface-2)",
              boxShadow: "var(--shadow-sm)",
            }}
          />
        </div>
      ) : (
        <div
          className="row"
          style={{
            gap: 12,
            padding: 16,
            borderRadius: 12,
            border: "1px solid var(--border)",
            background: "var(--surface-2)",
            marginBottom: 14,
          }}
        >
          <FileText size={30} style={{ color: "var(--brand)", flex: "none" }} />
          <div style={{ minWidth: 0 }}>
            <div className="strong">{media.original_name || "Document"}</div>
            <div className="xs muted">
              {media.mime_type || "Document"}
              {media.size_bytes ? ` · ${formatBytes(media.size_bytes)}` : ""}
            </div>
            <a
              href={src}
              target="_blank"
              rel="noreferrer"
              className="btn btn-outline btn-sm"
              style={{ marginTop: 8, textDecoration: "none" }}
            >
              <ExternalLink size={12} /> Open document
            </a>
          </div>
        </div>
      )}

      <label className="field">
        <span className="field-label">Caption / note</span>
        <input
          className="input"
          type="text"
          value={caption}
          maxLength={300}
          placeholder="e.g. Living room · east facing · 3rd floor view"
          onChange={(event) => setCaption(event.target.value)}
        />
        <span className="hint">
          {caption.length}/300 · shown on the gallery tile and saved with the photo.
        </span>
      </label>
      <div className="small muted" style={{ marginTop: 8 }}>
        {media.source_contact_id ? (
          <>
            Source: {media.source_contact_name || "contact"} ·{" "}
          </>
        ) : null}
        {media.created_at ? formatDateTime(media.created_at) : "—"}
        {media.auto_attached
          ? " · added automatically from the conversation; remove or replace it any time."
          : ""}
      </div>
      {confirmDelete ? (
        <div className="hint" style={{ marginTop: 8, color: "var(--danger)" }}>
          Click again to remove this {photo ? "photo" : "document"} from the property. The original
          WhatsApp message in the Inbox is not deleted.
        </div>
      ) : null}
    </Modal>
  );
}

/* ------------------------------------------------------- Add from Inbox modal */

function InboxMediaPickerModal({
  property,
  onClose,
  onAttached,
}: {
  property: PropertyDetail;
  onClose: () => void;
  onAttached: () => void;
}) {
  const toast = useToast();
  const items = useAsync(() => api.media.inbox({ limit: 80 }), []);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [attaching, setAttaching] = useState(false);

  const toggle = (messageId: number) => {
    setSelected((previous) => {
      const next = new Set(previous);
      if (next.has(messageId)) next.delete(messageId);
      else next.add(messageId);
      return next;
    });
  };

  const attachSelected = async () => {
    if (selected.size === 0) return;
    setAttaching(true);
    try {
      const result = await api.properties.attachMessages(property.id, Array.from(selected));
      if (result.added.length > 0) {
        toast.success(
          `${result.added.length} attachment${result.added.length === 1 ? "" : "s"} added to ${
            property.code || "the property"
          }`,
        );
      }
      if (result.duplicates.length > 0) {
        toast.info(
          `${result.duplicates.length} already on this property — linked, not duplicated.`,
        );
      }
      if (result.errors.length > 0) {
        toast.error(result.errors.map((item) => item.message).join(" · "));
      }
      onAttached();
      if (result.errors.length === 0) onClose();
    } catch (error) {
      toast.error(errorMessage(error, "Could not save the selected photos"));
    } finally {
      setAttaching(false);
    }
  };

  return (
    <Modal
      open
      onClose={attaching ? () => undefined : onClose}
      wide
      title="Add photos from the Inbox"
      sub={
        <span>
          Photos and PDFs sent by buyers, sellers and brokers that are not on a property yet.
          Auto-linked photos are already in this gallery.
        </span>
      }
      footer={
        <>
          <span className="small muted" style={{ marginRight: "auto" }}>
            {selected.size > 0 ? `${selected.size} selected` : "Select one or more attachments"}
          </span>
          <Button variant="outline" size="sm" onClick={onClose} disabled={attaching}>
            Cancel
          </Button>
          <Button
            variant="primary"
            size="sm"
            icon={<ImagePlus size={13} />}
            disabled={selected.size === 0}
            loading={attaching}
            onClick={() => void attachSelected()}
          >
            Attach selected
          </Button>
        </>
      }
    >
      {items.loading && !items.data ? (
        <LoadingBlock label="Loading incoming photos…" />
      ) : items.error ? (
        <ErrorState message={items.error} onRetry={items.reload} />
      ) : (items.data ?? []).length === 0 ? (
        <EmptyState
          icon={Camera}
          title="No unassigned inbound photos"
          description="When a buyer, seller or broker sends a photo or PDF on WhatsApp, it is kept in the Inbox and appears here until you save it to a property. Photos that match a recent property offer are added automatically."
        />
      ) : (
        <div className="inbox-media-grid">
          {(items.data ?? []).map((item) => {
            const active = selected.has(item.message_id);
            const isImage = (item.media_mime || "").startsWith("image/") || item.kind === "image";
            return (
              <button
                key={item.message_id}
                type="button"
                className={`inbox-media-card ${active ? "selected" : ""}`}
                onClick={() => toggle(item.message_id)}
                aria-pressed={active}
                title={item.caption || item.media_original_name || "Inbound attachment"}
              >
                <div className="inbox-media-thumb">
                  {isImage ? (
                    <img src={item.media_url} alt={item.caption || "Inbound photo"} loading="lazy" />
                  ) : (
                    <FileText size={28} />
                  )}
                  <span className="inbox-media-check">{active ? <Check size={12} /> : null}</span>
                </div>
                <div className="inbox-media-meta">
                  <div className="xs strong truncate">{item.contact_name || "Unknown sender"}</div>
                  <div className="xs muted truncate">
                    {item.received_at ? formatDateTime(item.received_at) : "—"}
                  </div>
                  {item.caption ? <div className="xs muted inbox-media-caption">{item.caption}</div> : null}
                </div>
              </button>
            );
          })}
        </div>
      )}
    </Modal>
  );
}

/* ------------------------------------------------------------------ gallery */

export function PropertyPhotoManager({
  property,
  onChanged,
}: {
  property: PropertyDetail;
  onChanged: () => void;
}) {
  const toast = useToast();
  const fileInput = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [viewer, setViewer] = useState<PropertyMedia | null>(null);

  const media = property.media ?? [];
  const photos = media.filter(isPropertyPhoto);
  const documents = media.filter((item) => !isPropertyPhoto(item));
  const legacyPhotos = photos.length === 0 ? (property.photos ?? []).filter((item) => item.url) : [];
  const cover = photos.find((item) => item.is_cover) || photos[0] || null;
  const morePhotos = cover ? photos.filter((item) => item.id !== cover.id) : [];

  const onFilesPicked = async (files: FileList | null) => {
    const picked = Array.from(files ?? []).slice(0, 40);
    if (picked.length === 0) return;
    setUploading(true);
    try {
      const result = await api.properties.uploadMediaBulk(property.id, picked);
      if (result.added.length > 0 || result.duplicates.length > 0) {
        const parts: string[] = [];
        if (result.added.length) parts.push(`${result.added.length} added`);
        if (result.duplicates.length) parts.push(`${result.duplicates.length} already present`);
        toast.success(`Gallery updated: ${parts.join(", ")}`);
      }
      if (result.errors.length > 0) {
        toast.error(
          result.errors
            .slice(0, 2)
            .map((item) => `${item.filename || "file"}: ${item.message}`)
            .join(" · "),
        );
      }
      onChanged();
    } catch (error) {
      toast.error(errorMessage(error, "Could not upload the photos"));
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  };

  return (
    <section aria-label="Property photos">
      <div className="row-between wrap" style={{ gap: 8, marginBottom: 8 }}>
        <div className="row wrap" style={{ gap: 6 }}>
          <span className="strong small">Photos</span>
          <Badge tone="muted">{photos.length + legacyPhotos.length}</Badge>
          {documents.length > 0 ? <Badge tone="muted">{documents.length} document{documents.length === 1 ? "" : "s"}</Badge> : null}
        </div>
        <div className="row" style={{ gap: 6 }}>
          <input
            ref={fileInput}
            type="file"
            multiple
            accept="image/jpeg,image/png,image/webp,image/gif,application/pdf"
            style={{ display: "none" }}
            onChange={(event) => void onFilesPicked(event.target.files)}
          />
          <Button
            variant="outline"
            size="sm"
            icon={<Upload size={13} />}
            loading={uploading}
            onClick={() => fileInput.current?.click()}
            title="Upload photos or a PDF to this property"
          >
            Upload photos
          </Button>
          <Button
            variant="outline"
            size="sm"
            icon={<ImagePlus size={13} />}
            onClick={() => setPickerOpen(true)}
            title="Choose photos already received in the Inbox"
          >
            Add from Inbox
          </Button>
        </div>
      </div>

      {photos.length === 0 && legacyPhotos.length === 0 ? (
        <div className="photo-empty">
          <div className="photo-empty-icon">
            <Camera size={22} />
          </div>
          <div style={{ minWidth: 0 }}>
            <div className="strong small">No photos yet</div>
            <div className="hint">
              Upload photos from your device, or add photos sent by a seller, broker or buyer in
              the Inbox. JPG, PNG, WebP, GIF or a PDF brochure — up to {formatBytes(25 * 1024 * 1024)}{" "}
              each. Photos arriving around a new property offer are saved automatically.
            </div>
          </div>
        </div>
      ) : (
        <>
          {cover ? (
            <button
              type="button"
              className="photo-cover"
              onClick={() => setViewer(cover)}
              title="Open this photo"
              aria-label={`Open cover photo${cover.caption ? `: ${cover.caption}` : ""}`}
            >
              <img src={propertyPhotoSrc(cover)} alt={cover.caption || cover.original_name || "Cover photo"} />
              <span className="photo-cover-badge">
                <Star size={11} /> Cover
              </span>
              {cover.caption ? <span className="photo-cover-caption">{cover.caption}</span> : null}
            </button>
          ) : null}
          {morePhotos.length > 0 ? (
            <div className="photo-grid">
              {morePhotos.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className="photo-tile"
                  onClick={() => setViewer(item)}
                  title={item.caption || item.original_name || "Open photo"}
                  aria-label={`Open photo${item.caption ? `: ${item.caption}` : ""}`}
                >
                  <img src={propertyPhotoSrc(item)} alt={item.caption || item.original_name || "Property photo"} loading="lazy" />
                  {item.caption ? <span className="photo-tile-caption">{item.caption}</span> : null}
                </button>
              ))}
            </div>
          ) : null}
          {legacyPhotos.length > 0 ? (
            <>
              <div className="photo-grid" style={{ marginTop: 8 }}>
                {legacyPhotos.map((item, index) => (
                  <a
                    key={`${item.url}-${index}`}
                    className="photo-tile"
                    href={item.url}
                    target="_blank"
                    rel="noreferrer"
                    title={item.caption || "Legacy photo"}
                  >
                    <img src={item.url} alt={item.caption || "Property photo"} loading="lazy" />
                  </a>
                ))}
              </div>
              <div className="hint" style={{ marginTop: 6 }}>
                These photos came from an older upload and are read-only. Re-upload them to manage
                captions and covers.
              </div>
            </>
          ) : null}
          {cover ? (
            <div style={{ marginTop: 6 }}>
              <SourceLine item={cover} />
            </div>
          ) : null}
        </>
      )}

      {documents.length > 0 ? (
        <div style={{ marginTop: 12 }}>
          <div className="small strong" style={{ marginBottom: 4 }}>
            Documents
          </div>
          <div className="photo-docs">
            {documents.map((item) => (
              <div key={item.id} className="photo-doc-row">
                <FileText size={15} style={{ color: "var(--brand)", flex: "none" }} />
                <div style={{ minWidth: 0, flex: 1 }}>
                  <button
                    type="button"
                    className="photo-doc-name"
                    onClick={() => setViewer(item)}
                    title={item.caption || item.original_name || "Open document"}
                  >
                    {item.caption || item.original_name || "Document"}
                  </button>
                  <SourceLine item={item} />
                </div>
                <a href={propertyPhotoSrc(item)} target="_blank" rel="noreferrer" className="btn btn-ghost btn-sm" title="Open document">
                  <ExternalLink size={13} />
                </a>
              </div>
            ))}
          </div>
        </div>
      ) : null}

      {pickerOpen ? (
        <InboxMediaPickerModal
          property={property}
          onClose={() => setPickerOpen(false)}
          onAttached={onChanged}
        />
      ) : null}
      {viewer ? (
        <MediaViewerModal
          key={viewer.id}
          property={property}
          media={viewer}
          onClose={() => setViewer(null)}
          onChanged={onChanged}
        />
      ) : null}
    </section>
  );
}
