# metaculus-dhaka-bot

Metaculus bot username: **v-for_vendetta**

MIT-licensed, **$0-upfront-capital** Metaculus forecasting bot for FutureEval / MiniBench, tuned for donated OpenRouter credits (OpenAI · Anthropic · Google) and free AskNews.

Built on [Metaculus/metac-bot-template](https://github.com/Metaculus/metac-bot-template) (`forecasting-tools`) with lean practices inspired by [nostreambot](https://github.com/No-Stream/metaculus-bot): AskNews-first research, 3-lab ensemble, PCHIP numeric smoothing, hard probability caps, Tier A/B spend routing. **No xAI/Grok** (not on donated keys).

Research uses the planned free feeds (AskNews, FRED, market prices, read-only Polymarket and Manifold, the resolution-source page). **Reddit is for market analysis**: prices, earnings, and traded markets, and it still runs when a price feed already returned a number. reddit.com blocks many server searches, so the workaround is a second search of the same words in the public Arctic Shift archive. AskNews stays latest-only on MiniBench and the testing area; archive search is reserved for FutureEval and Market Pulse. A close-time gate drops the slower calls in the last 30 minutes.

Ops playbook (Dhaka banking, Cup commenting, credit timing): [`docs/OPS.md`](docs/OPS.md).

## Quick start

```bash
cp .env.template .env
# Set METACULUS_TOKEN + OPENROUTER_API_KEY (+ AskNews if approved)
uv sync
uv run pytest -q
uv run python main.py --mode test_questions --tier A --dry-run
```

### Modes

| `--mode` | Target |
| --- | --- |
| `test_questions` | Unscored bot-testing-area (smoke first) |
| `tournament` | Seasonal FutureEval (MiniBench only if `ENABLE_MINIBENCH=1`) |
| `minibench` | Active MiniBench only — use for your **one-shot** credit eval |
| `metaculus_cup` | Cup questions (unscored bot practice; prizes are human-only) |
| `market_pulse` | `MARKET_PULSE_ID` (default `market-pulse-26q4`) |

### Tiers

- **A** (~$0.12/q): cheap cross-lab trio — MiniBench / tests  
- **B** (~$0.32/q): frontier trio — FutureEval / Market Pulse  
- `auto` (default): A for minibench/test, else B; degrades B→A if OpenRouter `limit_remaining` is tight

## GitHub Actions

Public repos get free Actions minutes. Workflow: [`.github/workflows/forecast.yml`](.github/workflows/forecast.yml) (cron `*/20 * * * *`, concurrency lock).

Required secrets: `METACULUS_TOKEN`, `OPENROUTER_API_KEY`, `ASKNEWS_CLIENT_ID`, `ASKNEWS_SECRET`.

Keep `ENABLE_MINIBENCH` unset until your hardened first MiniBench round (incremental funding evaluates **only the first** MiniBench you enter; open-source bots can earn **2.5×** performance credits).

## Credits

1. [Participation / LLM credit form](https://forms.gle/aQdYMq9Pisrf1v7d8) — paste this public repo URL  
2. [AskNews](https://my.asknews.app) + `@freqai` / `contact@asknews.app`  
3. Resources: [FutureEval bot tournament resources](https://www.metaculus.com/notebooks/38928/bot-tournament-resources-page/)

## Disclaimer

Forecasting competitions involve payout, tax, and local-law complexity. Confirm Ramp country eligibility and Bangladesh banking/tax treatment yourself. Not legal or tax advice.
