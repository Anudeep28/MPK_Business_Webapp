/** Follow-up tasks — call back buyers, send documents, site visits. */
import { FormEvent, useMemo, useState } from "react";
import { CalendarClock, CheckCircle2, Circle, ListChecks, Plus, Trash2 } from "lucide-react";
import { api, ApiError } from "../lib/api";
import type { ContactListItem, Task } from "../lib/types";
import { dueLabel, formatDateTime } from "../lib/format";
import { useAsync } from "../lib/hooks";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorState,
  Field,
  Input,
  LoadingBlock,
  Modal,
  PageHeader,
  SearchInput,
  Select,
  Tabs,
  Textarea,
  useToast,
} from "../components/ui";

type StatusTab = "open" | "done" | "all";

export default function TasksPage() {
  const toast = useToast();
  const [tab, setTab] = useState<StatusTab>("open");
  const [search, setSearch] = useState("");
  const [createOpen, setCreateOpen] = useState(false);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [form, setForm] = useState({
    title: "",
    notes: "",
    due_at: "",
    priority: "medium",
    contact_id: "",
  });
  const [saving, setSaving] = useState(false);

  const tasks = useAsync(
    () => api.tasks.list({ status: tab === "all" ? undefined : tab, page_size: 100 }),
    [tab],
  );
  const contacts = useAsync(() => api.contacts.list({ page_size: 200 }), []);
  const contactOptions: ContactListItem[] = contacts.data?.items || [];

  const filtered = useMemo(() => {
    const items = tasks.data?.items || [];
    if (!search.trim()) return items;
    const needle = search.trim().toLowerCase();
    return items.filter((task) =>
      `${task.title} ${task.notes || ""} ${task.contact_name || ""}`.toLowerCase().includes(needle),
    );
  }, [tasks.data, search]);

  const openCount = tasks.data?.total || 0;
  const overdue = filtered.filter((task) => task.status === "open" && task.due_at && new Date(task.due_at) < new Date());

  async function toggleTask(task: Task) {
    setBusyId(task.id);
    try {
      await api.tasks.update(task.id, { status: task.status === "done" ? "open" : "done" });
      toast.success(task.status === "done" ? "Task reopened" : "Task completed");
      tasks.reload();
    } catch (error) {
      toast.error(error instanceof ApiError ? error.message : "Could not update the task");
    } finally {
      setBusyId(null);
    }
  }

  async function removeTask(task: Task) {
    if (!window.confirm(`Delete "${task.title}"?`)) return;
    setBusyId(task.id);
    try {
      await api.tasks.remove(task.id);
      toast.success("Task deleted");
      tasks.reload();
    } catch (error) {
      toast.error(error instanceof ApiError ? error.message : "Could not delete the task");
    } finally {
      setBusyId(null);
    }
  }

  async function createTask(event: FormEvent) {
    event.preventDefault();
    if (!form.title.trim()) {
      toast.error("Give the follow-up a title.");
      return;
    }
    setSaving(true);
    try {
      await api.tasks.create({
        title: form.title.trim(),
        notes: form.notes.trim() || null,
        due_at: form.due_at ? new Date(form.due_at).toISOString() : null,
        priority: form.priority,
        contact_id: form.contact_id ? Number(form.contact_id) : null,
      });
      toast.success("Follow-up added");
      setCreateOpen(false);
      setForm({ title: "", notes: "", due_at: "", priority: "medium", contact_id: "" });
      tasks.reload();
    } catch (error) {
      toast.error(error instanceof ApiError ? error.message : "Could not create the task");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="page">
      <PageHeader
        title="Follow-ups"
        subtitle="Small commitments that move deals: call back a buyer, send photos, confirm documents, schedule a site visit."
        actions={
          <Button variant="primary" icon={<Plus size={15} />} onClick={() => setCreateOpen(true)}>
            Add follow-up
          </Button>
        }
      />

      <div className="toolbar">
        <Tabs
          items={[
            { value: "open", label: "Open" },
            { value: "done", label: "Done" },
            { value: "all", label: "All" },
          ]}
          value={tab}
          onChange={(value) => setTab(value)}
        />
        <SearchInput value={search} onChange={setSearch} placeholder="Search follow-ups…" className="search" />
        <div className="ml-auto small muted">
          {overdue.length > 0 ? (
            <Badge tone="red">{overdue.length} overdue</Badge>
          ) : (
            <Badge tone="muted">{openCount} open</Badge>
          )}
        </div>
      </div>

      <Card>
        {tasks.loading ? (
          <LoadingBlock label="Loading follow-ups…" />
        ) : tasks.error ? (
          <ErrorState message={tasks.error} onRetry={tasks.reload} />
        ) : filtered.length === 0 ? (
          <EmptyState
            icon={ListChecks}
            title={search ? "No follow-ups match your search" : tab === "done" ? "Nothing completed yet" : "No open follow-ups"}
            description="Add a follow-up so nothing slips when a buyer or broker calls."
            action={
              <Button variant="outline" icon={<Plus size={14} />} onClick={() => setCreateOpen(true)}>
                Add follow-up
              </Button>
            }
          />
        ) : (
          <div className="card-body" style={{ padding: "6px 18px" }}>
            {filtered.map((task) => {
              const due = dueLabel(task.due_at);
              const isDone = task.status === "done";
              return (
                <div key={task.id} className="list-row" style={{ padding: "12px 4px", alignItems: "flex-start" }}>
                  <button
                    className="btn btn-ghost btn-icon btn-sm"
                    style={{ marginTop: 1, color: isDone ? "var(--success)" : "var(--muted)" }}
                    onClick={() => toggleTask(task)}
                    disabled={busyId === task.id}
                    aria-label={isDone ? "Reopen task" : "Complete task"}
                    title={isDone ? "Reopen" : "Mark complete"}
                  >
                    {isDone ? <CheckCircle2 size={18} /> : <Circle size={18} />}
                  </button>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div
                      className="strong small"
                      style={{ textDecoration: isDone ? "line-through" : "none", opacity: isDone ? 0.65 : 1 }}
                    >
                      {task.title}
                    </div>
                    {task.notes ? <div className="hint truncate" style={{ maxWidth: 720 }}>{task.notes}</div> : null}
                    <div className="row wrap gap-4 mt-2">
                      {task.contact_name ? <Badge tone="muted">{task.contact_name}</Badge> : null}
                      <Badge
                        tone={task.priority === "high" ? "red" : task.priority === "low" ? "muted" : "amber"}
                      >
                        {task.priority}
                      </Badge>
                      {task.due_at ? (
                        <span
                          className="row xs"
                          style={{
                            gap: 5,
                            color:
                              due.tone === "danger" ? "var(--danger)" : due.tone === "warning" ? "var(--warn)" : "var(--muted)",
                          }}
                        >
                          <CalendarClock size={12} /> {due.text}
                          <span className="muted">· {formatDateTime(task.due_at)}</span>
                        </span>
                      ) : (
                        <span className="xs muted">No due date</span>
                      )}
                    </div>
                  </div>
                  <Button
                    variant="ghost"
                    size="sm"
                    iconOnly
                    icon={<Trash2 size={14} />}
                    onClick={() => removeTask(task)}
                    disabled={busyId === task.id}
                    aria-label="Delete task"
                  />
                </div>
              );
            })}
          </div>
        )}
      </Card>

      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="New follow-up"
        sub="Attach it to a contact so it shows in their timeline."
        footer={
          <>
            <Button variant="ghost" onClick={() => setCreateOpen(false)} disabled={saving}>
              Cancel
            </Button>
            <Button variant="primary" onClick={createTask} loading={saving}>
              Add follow-up
            </Button>
          </>
        }
      >
        <form onSubmit={createTask} className="form-grid">
          <div className="span-2">
            <Field label="What needs to be done?" required>
              <Input
                value={form.title}
                onChange={(event) => setForm({ ...form, title: event.target.value })}
                placeholder="Call Priya back with the Baner 2 BHK photos"
                autoFocus
              />
            </Field>
          </div>
          <Field label="Due">
            <Input
              type="datetime-local"
              value={form.due_at}
              onChange={(event) => setForm({ ...form, due_at: event.target.value })}
            />
          </Field>
          <Field label="Priority">
            <Select value={form.priority} onChange={(event) => setForm({ ...form, priority: event.target.value })}>
              <option value="high">High</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
            </Select>
          </Field>
          <div className="span-2">
            <Field label="Contact" hint="Optional — links the follow-up to a buyer, seller or broker.">
              <Select
                value={form.contact_id}
                onChange={(event) => setForm({ ...form, contact_id: event.target.value })}
              >
                <option value="">No contact</option>
                {contactOptions.map((contact) => (
                  <option key={contact.id} value={contact.id}>
                    {contact.name || contact.phone_e164 || `Contact #${contact.id}`}
                    {contact.phone_e164 && contact.name ? ` · ${contact.phone_e164}` : ""}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <div className="span-2">
            <Field label="Notes">
              <Textarea
                value={form.notes}
                onChange={(event) => setForm({ ...form, notes: event.target.value })}
                placeholder="Anything useful for future you…"
              />
            </Field>
          </div>
        </form>
      </Modal>
    </div>
  );
}
