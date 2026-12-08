"""Optional local Samsung Health export enrichment for the agent context.

Private JSON is never uploaded or sent to a service by this module.
"""
import json
import os
from datetime import date
from pathlib import Path

DEFAULT_FILE = Path(__file__).resolve().parent / 'biometrics_local.json'


def merge_samsung_health_biometrics(current: dict, today: str | None = None) -> dict:
    """Merge measured export fields without overwriting existing manual fatigue/sleep.

    Only expose steps_today/hourly_steps when export date equals the agent's today.
    Historical daily records are kept as recent history, max seven most recent days.
    """
    path = Path(os.getenv('SAMSUNG_HEALTH_JSON', str(DEFAULT_FILE)))
    if not path.is_file():
        return current
    payload = json.loads(path.read_text(encoding='utf-8'))
    incoming = payload.get('biometrics')
    if not isinstance(incoming, dict) or not isinstance(incoming.get('recent'), list):
        raise ValueError('Invalid Samsung Health biometrics JSON')
    result = dict(current or {})
    existing = {r['date']: dict(r) for r in result.get('recent', []) if isinstance(r, dict) and isinstance(r.get('date'), str)}
    for row in incoming['recent']:
        if not isinstance(row, dict) or not isinstance(row.get('date'), str):
            continue
        day = row['date']
        merged = existing.get(day, {'date': day})
        for key in ('sleep_hours', 'sleep_score', 'steps', 'distance_km'):
            if row.get(key) is not None and merged.get(key) is None:
                merged[key] = row[key]
        existing[day] = merged
    result['recent'] = [existing[k] for k in sorted(existing)[-7:]]
    today = today or date.today().isoformat()
    as_of = payload.get('metadata', {}).get('as_of_date')
    if as_of == today:
        if incoming.get('steps_today') is not None:
            result['steps_today'] = incoming['steps_today']
        if isinstance(incoming.get('hourly_steps'), list):
            result['hourly_steps'] = incoming['hourly_steps']
    return result
