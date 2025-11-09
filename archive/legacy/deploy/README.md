Deployment templates for CrownlandAI new stack (Django UI + FastAPI API)

What this provides
- Nginx vHost for crownlandai.ca pointing to the ASGI aggregator
- Systemd override to switch existing crownland@thevoice.service to apps.gateway.asgi:app
- Alternative dedicated service (crownland-site.service) if you prefer a separate unit

Prerequisites
- Python venv at /home/ubuntu/CrownlandAI_new/venv
- Repo at /home/ubuntu/CrownlandAI_new
- config/.env contains at least:
  - DJANGO_DEBUG=0
  - DJANGO_ALLOWED_HOSTS=crownlandai.ca,www.crownlandai.ca
  - DJANGO_SECRET_KEY=<random-long-secret>
  - BIND=127.0.0.1
  - PORT=8002

Database (first run)
  python3 server/crownland_site/manage.py migrate

Option A: Use the existing templated unit (recommended)
1) Copy the override file and reload systemd
   sudo mkdir -p /etc/systemd/system/crownland@thevoice.service.d
   sudo cp deploy/systemd/crownland@thevoice.service.override.conf \
           /etc/systemd/system/crownland@thevoice.service.d/override.conf
   sudo systemctl daemon-reload
   sudo systemctl restart crownland@thevoice.service

2) Verify the service
   sudo journalctl -u crownland@thevoice.service -f
   curl -I http://127.0.0.1:${PORT}/

Option B: Use a dedicated unit (alternative)
1) Copy service and enable
   sudo cp deploy/systemd/crownland-site.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now crownland-site

Nginx vHost
1) Copy and enable
   sudo mkdir -p /etc/nginx/sites-available /etc/nginx/sites-enabled
   sudo cp deploy/nginx/crownlandai.conf /etc/nginx/sites-available/crownlandai.ca
   sudo ln -sf /etc/nginx/sites-available/crownlandai.ca /etc/nginx/sites-enabled/crownlandai.ca

2) Adjust TLS paths if needed (Certbot default is already referenced)

3) Test and reload
   sudo nginx -t && sudo systemctl reload nginx

Notes
- The vHost serves /static/ directly from the Django app’s static folder.
- WebSockets are enabled at /api/thevoice/ws/ and also handled by the default location.
- Remove any legacy includes (e.g. /etc/nginx/crownland/upstream-active.conf) to avoid conflicts.
