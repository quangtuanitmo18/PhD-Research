# RunPod balance, auto-pay and low-balance behaviour: reads of 2026-12-04

Asked by the reviewer with the daily top-up rule. Read-only: no setting was changed, no card or payment detail was seen or entered.

## Reads (Runpod MCP, signed in to the researcher's account)

| Read | Result |
|---|---|
| `get-balance` | `balanceAmount` 35.52 USD, `billingMode` PREPAID |
| `search-docs` "automatic top-up auto-pay …" | docs.runpod.io/accounts-billing/billing (sections "Low balance behavior", "Low balance notifications", "Auto-pay"); support articles "Understanding Auto-Payments" (updated 2026-06-10) and "Why Auto-Pay Gets Disabled" (updated 2026-04-14) |
| `search-concepts` "balance runs out pod stopped low balance" | concept `credit-balance`: rules `low-balance-actions`, `avoid-interruptions`, `not-in-rest-v2` |

## What the sources say (paraphrased)

1. **Auto-pay exists** for prepaid accounts. In the console (Billing page), with a saved card, you set a **threshold** and an **amount**. When the balance drops near the threshold, Runpod charges the card for the amount. **At most one charge per hour** (Stripe limit).
2. **Auto-pay turns itself off after 10 consecutive declined charges**, with an e-mail notice.
3. **Low-balance notification** (Settings → Notification settings): a **daily e-mail** while the balance is below a threshold you set, and a console alert when pods are about to be force-stopped. It is separate from auto-pay.
4. **At 0 USD Runpod stops all running pods.** A pod **without a network volume is terminated, and its data cannot be recovered.** The main-campaign pod has no network volume (200 GB pod disk), so reaching 0 USD loses everything on the pod that has not been exported and copied.
5. Billing runs every 5 minutes. REST v2 has no balance route; the MCP `get-balance` call above does return it.

## Not verified

- The console pages themselves (not opened); the exact trigger margin of "near the threshold".
- Whether the researcher's account already has a saved card or auto-pay set.
