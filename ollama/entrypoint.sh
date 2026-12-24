#!/bin/sh
# starts the ollama server, pulls the model into the (persistent) model dir if it is not there yet, then stays up.
set -eu
MODEL="${OLLAMA_MODEL:-qwen3:4b}"

ollama serve &
SERVER=$!
trap 'kill $SERVER 2>/dev/null' TERM INT

# wait for the api
i=0
until ollama list >/dev/null 2>&1; do
  i=$((i + 1))
  [ "$i" -gt 60 ] && echo "ollama did not start" && exit 1
  sleep 1
done

if ollama list | grep -q "^${MODEL}[[:space:]]"; then
  echo "model ${MODEL} already present"
else
  echo "pulling ${MODEL} (first start only)"
  ollama pull "${MODEL}"
fi
touch /tmp/model-ready
echo "ready: ${MODEL}"
wait $SERVER
