/** Test console — run the full WhatsApp / voice / call pipeline without live credentials. */
import { useId, useRef, useState, type KeyboardEvent } from "react";
import { Link } from "react-router-dom";
import { FileAudio, ImagePlus, MessageSquare, Phone, RotateCcw, Send, Settings } from "lucide-react";
import { api } from "../lib/api";
import { useAsync } from "../lib/hooks";
import type { IngestResponse } from "../lib/types";
import { errorMessage, formatBytes } from "../components/ui-core/helpers";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  ErrorState,
  Field,
  Modal,
  PageHeader,
  Tabs,
  useToast,
} from "../components/ui";
import { NumberField, SelectField, TextField, TextareaField } from "../components/ui-core/FormControls";
import {
  ResultPanel,
  ResultPlaceholder,
  SampleChips,
  SimulatorHistory,
  TranscriptBlock,
  type SimHistoryItem,
  type SimKind,
  type SimulatorSample,
} from "../components/ui-core/SimulatorPanel";

type SimTab = SimKind;

const TABS: { value: SimTab; label: string }[] = [
  { value: "message", label: "WhatsApp message" },
  { value: "photo", label: "Photo message" },
  { value: "audio", label: "Voice note" },
  { value: "call", label: "Phone call" },
];

const OUTCOME_OPTIONS = [
  { value: "connected", label: "Connected" },
  { value: "interested", label: "Interested" },
  { value: "follow_up", label: "Follow up" },
  { value: "not_interested", label: "Not interested" },
  { value: "missed", label: "Missed" },
];

const STEPS = [
  "Store message",
  "Detect language",
  "Extract with AI or rules",
  "Clean, validate & dedupe",
  "Match buyers",
  "Draft reply",
];

const FALLBACK_SAMPLES: SimulatorSample[] = [
  {
    title: "English · flat for sale",
    text: "3 BHK flat for sale in Kothrud, 1450 sq ft, price 1.85 crore, semi furnished, 7th floor, ready possession. Call me on +919876543210.",
    from_number: "+919876543210",
    contact_name: "Rohit Deshpande",
  },
  {
    title: "Hindi · buyer requirement",
    text: "Mujhe Baner me 2 BHK flat chahiye, budget 85 lakh tak, family ke liye, turant possession. Rent nahi, kharidna hai.",
    from_number: "+919812345678",
    contact_name: "Priya Sharma",
  },
  {
    title: "Marathi · rental offer",
    text: "1 BHK flat bhade ne available aahe Hadapsar madhe, 22,000 mahina, furnished, 600 sq ft, parking aahe.",
    from_number: "+919823456789",
    contact_name: "Sagar Patil",
  },
  {
    title: "Price & area normalisation",
    text: "Plot available in Wagholi, 1 guntha, ₹1.1 Cr, clear title, ready for construction. WhatsApp ke liye 9 8 7 6 5 4 3 2 1 0.",
    from_number: "+919834567890",
    contact_name: "Amit Joshi",
  },
];

type TabErrors = Record<SimTab, string | null>;
const EMPTY_ERRORS: TabErrors = { message: null, audio: null, call: null, photo: null };

export default function SimulatorPage() {
  const toast = useToast();
  const samples = useAsync(() => api.simulator.samples(), [], FALLBACK_SAMPLES);
  const [tab, setTab] = useState<SimTab>("message");

  const [fromNumber, setFromNumber] = useState("+919876543210");
  const [contactName, setContactName] = useState("");

  const [messageText, setMessageText] = useState("");
  const [photoFile, setPhotoFile] = useState<File | null>(null);
  const [photoCaption, setPhotoCaption] = useState("");
  const [audioFile, setAudioFile] = useState<File | null>(null);
  const [transcriptHint, setTranscriptHint] = useState("");
  const [callTranscript, setCallTranscript] = useState("");
  const [callDuration, setCallDuration] = useState(95);
  const [callOutcome, setCallOutcome] = useState("connected");

  const [messageResult, setMessageResult] = useState<IngestResponse | null>(null);
  const [photoResult, setPhotoResult] = useState<IngestResponse | null>(null);
  const [audioResult, setAudioResult] = useState<IngestResponse | null>(null);
  const [callResult, setCallResult] = useState<IngestResponse | null>(null);

  const [busy, setBusy] = useState<SimTab | null>(null);
  const [errors, setErrors] = useState<TabErrors>(EMPTY_ERRORS);
  const [history, setHistory] = useState<SimHistoryItem[]>([]);
  const [resetOpen, setResetOpen] = useState(false);
  const [resetting, setResetting] = useState(false);

  const audioInputId = useId();
  const photoInputId = useId();
  const fileInput = useRef<HTMLInputElement>(null);
  const photoInput = useRef<HTMLInputElement>(null);

  const rawSamples = samples.data && samples.data.length > 0 ? samples.data : FALLBACK_SAMPLES;
  // The backend labels samples as `label`; the shared type calls it `title`.
  const sampleList: SimulatorSample[] = rawSamples.map((sample) => {
    const label = (sample as { label?: string }).label;
    return {
      title: label || sample.title || "",
      text: sample.text,
      from_number: sample.from_number,
      contact_name: sample.contact_name,
    };
  });
  const result =
    tab === "message"
      ? messageResult
      : tab === "photo"
        ? photoResult
        : tab === "audio"
          ? audioResult
          : callResult;
  const error = errors[tab];

  const pushHistory = (kind: SimKind, label: string, conversationId: number | null) => {
    const item: SimHistoryItem = {
      id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      kind,
      label: label.replace(/\s+/g, " ").trim() || "Simulation",
      at: Date.now(),
      conversationId,
    };
    setHistory((prev) => [item, ...prev].slice(0, 8));
  };

  const submitMessage = async () => {
    const text = messageText.trim();
    if (!text) {
      toast.error("Type a message first");
      return;
    }
    setBusy("message");
    setErrors((prev) => ({ ...prev, message: null }));
    setMessageResult(null);
    try {
      const response = await api.simulator.message({
        text,
        from_number: fromNumber.trim() || "+919876543210",
        contact_name: contactName.trim() || undefined,
      });
      setMessageResult(response);
      pushHistory("message", text.split("\n")[0].slice(0, 90), response.conversation_id ?? null);
      if (response.ok) toast.success("Message processed");
      else toast.error("The pipeline reported a problem — see the result panel");
    } catch (submitError) {
      const message = errorMessage(submitError, "Could not process the message");
      setErrors((prev) => ({ ...prev, message }));
      toast.error(message);
    } finally {
      setBusy(null);
    }
  };

  const submitAudio = async () => {
    if (!audioFile) {
      toast.error("Choose an audio file first");
      return;
    }
    setBusy("audio");
    setErrors((prev) => ({ ...prev, audio: null }));
    setAudioResult(null);
    try {
      const response = await api.simulator.audio({
        file: audioFile,
        from_number: fromNumber.trim() || "+919876543210",
        contact_name: contactName.trim() || undefined,
        transcript_hint: transcriptHint.trim() || undefined,
      });
      setAudioResult(response);
      pushHistory(
        "audio",
        transcriptHint.trim() || response.transcript || audioFile.name,
        response.conversation_id ?? null,
      );
      if (response.ok) toast.success("Voice note processed");
      else toast.error("The pipeline reported a problem — see the result panel");
    } catch (submitError) {
      const message = errorMessage(submitError, "Could not process the voice note");
      setErrors((prev) => ({ ...prev, audio: message }));
      toast.error(message);
    } finally {
      setBusy(null);
    }
  };

  const submitPhoto = async () => {
    if (!photoFile) {
      toast.error("Choose a photo first");
      return;
    }
    setBusy("photo");
    setErrors((prev) => ({ ...prev, photo: null }));
    setPhotoResult(null);
    try {
      const response = await api.simulator.photo({
        file: photoFile,
        from_number: fromNumber.trim() || "+919876543210",
        contact_name: contactName.trim() || undefined,
        caption: photoCaption.trim() || undefined,
      });
      setPhotoResult(response);
      pushHistory("photo", photoCaption.trim() || photoFile.name, response.conversation_id ?? null);
      if (response.ok) {
        const attached = response.property_attachments?.length ?? 0;
        toast.success(
          attached > 0
            ? "Photo processed and saved to the property gallery"
            : "Photo processed — waiting in the Inbox for Save to property",
        );
      } else {
        toast.error("The pipeline reported a problem — see the result panel");
      }
    } catch (submitError) {
      const message = errorMessage(submitError, "Could not process the photo");
      setErrors((prev) => ({ ...prev, photo: message }));
      toast.error(message);
    } finally {
      setBusy(null);
    }
  };

  const submitCall = async () => {
    const transcript = callTranscript.trim();
    if (!transcript) {
      toast.error("Add the call transcript first");
      return;
    }
    setBusy("call");
    setErrors((prev) => ({ ...prev, call: null }));
    setCallResult(null);
    try {
      const response = await api.simulator.call({
        from_number: fromNumber.trim() || "+919876543210",
        contact_name: contactName.trim() || undefined,
        direction: "inbound",
        transcript,
        duration_sec: Math.max(0, Math.round(callDuration)),
        outcome: callOutcome,
      });
      setCallResult(response);
      pushHistory("call", transcript.split("\n")[0].slice(0, 90), response.conversation_id ?? null);
      if (response.ok) toast.success("Call processed");
      else toast.error("The pipeline reported a problem — see the result panel");
    } catch (submitError) {
      const message = errorMessage(submitError, "Could not process the call");
      setErrors((prev) => ({ ...prev, call: message }));
      toast.error(message);
    } finally {
      setBusy(null);
    }
  };

  const resetSimulator = async () => {
    setResetting(true);
    try {
      const response = await api.simulator.reset();
      setHistory([]);
      setMessageResult(null);
      setPhotoResult(null);
      setAudioResult(null);
      setCallResult(null);
      setErrors(EMPTY_ERRORS);
      setResetOpen(false);
      samples.reload();
      toast.success(response.message || "Simulator data cleared");
    } catch (resetError) {
      toast.error(errorMessage(resetError, "Could not reset simulator data"));
    } finally {
      setResetting(false);
    }
  };

  const applySample = (sample: SimulatorSample) => {
    setMessageText(sample.text);
    if (sample.from_number) setFromNumber(sample.from_number);
    if (sample.contact_name) setContactName(sample.contact_name);
  };

  const handleShortcut = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== "Enter" || !(event.ctrlKey || event.metaKey)) return;
    event.preventDefault();
    if (busy !== null) return;
    if (tab === "message") void submitMessage();
    else if (tab === "photo") void submitPhoto();
    else if (tab === "audio") void submitAudio();
    else void submitCall();
  };

  const commonFields = (
    <div className="form-grid">
      <TextField
        label="From number"
        value={fromNumber}
        onChange={setFromNumber}
        placeholder="+919876543210"
        hint="E.164; +91 is assumed for 10-digit numbers."
      />
      <TextField
        label="Contact name"
        value={contactName}
        onChange={setContactName}
        placeholder="e.g. Rohit Deshpande"
        hint="Optional — a new contact is created if unknown."
      />
    </div>
  );

  return (
    <div className="page">
      <PageHeader
        eyebrow="Simulator"
        title="Test console"
        subtitle="Run the full WhatsApp / voice pipeline locally — no live account needed."
        actions={
          <>
            <Badge tone="brand" dot>
              Provider: simulator
            </Badge>
            <Link to="/settings" className="btn btn-outline btn-sm">
              <Settings size={14} /> Switch live settings
            </Link>
          </>
        }
      />

      <Card pad style={{ marginBottom: 16 }}>
        <div className="row-between wrap" style={{ alignItems: "flex-start", gap: 14 }}>
          <div style={{ minWidth: 0, maxWidth: 820 }}>
            <div className="row wrap" style={{ gap: 6, marginBottom: 6 }}>
              <Badge tone="muted" dot>
                No live account needed
              </Badge>
              <Badge tone="muted" dot>
                Data is stored in your local database
              </Badge>
            </div>
            <h2 style={{ fontSize: 17 }}>What happens when you press send</h2>
            <p className="small muted" style={{ marginTop: 4 }}>
              Each simulation runs the same pipeline as a real WhatsApp message or Twilio call: your message is stored,
              its language is detected, a property or requirement is extracted (AI when configured, otherwise built-in
              rules), the record is normalised, deduplicated and validated, buyer matches are scored, and a reply draft
              is written for your approval.
            </p>
            <div className="row wrap" style={{ gap: 6, marginTop: 10 }}>
              {STEPS.map((step, index) => (
                <span key={step} className="reason-tag">
                  {index + 1}. {step}
                </span>
              ))}
            </div>
          </div>
          <Link to="/settings" className="btn btn-outline btn-sm">
            Provider settings
          </Link>
        </div>
      </Card>

      <div style={{ marginBottom: 16, overflowX: "auto" }}>
        <Tabs items={TABS} value={tab} onChange={setTab} />
      </div>

      <div className="split" onKeyDown={handleShortcut}>
        <div style={{ display: "grid", gap: 14, alignContent: "start" }}>
          {tab === "message" ? (
            <Card>
              <CardHeader
                title={
                  <span className="row" style={{ gap: 7 }}>
                    <MessageSquare size={15} style={{ color: "var(--muted)" }} />
                    WhatsApp message
                  </span>
                }
                sub="Simulate an inbound text message from a customer."
              />
              <div className="card-body" style={{ display: "grid", gap: 14 }}>
                {commonFields}
                <TextareaField
                  label="Message text"
                  rows={6}
                  value={messageText}
                  onChange={setMessageText}
                  placeholder="e.g. 2 BHK flat available for rent in Baner, 25,000 per month, furnished…"
                  hint="Ctrl/⌘ + Enter to send. English, Hindi, Marathi and Hinglish all work."
                />
                <div>
                  <div className="label" style={{ marginBottom: 6 }}>
                    Try a sample message
                  </div>
                  <SampleChips samples={sampleList} onPick={applySample} loading={samples.loading && !samples.data} />
                </div>
                <div className="row-between wrap" style={{ gap: 10 }}>
                  <span className="xs muted">Rules mode extracts common patterns even without an API key.</span>
                  <Button
                    variant="primary"
                    icon={<Send size={14} />}
                    loading={busy === "message"}
                    disabled={busy !== null || !messageText.trim()}
                    onClick={() => void submitMessage()}
                  >
                    Send message
                  </Button>
                </div>
              </div>
            </Card>
          ) : null}

          {tab === "photo" ? (
            <Card>
              <CardHeader
                title={
                  <span className="row" style={{ gap: 7 }}>
                    <ImagePlus size={15} style={{ color: "var(--muted)" }} />
                    Photo message
                  </span>
                }
                sub="Simulate a customer sending a photo on WhatsApp, with or without a caption."
              />
              <div className="card-body" style={{ display: "grid", gap: 14 }}>
                {commonFields}
                <Field
                  label="Photo file"
                  htmlFor={photoInputId}
                  hint="JPG, PNG, WebP or GIF · stored in the local media folder."
                >
                  <div className="row" style={{ gap: 6 }}>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <input
                        id={photoInputId}
                        ref={photoInput}
                        className="input"
                        type="file"
                        accept="image/jpeg,image/png,image/webp,image/gif"
                        disabled={busy !== null}
                        onChange={(event) => setPhotoFile(event.target.files?.[0] ?? null)}
                      />
                    </div>
                    {photoFile ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setPhotoFile(null);
                          if (photoInput.current) photoInput.current.value = "";
                        }}
                      >
                        Clear
                      </Button>
                    ) : null}
                  </div>
                </Field>
                {photoFile ? (
                  <div className="xs muted">
                    Selected: <span className="strong">{photoFile.name}</span> · {formatBytes(photoFile.size)}
                  </div>
                ) : null}
                <TextareaField
                  label="Caption (optional)"
                  rows={4}
                  value={photoCaption}
                  onChange={setPhotoCaption}
                  placeholder="e.g. 2 BHK flat for sale in Kothrud, 950 sqft, 85 lakh — these are the living room photos."
                  hint="Add property details to create/update a property and save the photo to its gallery automatically. Leave the caption empty to test Save to property from the Inbox."
                />
                <div className="row-between wrap" style={{ gap: 10 }}>
                  <span className="xs muted">
                    Seller/broker photos around a property offer are auto-saved; buyer photos wait for your approval.
                  </span>
                  <Button
                    variant="primary"
                    icon={<Send size={14} />}
                    loading={busy === "photo"}
                    disabled={busy !== null || !photoFile}
                    onClick={() => void submitPhoto()}
                  >
                    Send photo
                  </Button>
                </div>
              </div>
            </Card>
          ) : null}

          {tab === "audio" ? (
            <Card>
              <CardHeader
                title={
                  <span className="row" style={{ gap: 7 }}>
                    <FileAudio size={15} style={{ color: "var(--muted)" }} />
                    Voice note
                  </span>
                }
                sub="Simulate a WhatsApp voice note."
              />
              <div className="card-body" style={{ display: "grid", gap: 14 }}>
                {commonFields}
                <Field
                  label="Audio file"
                  htmlFor={audioInputId}
                  hint="ogg / mp3 / wav / m4a · stored in the local media folder."
                >
                  <div className="row" style={{ gap: 6 }}>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <input
                        id={audioInputId}
                        ref={fileInput}
                        className="input"
                        type="file"
                        accept="audio/*"
                        disabled={busy !== null}
                        onChange={(event) => {
                          const file = event.target.files?.[0] ?? null;
                          if (file && file.type && !file.type.startsWith("audio/")) {
                            toast.error("Please choose an audio file");
                            event.target.value = "";
                            setAudioFile(null);
                            return;
                          }
                          setAudioFile(file);
                        }}
                      />
                    </div>
                    {audioFile ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setAudioFile(null);
                          if (fileInput.current) fileInput.current.value = "";
                        }}
                      >
                        Clear
                      </Button>
                    ) : null}
                  </div>
                </Field>
                {audioFile ? (
                  <div className="xs muted">
                    Selected: <span className="strong">{audioFile.name}</span> · {formatBytes(audioFile.size)}
                  </div>
                ) : null}
                <TextareaField
                  label="Transcript hint (optional)"
                  rows={4}
                  value={transcriptHint}
                  onChange={setTranscriptHint}
                  placeholder="Paste what the customer said, e.g. “Do bhk flat chahiye Baner mein, 25 hazaar rent…”"
                  hint="Without an ElevenLabs key the app cannot transcribe audio — paste the words here so extraction can still run."
                />
                <div className="row-between wrap" style={{ gap: 10 }}>
                  <span className="xs muted">Add ElevenLabs in Settings for real speech-to-text.</span>
                  <Button
                    variant="primary"
                    icon={<Send size={14} />}
                    loading={busy === "audio"}
                    disabled={busy !== null || !audioFile}
                    onClick={() => void submitAudio()}
                  >
                    Process voice note
                  </Button>
                </div>
              </div>
            </Card>
          ) : null}

          {tab === "call" ? (
            <Card>
              <CardHeader
                title={
                  <span className="row" style={{ gap: 7 }}>
                    <Phone size={15} style={{ color: "var(--muted)" }} />
                    Phone call
                  </span>
                }
                sub="Simulate a call transcript and outcome."
              />
              <div className="card-body" style={{ display: "grid", gap: 14 }}>
                {commonFields}
                <TextareaField
                  label="Call transcript"
                  rows={7}
                  value={callTranscript}
                  onChange={setCallTranscript}
                  placeholder={"Owner: MPK Realty, how can I help?\nCaller: I want a 2 BHK on rent in Baner under 30k…\nOwner: Sure, I have a couple of options."}
                  hint="Ctrl/⌘ + Enter to process. Write it like a conversation; the extractor handles the rest."
                />
                <div className="form-grid">
                  <NumberField
                    label="Duration (seconds)"
                    value={callDuration}
                    onChange={setCallDuration}
                    min={0}
                    max={7200}
                    integer
                    hint="Used for call analytics."
                  />
                  <SelectField
                    label="Outcome"
                    value={callOutcome}
                    options={OUTCOME_OPTIONS}
                    onChange={setCallOutcome}
                  />
                </div>
                <div className="row-between wrap" style={{ gap: 10 }}>
                  <span className="xs muted">The summary and extracted records appear on the right.</span>
                  <Button
                    variant="primary"
                    icon={<Send size={14} />}
                    loading={busy === "call"}
                    disabled={busy !== null || !callTranscript.trim()}
                    onClick={() => void submitCall()}
                  >
                    Process call
                  </Button>
                </div>
              </div>
            </Card>
          ) : null}
        </div>

        <div style={{ display: "grid", gap: 14, alignContent: "start" }}>
          {error ? (
            <Card>
              <ErrorState
                message={error}
                onRetry={() => {
                  if (tab === "message") void submitMessage();
                  else if (tab === "photo") void submitPhoto();
                  else if (tab === "audio") void submitAudio();
                  else void submitCall();
                }}
              />
            </Card>
          ) : null}
          {tab === "audio" && audioResult ? (
            <TranscriptBlock transcript={audioResult.transcript ?? null} />
          ) : null}
          {result ? <ResultPanel result={result} kind={tab} /> : <ResultPlaceholder kind={tab} />}
        </div>
      </div>

      <div style={{ marginTop: 16 }}>
        <SimulatorHistory items={history} onReset={() => setResetOpen(true)} />
      </div>

      <Modal
        open={resetOpen}
        onClose={() => setResetOpen(false)}
        title="Reset simulator data?"
        sub="This clears what the test console created."
        footer={
          <>
            <Button variant="ghost" onClick={() => setResetOpen(false)} disabled={resetting}>
              Cancel
            </Button>
            <Button
              variant="danger"
              icon={<RotateCcw size={14} />}
              loading={resetting}
              disabled={resetting}
              onClick={() => void resetSimulator()}
            >
              Reset simulator data
            </Button>
          </>
        }
      >
        <p className="small">
          The server removes data created through the simulator (test messages, calls and the records extracted from
          them) and this page forgets its session history. Real inbox conversations you received are not part of the
          test data. Reset is only allowed while the app is running with <strong>demo mode</strong> enabled; this
          cannot be undone.
        </p>
      </Modal>
    </div>
  );
}
