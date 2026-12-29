/** Properties — inventory management with URL-synced filters, drawer and create/edit. */
import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Building2, Download, Plus, RefreshCw, SearchX, X } from "lucide-react";
import { api } from "../lib/api";
import { useAsync, useDebouncedValue, useMediaQuery } from "../lib/hooks";
import { formatPriceShort, titleCase } from "../lib/format";
import type { Property, PropertyDetail, PropertyListItem } from "../lib/types";
import {
  Button,
  Card,
  EmptyState,
  ErrorState,
  Input,
  Modal,
  PageHeader,
  SearchInput,
  Select,
  Skeleton,
  Tabs,
  useToast,
} from "../components/ui";
import { errorMessage } from "../components/ui-inbox/inbox-utils";
import { PropertiesTable } from "../components/ui-inbox/properties/PropertiesTable";
import { MergeModal, PropertyDrawer } from "../components/ui-inbox/properties/PropertyDrawer";
import { PropertyFormModal } from "../components/ui-inbox/properties/PropertyFormModal";
import {
  DEFAULT_SORT,
  PAGE_SIZE,
  SORT_OPTIONS,
  exportParams,
  hasActiveFilters,
  listParams,
  parseFilters,
  priceSteps,
  propertyTypeLabel,
  transactionLabel,
  type PropertyFilters,
} from "../components/ui-inbox/properties/property-utils";

type FormState = { mode: "create" } | { mode: "edit"; property: PropertyDetail | PropertyListItem };

const FILTER_KEYS = ["q", "txn", "type", "status", "locality", "price_min", "price_max", "area_min", "sort", "page", "property"];

function ListSkeleton() {
  return (
    <Card className="card-pad" aria-hidden>
      {Array.from({ length: 8 }).map((_, index) => (
        <div key={index} className="row" style={{ gap: 14, padding: "10px 0" }}>
          <Skeleton height={12} width={`${30 + (index % 3) * 8}%`} />
          <Skeleton height={12} width={80} />
          <Skeleton height={12} width={110} />
          <Skeleton height={12} width={70} style={{ marginLeft: "auto" }} />
        </div>
      ))}
    </Card>
  );
}

function activeFilterChips(filters: PropertyFilters): string[] {
  const chips: string[] = [];
  if (filters.q.trim()) chips.push(`Search: ${filters.q.trim()}`);
  if (filters.transaction) chips.push(transactionLabel(filters.transaction));
  if (filters.property_type) chips.push(propertyTypeLabel(filters.property_type));
  if (filters.status) chips.push(titleCase(filters.status));
  if (filters.locality) chips.push(filters.locality);
  if (filters.min_price !== null) chips.push(`≥ ${formatPriceShort(filters.min_price)}`);
  if (filters.max_price !== null) chips.push(`≤ ${formatPriceShort(filters.max_price)}`);
  if (filters.min_area !== null) chips.push(`≥ ${filters.min_area} sq ft`);
  if (filters.sort !== DEFAULT_SORT) {
    chips.push(SORT_OPTIONS.find((option) => option.value === filters.sort)?.label || filters.sort);
  }
  return chips;
}

export default function PropertiesPage() {
  const toast = useToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const narrow = useMediaQuery("(max-width: 900px)");

  const [form, setForm] = useState<FormState | null>(null);
  const [archiveTarget, setArchiveTarget] = useState<PropertyDetail | PropertyListItem | null>(null);
  const [mergeTarget, setMergeTarget] = useState<PropertyDetail | null>(null);
  const [archiving, setArchiving] = useState(false);
  const [verifyingId, setVerifyingId] = useState<number | null>(null);
  const [drawerVersion, setDrawerVersion] = useState(0);

  const filters = useMemo(() => parseFilters(searchParams), [searchParams]);
  const debouncedSearch = useDebouncedValue(filters.q, 350);
  const apiFilters = useMemo<PropertyFilters>(() => ({ ...filters, q: debouncedSearch }), [filters, debouncedSearch]);
  const params = useMemo(() => listParams(apiFilters), [apiFilters]);
  const paramsKey = useMemo(() => JSON.stringify(params), [params]);

  const list = useAsync(() => api.properties.list(params), [paramsKey]);
  const options = useAsync(() => api.properties.options(), []);

  const propertyParam = searchParams.get("property");
  const parsedPropertyId = propertyParam ? Number(propertyParam) : Number.NaN;
  const openId = Number.isFinite(parsedPropertyId) && parsedPropertyId > 0 ? parsedPropertyId : null;

  const items = list.data?.items ?? [];
  const total = list.data?.total ?? 0;
  const pages = list.data?.pages ?? 0;
  const page = filters.page;
  const filtered = hasActiveFilters(filters);
  const chips = activeFilterChips(filters);
  const exportUrl = api.properties.exportUrl(exportParams(filters));

  const writeParams = useCallback(
    (updates: Record<string, string | number | null>, optionsArg?: { replace?: boolean; keepPage?: boolean }) => {
      setSearchParams(
        (previous) => {
          const next = new URLSearchParams(previous);
          for (const [key, value] of Object.entries(updates)) {
            if (value === null || value === undefined || value === "") next.delete(key);
            else next.set(key, String(value));
          }
          if (!optionsArg?.keepPage && !("page" in updates)) next.delete("page");
          return next;
        },
        { replace: optionsArg?.replace ?? false },
      );
    },
    [setSearchParams],
  );

  const clearFilters = useCallback(() => {
    setSearchParams((previous) => {
      const next = new URLSearchParams(previous);
      for (const key of FILTER_KEYS) {
        if (key !== "property") next.delete(key);
      }
      return next;
    });
  }, [setSearchParams]);

  const openProperty = useCallback(
    (id: number) => writeParams({ property: id }, { keepPage: true }),
    [writeParams],
  );
  const closeProperty = useCallback(
    () => writeParams({ property: null }, { keepPage: true }),
    [writeParams],
  );

  /* If the URL points past the last page (e.g. after filtering), fall back to page 1. */
  useEffect(() => {
    if (!list.data) return;
    const lastPage = Math.max(1, list.data.pages || 1);
    if (filters.page > lastPage) writeParams({ page: null }, { keepPage: true });
  }, [list.data, filters.page, writeParams]);

  const handleVerify = useCallback(
    async (item: PropertyDetail | PropertyListItem) => {
      setVerifyingId(item.id);
      try {
        await api.properties.verify(item.id, !item.verified);
        toast.success(item.verified ? "Property marked unverified" : "Property marked verified");
        list.reload();
      } catch (error) {
        toast.error(errorMessage(error));
      } finally {
        setVerifyingId(null);
      }
    },
    [list.reload, toast],
  );

  const confirmArchive = useCallback(async () => {
    if (!archiveTarget) return;
    setArchiving(true);
    try {
      await api.properties.remove(archiveTarget.id);
      toast.success("Property archived");
      if (openId === archiveTarget.id) closeProperty();
      setArchiveTarget(null);
      list.reload();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setArchiving(false);
    }
  }, [archiveTarget, closeProperty, list.reload, openId, toast]);

  const handleSaved = useCallback(
    (saved: Property) => {
      const wasCreate = form?.mode === "create";
      setForm(null);
      list.reload();
      if (wasCreate) {
        // Open the new property straight away so photos can be added from its gallery.
        writeParams({ property: saved.id }, { keepPage: true });
      } else if (openId === saved.id) {
        setDrawerVersion((value) => value + 1);
      }
    },
    [form, list.reload, openId, writeParams],
  );

  const handleMerged = useCallback(
    (masterId: number) => {
      setMergeTarget(null);
      list.reload();
      writeParams({ property: masterId }, { keepPage: true });
    },
    [list.reload, writeParams],
  );

  /* Modals sit below the drawer in the design system's stacking order, so close
     the drawer before opening edit/archive/merge from inside it. */
  const editFromDrawer = useCallback(
    (detail: PropertyDetail) => {
      closeProperty();
      setForm({ mode: "edit", property: detail });
    },
    [closeProperty],
  );
  const archiveFromDrawer = useCallback(
    (detail: PropertyDetail) => {
      closeProperty();
      setArchiveTarget(detail);
    },
    [closeProperty],
  );
  const mergeFromDrawer = useCallback(
    (detail: PropertyDetail) => {
      closeProperty();
      setMergeTarget(detail);
    },
    [closeProperty],
  );

  const subtitle = list.loading && !list.data
    ? "Loading inventory…"
    : `${total} ${total === 1 ? "property" : "properties"}${filters.status ? ` · ${titleCase(filters.status)}` : ""}${
        filters.transaction ? ` · ${transactionLabel(filters.transaction)}` : ""
      }${list.loading ? " · refreshing…" : ""}`;

  return (
    <div className="page">
      <PageHeader
        title="Properties"
        subtitle={subtitle}
        actions={
          <>
            <a
              className="btn btn-outline btn-sm"
              href={exportUrl}
              download
              title="Download the current filtered inventory as CSV"
              style={{ textDecoration: "none" }}
            >
              <Download size={14} /> Export CSV
            </a>
            <Button variant="outline" size="sm" icon={<RefreshCw size={14} />} onClick={list.reload} title="Refresh inventory">
              Refresh
            </Button>
            <Button variant="primary" size="sm" icon={<Plus size={14} />} onClick={() => setForm({ mode: "create" })}>
              Add property
            </Button>
          </>
        }
      />

      {options.error ? (
        <div className="row-between wrap mb-4">
          <span className="small" style={{ color: "var(--warn)" }}>
            Filter and form options could not load: {options.error}
          </span>
          <Button variant="outline" size="sm" onClick={options.reload}>
            Retry
          </Button>
        </div>
      ) : null}

      <div className="toolbar">
        <div className="search">
          <SearchInput
            value={filters.q}
            onChange={(value) => writeParams({ q: value || null }, { replace: true })}
            placeholder="Search title, code, locality, address…"
          />
        </div>
        <Tabs<"" | "sale" | "rent">
          items={[
            { value: "", label: "All" },
            { value: "sale", label: "Sale" },
            { value: "rent", label: "Rent" },
          ]}
          value={filters.transaction}
          onChange={(value) =>
            writeParams({ txn: value || null, price_min: null, price_max: null })
          }
        />
        <Select
          value={filters.property_type}
          onChange={(event) => writeParams({ type: event.target.value || null })}
          aria-label="Filter by property type"
          style={{ width: 160 }}
        >
          <option value="">All types</option>
          {(options.data?.property_types ?? []).map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
          {filters.property_type &&
          !(options.data?.property_types ?? []).some((option) => option.value === filters.property_type) ? (
            <option value={filters.property_type}>{propertyTypeLabel(filters.property_type)}</option>
          ) : null}
        </Select>
        <Select
          value={filters.status}
          onChange={(event) => writeParams({ status: event.target.value || null })}
          aria-label="Filter by status"
          style={{ width: 150 }}
        >
          <option value="">All statuses</option>
          {(options.data?.statuses ?? []).map((value) => (
            <option key={value} value={value}>
              {titleCase(value)}
            </option>
          ))}
          {filters.status && !(options.data?.statuses ?? []).includes(filters.status) ? (
            <option value={filters.status}>{titleCase(filters.status)}</option>
          ) : null}
        </Select>
        <Select
          value={filters.locality}
          onChange={(event) => writeParams({ locality: event.target.value || null })}
          aria-label="Filter by locality"
          style={{ width: 170 }}
        >
          <option value="">All localities</option>
          {(options.data?.localities ?? []).map((locality) => (
            <option key={locality} value={locality}>
              {locality}
            </option>
          ))}
          {filters.locality && !(options.data?.localities ?? []).includes(filters.locality) ? (
            <option value={filters.locality}>{filters.locality}</option>
          ) : null}
        </Select>
        <Select
          value={filters.min_price !== null ? String(filters.min_price) : ""}
          onChange={(event) => writeParams({ price_min: event.target.value || null })}
          aria-label="Minimum price"
          style={{ width: 140 }}
        >
          <option value="">Min price</option>
          {priceSteps(filters.transaction).map((step) => (
            <option key={step.value} value={step.value}>
              {step.label}
            </option>
          ))}
        </Select>
        <Select
          value={filters.max_price !== null ? String(filters.max_price) : ""}
          onChange={(event) => writeParams({ price_max: event.target.value || null })}
          aria-label="Maximum price"
          style={{ width: 140 }}
        >
          <option value="">Max price</option>
          {priceSteps(filters.transaction).map((step) => (
            <option key={step.value} value={step.value}>
              {step.label}
            </option>
          ))}
        </Select>
        <Input
          type="number"
          min={0}
          step={50}
          value={filters.min_area ?? ""}
          onChange={(event) => writeParams({ area_min: event.target.value || null }, { replace: true })}
          placeholder="Min area (sq ft)"
          aria-label="Minimum area in square feet"
          style={{ width: 150 }}
        />
        <Select
          value={filters.sort}
          onChange={(event) => writeParams({ sort: event.target.value === DEFAULT_SORT ? null : event.target.value })}
          aria-label="Sort properties"
          style={{ width: 180 }}
        >
          {SORT_OPTIONS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </Select>
        {filtered ? (
          <Button variant="ghost" size="sm" icon={<X size={14} />} onClick={clearFilters}>
            Clear filters
          </Button>
        ) : null}
      </div>

      {chips.length > 0 ? (
        <div className="reason-list mb-4">
          {chips.map((chip) => (
            <span key={chip} className="reason-tag">
              {chip}
            </span>
          ))}
        </div>
      ) : null}

      {list.loading && !list.data ? (
        <ListSkeleton />
      ) : list.error && items.length === 0 ? (
        <Card>
          <ErrorState message={list.error} onRetry={list.reload} />
        </Card>
      ) : items.length === 0 ? (
        <Card>
          {filtered ? (
            <EmptyState
              icon={SearchX}
              title="No properties match these filters"
              description="Try clearing a filter or widening the price and area range."
              action={
                <Button variant="outline" size="sm" onClick={clearFilters}>
                  Clear filters
                </Button>
              }
            />
          ) : (
            <EmptyState
              icon={Building2}
              title="No properties yet"
              description="Add your first listing, or let the WhatsApp pipeline create one automatically from an inbound message."
              action={
                <Button variant="primary" size="sm" icon={<Plus size={14} />} onClick={() => setForm({ mode: "create" })}>
                  Add property
                </Button>
              }
            />
          )}
        </Card>
      ) : (
        <>
          {list.error ? (
            <div className="row-between wrap mb-4">
              <span className="small" style={{ color: "var(--danger)" }}>
                Could not refresh the inventory: {list.error}
              </span>
              <Button variant="ghost" size="sm" onClick={list.reload}>
                Retry
              </Button>
            </div>
          ) : null}
          <PropertiesTable
            items={items}
            narrow={narrow}
            options={options.data}
            verifyingId={verifyingId}
            onOpen={openProperty}
            onEdit={(item) => setForm({ mode: "edit", property: item })}
            onVerify={(item) => void handleVerify(item)}
            onArchive={(item) => setArchiveTarget(item)}
          />
          {pages > 1 ? (
            <div className="row-between wrap" style={{ marginTop: 12 }}>
              <span className="small muted">
                Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, total)} of {total}
              </span>
              <div className="row" style={{ gap: 8 }}>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={page <= 1}
                  onClick={() => writeParams({ page: page - 1 > 1 ? page - 1 : null }, { keepPage: true })}
                >
                  Previous
                </Button>
                <span className="small">
                  Page {page} of {pages}
                </span>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={page >= pages}
                  onClick={() => writeParams({ page: page + 1 }, { keepPage: true })}
                >
                  Next
                </Button>
              </div>
            </div>
          ) : null}
        </>
      )}

      {form ? (
        <PropertyFormModal
          mode={form.mode}
          initial={form.mode === "edit" ? form.property : null}
          options={options.data}
          optionsLoading={options.loading}
          onClose={() => setForm(null)}
          onSaved={handleSaved}
        />
      ) : null}

      {openId !== null ? (
        <PropertyDrawer
          key={`${openId}:${drawerVersion}`}
          propertyId={openId}
          onClose={closeProperty}
          onEdit={editFromDrawer}
          onArchive={archiveFromDrawer}
          onRequestMerge={mergeFromDrawer}
          onChanged={list.reload}
        />
      ) : null}

      {mergeTarget ? (
        <MergeModal detail={mergeTarget} onClose={() => setMergeTarget(null)} onMerged={handleMerged} />
      ) : null}

      <Modal
        open={archiveTarget !== null}
        onClose={() => setArchiveTarget(null)}
        closeOnBackdrop={!archiving}
        title="Archive this property?"
        sub={archiveTarget ? (archiveTarget.title || archiveTarget.code || `Property #${archiveTarget.id}`) : undefined}
        footer={
          <>
            <Button variant="outline" onClick={() => setArchiveTarget(null)} disabled={archiving}>
              Cancel
            </Button>
            <Button variant="danger" onClick={() => void confirmArchive()} loading={archiving}>
              Archive property
            </Button>
          </>
        }
      >
        <p className="small">
          Archived properties are removed from the active inventory and the export. The record and its history stay in
          the database, so you can restore it later.
        </p>
      </Modal>
    </div>
  );
}
