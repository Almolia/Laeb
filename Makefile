.PHONY: help up down fresh logs ps build seed demo verify test smoke open clean tools

# The helper scripts talk to the platform from the HOST (localhost:8000 for the API,
# localhost:9000 for presigned MinIO uploads), so they run in a local virtualenv
# rather than in a container. `make tools` builds it on demand; every target that
# needs it depends on it, so nothing has to be installed by hand.
VENV := .venv
PY   := $(VENV)/bin/python

help:            ## Show this help
	@grep -E '^[a-z-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-10s\033[0m %s\n",$$1,$$2}'

$(VENV)/.ready:
	@echo "→ creating $(VENV) for the helper scripts"
	@python3 -m venv $(VENV)
	@$(VENV)/bin/pip install --quiet --upgrade pip
	@$(VENV)/bin/pip install --quiet httpx pyjwt pika
	@touch $(VENV)/.ready

tools: $(VENV)/.ready   ## Install the Python deps the scripts need

up:              ## Build and start the whole platform
	docker compose up -d --build

down:            ## Stop everything (keeps data)
	docker compose down

fresh:           ## Wipe all data and start clean
	docker compose down -v && docker compose up -d --build

ps:              ## Container status
	docker compose ps

logs:            ## Tail logs — make logs S=order
	docker compose logs -f $(S)

seed: tools      ## Populate a realistic demo dataset
	$(PY) scripts/seed_demo.py

reset:           ## Demo-day command: wipe, rebuild and seed in one go
	$(MAKE) fresh
	@echo "→ waiting for services to become healthy"
	@until [ "$$(docker compose ps --format '{{.Health}}' | grep -c starting)" = "0" ]; do sleep 5; done
	@sleep 15
	$(MAKE) seed

traffic: tools   ## Generate live traffic for the monitoring demo — make traffic ARGS="--errors"
	$(PY) scripts/demo_traffic.py $(ARGS)

k8s-validate: tools  ## Check the Kubernetes manifests are internally consistent
	$(PY) scripts/validate_k8s.py

smoke:           ## Check every service answers through the gateway
	bash scripts/smoke.sh

demo:            ## Scripted walkthrough of the main flows
	bash scripts/demo.sh

verify: tools    ## Acceptance: all 39 user stories + the UI contract
	$(PY) scripts/verify_all_stories.py && $(PY) scripts/verify_ui.py

test:            ## Unit tests in every service container
	@for s in identity profile catalog order wallet review trading forum festival media notification achievements; do \
		printf "%-14s " "$$s"; docker compose exec -T $$s pytest -q 2>&1 | tail -1; done

open:            ## Open the web client
	@open http://localhost:3001 2>/dev/null || xdg-open http://localhost:3001

clean:           ## Remove containers, volumes, built images and the local venv
	docker compose down -v --rmi local
	rm -rf $(VENV)
