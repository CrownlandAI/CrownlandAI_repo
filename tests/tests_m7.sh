#!/usr/bin/env bash
echo -n "T1 " ; curl -s http://127.0.0.1:8002/api/thevoice/ethics/status ; echo
echo -n "T2 " ; curl -s http://127.0.0.1:8002/api/thevoice/ethics/text ; echo
echo -n "T3 " ; curl -s http://127.0.0.1:8002/api/thevoice/health ; echo
