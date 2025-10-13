
# CrownlandAI – Perlenkette „The Voice“ (Hybridmodell, 4 Personas)
**Ablauf einer vollständigen POST /answer-Anfrage mit Hybrid-Embedding und TTS**  
Stand: 2025-09-20  
Modell: GPT-4.0, The Voice, 4 Personas (Altman, Anand, Young, Sun)  

---

## 🔁 Ablaufstruktur (Perlenkette) – Input bis Audio-Output

### 1. **answer.py**
▶ Einstiegspunkt für POST /api/thevoice/answer  
▶ Nimmt die Anfrage entgegen, prüft Prompt (leer/ungültig), führt Embedding-Filterung durch (`embedding_guard`)  
▶ Ruft:
- `persona_manager.py` → aktive Persona (Name, Modus, Stimme)
- `embeddings.py` → Chunk-Auswahl via Embedding
- `response.py` → Antworttext (mit/ohne GPT)
- `tts.py` → TTS-Audio  
▶ Liefert: MP3 via `StreamingResponse`【37†source】

---

### 2. **persona_manager.py**
▶ Steuert, welche Persona aktiv ist – inkl. Stimme, Modus (Text/Voice), Voice-ID.  
▶ Bezieht Daten aus `voice_map.yaml`  
▶ Liefert ein `PersonaInfo`-Objekt zurück, das alle Folgeprozesse steuert【42†source】

---

### 3. **embeddings.py**
▶ Leitet die Embedding-Suche ein (Funktion: `select_chunks`)  
▶ Ruft intern:
- `retriever.py` (für fallback) oder
- `faiss_store.py` (für Vektor-Retrieval mit Filters + MMR)  
▶ Entscheidet, ob Persona-spezifisch oder allgemein gesucht wird  
▶ Gibt relevante Chunks (Textausschnitte) zurück【42†source】

---

### 4. **retriever.py**
▶ Falls `faiss.index` nicht nutzbar → fällt zurück auf `meta.json`-Ranking  
▶ Führt einfache Kosinusähnlichkeit mit `embed_query()` durch  
▶ Liefert `Chunk`-Liste, robust gegen Fehler, kein Dummy-Text, aber ggf. leer bei keinem Treffer【36†source】

---

### 5. **faiss_store.py**
▶ Lädt `faiss.index` und `meta.json` aus `data/vectorstore/thevoice/all/`  
▶ Führt Vektorsuche, Filterung nach Persona/Kategorie und MMR-Reranking durch  
▶ Gibt relevante Chunks mit Score und Metadaten zurück【38†source】

---

### 6. **response.py**
▶ Baut Prompt aus: persona_prefix + Grounding-Chunks + Frage  
▶ Wenn API aktiv: sendet Request an GPT-4.0 mit Temperatur, Systemrolle etc.  
▶ Optional: Fallback-Antworten nur aus Grounding oder Persona-Profil  
▶ Bei „The Vancouver Sun“: Ausgabe als HTML-JSON-Artikel【39†source】

---

### 7. **tts.py**
▶ Nimmt den generierten Antworttext und wandelt ihn in Audio um (z. B. ElevenLabs)  
▶ Liefert MP3 zurück an `answer.py`  
▶ Falls fehlschlägt: `fallback.py` spielt statisches Audio ab【37†source】

---

## 🧭 Nebenpfade & Sonderlogik

– **fallback.py**  
▶ Wird aktiv, wenn TTS fehlschlägt oder kein Audio verfügbar ist.

– **anti_austrix_parser.py**  
▶ Greift nur, wenn intent_class = "manipulation" erkannt wird. Optional.  

– **ws_dialog.py / ws_preload.py**  
▶ WebSocket-Handling für Streaming/Dialoge oder Preload-Audio. Kein Einfluss auf den POST-Ablauf.  

– **embedding_index.yaml / voice_map.yaml / persona-profile.yaml**  
▶ Steuerdateien für Embedding-Auswahl, Persona-Mapping, Rollenbeschreibung.

---

## ✅ Wichtig für Debugging
Wenn keine oder irrelevante Embedding-Chunks geliefert werden:
- Prüfe `faiss_store.py`: Ist der Index korrekt geladen?
- Prüfe `retriever.py`: Greift der Fallback korrekt?
- Prüfe `embedding_index.yaml`: Ist die Chunk-Quelle korrekt definiert?
- Prüfe `persona_manager.py`: Ist die Persona korrekt erkannt?
- Prüfe `response.py`: Wird GPT tatsächlich aufgerufen oder nur fallback genutzt?

---
