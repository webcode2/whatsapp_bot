import hmac
import hashlib
import json
import logging
import httpx

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("webhook_security_test")

def run_security_test():
    logger.info("=== STARTING WEBHOOK SIGNATURE SECURITY VERIFICATION ===")
    
    app_url = "http://localhost:8000/webhook"
    test_secret = "test_app_secret_123"
    
    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "12345",
                "changes": [
                    {
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "16505553333",
                                "phone_number_id": "123456789"
                            },
                            "contacts": [
                                {
                                    "profile": {
                                        "name": "Alice Security"
                                    },
                                    "wa_id": "1234567890"
                                }
                            ],
                            "messages": [
                                {
                                    "from": "1234567890",
                                    "id": "wamid.HBgLMTIzNDU2Nzg5MFVAChIWBVUxMjM0NTY3ODkwAA==",
                                    "timestamp": "1672531199",
                                    "text": {
                                        "body": "Testing secure signature verification!"
                                    },
                                    "type": "text"
                                }
                            ]
                        },
                        "field": "messages"
                    }
                ]
            }
        ]
    }
    
    payload_bytes = json.dumps(payload).encode("utf-8")
    
    # 1. Test Webhook Ingestion with Missing X-Hub-Signature-256 Header
    logger.info("\nTest 1: Sending request with MISSING signature header...")
    try:
        response = httpx.post(app_url, content=payload_bytes)
        logger.info(f"Response code: {response.status_code}")
        logger.info(f"Response body: {response.text}")
        # Note: If WHATSAPP_APP_SECRET is default/unset in .env, this will return 200 OK (bypass mode)
        # If WHATSAPP_APP_SECRET is set, it will return 401 Unauthorized. We print the configuration-dependent outcome.
    except Exception as e:
        logger.error(f"Test 1 request failed: {e}")

    # 2. Test Webhook Ingestion with Invalid Signature
    logger.info("\nTest 2: Sending request with INVALID signature header...")
    invalid_headers = {"X-Hub-Signature-256": "sha256=invalid_hash_value_here"}
    try:
        response = httpx.post(app_url, content=payload_bytes, headers=invalid_headers)
        logger.info(f"Response code: {response.status_code}")
        logger.info(f"Response body: {response.text}")
    except Exception as e:
        logger.error(f"Test 2 request failed: {e}")

    # 3. Direct Unit Validation of verify_signature logic
    logger.info("\nTest 3: Unit testing verify_signature method directly...")
    from app.whatsapp import verify_signature
    from app.config import settings
    
    # Cache original setting to restore later
    original_secret = settings.WHATSAPP_APP_SECRET
    
    try:
        # Override configuration for unit testing
        settings.WHATSAPP_APP_SECRET = test_secret
        
        # Calculate correct signature
        valid_signature = "sha256=" + hmac.new(
            test_secret.encode("utf-8"),
            payload_bytes,
            hashlib.sha256
        ).hexdigest()
        
        # Validate match
        match_success = verify_signature(payload_bytes, valid_signature)
        logger.info(f"verify_signature with VALID signature returned: {match_success} (Expected: True)")
        assert match_success is True
        
        # Validate mismatch
        mismatch_success = verify_signature(payload_bytes, "sha256=wrong_signature_here")
        logger.info(f"verify_signature with INVALID signature returned: {mismatch_success} (Expected: False)")
        assert mismatch_success is False
        
        # Validate missing
        missing_success = verify_signature(payload_bytes, None)
        logger.info(f"verify_signature with MISSING signature returned: {missing_success} (Expected: False)")
        assert missing_success is False
        
        logger.info("\n=== ALL CRYPTOGRAPHIC SIGNATURE UNIT TESTS PASSED ===")
        
    finally:
        # Restore configuration
        settings.WHATSAPP_APP_SECRET = original_secret

if __name__ == "__main__":
    run_security_test()
