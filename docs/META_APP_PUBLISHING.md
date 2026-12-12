# Meta app publishing / app modes — what it means for this app

Meta shows new apps as **Unpublished** (App mode: Development). The behaviour differs by
phase:

| Phase | App mode | Phone number | Who can message whom | Inbound webhooks |
|---|---|---|---|---|
| Testing | Unpublished (Development) | Free **test number** | Up to 5 verified test recipients; messages are marked as test messages | Only test webhooks triggered from the dashboard, plus messages from the 5 test recipients — **not** arbitrary production customers |
| Production | **Published (Live)** | Real business number registered to the WABA | Real customers, within your messaging limits/tiers | Production inbound messages are delivered |

So:

- **While you are building/testing** (Test Console, webhook handshake, extraction,
  templates on the test number), leaving the app unpublished is fine.
- **Before real customers use it**, publish the app. Otherwise real inbound messages will
  not reach this app's webhook, and the test number cannot message real customers.

## How to publish (typical current Meta flow)

1. Complete **App settings → Basic**: app icon, app category, privacy policy URL, terms of
   service URL, and any other fields shown as required for your app type.
2. Complete **Business verification** if Meta asks for it (Business settings → Security
   Center). Have company documents ready; approval can take days.
3. Switch **App mode: Development → Live** (the "Unpublished" banner → *Publish* /
   *Switch to Live*). Some app types use an "access levels" screen instead of a toggle —
   in that case ensure the app is published / standard access is granted for your own
   business.
4. Complete the **WhatsApp production setup**:
   - add and verify a real business phone number in API Setup (not the test number),
   - add a payment method to the WhatsApp Business Account,
   - get the display name approved,
   - create and get message templates approved for conversations outside the 24-hour
     service window,
   - create a permanent **System User token** (Business settings → Users → System users)
     with `whatsapp_business_messaging` + `whatsapp_business_management`, and replace the
     temporary token in this app,
   - point the webhook at the production HTTPS URL and subscribe to `messages`,
     `message_status` (and `calls` if WhatsApp Calling is enabled).
5. App Review is only needed if Meta asks for advanced permissions for your use case; a
   business messaging itself uses your own WABA and normally does not require a review for
   sending to your own customers. WhatsApp **Business Calling** additionally requires
   Meta's approval/allow-listing.

## How to test before publishing

- Use the free **test number** and add up to 5 destination numbers under API Setup.
- Paste the verify token + app secret in this app first, start the tunnel
  (`scripts/start_tunnel.ps1`), then use Meta's webhook **Verify and save** and **Test**
  buttons. Test payloads are delivered even while unpublished.
- Send test WhatsApp messages from one of the 5 verified numbers and confirm they appear
  in the Inbox with extraction.
- Twilio can be used in parallel for live calls if you need real phone calls before the
  Meta app is published.

> Meta changes this UI often. If the "App mode" toggle is missing, check
> **App settings → Basic** and the app dashboard banner; if the app is already in a
> "Standard access / access levels" flow, your own business is typically covered.
