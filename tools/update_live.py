#!/usr/bin/env python3
"""OKTOGO — écrit le suivi en direct d'un événement (live/<event>.json) à partir des statuts Sportradar.

ANTI-SPOILER : seuls le statut et les heures de début / fin observées sont écrits.
Jamais de vainqueur, de méthode, de round de fin ni de score.

Usage (dans le dépôt oktogo-app) :
  python3 tools/update_live.py --statuses /tmp/statuts.json [--interval 5] [--source sportradar] [--push]
/tmp/statuts.json : [{"id": "sr:sport_event:…", "status": "not_started|live|closed|cancelled|…", "ended_at": "<ISO UTC, facultatif, seulement si la source donne l'heure>"}, …]
Les identifiants inconnus sont ignorés ; l'événement est déduit de live/events.json.
"""
import argparse, datetime as dt, json, os, subprocess, sys, time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
MAP = {'not_started': 'scheduled', 'scheduled': 'scheduled', 'created': 'scheduled', 'delayed': 'scheduled',
       'live': 'in_progress', 'inprogress': 'in_progress', 'in_progress': 'in_progress', 'started': 'in_progress', 'interrupted': 'in_progress',
       'closed': 'finished', 'ended': 'finished', 'complete': 'finished', 'completed': 'finished', 'finished': 'finished',
       'cancelled': 'cancelled', 'canceled': 'cancelled', 'postponed': 'cancelled', 'abandoned': 'cancelled'}
ORDER = {'scheduled': 0, 'in_progress': 1, 'finished': 2, 'cancelled': 3}


def iso(t):
    return t.strftime('%Y-%m-%dT%H:%M:%SZ')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--statuses', required=True)
    ap.add_argument('--interval', type=int, default=5, help='minutes avant le prochain relevé prévu')
    ap.add_argument('--source', default='sportradar')
    ap.add_argument('--now', help='heure UTC ISO (tests)')
    ap.add_argument('--push', action='store_true')
    a = ap.parse_args()
    now = dt.datetime.fromisoformat(a.now.replace('Z', '+00:00')) if a.now else dt.datetime.now(dt.timezone.utc)
    events = json.load(open(os.path.join(ROOT, 'live', 'events.json'), encoding='utf-8'))
    raw = json.load(open(a.statuses, encoding='utf-8'))
    def okiso(v):
        try:
            t = dt.datetime.fromisoformat(str(v).replace('Z', '+00:00'))
            return iso(t.astimezone(dt.timezone.utc)) if t <= now + dt.timedelta(minutes=1) else None
        except Exception:
            return None
    given = {r['id']: {k: okiso(r[k]) for k in ('started_at', 'ended_at') if r.get(k) and okiso(r[k])} for r in raw if isinstance(r, dict) and r.get('id')}
    incoming = {r['id']: MAP.get(str(r.get('status', '')).lower().replace(' ', '_')) for r in raw if isinstance(r, dict) and r.get('id')}
    touched = []
    for ev_id, ev in events.items():
        ids = [i for i in ev['fights'] if i in incoming]
        if not ids:
            continue
        path = os.path.join(ROOT, 'live', ev_id + '.json')
        cur = json.load(open(path, encoding='utf-8')) if os.path.exists(path) else {'event': ev_id, 'fights': {}}
        fights = cur.get('fights', {})
        for fid in ev['fights']:
            prev = fights.get(fid, {'status': 'scheduled'})
            new = incoming.get(fid)
            if new is None:
                continue
            if new == 'cancelled':
                fights[fid] = {'status': 'cancelled'}
                continue
            if ORDER.get(new, 0) < ORDER.get(prev.get('status'), 0) and prev.get('status') != 'cancelled':
                new = prev['status']  # un statut ne revient jamais en arrière (évite les retours de cache)
            rec = {'status': new}
            if prev.get('started_at'):
                rec['started_at'] = prev['started_at']
            if prev.get('ended_at'):
                rec['ended_at'] = prev['ended_at']
            src = given.get(fid, {})
            if new in ('in_progress', 'finished') and 'started_at' not in rec and src.get('started_at'):
                rec['started_at'] = src['started_at']  # heure donnée explicitement par la source
            if new == 'finished' and 'ended_at' not in rec and src.get('ended_at'):
                rec['ended_at'] = src['ended_at']
            if new == 'in_progress' and 'started_at' not in rec:
                rec['started_at'] = iso(now)  # première observation : précision = intervalle de relevé
            if new == 'finished' and 'ended_at' not in rec:
                rec['ended_at'] = iso(now)
            fights[fid] = rec
        # cohérence : si un combat a commencé, tous les combats non annulés placés avant sont terminés
        order = ev['fights']
        started = [i for i, f in enumerate(order) if fights.get(f, {}).get('status') in ('in_progress', 'finished')]
        if started:
            for f in order[:max(started)]:
                s = fights.get(f, {'status': 'scheduled'})
                if s['status'] in ('scheduled', 'in_progress'):
                    rec = {'status': 'finished', 'ended_at': s.get('ended_at') or iso(now)}
                    if s.get('started_at'):
                        rec['started_at'] = s['started_at']
                    fights[f] = rec
        out = {'event': ev_id, 'updated_at': iso(now), 'next_check_at': iso(now + dt.timedelta(minutes=a.interval)),
               'source': a.source, 'checks': int(cur.get('checks', 0)) + 1, 'fights': fights}
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(out, fh, ensure_ascii=False, indent=1)
            fh.write('\n')
        touched.append(path)
        summary = {k: v['status'] for k, v in fights.items()}
        print(ev_id, '->', json.dumps(summary))
    if not touched:
        print('Aucun combat suivi dans ces statuts.')
        return
    if a.push:
        for attempt in range(4):
            subprocess.run(['git', '-C', ROOT, 'add'] + touched, check=True)
            r = subprocess.run(['git', '-C', ROOT, 'commit', '-qm', 'live: ' + iso(now)])
            if r.returncode not in (0, 1):
                sys.exit('commit impossible')
            subprocess.run(['git', '-C', ROOT, 'pull', '-q', '--rebase', '-X', 'theirs'])
            p = subprocess.run(['git', '-C', ROOT, '-c', 'push.negotiate=true', 'push', '-q', 'origin', 'HEAD'])
            if p.returncode == 0:
                print('poussé')
                return
            time.sleep(5)
        sys.exit('push impossible')


if __name__ == '__main__':
    main()
