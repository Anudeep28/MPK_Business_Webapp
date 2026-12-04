/** Settings → Localities tab (Pune gazetteer management). */
import { useMemo, useState } from "react";
import { Check, MapPin, Pencil, Plus, Trash2 } from "lucide-react";
import { api } from "../../lib/api";
import type { Locality } from "../../lib/types";
import { formatCompactNumber } from "../../lib/format";
import { Badge, Button, Card, CardHeader, EmptyState, ErrorState, LoadingBlock, Modal, SearchInput, useToast } from "../ui";
import { useAsync } from "../../lib/hooks";
import { errorMessage } from "./helpers";
import { TextField } from "./FormControls";

type LocalityForm = {
  name: string;
  city: string;
  aliases: string;
  pincode: string;
  zone: string;
  ppsf_min: string;
  ppsf_max: string;
};

const EMPTY_FORM: LocalityForm = {
  name: "",
  city: "Pune",
  aliases: "",
  pincode: "",
  zone: "",
  ppsf_min: "",
  ppsf_max: "",
};

function formFrom(locality: Locality): LocalityForm {
  return {
    name: locality.name,
    city: locality.city,
    aliases: locality.aliases.join(", "),
    pincode: locality.pincode ?? "",
    zone: locality.zone ?? "",
    ppsf_min: locality.ppsf_min === null ? "" : String(locality.ppsf_min),
    ppsf_max: locality.ppsf_max === null ? "" : String(locality.ppsf_max),
  };
}

function optionalNumber(raw: string): number | null {
  const text = raw.trim();
  if (!text) return null;
  const parsed = Number(text);
  return Number.isFinite(parsed) ? parsed : null;
}

function ppsfBand(locality: Locality): string {
  if (locality.ppsf_min === null && locality.ppsf_max === null) return "—";
  if (locality.ppsf_min !== null && locality.ppsf_max !== null) {
    return `${formatCompactNumber(locality.ppsf_min)} – ${formatCompactNumber(locality.ppsf_max)}`;
  }
  if (locality.ppsf_min !== null) return `from ${formatCompactNumber(locality.ppsf_min)}`;
  return `up to ${formatCompactNumber(locality.ppsf_max)}`;
}

export default function SettingsLocalitiesTab() {
  const toast = useToast();
  const localities = useAsync(() => api.settings.localities(), []);
  const [search, setSearch] = useState("");
  const [formOpen, setFormOpen] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [form, setForm] = useState<LocalityForm>(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<Locality | null>(null);
  const [deleting, setDeleting] = useState(false);

  const list = localities.data ?? [];
  const query = search.trim().toLowerCase();
  const filtered = useMemo(() => {
    if (!query) return list;
    return list.filter((locality) => {
      const haystack = [locality.name, locality.zone ?? "", locality.pincode ?? "", locality.city, ...locality.aliases]
        .join(" ")
        .toLowerCase();
      return haystack.includes(query);
    });
  }, [list, query]);

  const setField = (key: keyof LocalityForm, value: string) => {
    setForm((current) => ({ ...current, [key]: value }));
  };

  const openAdd = () => {
    setEditingId(null);
    setForm(EMPTY_FORM);
    setFormOpen(true);
  };

  const openEdit = (locality: Locality) => {
    setEditingId(locality.id);
    setForm(formFrom(locality));
    setFormOpen(true);
  };

  const saveLocality = async () => {
    const name = form.name.trim();
    if (!name) {
      toast.error("Locality name is required");
      return;
    }
    if (form.ppsf_min.trim() && !Number.isFinite(Number(form.ppsf_min))) {
      toast.error("Minimum price / sq ft must be a number");
      return;
    }
    if (form.ppsf_max.trim() && !Number.isFinite(Number(form.ppsf_max))) {
      toast.error("Maximum price / sq ft must be a number");
      return;
    }
    const ppsfMin = optionalNumber(form.ppsf_min);
    const ppsfMax = optionalNumber(form.ppsf_max);
    if (ppsfMin !== null && ppsfMax !== null && ppsfMin > ppsfMax) {
      toast.error("Minimum price / sq ft cannot be greater than the maximum");
      return;
    }

    const aliases = form.aliases
      .split(",")
      .map((alias) => alias.trim())
      .filter(Boolean);
    const payload = {
      aliases,
      pincode: form.pincode.trim() || null,
      zone: form.zone.trim() || null,
      ppsf_min: ppsfMin,
      ppsf_max: ppsfMax,
    };

    setSaving(true);
    try {
      if (editingId === null) {
        await api.settings.createLocality({
          name,
          city: form.city.trim() || "Pune",
          ...payload,
        });
        toast.success(`Added ${name}`);
      } else {
        await api.settings.updateLocality(editingId, payload);
        toast.success(`Updated ${name}`);
      }
      setFormOpen(false);
      localities.reload();
    } catch (error) {
      toast.error(errorMessage(error, "Could not save the locality"));
    } finally {
      setSaving(false);
    }
  };

  const deactivate = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      // The endpoint returns the LocalityRead (deactivated or removed); the
      // shared client types it as OkResponse, so don't rely on `.message`.
      await api.settings.removeLocality(deleteTarget.id);
      toast.success(`${deleteTarget.name} removed from active localities`);
      setDeleteTarget(null);
      localities.reload();
    } catch (error) {
      toast.error(errorMessage(error, "Could not deactivate the locality"));
    } finally {
      setDeleting(false);
    }
  };

  const reactivate = async (locality: Locality) => {
    try {
      await api.settings.updateLocality(locality.id, { is_active: true });
      toast.success(`${locality.name} reactivated`);
      localities.reload();
    } catch (error) {
      toast.error(errorMessage(error, "Could not reactivate the locality"));
    }
  };

  return (
    <>
      <Card>
        <CardHeader
          title="Localities"
          sub="The Pune gazetteer used to normalise locality names and benchmark prices."
          actions={
            <Button variant="primary" size="sm" icon={<Plus size={14} />} onClick={openAdd}>
              Add locality
            </Button>
          }
        />
        <div className="card-body" style={{ display: "grid", gap: 14 }}>
          <div className="toolbar" style={{ marginBottom: 0 }}>
            <div className="search">
              <SearchInput value={search} onChange={setSearch} placeholder="Search by name, zone, pincode or alias…" />
            </div>
            <span className="small muted">
              {filtered.length} of {list.length}
            </span>
          </div>

          {localities.loading && !localities.data ? (
            <LoadingBlock label="Loading localities…" />
          ) : localities.error ? (
            <ErrorState message={localities.error} onRetry={localities.reload} />
          ) : filtered.length === 0 ? (
            <EmptyState
              icon={MapPin}
              title={query ? "No localities match your search" : "No localities yet"}
              description={
                query
                  ? "Try a different name, zone, pincode or alias."
                  : "Add the localities you work in so incoming messages can be normalised automatically."
              }
              action={
                query ? (
                  <Button variant="outline" size="sm" onClick={() => setSearch("")}>
                    Clear search
                  </Button>
                ) : (
                  <Button variant="primary" size="sm" onClick={openAdd}>
                    Add the first locality
                  </Button>
                )
              }
            />
          ) : (
            <div className="table-wrap">
              <table className="data">
                <thead>
                  <tr>
                    <th>Locality</th>
                    <th>Zone</th>
                    <th>Pincode</th>
                    <th>₹ / sq ft band</th>
                    <th>Active</th>
                    <th style={{ textAlign: "right" }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((locality) => (
                    <tr key={locality.id}>
                      <td>
                        <div className="cell-main">{locality.name}</div>
                        <div className="cell-sub">
                          {locality.city}
                          {locality.aliases.length ? ` · ${locality.aliases.length} alias${locality.aliases.length === 1 ? "" : "es"}` : ""}
                        </div>
                      </td>
                      <td className="small">{locality.zone || "—"}</td>
                      <td className="small mono">{locality.pincode || "—"}</td>
                      <td className="small num">{ppsfBand(locality)}</td>
                      <td>
                        <Badge tone={locality.is_active ? "green" : "muted"} dot>
                          {locality.is_active ? "Active" : "Inactive"}
                        </Badge>
                      </td>
                      <td>
                        <div className="row" style={{ justifyContent: "flex-end", gap: 2 }}>
                          <Button
                            variant="ghost"
                            size="sm"
                            iconOnly
                            icon={<Pencil size={13} />}
                            onClick={() => openEdit(locality)}
                            aria-label={`Edit ${locality.name}`}
                            title="Edit locality"
                          />
                          {locality.is_active ? (
                            <Button
                              variant="ghost"
                              size="sm"
                              iconOnly
                              icon={<Trash2 size={13} />}
                              onClick={() => setDeleteTarget(locality)}
                              aria-label={`Deactivate ${locality.name}`}
                              title="Deactivate locality"
                            />
                          ) : (
                            <Button
                              variant="ghost"
                              size="sm"
                              iconOnly
                              icon={<Check size={13} />}
                              onClick={() => void reactivate(locality)}
                              aria-label={`Reactivate ${locality.name}`}
                              title="Reactivate locality"
                            />
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="row" style={{ gap: 8, alignItems: "flex-start" }}>
            <MapPin size={15} style={{ color: "var(--muted)", flex: "none", marginTop: 2 }} />
            <span className="xs muted">
              These localities drive locality normalisation (e.g. “kothrud gaon” → Kothrud) and price sanity checks.
              Deactivating a locality keeps existing properties but stops it being used for new normalisation.
            </span>
          </div>
        </div>
      </Card>

      <Modal
        open={formOpen}
        onClose={() => setFormOpen(false)}
        title={editingId === null ? "Add locality" : "Edit locality"}
        sub={
          editingId === null
            ? "Add aliases the way customers write them in WhatsApp."
            : "Name and city are fixed after creation; you can update aliases and the price band."
        }
        footer={
          <>
            <Button variant="ghost" onClick={() => setFormOpen(false)} disabled={saving}>
              Cancel
            </Button>
            <Button variant="primary" onClick={() => void saveLocality()} loading={saving} disabled={saving}>
              {editingId === null ? "Add locality" : "Save changes"}
            </Button>
          </>
        }
      >
        <div className="form-grid">
          <TextField
            label="Name"
            required
            value={form.name}
            onChange={(value) => setField("name", value)}
            placeholder="e.g. Kothrud"
            disabled={editingId !== null}
          />
          <TextField
            label="City"
            value={form.city}
            onChange={(value) => setField("city", value)}
            placeholder="Pune"
            disabled={editingId !== null}
          />
          <TextField
            label="Pincode"
            value={form.pincode}
            onChange={(value) => setField("pincode", value)}
            placeholder="411038"
          />
          <TextField
            label="Zone"
            value={form.zone}
            onChange={(value) => setField("zone", value)}
            placeholder="e.g. West"
          />
          <TextField
            label="Min price / sq ft (₹)"
            value={form.ppsf_min}
            onChange={(value) => setField("ppsf_min", value)}
            placeholder="e.g. 7500"
          />
          <TextField
            label="Max price / sq ft (₹)"
            value={form.ppsf_max}
            onChange={(value) => setField("ppsf_max", value)}
            placeholder="e.g. 12500"
          />
          <div className="span-2">
            <TextField
              label="Aliases"
              value={form.aliases}
              onChange={(value) => setField("aliases", value)}
              placeholder="Kothrud Gaon, Kothrud Depot"
              hint="Comma separated. Include spellings customers actually use."
            />
          </div>
        </div>
      </Modal>

      <Modal
        open={deleteTarget !== null}
        onClose={() => setDeleteTarget(null)}
        title="Deactivate locality?"
        sub={deleteTarget?.name}
        footer={
          <>
            <Button variant="ghost" onClick={() => setDeleteTarget(null)} disabled={deleting}>
              Cancel
            </Button>
            <Button variant="danger" onClick={() => void deactivate()} loading={deleting} disabled={deleting}>
              Deactivate
            </Button>
          </>
        }
      >
        <p className="small">
          <strong>{deleteTarget?.name}</strong> will be removed from the locality list. If listings already reference
          it, it is deactivated instead and kept for history, so existing properties retain the name. Either way it
          will no longer be used for normalising new messages or price benchmarks.
        </p>
      </Modal>
    </>
  );
}
