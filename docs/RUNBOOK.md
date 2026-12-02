# RISE on the Mac mini: runbook

## Where things live
| What | Where |
|---|---|
| Code and data files (CSV) | `~/rise/app` (from github.com/thevc3477/rise-terminal, public) |
| Python libraries | `~/rise/venv` |
| Database | `~/rise/data/rise.db` (rebuilt daily from the CSVs) |
| Model, its report and estimates | `~/rise/data/fan_model.pkl`, `fan_model_report.json`, `fan_estimates.csv` |
| Logs | `~/rise/logs/refresh.csv` (one line per job), `refresh_output.txt`, `app_output.txt` |
| Contact email for SEC/BLS | `~/rise/contact_email.txt` (never leaves the mini) |
| Backup working copies | `~/rise/backup`, `~/rise/backup_db` (to github.com/thevc3477/rise-backup, private) |
| Backup key | `~/.ssh/rise_backup` (private half; never share) |
| Schedules | `~/Library/LaunchAgents/com.rise.refresh.plist`, `com.rise.app.plist` |

## What runs by itself
- **App**: always on, restarts if it crashes. http://localhost:8501 on the mini, http://quincys-mac-mini:8501 over Tailscale.
- **Daily at 6:10 AM** (`scripts/refresh.py`), in this order: news, pageviews, schedule (Mondays only), database, estimates, backup.

## Checks
- Did it run? `tail -n 8 ~/rise/logs/refresh.csv`
- Is the app up? `launchctl print gui/$(id -u)/com.rise.app | grep state`
- Run the refresh now: `launchctl kickstart gui/$(id -u)/com.rise.refresh`
- Restart the app: `launchctl kickstart -k gui/$(id -u)/com.rise.app`
- Get new code: `cd ~/rise/app && git pull`, then restart the app.
- Retrain the model: `~/rise/venv/bin/python ~/rise/app/model/fan_model.py train`
