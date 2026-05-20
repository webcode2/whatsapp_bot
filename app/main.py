import logging
import json
from fastapi import FastAPI, Request, Query, HTTPException, Depends
from fastapi.responses import PlainTextResponse, JSONResponse
from typing import Dict, Any, Optional
from app.config import settings
from app.database import init_db
from app.qdrant_client import init_qdrant
from app.redis_client import redis_client, is_duplicate_message, enqueue_message
from app.whatsapp import verify_webhook, verify_signature, parse_incoming_whatsapp_webhook, whatsapp_client

# Setup Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="LangGraph WhatsApp Automation API",
    version="1.0.0",
    description="Resilient, event-driven WhatsApp bot backed by LangGraph and Qdrant."
)

@app.on_event("startup")
async def startup_event():
    """Triggered on application startup to initialize external storage and DB schemas."""
    logger.info("Starting up application...")
    try:
        # Initialize PostgreSQL tables
        await init_db()
        # Initialize Qdrant Collections
        await init_qdrant()
        logger.info("All datastores successfully initialized.")
    except Exception as e:
        logger.critical(f"Datastore initialization failed on startup: {e}")
        raise e

@app.on_event("shutdown")
async def shutdown_event():
    """Triggered on application teardown to clean up connection pools."""
    logger.info("Shutting down application...")
    # Close Redis client
    await redis_client.close()
    logger.info("Connection pools successfully closed.")

@app.get("/")
async def root_status():
    """Diagnostic root endpoint returning complete microservice server state."""
    db_ok = False
    redis_ok = False
    
    # Check DB
    try:
        from sqlalchemy import text
        from app.database import AsyncSessionLocal
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
        db_ok = True
    except Exception as e:
        logger.error(f"Root check: DB connection down: {e}")
        
    # Check Redis
    try:
        await redis_client.ping()
        redis_ok = True
    except Exception as e:
        logger.error(f"Root check: Redis connection down: {e}")
        
    return {
        "status": "online",
        "app": "LangGraph WhatsApp Automation API",
        "environment": settings.ENVIRONMENT,
        "database_connected": db_ok,
        "redis_connected": redis_ok,
        "whatsapp_phone_number_id": settings.WHATSAPP_PHONE_NUMBER_ID
    }

@app.get("/health")
async def health_check():
    """Simple status check API."""
    return {
        "status": "healthy",
        "environment": settings.ENVIRONMENT,
        "whatsapp_phone_number_id": settings.WHATSAPP_PHONE_NUMBER_ID
    }

@app.get("/contacts")
async def list_registered_contacts():
    """Lists all connected/registered WhatsApp phone numbers from the PostgreSQL database."""
    from app.models import User
    from app.database import AsyncSessionLocal
    from sqlalchemy.future import select
    
    try:
        async with AsyncSessionLocal() as session:
            result = await session.execute(select(User).order_by(User.created_at.desc()))
            users = result.scalars().all()
            
            return {
                "total_contacts": len(users),
                "contacts": [
                    {
                        "phone_number": user.phone_number,
                        "name": user.name,
                        "created_at": user.created_at.isoformat() if user.created_at else None,
                        "updated_at": user.updated_at.isoformat() if user.updated_at else None,
                        "metadata": user.metadata_json
                    }
                    for user in users
                ]
            }
    except Exception as e:
        logger.error(f"Error listing registered contacts: {e}")
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")

@app.get("/meta-numbers")
async def list_meta_numbers():
    """
    Queries the Meta Graph API to list all phone numbers registered/connected
    to the WhatsApp Business Account associated with this Meta App.
    """
    try:
        numbers = await whatsapp_client.get_registered_phone_numbers()
        return {
            "total_meta_numbers": len(numbers),
            "numbers": numbers
        }
    except Exception as e:
        logger.error(f"Error querying Meta registered numbers: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch phone numbers from Meta: {str(e)}"
        )

@app.get("/webhook", response_class=PlainTextResponse)
async def whatsapp_webhook_verification(
    mode: Optional[str] = Query(None, alias="hub.mode"),
    token: Optional[str] = Query(None, alias="hub.verify_token"),
    challenge: Optional[str] = Query(None, alias="hub.challenge")
):
    """
    WhatsApp Cloud API Webhook verification endpoint (Hub check).
    Must respond with a 200 OK plain text body of the hub.challenge value.
    """
    logger.info(f"Received WhatsApp Hub verification request. Mode: {mode}, Token: {token}, Challenge: {challenge}")
    challenge_val = verify_webhook(mode, token, challenge)
    if challenge_val:
        logger.info("WhatsApp Hub verification request succeeded!")
        return challenge_val
    logger.warning(f"WhatsApp Hub verification request failed with token mismatch for token: {token}")
    raise HTTPException(status_code=403, detail="Verification token mismatch")

@app.post("/webhook")
async def whatsapp_webhook_ingest(request: Request):
    """
    WhatsApp Cloud API Webhook event ingestion endpoint.
    Fast-acks events under 3 seconds to avoid duplicate retries.
    """
    # 1. Retrieve raw body bytes and signature header for security verification
    payload_bytes = await request.body()
    signature_header = request.headers.get("X-Hub-Signature-256")
    
    if not verify_signature(payload_bytes, signature_header):
        logger.warning("Rejecting webhook post: Signature verification failed.")
        return JSONResponse(
            status_code=401,
            content={"status": "unauthorized", "detail": "Invalid signature"}
        )

    try:
        # 2. Parse payload JSON from raw bytes
        payload = json.loads(payload_bytes.decode("utf-8"))
        logger.info(f"Received raw webhook payload: {json.dumps(payload, indent=2)}")
        
        # 3. Parse payload structure
        parsed = parse_incoming_whatsapp_webhook(payload)
        if not parsed:
            # We must respond with 200 to status updates or unsupported items
            logger.info("Webhook event contains no user messages (status update or metadata event). Acknowledged and ignored.")
            return {"status": "ignored"}
            
        message_id = parsed["message_id"]
        
        # 4. Check for duplicate webhook transmissions (Deduplication)
        is_duplicate = await is_duplicate_message(message_id)
        if is_duplicate:
            return {"status": "duplicate_ignored"}
            
        # 5. Enqueue the parsed payload for asynchronous background execution
        await enqueue_message(parsed)
        
        # 6. Immediate ACK (Respond HTTP 200 OK within milliseconds)
        return {"status": "queued"}
        
    except Exception as e:
        logger.error(f"Error handling webhook ingestion: {e}")
        # Always return 200 to Facebook webhook, otherwise they block the webhook URL
        return {"status": "error", "detail": str(e)}
