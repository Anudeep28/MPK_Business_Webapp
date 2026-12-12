/** Contact details drawer for the Inbox (profile, linked records, owner note). */
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Building2, Phone, Save, Target } from "lucide-react";
import { api } from "../../lib/api";
import { formatDateTime, formatPriceShort, statusLabel, titleCase, toneFor } from "../../lib/format";
import type { ConversationDetail, ContactDetail } from "../../lib/types";
import { useAsync } from "../../lib/hooks";
import { Badge, Button, Divider, Drawer, ErrorState, KV, LoadingBlock, Textarea, useToast } from "../ui";
import { asNumber, errorMessage, languageLabel } from "./inbox-utils";

export function InboxContactDrawer({
  conversation,
  onClose,
  onConversationUpdated,
}: {
  conversation: ConversationDetail;
  onClose: () => void;
  onConversationUpdated: () => void;
}) {
  const toast = useToast();
  const contactId = conversation.contact?.id ?? conversation.contact_id;
  const profile = useAsync<ContactDetail | null>(
    () => (contactId ? api.contacts.get(contactId) : Promise.resolve(null)),
    [contactId],
  );
  const [note, setNote] = useState(conversation.owner_note || "");
  const [savingNote, setSavingNote] = useState(false);
  const [savingPersonal, setSavingPersonal] = useState(false);

  useEffect(() => {
    setNote(conversation.owner_note || "");
  }, [conversation.id]);

  const contact = profile.data?.contact ?? conversation.contact;
  const name = contact?.name || conversation.contact?.name || `Contact #${conversation.contact_id}`;
  const phone = contact?.phone_e164 || contact?.phone_raw || conversation.contact?.phone_raw || null;
  const roles = contact?.roles || conversation.contact?.roles || [];
  const languages = contact?.languages || [];
  const linkedProperties = conversation.linked_properties || [];
  const linkedRequirements = conversation.linked_requirements || [];
  const calls = profile.data?.calls || [];
  const personalTagNames = ["personal", "ignore", "friend", "family"];
  const tags = contact?.tags || [];
  const isPersonal = tags.some((tag) => personalTagNames.includes(String(tag).toLowerCase()));

  const saveNote = async () => {
    setSavingNote(true);
    try {
      await api.inbox.updateConversation(conversation.id, { owner_note: note });
      toast.success("Owner note saved");
      onConversationUpdated();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setSavingNote(false);
    }
  };

  const togglePersonal = async () => {
    if (!contactId) return;
    setSavingPersonal(true);
    try {
      const next = new Set(tags.map(String));
      if (isPersonal) {
        Array.from(next).forEach((tag) => {
          if (personalTagNames.includes(tag.toLowerCase())) next.delete(tag);
        });
      } else {
        next.add("personal");
      }
      await api.contacts.update(contactId, { tags: Array.from(next) });
      toast.success(
        isPersonal
          ? "AI processing restored for this contact"
          : "Marked as personal — no AI extraction or reply drafts",
      );
      profile.reload();
      onConversationUpdated();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setSavingPersonal(false);
    }
  };

  return (
    <Drawer open onClose={onClose} title={name} sub={phone || "No phone number on file"}>
      <section aria-label="Contact details" style={{ display: "grid", gap: 2 }}>
        <div className="row wrap" style={{ gap: 6, marginBottom: 10 }}>
          {roles.map((role) => (
            <Badge key={role} tone={role === "seller" || role === "landlord" ? "accent" : "blue"}>
              {titleCase(role)}
            </Badge>
          ))}
          {contact?.status ? <Badge tone={toneFor(contact.status) || "muted"}>{statusLabel(contact.status)}</Badge> : null}
          {languages.length > 0 ? (
            <span className="xs muted">Speaks {languages.map((code) => languageLabel(code) || code).join(", ")}</span>
          ) : null}
        </div>
        <KV label="Phone" value={phone || "—"} mono />
        <KV label="Company" value={contact?.company || "—"} />
        <KV label="Email" value={contact?.email || "—"} />
        <KV label="Quality score" value={contact?.quality_score !== null && contact?.quality_score !== undefined ? `${contact.quality_score}/100` : "—"} />
        <KV label="First seen" value={formatDateTime(contact?.first_seen_at)} />
        <KV label="Last seen" value={formatDateTime(contact?.last_seen_at)} />
        {contact?.tags && contact.tags.length > 0 ? <KV label="Tags" value={contact.tags.join(", ")} /> : null}
        {contact?.notes ? <KV label="Contact notes" value={contact.notes} /> : null}
        <div
          className="mt-4"
          style={{
            padding: "10px 12px",
            borderRadius: "var(--radius-sm)",
            background: "var(--surface-2)",
            border: "1px solid var(--border)",
          }}
        >
          <div className="row-between wrap" style={{ gap: 10 }}>
            <div style={{ minWidth: 0 }}>
              <div className="strong small">{isPersonal ? "Personal contact" : "Personal contact?"}</div>
              <div className="hint">
                {isPersonal
                  ? "Messages are stored for history, but the AI never reads or drafts replies for this contact."
                  : "Use for friends/family on the business number — stops AI extraction and reply drafts for this contact."}
              </div>
            </div>
            <Button
              size="sm"
              variant={isPersonal ? "outline" : "danger"}
              loading={savingPersonal}
              onClick={togglePersonal}
              disabled={!contactId}
            >
              {isPersonal ? "Restore AI processing" : "Mark as personal"}
            </Button>
          </div>
        </div>
      </section>

      <Divider />

      <section aria-label="Owner note">
        <div className="section-title" style={{ marginTop: 0 }}>
          Owner note
        </div>
        <Textarea
          value={note}
          onChange={(event) => setNote(event.target.value)}
          rows={3}
          placeholder="Private note about this lead, follow-ups, price hints…"
          aria-label="Conversation owner note"
        />
        <div className="row" style={{ justifyContent: "flex-end", marginTop: 8 }}>
          <Button
            variant="primary"
            size="sm"
            icon={<Save size={13} />}
            onClick={() => void saveNote()}
            loading={savingNote}
            disabled={note === (conversation.owner_note || "")}
          >
            Save note
          </Button>
        </div>
      </section>

      <Divider />

      <section aria-label="Linked properties">
        <div className="section-title" style={{ marginTop: 0 }}>
          <span className="row" style={{ gap: 6 }}>
            <Building2 size={14} aria-hidden /> Linked properties
          </span>
        </div>
        {linkedProperties.length === 0 ? (
          <div className="small muted">No properties linked to this contact yet.</div>
        ) : (
          <div className="list-tight">
            {linkedProperties.map((property) => (
              <div key={property.id} className="list-row">
                <div style={{ minWidth: 0, flex: 1 }}>
                  <Link to={`/properties?property=${property.id}`} className="small strong truncate" style={{ display: "block" }}>
                    {property.title || property.code || `Property #${property.id}`}
                  </Link>
                  <div className="xs muted">
                    {property.code ? `${property.code} · ` : ""}
                    {formatPriceShort(property.price_inr)}
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <section aria-label="Linked requirements">
        <div className="section-title">
          <span className="row" style={{ gap: 6 }}>
            <Target size={14} aria-hidden /> Linked requirements
          </span>
        </div>
        {linkedRequirements.length === 0 ? (
          <div className="small muted">No requirements linked to this contact yet.</div>
        ) : (
          <div className="list-tight">
            {linkedRequirements.map((requirement) => {
              const raw = requirement as unknown as Record<string, unknown>;
              const budgetMax = asNumber(raw.budget_max_inr) ?? asNumber(raw.budget_max);
              return (
                <div key={requirement.id} className="list-row">
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <Link
                      to={`/requirements?requirement=${requirement.id}`}
                      className="small strong truncate"
                      style={{ display: "block" }}
                    >
                      {titleCase(requirement.intent)} · {requirement.localities?.join(", ") || "Any locality"}
                    </Link>
                    <div className="xs muted">
                      {requirement.id ? `Requirement #${requirement.id}` : ""} · {budgetMax ? `≤ ${formatPriceShort(budgetMax)}` : "Budget not set"}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      <Divider />

      <section aria-label="Recent calls">
        <div className="section-title" style={{ marginTop: 0 }}>
          <span className="row" style={{ gap: 6 }}>
            <Phone size={14} aria-hidden /> Recent calls
          </span>
        </div>
        {profile.loading && !profile.data ? (
          <LoadingBlock label="Loading contact profile…" />
        ) : profile.error ? (
          <ErrorState message={profile.error} onRetry={profile.reload} />
        ) : calls.length === 0 ? (
          <div className="small muted">No calls on record for this contact.</div>
        ) : (
          <div className="list-tight">
            {calls.slice(0, 5).map((call) => (
              <div key={call.id} className="list-row">
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div className="row" style={{ gap: 6 }}>
                    <span className="small strong">{titleCase(call.direction)} call</span>
                    {call.outcome ? <Badge tone={toneFor(call.outcome) || "muted"}>{statusLabel(call.outcome)}</Badge> : null}
                  </div>
                  <div className="xs muted">
                    {formatDateTime(call.started_at)}
                    {call.duration_sec ? ` · ${call.duration_sec}s` : ""}
                  </div>
                  {call.summary ? <div className="small clamp-2" style={{ marginTop: 2 }}>{call.summary}</div> : null}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <div className="row" style={{ justifyContent: "flex-end", marginTop: 18 }}>
        <Button variant="outline" onClick={onClose}>
          Close
        </Button>
      </div>
    </Drawer>
  );
}
