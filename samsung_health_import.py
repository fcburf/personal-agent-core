"""Extract only seven-day steps and sleep summaries from a Samsung Health ZIP.

No raw export files are extracted to disk. No network calls.
Usage: python samsung_health_import.py export.zip --end-date 2026-11-13 --output biometrics_local.json
"""
import argparse
import csv
import io
import json
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))


def csv_rows(z, marker):
    names = [n for n in z.namelist() if n.endswith('.csv') and marker in n.split('/')[-1]]
    if len(names) != 1:
        raise ValueError(f'Expected one {marker} CSV, found {len(names)}')
    content = z.read(names[0]).decode('utf-8-sig')
    return list(csv.DictReader(io.StringIO('\n'.join(content.splitlines()[1:]))))


def extract(zip_path, end_date=None):
    with zipfile.ZipFile(zip_path) as z:
        steps_rows = csv_rows(z, 'tracker.pedometer_day_summary.')
        sleep_rows = csv_rows(z, 'sleep_combined.')
        by_day = defaultdict(list)
        for row in steps_rows:
            day = row.get('day_time', '')[:10]
            if not day or not row.get('step_count'):
                continue
            by_day[day].append(row)
        if not by_day:
            raise ValueError('No daily step data found')
        # Export's last day may be incomplete. Explicit --end-date recommended.
        end = date.fromisoformat(end_date) if end_date else date.fromisoformat(max(by_day))
        dates = [(end - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
        names = {n.rsplit('/', 1)[-1]: n for n in z.namelist() if n.endswith('.binning_data.json') and 'pedometer_day_summary/' in n}
        daily = {}
        for day in dates:
            candidates = by_day.get(day, [])
            if not candidates:
                daily[day] = {'steps': None, 'distance_km': None, 'hourly_steps': []}
                continue
            # Multiple device/source summaries can overlap: do NOT sum them.
            row = max(candidates, key=lambda x: int(float(x['step_count'])))
            hourly = defaultdict(int)
            bin_name = row.get('binning_data', '')
            if bin_name in names:
                for bucket in json.loads(z.read(names[bin_name])):
                    ts = bucket.get('mStartTime')
                    if not ts:
                        continue
                    moment = datetime.fromtimestamp(ts / 1000, tz=KST)
                    if moment.date().isoformat() == day:
                        hourly[moment.hour] += int(bucket.get('mStepCount') or 0)
            distance = row.get('distance')
            daily[day] = {
                'steps': int(float(row['step_count'])),
                'distance_km': round(float(distance) / 1000, 3) if distance else None,
                'hourly_steps': [{'hour': hour, 'steps': hourly[hour]} for hour in range(24)] if bin_name in names else [],
            }
        # Combined sleep records are deduplicated summaries. Timestamp is UTC in this export.
        sleep_by_day = {}
        for row in sleep_rows:
            end_raw = row.get('end_time')
            if not end_raw:
                continue
            wake_date = datetime.fromisoformat(end_raw).replace(tzinfo=timezone.utc).astimezone(KST).date().isoformat()
            if wake_date not in dates:
                continue
            duration = row.get('sleep_duration')
            score = row.get('sleep_score')
            if not duration:
                continue
            record = {'sleep_hours': round(float(duration) / 60, 2), 'sleep_score': int(float(score)) if score else None}
            if wake_date not in sleep_by_day or record['sleep_hours'] > sleep_by_day[wake_date]['sleep_hours']:
                sleep_by_day[wake_date] = record
        recent = []
        for day in dates:
            item = {'date': day, 'sleep_hours': None, 'sleep_score': None, 'fatigue_level': None,
                    'steps': daily[day]['steps']}
            if daily[day]['distance_km'] is not None:
                item['distance_km'] = daily[day]['distance_km']
            item.update(sleep_by_day.get(day, {}))
            recent.append(item)
        return {'biometrics': {'recent': recent, 'steps_today': daily[dates[-1]]['steps'],
                              'hourly_steps': daily[dates[-1]]['hourly_steps']},
                'metadata': {'source': 'Samsung Health export', 'as_of_date': dates[-1],
                             'note': 'Historical export, not live synchronization. Missing measurements are null; fatigue requires separate input.'}}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('zip_file')
    p.add_argument('--end-date', help='Last date of the 7-day window (YYYY-MM-DD)')
    p.add_argument('--output', default='biometrics_local.json')
    args = p.parse_args()
    data = extract(args.zip_file, args.end_date)
    Path(args.output).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    print('Created:', args.output, '| last date:', data['metadata']['as_of_date'], '| days:', len(data['biometrics']['recent']))

if __name__ == '__main__':
    main()
