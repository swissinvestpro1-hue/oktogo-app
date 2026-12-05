# Suivi en direct OKTOGO

Un fichier par événement : `live/<id>.json`, écrit pendant les soirées par `tools/update_live.py`
à partir des statuts Sportradar (relevés automatiques planifiés).

Format : `updated_at`, `next_check_at`, `source`, `fights` → `{status, started_at?, ended_at?}`.
Statuts : `scheduled`, `in_progress`, `finished`, `cancelled`.

ANTI-SPOILER : aucun résultat (vainqueur, méthode, round de fin, score) n'est jamais stocké.

`live/events.json` liste les événements suivis, leur fenêtre horaire (UTC) et l'ordre des combats.
