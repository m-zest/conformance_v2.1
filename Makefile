.DEFAULT_GOAL := help
COMPOSE := docker compose

help:  ## Show this help
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  %-14s %s\n", $$1, $$2}'

up:  ## Build and start the full stack
	$(COMPOSE) up -d --build
	@echo ""
	@echo "  Dashboard        http://localhost:8080   (admin@meridian.example / see ADMIN_PASSWORD)"
	@echo "  Sample tool      http://localhost:8090"
	@echo "  Gateway          http://localhost:8000"

down:  ## Stop the stack and keep the data
	$(COMPOSE) down

reset:  ## Stop the stack and delete all data
	$(COMPOSE) down -v

logs:  ## Follow the gateway log
	$(COMPOSE) logs -f gateway

ps:  ## Show service status
	$(COMPOSE) ps

guard:  ## Start the optional Llama Guard service (set GUARD_LLM_ENABLED=true in .env)
	$(COMPOSE) --profile guard up -d

examples:  ## Send a few example requests through the gateway
	./scripts/send-examples.sh

verify:  ## Verify the audit ledger from the command line
	$(COMPOSE) exec gateway python -m app.cli verify-ledger

test:  ## Run the backend test suite locally
	cd backend && python -m pytest -q

# Routing commands use the routing override; on a live installation COMPOSE_FILE in .env already names it.
ROUTING := $(COMPOSE) $(if $(shell grep -s '^COMPOSE_FILE=.*routing' .env),,-f docker-compose.yml -f docker-compose.routing.yml)
EVAL := $(ROUTING) --profile eval run --rm $(if $(EVAL_MAX_USD),-e EVAL_MAX_USD=$(EVAL_MAX_USD),) eval
CONFIRM := $(if $(YES),--yes,)
RUN ?= pilot

routing-up:  ## Start the stack with routing (LiteLLM tiers; simulator tiers unless .env says otherwise)
	$(ROUTING) up -d --build

routing-test:  ## Routing tests with coverage, lint and type checks
	cd backend && python -m pytest -q tests/test_routing.py --cov=app/routing --cov-report=term-missing --cov-fail-under=90
	cd backend && ruff check app/routing tests/test_routing.py && python -m mypy app/routing

openlit-password:  ## Replace OpenLIT's default sign-in with a random password (stored in .env)
	./scripts/set-openlit-password.sh

eval-build:  ## Build the sandbox and evaluation images
	$(ROUTING) --profile eval build sandbox eval

eval-check:  ## Send one short request to every model group and show which answer
	$(EVAL) check

eval-fetch:  ## Download the benchmark files and pin their checksums in eval/datasets/lock.json
	$(EVAL) fetch

eval-selfcheck:  ## Grade every reference solution in the sandbox; failing tasks are excluded
	$(EVAL) selfcheck

eval-pilot:  ## Pilot: 20 tasks per suite, 6 candidates, 1 sample; prints a cost estimate and asks first
	$(EVAL) pilot $(CONFIRM)

eval-label:  ## Full labelling run and final report; prints a cost estimate and asks first
	$(EVAL) label $(CONFIRM)

eval-report:  ## Rebuild a report from the cache without calling any model (RUN=pilot|full|quick)
	$(EVAL) report --run $(RUN)

eval-router:  ## Train and evaluate the difficulty router on a run's labels, no model calls (RUN=pilot|full)
	$(EVAL) router --run $(RUN)

otp-run:  ## Route OTP's tasks, score against OTP's light/medium/heavy labels (MAPPING=config/otp.mapping.yaml)
	$(EVAL) otp --mapping $(or $(MAPPING),config/otp.mapping.yaml) $(if $(TAU),--tau $(TAU),)

eval-judge:  ## LLM-as-judge baseline: cost estimate only, no model call
	$(EVAL) judge

eval-judge-run:  ## LLM-as-judge baseline, paid: GROUP=cand-... YES=1, capped by EVAL_MAX_USD
	$(EVAL) judge --group $(GROUP) $(CONFIRM)

eval-inspect:  ## Evidence for a model's failed answers, from the cache (RUN=pilot|full, GROUP=cand-...)
	$(EVAL) inspect --run $(RUN) $(if $(GROUP),--group $(GROUP),)

eval-quick:  ## Pipeline check on the bank tickets with the configured tiers
	$(EVAL) quick --suites tickets

eval-check-cache:  ## Prove the cache and reports hold no keys, headers or credentials
	$(EVAL) check-cache

eval-test:  ## Evaluation and sandbox tests, lint and type checks (no Docker needed)
	cd eval && python -m pytest -q tests --cov=conformance_eval --cov=sandbox_server --cov-report=term --cov-fail-under=90
	cd eval && ruff check conformance_eval tests ../sandbox/sandbox_server && python -m mypy conformance_eval

.PHONY: help up down reset logs ps guard examples verify test routing-up routing-test eval-build eval-check eval-inspect eval-router eval-judge eval-judge-run otp-run \
	eval-fetch eval-selfcheck openlit-password eval-pilot eval-label eval-report eval-quick eval-check-cache eval-test
