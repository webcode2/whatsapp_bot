import logging
import httpx
from typing import List, Dict, Any, Optional
from app.config import settings

logger = logging.getLogger(__name__)

class GeminiClient:
    def __init__(self):
        self.api_key = settings.GEMINI_API_KEY
        self.llm_model = settings.LLM_MODEL
        self.embedding_model = settings.EMBEDDING_MODEL

    async def get_embedding(self, text: str) -> List[float]:
        """Generates a 768-dimension vector embedding for the given text using Gemini API."""
        if not self.api_key or self.api_key in ("mock_gemini_api_key", "your_gemini_api_key_here"):
            # Return a mock vector of length 768 for development/testing if API key is not active
            import random
            return [random.uniform(-0.1, 0.1) for _ in range(768)]

        # clean the model name format
        model = self.embedding_model if "/" in self.embedding_model else f"models/{self.embedding_model}"
        url = f"https://generativelanguage.googleapis.com/v1beta/{model}:embedContent?key={self.api_key}"
        
        payload = {
            "content": {
                "parts": [{"text": text}]
            }
        }
        
        async with httpx.AsyncClient() as client:
            try:
                response = await client.post(url, json=payload, timeout=10.0)
                response.raise_for_status()
                data = response.json()
                return data["embedding"]["values"]
            except Exception as e:
                logger.error(f"Error calling Gemini Embedding API: {e}")
                # Fallback to mock in case of failure to keep system running
                import random
                return [random.uniform(-0.1, 0.1) for _ in range(768)]

    async def generate_content(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        json_mode: bool = False
    ) -> str:
        """Generates text completion using the Gemini LLM with options for JSON schemas."""
        if not self.api_key or self.api_key in ("mock_gemini_api_key", "your_gemini_api_key_here"):
            # Return standard fallback messages for sandbox environment
            if json_mode:
                return '{"facts": []}'
            return "This is a sandbox response since no active GEMINI_API_KEY was provided."

        model = self.llm_model if "/" in self.llm_model else f"models/{self.llm_model}"
        url = f"https://generativelanguage.googleapis.com/v1beta/{model}:generateContent?key={self.api_key}"
        
        # Format payload
        contents = [{"parts": [{"text": prompt}]}]
        
        payload: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {}
        }
        
        if system_instruction:
            payload["systemInstruction"] = {
                "parts": [{"text": system_instruction}]
            }
            
        if json_mode:
            payload["generationConfig"]["responseMimeType"] = "application/json"

        async with httpx.AsyncClient() as client:
            try:
                response = await client.post(url, json=payload, timeout=30.0)
                response.raise_for_status()
                data = response.json()
                
                # Extract text response safely
                candidates = data.get("candidates", [])
                if candidates:
                    parts = candidates[0].get("content", {}).get("parts", [])
                    if parts:
                        return parts[0].get("text", "")
                
                return ""
            except Exception as e:
                logger.error(f"Error calling Gemini Chat API: {e}")
                if json_mode:
                    return '{"facts": []}'
                return "I'm sorry, I'm having trouble thinking right now. Please try again in a moment."

gemini_client = GeminiClient()
