# **CrownlandAI Architecture Overview -- Lay Version (für interessierte Laien)**

## Was ist CrownlandAI?

CrownlandAI ist kein „Chatbot" im herkömmlichen Sinn.\
Es ist eine **strukturierte Systemarchitektur**, mit der sprechende,
verständnisfähige und ethisch abgesicherte KI-Instanzen gebaut werden --
so, dass sie **nicht improvisieren**, sondern **nachvollziehbar
handeln**.

Statt einem Prompt + Antwort-Verhältnis arbeitet CrownlandAI mit:

-   **Verbindlichen Rollen** (z. B. The Voice, NeuroTrust, ClearAccess)
-   **Systemprompts, die nicht verändert werden**
-   **Verhaltensregeln**, die bestimmen, wie eine Antwort auszusehen hat
    -- strukturell, sprachlich, moralisch
-   **Fehlerkontrolle auf Systemebene**, nicht auf Chat-Ebene

## Was ist anders als bei klassischen Bots?

### Klassisch:

-   Prompt rein → Antwort raus
-   Entwickler verändert, probiert, testet, hofft auf Konsistenz
-   GPT verhält sich oft unkontrolliert, situationsabhängig, wiederholt
    sich, oder driftet

### CrownlandAI:

-   Die KI antwortet **nicht aus einem Modell**, sondern **aus einem
    strukturierten Verhalten**

-   Jeder Bot ist durch ein **Runbook vollständig definiert**

-   Systemfehler wie „Port belegt" oder „API tot" führen nicht zu
    Abstürzen -- sondern zu einer Stimme, die freundlich sagt:

    „Wir sind gerade offline. Versuch es gleich nochmal."

## Warum das relevant ist

Weil es zeigt:\
**Mensch-Maschine-Kommunikation muss nicht unberechenbar sein.**\
Mit CrownlandAI ist jede Antwort prüfbar, jeder Prozess auditierbar,
jede Stimme kontrollierbar.

Und jeder Bot -- ob Arzt, Interviewofficer oder Architekt -- kann
**reproduzierbar gebaut werden**, auf einer festen Logik, statt auf
Hoffnung.

# ? **CrownlandAI Architecture Overview -- Technical Version (für Entwickler:innen)**

## Kurzfassung für Entwickler:innen

CrownlandAI ist eine **deterministische, API-gesteuerte
KI-Architektur**, die GPT-Modelle (z. B. GPT-4o) und TTS-Systeme (z. B.
ElevenLabs) **nicht als Dienste**, sondern als **reine
Funktionseinheiten** behandelt.

Alles Verhalten wird über:

-   **Systemprompts (readonly)**
-   **Verhaltensmodule (BR)**
-   **CAB-konforme Runbooks**
-   **Persona-Router**
-   **Fallback-Mechanik**
-   **Hash-Sicherung + Statussteuerung**

gesteuert -- nicht über klassische App-Logik, nicht über Retry-Logik.

## Entscheidende Unterschiede zur Standardentwicklung

  -------------------------------- -----------------------------------------
  Prompt als Hauptsteuerung        Systemprompt + Rules + Embeddings
  Flexible Sessions                deterministische Sessionlogik
  Retry bei Fehlern                Fallback-Audio per Persona
  API frei konfigurierbar          CAB Execution Barrier + *.status*
  Sessionfluktuation               Sessionverlauf ist Teil der Architektur
  Entwickler macht Try-and-Error   Entwickler implementiert ein Runbook
  -------------------------------- -----------------------------------------

## Technisch realisiert mit:

-   FastAPI (modular per */api/\<bot\>/...*)
-   systemd-Template-Start mit *ExecStartPre*-Validierung
-   Sessionlogging als JSONL pro Bot
-   verify_bot.py prüft Livefähigkeit in 10 Dimensionen
-   preflight.sh garantiert: kein Zombieprozess, kein Port-Fehler, kein
    Drift
-   Persona & io_mode sind Teil der Systemsteuerung, nicht der UI
-   Systemnachrichten werden durch `build_system_message` aufgebaut:
    kompletter Systemprompt ohne Truncation + vollumfängliche
    Governance-Dokumente (CAB/Behaviour/Ethics) werden vor jedem LLM-Call
    injiziert

## Ergebnis:

-   Jeder Bot ist ein vollständig isoliertes, reproduzierbares KI-Modul
-   Jeder Fehler erzeugt eine sprechende Antwort -- nicht einen
    Stacktrace
-   Jeder GPT-Output ist CAB-validiert, embedding-gestützt und
    persona-gesteuert
-   Kein Bot improvisiert. Kein Bot driftet. Kein Bot ratet.
