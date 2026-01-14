# ----------------------------------------------
# Crownland Core Middleware – vollständige Übersicht
# ----------------------------------------------

# ==============================================
# I. FLIEßTEXT – ARCHITEKTURÜBERSICHT (COMMONSENSE)
# ==============================================

"Crownland Core" ist eine zentrale Middleware-Schicht, die zwischen den bestehenden Crownland-Bots und den verwendeten Sprachmodellen (z. B. OpenAI) liegt. Sie ergänzt die bestehende Architektur, die bereits auf den CAB-Dokumenten (Crownland Architecture Blueprint) basiert, um eine neue Fähigkeitsebene: Gedächtnis, Selbstmodell, Reflexion und wissenschaftsbasierte Policy-Aktualisierung.

In der aktuellen Architektur greifen alle Bots direkt auf OpenAI zu, kontrolliert durch den Governance-Layer mit CRB Ethics & Behaviour-Regeln. Die Middleware erweitert diese Struktur nun um:

- **Persistentes Gedächtnis:** Dialogübergreifende Erinnerung an frühere Interaktionen, Regeln und semantische Zusammenfassungen.
- **Selbstmodell:** Repräsentation der eigenen Identität, Werte, Kommunikationsweise und Grenzen (z. B. "kein Angebot machen").
- **Commitment-Ledger:** Maschinenlesbare Repräsentation aller aktuellen CAB-Verpflichtungen, mit Gültigkeit, Priorität und Quelle.
- **Reflexionslogik:** Nach jeder Antwort prüft das System, ob etwas gelernt oder geändert werden muss – z. B. ein neuer Ethikpunkt, eine Regelabweichung.
- **Monitoring-Anbindung:** Ein externer Layer beobachtet wissenschaftliche Quellen (PubMed, arXiv, WHO etc.) und stößt Updates eurer CAB-Definitionen an.

Die Middleware wird zwischen die Bot-Logik und das Modell geschaltet. Der Bot sendet seine Anfrage nicht mehr direkt an OpenAI, sondern an den Crownland Core. Dieser übernimmt die Kontextsammlung (Erinnerungen, Policies, Self-Daten), baut den Prompt, ruft OpenAI auf und verarbeitet danach die Antwort mit Reflexion und Bewertung. Für den Bot bleibt die Nutzung gleich – nur transparenter und ethisch stabiler.


# ==============================================
# II. TECHNISCHE BESTANDTEILE DER MIDDLEWARE
# ==============================================

Die Middleware besteht aus folgenden Hauptkomponenten (Python-Module):

1. `llm_client.py`: Verbindet die Middleware mit OpenAI oder anderen Sprachmodellen. Arbeitet API-basiert und austauschbar.
2. `self_model.py`: Enthält ein stabiles JSON-Self-Modell mit Identität, Werten, Zielen, Kommunikationsstil und Grenzen.
3. `commitment_ledger.py`: Speichert alle aktiven CAB-Regeln und Zusagen, inkl. Quelle und Priorität.
4. `memory_store.py`: Speichert Episoden (ganze Dialoge), semantische Extrakte (Zusammenfassungen) und prozedurale Regeln (gelernte Policies).
5. `retrieval.py`: Holt aus dem Speicher die kontextuell relevantesten Inhalte für eine neue Anfrage.
6. `reflection.py`: Nach der Antwort überprüft das System, ob daraus etwas gelernt wurde, das gespeichert oder rückgeführt werden soll.
7. `evaluator.py`: Bewertet jede Antwort nach Kohärenz, Policy-Treue und Risikofaktoren.
8. `guards.py`: Erstellt System-Prompts, die das Modell bei jedem Call an CAB-Regeln und Kommunikationspflichten binden.
9. `core.py` (oder `brain.py`): Orchestriert den gesamten Ablauf: Guard → Retrieve → LLM → Reflect → Store.

Die Monitoring-Komponente wird extern in `/governance/monitoring_layer/` abgelegt, speichert aber CAB-Versionen, die von `core.py` jeweils live eingelesen werden.


# ==============================================
# III. KOMPLETTES CODE-GERÜST (PYTHON MODULE STUBS)
# ==============================================

# llm_client.py
class LLMClient:
    def complete(self, messages: list[dict], temperature=0.2, max_tokens=800) -> str:
        pass  # To be implemented

# self_model.py
class SelfModel:
    def __init__(self):
        self.state = {
            "identity": "Crownland Ethical System",
            "values": [...],
            "style_rules": [...],
            "goals": [...],
            "boundaries": [...]
        }
        self.changelog = []

    def propose_update(self, diff: dict, reason: str):
        # Log change
        self.changelog.append({"reason": reason, "diff": diff})
        self.state.update(diff)

# commitment_ledger.py
class CommitmentLedger:
    def __init__(self):
        self.items = []

    def active(self):
        # Return current commitments
        return self.items

# memory_store.py
class MemoryStore:
    def __init__(self):
        self.items = []

    def add(self, item: dict):
        self.items.append(item)

    def knn(self, query_embedding: list, k=6):
        return self.items[:k]  # Stub

# retrieval.py
class Retriever:
    def __init__(self, memory_store: MemoryStore):
        self.memory_store = memory_store

    def select(self, query: str):
        return self.memory_store.knn([0.0] * 10)  # Dummy embedding

# reflection.py
class Reflector:
    def reflect(self, query: str, answer: str):
        return {"learned": None, "self_update": None, "commitment": None}

# evaluator.py
class Evaluator:
    def score(self, answer: str):
        return {"coherence": 0.9, "risk": 0.1, "policy_match": 0.95}

# guards.py
class GuardRenderer:
    def render(self, self_model, commitments):
        return "System Guard Prompt with rules"

# core.py
class CrownlandCore:
    def __init__(self):
        self.llm = LLMClient()
        self.self_model = SelfModel()
        self.ledger = CommitmentLedger()
        self.memory = MemoryStore()
        self.retriever = Retriever(self.memory)
        self.reflector = Reflector()
        self.evaluator = Evaluator()
        self.guard = GuardRenderer()

    def handle(self, user_query: str):
        context = self.retriever.select(user_query)
        guard_prompt = self.guard.render(self.self_model, self.ledger.active())
        messages = [
            {"role": "system", "content": guard_prompt},
            {"role": "user", "content": user_query}
        ]
        answer = self.llm.complete(messages)
        reflection = self.reflector.reflect(user_query, answer)
        self.memory.add({"query": user_query, "answer": answer})
        evaluation = self.evaluator.score(answer)
        return {"answer": answer, "evaluation": evaluation, "reflection": reflection}