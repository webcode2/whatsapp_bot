import logging
import json
from typing import Optional, Dict, Any
import redis.asyncio as aioredis
from app.config import settings

logger = logging.getLogger(__name__)

# Async Redis Connection Pool
redis_pool = aioredis.ConnectionPool.from_url(settings.REDIS_URL, decode_responses=True)
redis_client = aioredis.Redis(connection_pool=redis_pool)

QUEUE_KEY = "whatsapp_message_queue"
LOCK_PREFIX = "lock:user:"
DEDUPLICATION_PREFIX = "msg_seen:"

async def is_duplicate_message(whatsapp_message_id: str, expire_seconds: int = 86400) -> bool:
    """
    Checks if a WhatsApp message has already been received/processed.
    Uses Redis SETNX to store the message ID. Returns True if duplicate, False if new.
    """
    key = f"{DEDUPLICATION_PREFIX}{whatsapp_message_id}"
    # setnx returns True if key was set (i.e. first time seen)
    is_new = await redis_client.set(key, "1", ex=expire_seconds, nx=True)
    if is_new:
        return False
    logger.warning(f"Duplicate WhatsApp message ID detected: {whatsapp_message_id}")
    return True

async def acquire_user_lock(phone_number: str, lock_timeout: int = 30) -> bool:
    """
    Acquires a distributed lock for a specific user to serialize message processing.
    Returns True if acquired successfully, False if already locked.
    """
    key = f"{LOCK_PREFIX}{phone_number}"
    # Set key only if it doesn't exist (nx=True) with an expiration (ex=lock_timeout)
    acquired = await redis_client.set(key, "locked", ex=lock_timeout, nx=True)
    if acquired:
        logger.debug(f"Acquired distributed lock for user: {phone_number}")
        return True
    logger.debug(f"Failed to acquire lock for user: {phone_number} (already locked)")
    return False

async def release_user_lock(phone_number: str) -> None:
    """Releases the distributed lock for a specific user."""
    key = f"{LOCK_PREFIX}{phone_number}"
    await redis_client.delete(key)
    logger.debug(f"Released distributed lock for user: {phone_number}")

async def enqueue_message(payload: Dict[str, Any]) -> None:
    """Enqueues an incoming WhatsApp webhook payload into the Redis processing queue."""
    serialized = json.dumps(payload)
    await redis_client.lpush(QUEUE_KEY, serialized)
    logger.info(f"Enqueued incoming message for async processing.")

async def dequeue_message(timeout: int = 5) -> Optional[Dict[str, Any]]:
    """
    Pops a message payload from the queue. Blocks up to `timeout` seconds.
    Uses BRPOP to avoid CPU polling overhead.
    """
    # brpop returns (key, value) tuple or None if timeout
    result = await redis_client.brpop(QUEUE_KEY, timeout=timeout)
    if result:
        _, val = result
        return json.loads(val)
    return None
