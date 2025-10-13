# Crownland Architecture -- Leitfaden für Jan

**Ziel:** Dir zeigen, warum unser Ansatz nicht „Prompt + API", sondern
**Betriebslogik** ist -- und wie du ihn technisch sauber, reproduzierbar
und ohne Flickenteppich umsetzt.

## 1) Was hier wirklich neu ist

-   **CAB/BR/EC = Betriebsebene.**\
    *Crownland Architecture Blueprint*, *Behaviour Rules*, *Ethics Core*
    sind keine Konfigtexte, sondern **laufzeitwirksame Regeln**. Du
    baust die Pipeline so, dass **jede Antwort** diese Regeln
    **erzwingt** -- Phase für Phase.
-   **Phase statt Freistil.**\
    CAB verlangt einen festen Ablauf (Rolle/Ziel → Ton → Logik →
    **Embeddings** → Export). Keine Phase wird übersprungen oder
    „zusammengekürzt".
-   **Persona ist Routing, nicht Dekoration.**\
    Persona/Voice wird **serverseitig** gemappt (Router), nicht im
    Frontend umgeschaltet und nicht als „Stilwunsch" im Prompt
    angehängt.
-   **Ethik vor Ausspielung.**\
    Der Ethics-Hook sitzt **vor** TTS/Output. Block/Redirect passiert in
    der Pipeline, nicht nachträglich.

## 2) Warum die klassische Sicht hier scheitert

-   Klassisch: *„Input → LLM → Output"*, optional etwas Prompt-Text.\
    Crownland: **Prozessmaschine** mit Phasen, Personas, Embeddings und
    Policy-Gate -- plus **Echtzeit-Orchestrierung** (Stream, Interrupt,
    Reconnect).
-   Wenn man CAB/BR/EC wie „Kontexttext" behandelt, entsteht **Drift**:
    heute so, morgen anders. Der Router, die Phasen-Checks und der
    Ethics-Hook fehlen -- Ergebnis wirkt „unzuverlässig".

## 3) Pipeline in Echtzeit (High-Level)

-   **Pfad:** *ASR(partials) → LLM(stream) → TTS(stream)* (bei
    Textstart: *LLM→TTS*).
-   **Turn-State-Machine:** *Listening → Thinking → Speaking* mit
    **Barge-in** (hartes Stoppen, sauberes Resume).
-   **Persona-Router:** Tag vom LLM → **Voice-ID** (Altman, Anand,
    Young, Sun, plus Neutral-Fallback).
-   **Embeddings (Phase 5):** Abfrage **bevor** die Antwort streamt bzw.
    parallel, aber deterministisch integriert.
-   **Ethics-Hook:** Filter **vor** TTS.
-   **Akzeptanz (Richtwerte):** Start-to-Speak p95 ≤ **250 ms**,
    Persona-Switch ≤ **300 ms**, Interrupt-Stop ≤ **150 ms**.

## 4) Realtime-Contract (Kurzfassung, **muss**)

-   **Ein Takt:** ein Event-Loop für Audio & Stream (kein
    Doppel-Herzschlag).
-   **Format:** PCM16, 16 kHz, mono, **20 ms Frames** (320 Samples).
-   **Transport:** WebSocket Full-Duplex, *TCP_NODELAY*, kein
    permessage_deflate.
-   **Jitter/Backpressure:** in/out-Buffer, Stop/Slow bei Stau; harte
    Timeouts (Turn, API-Call).
-   **Pre-warm & Reuse:** Sessions für LLM/11labs/ASR warmhalten;
    11labs-Session wiederverwenden.
-   **Reconnect+Resume:** bei Abbruch sofort wieder dran, mit letzter
    Token-/Audio-Position.
-   **Neutral-Fallback:** bei TTS-Delay → Neutral-Voice, ohne Turn zu
    verlieren.
-   **Metriken/Trace:** RTT, Queue-Längen, Tokens/ms, Frames/s;
    Session-ID/Turn-ID/Persona loggen.

## 5) Dein Arbeitsablauf (schrittweise, **ohne** Patchwork)

1.  **.env füllen** (Keys, Voice-IDs, Latenz-Parameter) -- **keine**
    Secrets im Code.
2.  **Persona-Registry & Router** implementieren (Persona-Tag →
    Voice-ID).
3.  **Streaming-Controller** (WS-Server): Token-Chunks **sofort** an
    TTS, 20 ms-Frames, Backpressure.
4.  **State-Machine & Interrupt**: harter Stopp, Out-Queue leeren,
    Resume an Satz-Cut.
5.  **Embeddings-Loader** (Index + Store) in **Phase 5** einhängen.
6.  **Ethics-Hook** vor TTS (block/redirect).
7.  **Metriken/Logs** (Basiswerte) + **Akzeptanztests** gegen die
    p95-Ziele.
8.  **Deploy** ins **neue** Projektroot, Service neu starten, **Toggle**
    für Live-Umschaltung.

## 6) Was du bewusst **nicht** tust

-   Keine CAB/BR/EC-„Vereinfachung" oder Phasen-Mischung.
-   Kein Persona-Wechsel im Frontend; kein „Stil-Prompten".
-   Kein hartcodiertes Tuning im Code (alles per *.env*).
-   Keine Nginx-Direktänderungen am Umschalt-Mechanismus.

## 7) Server-Kurzbriefing (bedienen, nicht verbiegen)

-   **Projektroot (NEW):** */home/ubuntu/CrownlandAI_new* -- hier liegt
    dein Code, eigenes *venv*.
-   **Service:** *crownland-new.service* (bindet auf *127.0.0.1:8002*).
-   **Blue/Green-Toggle:** *sudo crownland-toggle {new\|old}* wechselt
    Root/WS zentral (Nginx-Include).\
    Tests: */health*, Header *X-Crownland-Upstream: new*, */new/health*
    bleibt zusätzlich erreichbar.

## 8) Definition of Done (messbar)

-   Start-to-Speak p95 ≤ **250 ms**
-   Interrupt-Stop ≤ **150 ms**
-   Persona-Switch ≤ **300 ms** (ohne Re-Handshake)
-   Embedding-Lookup ≤ **50 ms** lokal
-   Keine Phase-Verletzung (CAB), keine Policy-Leaks (EC), saubere
    Logs/Metriken

## 9) Häufige Fehlerbilder → Maßnahmen

-   **„Lag" beim Sprechen:** kein *TCP_NODELAY*, Sammeln statt Stream;
    fix: Token-Eager + 20 ms-Frames.
-   **Abgeschnittene Silben:** Interrupt ohne Queue-Clear; fix: Stop +
    Queue-Leerung + Resume an Pause.
-   **Voice/Persona driftet:** Mapping fehlt im Server; fix: zentraler
    Router, nicht via Prompt.
-   **Kaltstart-Verzug:** fehlendes Pre-warm/Session-Reuse; fix:
    Sessions erhalten.
-   **„Mal so, mal so"-Antworten:** Phasen-Checks/Embeddings nicht fest
    verdrahtet; fix: Phase-Gates erzwingen.

## 10) Warum das Sinn macht

Du arbeitest nicht gegen wechselnde Prompts, sondern **innerhalb eines
Vertrages**. Die Architektur nimmt dir Chaos ab: klare Pfade,
reproduzierbare Deploys, schnelle Rollbacks -- und ein
Realtime-Verhalten, das messbar stabil bleibt.
