docker run --rm --name architect-assistant \
  -p 7860:7860 \
  --env-file ./.env \
  --add-host=host.docker.internal:host-gateway \
  -e OLLAMA_BASE_URL=http://host.docker.internal:11434/v1 \
  -e LANGFUSE_BASE_URL=http://host.docker.internal:3000 \
  architect-assistant
