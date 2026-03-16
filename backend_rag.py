"""
Production RAG Chatbot Backend with Cohere + Qdrant + Gemini
Full implementation using external APIs for best performance
"""
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, List
import os
import re
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Initialize FastAPI app
app = FastAPI(title="Robotics Textbook RAG API")

# Enable CORS for frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Models
class QueryRequest(BaseModel):
    query: str
    top_k: Optional[int] = 5

class QueryResponse(BaseModel):
    answer: str
    sources: List[str]
    confidence: float

# Initialize API clients
class RAGSystem:
    def __init__(self):
        self.cohere_api_key = os.getenv('COHERE_API_KEY')
        self.qdrant_url = os.getenv('QDRANT_URL')
        self.qdrant_api_key = os.getenv('QDRANT_API_KEY')
        self.gemini_api_key = os.getenv('GEMINI_API_KEY')
        
        self.documents = {}
        self.chunks = []
        
        # Initialize Qdrant client if credentials available
        self.qdrant_client = None
        if self.qdrant_url and self.qdrant_api_key:
            try:
                from qdrant_client import QdrantClient
                from qdrant_client.http import models
                self.qdrant_client = QdrantClient(
                    url=self.qdrant_url,
                    api_key=self.qdrant_api_key
                )
                print("[OK] Qdrant client initialized")
            except Exception as e:
                print(f"[WARN] Qdrant initialization failed: {e}")
        
        # Load documents
        self._load_all_content()
    
    def _load_all_content(self):
        """Load ALL markdown files from the entire project"""
        root_dir = os.path.dirname(os.path.abspath(__file__))
        
        # Directories to EXCLUDE (minimal exclusions)
        exclude_dirs = {
            'node_modules', '.git', '__pycache__', '.qwen', 
            'venv', '.venv', 'dist', 'build', '.pytest_cache',
            '.mypy_cache', 'migrations'
        }
        
        # Files to EXCLUDE
        exclude_files = {
            'CHANGELOG.md', 'CONTRIBUTING.md', 'LICENSE.md',
        }
        
        files_loaded = 0
        total_chars = 0
        
        # Walk through ALL directories and files
        for dirpath, dirnames, filenames in os.walk(root_dir):
            # Remove excluded directories from traversal
            dirnames[:] = [d for d in dirnames if d not in exclude_dirs]
            
            for filename in filenames:
                if not filename.endswith('.md'):
                    continue
                
                if filename in exclude_files:
                    continue
                
                filepath = os.path.join(dirpath, filename)
                rel_path = os.path.relpath(filepath, root_dir)
                
                # Skip if already loaded
                if rel_path in self.documents:
                    continue
                
                try:
                    with open(filepath, 'r', encoding='utf-8') as f:
                        content = f.read()
                    
                    self.documents[rel_path] = content
                    files_loaded += 1
                    total_chars += len(content)
                    
                    # Create chunks
                    self._create_chunks(content, rel_path)

                except Exception as e:
                    pass  # Skip files that can't be read

        print(f"[OK] Loaded {files_loaded} documents, {len(self.chunks)} chunks")
        print(f"[INFO] Total content: {total_chars:,} characters")
    
    def _create_chunks(self, content: str, source: str, chunk_size: int = 500):
        """Create smart chunks based on headings"""
        heading_pattern = r'^(#{1,3})\s+(.+)$'
        lines = content.split('\n')
        
        current_section = []
        current_heading = "Content"
        
        for line in lines:
            match = re.match(heading_pattern, line, re.MULTILINE)
            if match:
                # Save previous section
                if current_section:
                    section_text = '\n'.join(current_section).strip()
                    if len(section_text) > 50:
                        self.chunks.append({
                            "content": section_text,
                            "source": source,
                            "section": current_heading,
                            "title": self._extract_title(source)
                        })
                
                current_heading = match.group(2)
                current_section = [line]
            else:
                current_section.append(line)
        
        # Don't forget last section
        if current_section:
            section_text = '\n'.join(current_section).strip()
            if len(section_text) > 50:
                self.chunks.append({
                    "content": section_text,
                    "source": source,
                    "section": current_heading,
                    "title": self._extract_title(source)
                })
    
    def _extract_title(self, source: str):
        """Extract title from file path"""
        filename = os.path.basename(source).replace('.md', '')
        return filename.replace('-', ' ').replace('_', ' ').title()
    
    def _keyword_search(self, query: str, top_k: int = 5):
        """Enhanced keyword search with scoring - prioritizes chapter content"""
        query_words = query.lower().split()
        query_phrases = [query.lower()]
        
        # Create 2-word phrases
        if len(query_words) > 1:
            for i in range(len(query_words) - 1):
                query_phrases.append(f"{query_words[i]} {query_words[i+1]}")
        
        results = []
        
        for chunk in self.chunks:
            content_lower = chunk["content"].lower()
            section_lower = chunk.get("section", "").lower()
            title_lower = chunk.get("title", "").lower()
            source_lower = chunk.get("source", "").lower()
            score = 0
            
            # Check if this is from a chapter (give priority)
            is_chapter = source_lower.startswith('0') or 'chapters' in source_lower
            chapter_bonus = 100 if is_chapter else 0
            
            # Extra bonus for specific chapter-topic matching
            topic_bonus = 0
            if 'sensor' in query_words and '02' in source_lower:
                topic_bonus = 50
            if 'balance' in query_words and '03' in source_lower:
                topic_bonus = 50
            if 'physical ai' in query.lower() and '01' in source_lower:
                topic_bonus = 50
            
            # Exact phrase match
            for phrase in query_phrases:
                if phrase in content_lower:
                    score += 20
                if phrase in section_lower:
                    score += 30
                if phrase in title_lower:
                    score += 40
            
            # Word matches with higher weight
            for word in query_words:
                if len(word) < 3:
                    continue
                word_count = content_lower.count(word)
                if word_count > 0:
                    score += word_count * 3
                if word in section_lower:
                    score += 10
                if word in title_lower:
                    score += 15
            
            # Bonus for multiple matches
            matched_words = sum(1 for word in query_words if len(word) >= 3 and word in content_lower)
            if matched_words >= 2:
                score += matched_words * 5
            
            # Add bonuses
            score += chapter_bonus + topic_bonus
            
            if score > 0:
                results.append({**chunk, "score": score, "is_chapter": is_chapter})
        
        # Sort by score (chapter content gets priority)
        results.sort(key=lambda x: x["score"], reverse=True)
        
        # Return top results, removing the is_chapter flag
        final_results = []
        for r in results[:top_k]:
            del r['is_chapter']
            final_results.append(r)
        
        return final_results
    
    def search(self, query: str, top_k: int = 5):
        """Search using keyword search (fallback to Qdrant if available)"""
        if self.qdrant_client:
            try:
                # Use Qdrant for semantic search
                from qdrant_client.http import models
                
                # Generate embedding using Cohere
                import requests
                
                cohere_response = requests.post(
                    "https://api.cohere.ai/v1/embed",
                    headers={
                        "Authorization": f"Bearer {self.cohere_api_key}",
                        "Content-Type": "application/json"
                    },
                    json={
                        "texts": [query],
                        "model": "embed-english-v3.0",
                        "input_type": "search_query"
                    }
                )
                
                if cohere_response.status_code == 200:
                    embedding = cohere_response.json()["embeddings"][0]
                    
                    # Search Qdrant
                    search_result = self.qdrant_client.search(
                        collection_name="book_content",
                        query_vector=embedding,
                        limit=top_k,
                        with_payload=True
                    )
                    
                    if search_result:
                        return [
                            {
                                "content": r.payload.get("content", ""),
                                "source": r.payload.get("source", ""),
                                "section": r.payload.get("section", ""),
                                "title": r.payload.get("title", ""),
                                "score": r.score
                            }
                            for r in search_result
                        ]
            except Exception as e:
                print(f"Qdrant search failed, falling back to keyword search: {e}")
        
        # Fallback to keyword search
        return self._keyword_search(query, top_k)
    
    def generate_answer(self, query: str, context: str):
        """Generate answer using Google Gemini - ChatGPT style with appropriate length"""
        
        # Try Gemini first
        if self.gemini_api_key:
            try:
                import requests
                
                # Determine appropriate answer length based on query
                query_length = len(query.split())
                if query_length <= 3:
                    length_instruction = "Keep your answer concise and focused (2-3 short paragraphs)."
                elif query_length <= 6:
                    length_instruction = "Provide a moderate answer with key details (3-4 paragraphs)."
                else:
                    length_instruction = "Provide a comprehensive answer with good detail (4-5 paragraphs)."
                
                full_prompt = f"""You are a friendly, knowledgeable AI tutor for a Physical AI and Humanoid Robotics textbook. Answer student questions in a natural, conversational style like ChatGPT.

RELEVANT TEXTBOOK CONTENT:
{context}

STUDENT'S QUESTION: {query}

IMPORTANT GUIDELINES:
- Write in a natural, conversational tone - like a helpful human tutor explaining concepts
- DO NOT use markdown headings like "###" or section titles from the textbook
- DO NOT say "Based on the textbook content" or mention sources explicitly
- DO NOT copy the textbook text verbatim - explain it in your own words
- {length_instruction}
- Use clear, focused paragraphs - avoid unnecessary repetition
- If the textbook content doesn't have enough information, briefly say so and share what you can
- Use simple examples when helpful, but keep them brief
- Keep the tone friendly and educational

Your response:"""

                response = requests.post(
                    f"https://generativelanguage.googleapis.com/v1/models/gemini-2.5-flash:generateContent",
                    headers={"Content-Type": "application/json"},
                    json={
                        "contents": [{
                            "parts": [{"text": full_prompt}]
                        }],
                        "generationConfig": {
                            "temperature": 0.6,
                            "maxOutputTokens": 800,
                            "topP": 0.85,
                            "topK": 40
                        }
                    },
                    params={"key": self.gemini_api_key}
                )
                
                if response.status_code == 200:
                    result = response.json()
                    if "candidates" in result and len(result["candidates"]) > 0:
                        answer = result["candidates"][0]["content"]["parts"][0]["text"]
                        # Clean up any remaining markdown headings
                        answer = answer.replace("### ", "").replace("## ", "").replace("# ", "")
                        return answer
                elif response.status_code == 429:
                    print("[INFO] Gemini quota exceeded, using fallback")
                else:
                    print(f"Gemini API error: {response.status_code} - {response.text}")
                    
            except Exception as e:
                print(f"Gemini API error: {e}")
        
        # Fallback: Generate natural response from context directly
        return self._generate_fallback_answer(query, context)
    
    def _generate_fallback_answer(self, query: str, context: str):
        """Generate a natural-sounding answer from context without LLM - concise version"""
        # Extract key information from context
        sections = context.split('###')
        relevant_content = []
        
        for section in sections:
            if section.strip():
                # Remove source markers
                lines = section.strip().split('\n')
                clean_lines = []
                for line in lines:
                    if not line.strip().startswith('(from') and not line.strip().startswith('For more details'):
                        clean_lines.append(line)
                
                content = '\n'.join(clean_lines).strip()
                if content:
                    relevant_content.append(content)
        
        if not relevant_content:
            return "I couldn't find specific information about this topic in the project. Please try rephrasing your question."
        
        # Build natural response - keep it concise
        query_length = len(query.split())
        if query_length <= 3:
            intro = f"Good question! "
            max_sections = 1
        elif query_length <= 6:
            intro = f"Great question! Here's what the project says about {query}:\n\n"
            max_sections = 2
        else:
            intro = f"That's an interesting question! Let me explain based on the project content:\n\n"
            max_sections = 2
        
        # Combine the most relevant content (limited for brevity)
        main_content = []
        for i, content in enumerate(relevant_content[:max_sections]):
            # Clean up the content
            cleaned = content.strip()
            # Remove leading headings that are just titles
            lines = cleaned.split('\n')
            if lines and lines[0].strip() and len(lines[0].strip()) < 100:
                lines = lines[1:]
            cleaned = '\n'.join(lines).strip()
            
            # Truncate long content
            if len(cleaned) > 400:
                cleaned = cleaned[:400] + "..."
            
            if cleaned:
                main_content.append(cleaned)
        
        if main_content:
            body = '\n\n'.join(main_content)
            # Clean up multiple newlines
            import re
            body = re.sub(r'\n{3,}', '\n\n', body)
            return intro + body
        
        return "I found some relevant information, but I'm having trouble extracting a clear answer. Could you try rephrasing your question?"

# Initialize RAG system
print("=" * 60)
print("Initializing RAG System with Cohere + Qdrant + Gemini")
print("=" * 60)
rag_system = RAGSystem()
print("=" * 60)

@app.get("/")
def root():
    return {
        "message": "Robotics Textbook RAG API",
        "status": "running",
        "documents_loaded": len(rag_system.documents),
        "chunks": len(rag_system.chunks)
    }

@app.get("/health")
def health():
    return {
        "status": "healthy",
        "documents_loaded": len(rag_system.documents),
        "chunks": len(rag_system.chunks),
        "qdrant_connected": rag_system.qdrant_client is not None,
        "gemini_available": rag_system.gemini_api_key is not None,
        "cohere_available": rag_system.cohere_api_key is not None
    }

@app.post("/query", response_model=QueryResponse)
def query_endpoint(request: QueryRequest):
    """Main RAG chatbot endpoint"""
    try:
        # Search for relevant content
        results = rag_system.search(request.query, request.top_k)
        
        if not results:
            return QueryResponse(
                answer="I couldn't find relevant information in the textbook. Please try rephrasing your question. You can ask about Physical AI, Robotics, Humanoids, Sensors, Control Systems, Motion Planning, or any topic from the textbook.",
                sources=[],
                confidence=0.0
            )
        
        # Build context from results
        context_parts = []
        sources = []
        
        for r in results:
            section_info = f"### {r.get('section', 'Content')} (from {r.get('title', 'Unknown')})\n\n"
            content = r["content"][:600]
            if len(r["content"]) > 600:
                content += "..."
            context_parts.append(section_info + content)
            
            if r["source"] not in sources:
                sources.append(r["source"])
        
        context = "\n\n".join(context_parts)
        
        # Generate answer using Gemini
        answer = rag_system.generate_answer(request.query, context)
        
        # Calculate confidence
        max_score = results[0]["score"] if results else 0
        confidence = min(0.5 + (max_score * 0.02), 0.95)
        
        return QueryResponse(
            answer=answer,
            sources=sources[:5],
            confidence=confidence
        )
        
    except Exception as e:
        print(f"Query error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/chapters")
def list_chapters():
    """List all available documents"""
    return {"documents": list(rag_system.documents.keys())}

@app.get("/search/stats")
def search_stats():
    """Get statistics about loaded content"""
    dir_counts = {}
    for doc in rag_system.documents.keys():
        parts = doc.split(os.sep)
        if parts:
            top_dir = parts[0]
            dir_counts[top_dir] = dir_counts.get(top_dir, 0) + 1
    
    return {
        "total_documents": len(rag_system.documents),
        "total_chunks": len(rag_system.chunks),
        "by_directory": dir_counts,
        "all_files": sorted(list(rag_system.documents.keys()))
    }

if __name__ == "__main__":
    import uvicorn
    print("\n[OK] Starting Robotics Textbook RAG API...")
    print(f"[INFO] Loaded {len(rag_system.documents)} documents with {len(rag_system.chunks)} searchable chunks")
    print("[INFO] API Docs: http://localhost:8000/docs")
    print("[INFO] Chat endpoint: POST http://localhost:8000/query")
    print("[INFO] Stats: http://localhost:8000/search/stats")
    print("=" * 60)
    uvicorn.run(app, host="0.0.0.0", port=8000)
