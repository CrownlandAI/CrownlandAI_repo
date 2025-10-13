**Warum das Blueprint-tauglich ist**

-   **Blue/Green-Umschaltung:** Symlink + Nginx-Toggle → risikofreies
    Deploy, sofort reversibel.
-   **Stabile Pfadverträge:** Code denkt immer
    „/home/ubuntu/CrownlandAI", wir wechseln nur das Ziel. Kein
    Umbenennen, kein Flickwerk.
-   **Getrennte Laufzeitumgebungen:** Eigenes venv, eigener
    systemd-Dienst/Port → keine Seiteneffekte.
-   **Realtime-Readiness:** Nginx mit */ws*-Upgrade, separater
    Health-Pfad und Test-Namespace */new/*.
-   **Konfig-Disziplin:** *.env* + feste Ordnerstruktur → duplizierbar
    für weitere Bots/Instanzen.
-   **Vendor-agnostisch:** Funktioniert mit OpenAI-Realtime, 11labs u.
    a.; Streaming bleibt identisch, nur Adapter tauschen.

**Wiederverwendbar für eure Modi**

-   **t2t, v2t, v2v, Single- oder Multi-Voice:** gleicher
    Server-Unterbau; nur Backend-Endpunkte/Adapter wechseln.
-   **Weitere Bots:** einfach neue Projektwurzel
    */home/ubuntu/\<Bot\>\_new*, eigener Dienst (Port), eigenes
    Toggle-Snippet.

**Was noch fehlt, damit es "Blueprint-grade" ist**

-   **Observability:** strukturierte Logs (uvicorn access/error),
    Nginx-Logs, *logrotate*, einfache Dashboards (z. B. Promtail/Loki
    oder journald-Filter).
-   **State & Jobs:** DB/Cache (Postgres/Redis) für
    Sessions/Embeddings-Index, Queue für PDF-Exports (kein Blocken im
    Realtime-Pfad).
-   **Limits & Sicherheit:** sinnvolles *proxy_read_timeout*,
    *client_max_body_size*, optional *limit_req*, *ufw*/*fail2ban*.
-   **Releases:** Versionierung der NEW-Ordner (z. B. *\_new_r1*,
    *\_new_r2*) + kurzer Rollback-Plan.
-   **Secrets-Handling:** *.env* reicht, professioneller mit sops/Vault
    (optional).
