MINI CHANGE CYCLE
NeuroTrust Quick Fix (kleine Änderungen ohne Strukturumbau)

Vorher: sauber starten

git status
git pull


Ändern (kleine Fixes: Text, YAML-Tweak, kleiner Bugfix)

Prüfen, was du geändert hast

git diff


Preflight (wenn NeuroTrust betroffen ist)

scripts/ops/preflight.sh neurotrust


Stagen (nur die betroffenen Dateien)

git add path/zur/datei
git status
git diff --cached


Commit

git commit -m "neurotrust: quick fix <kurz>"


Push

git push


Wenn du nach dem Push nochmal vergleichen willst

git log --oneline -n 10
git diff HEAD~1..HEAD