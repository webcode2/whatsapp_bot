# System Bootstrap Roadmap: LangGraph WhatsApp Automation with Qdrant & Agent Memory

This roadmap outlines the milestones for bootstrapping a distributed, resilient, and cognitive WhatsApp Automation service featuring a dedicated Qdrant Vector Database, RAG, and Long-Term Semantic Memory.

---

## Service boundaries and Component Roadmap

### Phase 1: Core Configuration and Docker Infrastructure
- [ ] Create `.env.example` defining database credentials, WhatsApp secrets, Redis configurations, Qdrant endpoints, and LLM / Embedding API keys.
- [ ] Define `requirements.txt` with FastAPI, LangGraph, SQL Alchemy, Qdrant-Client, Httpx, Redis, and LangChain packages.
- [ ] Implement multi-stage `Dockerfile` optimizing build speeds and caching packages.
- [ ] Write `docker-compose.yml` orchestrating `app` (FastAPI), `worker` (async processor), `redis` (lock/queue), `db` (PostgreSQL), and `qdrant` (Vector DB).

### Phase 2: Relational Schema & Checkpointer Storage
- [ ] Configure `app/database.py` with an asynchronous connection engine for PostgreSQL.
- [ ] Implement `app/models.py` with SQLAlchemy models:
  - `User`: Storing user details, metadata, and custom states.
  - `MessageLog`: Tracking incoming/outgoing message payloads, timestamps, status, and processing latency.
- [ ] Design database initialization hooks to automatically create tables.
- [ ] Configure LangGraph Postgres Saver for persistent, short-term conversational session checkpoints.

### Phase 3: Vector Storage & Memory Layer (Qdrant)
- [ ] Write `app/qdrant_client.py` initializing async connection pool for Qdrant.
- [ ] Set up auto-initialization script/hooks creating two collections:
  - `knowledge_base`: Cosine distance, storing embedded RAG documents.
  - `user_memory`: Cosine distance, storing embedded long-term user facts and preferences.
- [ ] Write asynchronous retrieval and upsert functions for both collections.

### Phase 4: Redis Ingestion Queue & Locking
- [ ] Implement `app/redis_client.py` for Redis connection pooling.
- [ ] Write a Redis distributed lock mechanism (`acquire_lock`, `release_lock`) using `redlock` principles to serialize message handling per user.
- [ ] Implement a deduplication check utilizing WhatsApp's unique `message_id` to ignore duplicate webhook payloads from retry attempts.
- [ ] Design a simple, high-performance Redis Queue (`push_job`, `pop_job`) to handle asynchronous payload processing.

### Phase 5: WhatsApp Integration Engine
- [ ] Write `app/whatsapp.py` to handle:
  - Verification challenge logic (`GET /webhook`).
  - Webhook parser for text messages, media logs, interactive replies.
  - Robust outgoing HTTPX client with retry handlers using exponential backoff to handle rate limits or network issues.

### Phase 6: Stateful LangGraph Engine with RAG & Agent Memory
- [ ] Define `app/agent/state.py` containing custom schema keys for conversation history, retrieved knowledge context, semantic memories, slots, and variables.
- [ ] Implement `app/agent/memory.py` utilizing LLM structured output parsing to extract structured user facts (e.g. key preferences, names, locations) from conversations.
- [ ] Implement RAG search tool and memory recall tool in `app/agent/tools.py`.
- [ ] Design `app/agent/graph.py` compiling nodes:
  - **Memory Recall Node**: Automatically queries Qdrant at turn startup for long-term user profile context.
  - **Router Node**: Decides if semantic search is required.
  - **RAG Retrieval Node**: Runs vector similarity search via Qdrant and updates state context.
  - **Conversational Generator Node**: Answers queries fusing conversation history, memory facts, and retrieved RAG context.
  - **Memory Consolidation Node**: Executes post-generation, analyzing dialogue to extract new user facts and update Qdrant.

### Phase 7: Webhook API, Ingestion, & Background Worker
- [ ] Develop FastAPI endpoints in `app/main.py` for quick webhook acknowledgment.
- [ ] Develop `app/worker.py` which continually pulls messages from the Redis queue, obtains the per-user Redis lock, runs the LangGraph engine, persists data, sends out the reply, and unlocks.
- [ ] Develop `scripts/ingest_documents.py` to load markdown files, split into chunks, embed, and store in Qdrant `knowledge_base`.
- [ ] Setup unified graceful shutdown handlers for the worker and FastAPI web application.

### Phase 8: Verification and Observability
- [ ] Implement integration tests validating concurrent lock-acquisition and deduplication logic.
- [ ] Run RAG similarity search and semantic memory extraction tests using mock vectors.
- [ ] Run system verification using Mock WhatsApp APIs inside Docker.
