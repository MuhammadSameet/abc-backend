---
title: Backend Agentic AI Book
emoji: 🤖
colorFrom: green
colorTo: blue
sdk: docker
pinned: false
license: mit
---

# Robotics Textbook RAG Backend

Production RAG Chatbot Backend with Cohere + Qdrant + Gemini

## Environment Variables

Set these in Hugging Face Spaces secrets:

- `COHERE_API_KEY` - Cohere API key for embeddings
- `QDRANT_URL` - Qdrant Cloud URL
- `QDRANT_API_KEY` - Qdrant API key
- `GEMINI_API_KEY` - Google Gemini API key

## Features

✅ Cohere embeddings (embed-english-v3.0)
✅ Qdrant vector search
✅ Gemini Pro LLM for answer generation
✅ Keyword search fallback
✅ Source citations
✅ Confidence scores

## API Endpoints

- `GET /` - API info
- `GET /health` - Health check
- `POST /query` - Main RAG chatbot endpoint
- `GET /chapters` - List available chapters
- `GET /search/stats` - Search statistics

## Usage

```bash
curl -X POST https://your-space.hf.space/query \
  -H "Content-Type: application/json" \
  -d '{"query": "What is Physical AI?", "top_k": 3}'
```
