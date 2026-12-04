# events.py
import json
import logging
import os
import time

import redis

logger = logging.getLogger(__name__)

HISTORY_TTL_SECONDS = 3600

redis_client = redis.Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"))


def publish_event(job_id: str, event: dict) -> int:
    """Publie un événement en direct ET l'ajoute à l'historique persistant du job,
    avec un numéro de séquence (seq) et un horodatage (ts). Retourne seq, ou -1
    en cas d'erreur (la publication ne doit jamais casser le pipeline)."""
    channel = f"job:{job_id}"
    history_key = f"job-history:{job_id}"
    seq_key = f"job-seq:{job_id}"
    try:
        seq = int(redis_client.incr(seq_key))
        payload = json.dumps({**event, "seq": seq, "ts": time.time()}, default=str)
        pipe = redis_client.pipeline(transaction=True)
        pipe.rpush(history_key, payload)
        pipe.expire(history_key, HISTORY_TTL_SECONDS)
        pipe.expire(seq_key, HISTORY_TTL_SECONDS)
        pipe.publish(channel, payload)
        pipe.execute()
        return seq
    except Exception as e:
        logger.warning("publish_event a échoué pour %s : %s", job_id, e)
        return -1
