# Licensing guidance (selling the app to a client)

> This is practical guidance, not legal advice. Have a lawyer review the final
> commercial agreement before signing with the client.

## Recommendation: proprietary / all rights reserved + private repo

The repository currently uses a **proprietary "all rights reserved"** license
(`LICENSE`). This is the correct default when the app is a commercial product
that you sell to a client:

- No one receives any rights except through your signed agreement.
- Your client's rights are defined precisely in the contract (the important part).
- Competitors cannot take the code from GitHub and resell it.
- You remain the owner of the intellectual property (unless you explicitly sell
  or assign it).

Keep the GitHub repository **private** while it contains commercial source.
Source visibility and licensing are separate: a public repo already exposes the
code to copying, even with a proprietary license.

### What to grant the client (contract checklist)

For a typical single-business sale:

1. **Parties and scope** — client name/entity; one business, one installation
   (or stated number of locations/users).
2. **License grant** — perpetual, non-exclusive, non-transferable right to use,
   run and modify the Software **for the client's internal business purposes**.
   Say explicitly whether source code is delivered and whether modifications are
   permitted.
3. **Restrictions** — no resale, sublicensing, redistribution, or offering it as
   a competing product/SaaS to third parties; no removal of notices.
4. **Ownership** — you retain all intellectual property; client owns its business
   data (contents of the database, media, imports).
5. **Delivery & acceptance** — what is delivered, how acceptance is verified, and
   the support/warranty period.
6. **Maintenance & updates** — whether updates are included, for how long, and
   at what price after that.
7. **Services & API terms** — the client is responsible for their own Meta/
   WhatsApp Business, Twilio, DeepSeek and ElevenLabs accounts, usage costs and
   compliance with those platforms' terms (WhatsApp business messaging policy,
   opt-ins, templates, calling rules).
8. **Third-party components** — acknowledge the notices in
   [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md); those licenses survive.
9. **Confidentiality & data protection** — customer data stays on the client's
   infrastructure; if you access it for support, define handling. Include an NDA
   if you are sharing source.
10. **Warranty and liability** — "as is" baseline, limitation of liability, no
    guarantee of third-party API availability.
11. **Termination, fees, payment schedule.**
12. **Assignment** — if you later sell the business/product, the agreement should
    allow assignment to the buyer (or the client's consent may be required).

If the client wants **exclusive ownership of the code**, that is an IP
assignment, not a license — price it accordingly and state it explicitly in
writing.

## License options compared

| License | Suitable for selling? | Notes |
|---|---|---|
| **Proprietary / All rights reserved** (current) | ✅ Recommended | No public rights; client gets rights via your contract; keep repo private |
| MIT | ❌ For this goal | Anyone can use, modify and resell, including your competitors; no patent grant |
| Apache-2.0 | ❌ For this goal | Same as MIT plus an express patent grant — even more permissive |
| BSL 1.1 | ⚠️ Niche | Source-available; grants usage except competing services, converts to open source after a change date; extra complexity for a one-client sale |
| AGPL-3.0 | ❌ Not recommended | Network copyleft; many commercial clients (and their lawyers) reject it |
| Dual license (proprietary + paid commercial) | Optional later | Useful if you later sell the same app to multiple clients |

### Note about the repo's previous license

The GitHub repository was created with an **Apache-2.0** license. It has been
replaced with the proprietary license and the repository history is being
replaced. Apache-2.0 is irrevocable *for copies already obtained* by third
parties before the change — unlikely to matter for a brand-new repo, but mention
it to your lawyer if the repo was shared publicly.

## Third-party software and services

- Runtime/dependency licenses are permissive (MIT, BSD, Apache-2.0, ISC), with
  **psycopg (PostgreSQL driver) under LGPL-3.0** — using it as an installed,
  dynamically loaded dependency is normally fine for a proprietary application;
  do not statically modify/embed it without reviewing LGPL obligations. Keep the
  notices file with distributions.
- You are **not** redistributing DeepSeek, ElevenLabs, Meta or Twilio code; the
  client uses those services under their own accounts and terms. Make the client
  aware of their platform obligations (WhatsApp opt-in/24-hour window/templates,
  calling permissions) and usage costs.
- Fonts/icons: the UI uses system fonts and the Lucide icon set (ISC), so no
  commercial font license is required.
- If you later add AI4Bharat/other local models, check each model's license —
  some are research/non-commercial (e.g. CC-BY-NC) and would require a separate
  commercial license before resale.

## Practical steps

1. Keep this repository **private** (GitHub → Settings → General → Danger Zone →
   Change visibility).
2. Enable **2FA** on the GitHub account and on the client's Meta/Twilio/AI
   accounts; never commit `.env` or the runtime database (already git-ignored).
3. Deliver the app to the client as a built package + documentation; include
   `LICENSE`, `THIRD_PARTY_NOTICES.md` and the signed commercial agreement.
4. If you transfer the source code, state clearly in the agreement whether it is
   a license or an assignment, and what happens to updates/support.
5. Keep a dated copy of the delivered version (tag/release) for auditing.
