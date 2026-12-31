# Adaptive odds on Render

## Rollout checklist

1. Use one web instance and one Uvicorn worker. Keep the existing 512 MB service, ephemeral SQLite path, MoneyPuck refresh disabled and existing Render secrets. Confirm the five-minute laptop lineup collector is running in [uploaded mode](lineup-uploader.md). It will also download odds history after the new backend is live.
2. Preview the UTC month with `.venv/bin/python -m backend.odds_forecast 2027-01 --capacity 27000`. Supply the actual pool capacity for other deployments. This reads public NHL schedule data only. The baseline includes all standard slots. The planned schedule applies the target, capacity and optional daily cap. A full month assumes continuous uptime, no failures and full market availability.
3. Set these service variables, keeping the existing `NHL_ODDS_ADMIN_TOKEN` and `NHL_LINEUP_UPLOAD_TOKEN` private. Leave `NHL_ODDS_DAILY_BUDGET` unset for automatic pacing. An explicit value remains a hard UTC daily cap, including zero.

```text
NHL_AUTOMATIC_ODDS_REFRESH_ENABLED=true
NHL_MANUAL_ODDS_REFRESH_ENABLED=false
NHL_FIRST_PERIOD_ODDS_ON_STARTUP=true
NHL_ODDS_REFRESH_MODE=adaptive
NHL_ODDS_TARGET_UTILIZATION=0.825
NHL_ODDS_MEMORY_LIMIT_MB=512
NHL_DFO_LINEUP_MODE=uploaded
NHL_MONEYPUCK_REFRESH_HOURS=0
```

4. Deploy the tested revision. Check `/api/health`, then use Alt+Shift+O → **Check budget**. Confirm the live key count, available balance, allocations and next slots. Watch for fallback warnings. Confirm the browser reads `GET /api/odds/versions?date=YYYY-MM-DD` while visible and makes no paid refresh POST on focus.
5. Check the first busy slate against Render's memory graph. Aim for less than 400 MB, no restart spikes and no continuing growth. Compare provider usage with the projection daily during the first week. Verify the final pregame captures on the laptop after each feed's last scheduled slot.
6. To roll back the cadence, set `NHL_ODDS_REFRESH_MODE=legacy`. To halt all scheduled purchases, turn off both automatic refresh and the startup load. Set `NHL_ODDS_DAILY_BUDGET=0` to block every paid request. A redeploy may erase unsynced history. Check the laptop archive before redeploying.

## Refresh policy

The local scheduler remains off by default. When enabled, the default mode is legacy until the adaptive setting is selected. The independent first-period startup load is on by default. All prices are pregame. Times below are Eastern.

| Feed | Standard times | Additional slots before each start |
| --- | --- | --- |
| Game lines and totals, one combined request | Hourly before 9 AM, every 15 minutes afterward | Every five minutes within two hours of any start |
| First-period totals | 11 AM, 3 PM, 6 PM | 120, 90, 60, 45, 30, 25, 20, 15, 10, 5 minutes |
| Player props | 11 AM, 3 PM, 6 PM | 120, 90, 60, 30, 15, 5 minutes |

The scheduler collapses duplicate slots, skips started and canceled games, and takes at most the latest missed standard slot per feed and game. The last five-minute slots have first priority. Failed requests retain saved prices and back off ten minutes. A five-minute cooldown also applies across startup, automatic and manual loads.

The scheduler checks for changes every 15 seconds while running. It uses fresh laptop uploads to compare goalie confirmations and replacements, top-six lines, defensive pairs and power-play units. A goalie change requests game lines and that game's 1P odds. A skater change requests that game's props. Initial snapshots and timestamp-only changes do not trigger requests. Changes settle for 60 seconds, with nearby scheduled requests taking precedence.

## Credit pacing and memory

The default UTC monthly allocation is 82.5% routine, 7.5% news and 10% manual or contingency. The routine target can be changed between zero (exclusive) and 0.925. Hourly replanning uses the remaining NHL schedule and provider balances. The planner also responds to schedule and key changes. Daily reconciliation and pool changes use free balance requests. Incomplete data falls back to legacy pacing. When adding keys, update the configured secret file and check the verified balance.

The routine planner protects closing slots, trims overnight requests first and uses extra room for 45- and 10-minute props, further prop updates, more daytime game lines and additional 1P coverage. The target is a forecast. Empty markets, a sleeping service, source failures, manual usage, cooldowns and memory pressure can change actual spend. The daily allowance reflects scheduled work plus a share of the remaining reserve. The admin tool distinguishes provider totals from the current instance's ledger, which can reset on redeploy.

The admin panel samples container working memory (cgroup usage less inactive file cache) or Linux process RSS. The peak shown is the largest sampled value. At 400 MB the service defers lower-priority refreshes and export. At 440 MB it pauses new background purchases. Below 375 MB it resumes normal operation. Thresholds scale with the configured limit. Monitor the actual Render graph as well.

## Local history

The existing five-minute collector uses its upload credential for read-only, paginated `GET /api/admin/lineups/odds-export` requests. No odds API credentials are sent to the laptop in the archive. The server retains a seven-day export buffer. A 20-second sync timeout lets lineup uploads continue even when backfilling is slow. Interrupted imports resume from the last committed page.

The laptop's ignored `data/odds-archive.sqlite3` contains `observations`, a `closing_prices` view of the latest received pregame snapshot per game and feed, and a `gaps` table. Observation and start times are Unix seconds. Payloads are zlib-compressed UTF-8 JSON. Decode with `json.loads(zlib.decompress(payload))`. Usage rows contain the charged feed, bucket, status and cost. Prices include available source timestamps and liquidity. These records contain market data only and remain separate from locally generated forecasts.

```sh
sqlite3 -readonly data/odds-archive.sqlite3 "SELECT feed,count(*),datetime(max(observed),'unixepoch') FROM observations GROUP BY feed"
sqlite3 -readonly data/odds-archive.sqlite3 "SELECT game_id,feed,round((start-observed)/60,1) AS minutes_before_start FROM closing_prices WHERE start<unixepoch() ORDER BY start DESC LIMIT 24"
sqlite3 -readonly data/odds-archive.sqlite3 "SELECT datetime(noticed,'unixepoch'),after_seq FROM gaps ORDER BY noticed DESC LIMIT 10"
```

The laptop can be asleep while Render refreshes. [Render ephemeral storage](https://render.com/docs/disks) can lose queued records on restart. Sequence gaps and stream replacements are recorded as possible gaps. Missing snapshots cannot be reconstructed. [Free web services](https://render.com/docs/free) can also spin down during inactivity. No keep-alive traffic or extra paid infrastructure is required by this setup.
