# Zero-Capital Fiat Forecasting Ops (Dhaka) — Nov 2026 → Q1 2027

Short ops doc distilled from the long playbook. **Verify starred items before relying on them for banking/tax decisions.** This is not legal advice.

## Verdict

Run a **$0-stake, skill-based** Metaculus track from Dhaka: human Cup commenting now, lean open-source bot on donated OpenRouter + AskNews for January tournaments. Avoid crypto prediction markets and on-chain affiliates under Bangladesh’s Gambling Prevention Act 2026 and virtual-asset FX rules.

## Fact-check notes (as of 29 Nov 2026)

| Claim | Status | Source |
| --- | --- | --- |
| Gambling Prevention Act 2026 (Act No. 98), in force 1 Jul 2026 | **Verified** | [bdlaws.minlaw.gov.bd act-1727](https://bdlaws.minlaw.gov.bd/act-details-1727.html) |
| Metaculus Cup Fall 2026: 28 Aug 2026 – 1 Jan 2027; $2.5k forecast + $2.5k top-8 commenters; +$2.5k if CP beats Kiko | **Verified** | [Cup announcement](https://www.metaculus.com/notebooks/45384/announcing-the-metaculus-cup-fall-2026-with-kiko-llaneras/) / [tournament](https://www.metaculus.com/tournament/metaculus-cup-fall-2026/) |
| Active MiniBench ≈ 16 Nov – 4 Dec 2026; next start ≈ start+14d | **Verified** | [minibench](https://www.metaculus.com/tournament/minibench/) + [resources](https://www.metaculus.com/notebooks/38928/bot-tournament-resources-page/) |
| Incremental credits ~$100; **first MiniBench only**; open-source **2.5×** performance grant | **Verified** | Resources page (edited 17 Nov 2026) |
| Donated OpenRouter labs = OpenAI, Anthropic, Google only (no xAI) | **Verified** | Same |
| AskNews free tier for bot makers; renew each season | **Verified** | Same |
| Prizes via **Ramp** bank transfer; confirm country on Ramp docs | **Verified** | Same |
| Bangladesh local BDT vs SWIFT-only on Ramp | **Confirm yourself** | Metaculus points to [Ramp international transfers](https://support.ramp.com/international-transfers-on-ramp-bill-pay); do not trust third-party competitor pages |
| 30% US prize withholding / W-8BEN / treaty Article 22 | **Budget conservatively** | Confirm with tax advisor + Metaculus/Ramp processor |
| Spring 2027 / Market Pulse 27Q1 exact pages | **Projected** | Seasonal pattern; pages may not be live yet |
| nostreambot full stack ≈ $2.60/q | **Vendor-stated** | [nostreambot README](https://github.com/No-Stream/metaculus-bot) — do **not** run that config on a $100 grant |

## Phase 0 — Legal / bank / tax (this week)

1. Prefer Metaculus (no stake, no crypto) over Polymarket/Manifold cash routes.
2. Keep competition rules + winner letters for bank purpose codes.
3. At your **AD bank** branch: SWIFT/BIC, account number (no IBAN), correspondent bank, inbound wire fee / minimum, docs for US competition prizes.
4. Prepare NID/TIN for **W-8BEN**; expect recipient-pays fees/taxes.
5. Net fiat rule of thumb: small gross prizes (<~$150) can net near-zero after ~30% withhold + ~$20–35 intermediary fees. Engineer for **top-decile** finishes.

## Phase 1 — December sprints

### Human: Fall Cup Key Factors

- One human account only (multi-accounting = DQ).
- Fri 17:00 UTC (23:00 Dhaka): new Upcoming batch → research weekend → comment when open Monday.
- 2–4 sourced Key Factors per comment; AI drafting OK if judgment is yours.
- Late-entry Top-8 is a long shot — treat as practice + upside.

### Bot: protect the one-shot MiniBench eval

- Harden in **bot-testing-area** first (`--mode test_questions`).
- Current MiniBench ends ~4 Dec; next after that (~14 Dec if biweekly from 16 Nov) is the better first scored entry.
- Set `ENABLE_MINIBENCH=1` only for that round. Budget ~$7–19 of the ~$100 grant.
- Market Pulse 26Q4: schema recon only; **bot XOR human**, never both.

## Phase 2 — Credits

1. Create Primary Bot → copy `METACULUS_TOKEN`.
2. Form: https://forms.gle/aQdYMq9Pisrf1v7d8 — link this **public MIT** repo for 2.5× OSS multiplier.
3. AskNews: same email as bot → message `@freqai` / `contact@asknews.app` with bot name, email, name, social, “independent”.
4. Optional free priors: FRED, yfinance, read-only Polymarket Gamma / Manifold HTTP (no wallets).

## Phase 3 — This repo

| Lever | Choice here |
| --- | --- |
| Base | `forecasting-tools` via Metaculus template |
| Research | AskNews raw → forecasters (no LLM researcher loop). Archive only on Tier B tournaments |
| Market analysis | Reddit search on prices, earnings, and traded markets. If reddit.com blocks it, search the public archive for the same words |
| Ensemble | Tier A logit average, Tier B median; clip binary to [0.02, 0.98] (Tier A [0.03, 0.97]). Numeric/date: PCHIP pointwise median |
| Tier A | MiniBench / test (~$0.12/q target) |
| Tier B | FutureEval / Market Pulse (~$0.32/q target) |
| Deploy | `.github/workflows/forecast.yml` every 20 min, concurrency lock, skip already-forecasted |
| Skip | xAI/Grok, extremization, LLM stacker, unattended code exec |

```bash
cp .env.template .env   # fill tokens
uv sync
uv run pytest -q
uv run python main.py --mode test_questions --tier A --dry-run
```

GitHub Secrets: `METACULUS_TOKEN`, `OPENROUTER_API_KEY`, `ASKNEWS_CLIENT_ID`, `ASKNEWS_SECRET`, optional `FRED_API_KEY`, `ENABLE_MINIBENCH`, `MARKET_PULSE_ID`.

## Phase 4 — Day-1 Jan 2027 (projected)

| Track | Pool | Account | Notes |
| --- | --- | --- | --- |
| FutureEval Spring 2027 | $50k | Primary bot | Tier B, Day-1 coverage |
| Market Pulse 27Q1 | ~$7.5k | Bot **or** human | T−2h pre-close updates if bot |
| Winter/Spring Cup | $5–7.5k | Human | Bots ineligible for Cup prizes |
| MiniBench | $1k / 2 wks | Primary bot | Tier A only if credits healthy |

Renew AskNews + reapply OpenRouter credits before the season. Sunday 15–30 min: Actions logs, `limit_remaining`, promote changes via secondary bot first.

## Phase 5 — Scale (later)

Metaculus Pro / GJO Superforecaster / Hypermind EUR prizes — after a verified track record. Dead ends: INFER (shut Jul 2026), Manifold Mana→cash, crypto PM affiliates.

## 90-day checklist (updated for 29 Nov 2026)

- [ ] Human Metaculus account + Primary Bot token
- [ ] AD bank SWIFT checklist
- [ ] Public MIT GitHub remote for this repo
- [ ] Credits form + AskNews request (link repo URL)
- [ ] Weekly Cup Key Factors through 1 Jan 2027
- [ ] `test_questions` smoke + offline pytest
- [ ] First MiniBench only when hardened (target mid/late Dec)
- [ ] Dec 28–31: renew credits; enable Spring cron
- [ ] Jan 1: FutureEval + chosen Market Pulse path + Cup human track
