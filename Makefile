.PHONY: help up down fresh logs ps build seed demo verify test smoke open clean

help:            ## Show this help
	@grep -E '^[a-z-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-10s\033[0m %s\n",$$1,$$2}'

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

seed:            ## Populate a realistic demo dataset
	python3 scripts/seed_demo.py

smoke:           ## Check every service answers through the gateway
	bash scripts/smoke.sh

demo:            ## Scripted walkthrough of the main flows
	bash scripts/demo.sh

verify:          ## Acceptance: all 39 user stories + UI contract
	python3 scripts/verify_all_stories.py && python3 scripts/verify_ui.py

test:            ## Unit tests in every service container
	@for s in identity profile catalog order wallet review trading forum festival media notification achievements; do \
		printf "%-14s " "$$s"; docker compose exec -T $$s pytest -q 2>&1 | tail -1; done

open:            ## Open the web client
	open http://localhost:3001 || xdg-open http://localhost:3001

clean:           ## Remove containers, volumes and built images
	docker compose down -v --rmi local
