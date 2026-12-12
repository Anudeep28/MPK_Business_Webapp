# Website enquiry form → CRM

The app exposes a small **public endpoint** so the business website can send contact
enquiries into the same inbox, extraction and matching pipeline as WhatsApp messages.

```
POST {PUBLIC_BASE_URL}/api/public/enquiry
Content-Type: application/json
```

`PUBLIC_BASE_URL` is the tunnel origin shown in **Settings → WhatsApp & calls → Public
base URL** (the same tunnel used for webhooks). While testing locally you can also use
`http://127.0.0.1:8787`.

## Request body

| Field | Type | Required | Notes |
|---|---|---|---|
| `message` | string | ✅ | 2–4000 chars. The customer's enquiry text. |
| `name` | string | – | Up to 160 chars. |
| `phone` | string | ⚠️ | Any Indian format; normalised to `+91…`. Required unless `email` is given. |
| `email` | string | ⚠️ | Required if no phone. |
| `property_code` | string | – | Optional listing reference, e.g. `MPK-P-00042`, appended to the enquiry. |
| `source` | string | – | Optional page/campaign label (e.g. `homepage`, `google-ads`). |
| `consent` | boolean | – | Default `true`; store the customer's consent state in your website. |
| `website` | string | – | **Honeypot** — leave empty in your HTML; never pre-fill it. |

At least one of `phone` / `email` is required.

## Response

```json
{ "ok": true, "reference": "WEB-000123", "message": "Thank you for your enquiry. Our team will contact you shortly." }
```

Errors use the standard envelope (`{"error": {"code": "...", "message": "...", "details": null}}`):

| Status | Meaning |
|---|---|
| 200 | stored (or honeypot silently accepted) |
| 404 | website form disabled in Settings |
| 422 | validation error (e.g. no message/contact) |
| 429 | rate limit: max 5 enquiries per IP per 10 minutes |

## What happens to the enquiry

1. The message is stored as a **website** conversation/message and appears in the Inbox.
2. A contact is created/updated (phone normalised, email stored, tags `website`, `lead`).
3. The normal extraction pipeline runs (unless the keyword prefilter is enabled and the
   text has no property signals): property/requirement extraction, dedupe, review queue,
   matching, and an AI reply draft **for your approval**.
4. No customer data is ever returned by the endpoint.

## HTML example

```html
<form id="mpk-enquiry">
  <input name="name" placeholder="Your name" />
  <input name="phone" type="tel" placeholder="Phone (+91…)" required />
  <input name="email" type="email" placeholder="Email (optional)" />
  <textarea name="message" rows="4" placeholder="What are you looking for?" required></textarea>
  <!-- honeypot: hidden from humans -->
  <input name="website" tabindex="-1" autocomplete="off" style="position:absolute;left:-9999px" />
  <button type="submit">Send enquiry</button>
  <p id="mpk-status" class="small"></p>
</form>

<script>
  const ENDPOINT = "https://<your-tunnel>/api/public/enquiry";
  const form = document.getElementById("mpk-enquiry");
  const status = document.getElementById("mpk-status");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(form).entries());
    status.textContent = "Sending…";
    try {
      const response = await fetch(ENDPOINT, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: data.name,
          phone: data.phone,
          email: data.email,
          message: data.message,
          source: "website",
          website: data.website, // honeypot
        }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body?.error?.message || "Could not send enquiry");
      form.reset();
      status.textContent = body.reference
        ? `Thank you! Your reference: ${body.reference}`
        : "Thank you! Our team will contact you shortly.";
    } catch (error) {
      status.textContent = error.message || "Could not send enquiry. Please call us instead.";
    }
  });
</script>
```

Cross-origin requests from the website are supported (the endpoint sends permissive CORS
headers). If your website is server-rendered, POST from your backend instead — no CORS
needed.

## Security notes

- The endpoint is intentionally reachable through the tunnel, unlike the rest of the app.
  It is protected by the honeypot, strict validation, a 5-per-IP/10-minute rate limit and
  never returns data. Everything else still returns 403 to remote callers.
- It can be turned off any time in **Settings → WhatsApp & calls → Website enquiry form**.
  When disabled the endpoint returns 404.
- For heavier protection, put the website behind Cloudflare and add Turnstile/reCAPTCHA
  in your form; the backend can be extended to verify the token.
- The quick-tunnel URL changes when the tunnel restarts — update your website's `ENDPOINT`.
  For production, use a named Cloudflare tunnel with a stable domain.
- The owner's Meta/Twilio/AI keys are never used or exposed by this endpoint.

## Testing

```powershell
curl.exe -X POST "https://<tunnel>/api/public/enquiry" `
  -H "Content-Type: application/json" `
  -d "{\"name\":\"Test Buyer\",\"phone\":\"+919876501234\",\"message\":\"Looking for a 3 BHK in Baner, budget 1.2 crore\"}"
```

The enquiry should appear in the app's **Inbox** within a second, with the extraction card.
