.PHONY: bootstrap build dev-up sim-up voice-up whisper-up vosk-up hw-up down test shell

bootstrap:
	./scripts/bootstrap_dev.sh

build:
	./scripts/build_docker_stack.sh

dev-up:
	TFG_REPO_ROOT=$$(pwd) docker compose -f compose/compose.yaml --profile dev up -d dev-shell

sim-up:
	./scripts/run_mock_stack.sh

voice-up:
	TFG_REPO_ROOT=$$(pwd) docker compose -f compose/compose.yaml --profile voice up -d voice-gateway-mock

whisper-up:
	TFG_REPO_ROOT=$$(pwd) docker compose -f compose/compose.yaml --profile asr-whisper up -d ros-mock-stack voice-gateway-whisper

vosk-up:
	TFG_REPO_ROOT=$$(pwd) docker compose -f compose/compose.yaml --profile asr-vosk up -d ros-mock-stack voice-gateway-vosk

hw-up:
	./scripts/run_hw_stack.sh

down:
	TFG_REPO_ROOT=$$(pwd) docker compose -f compose/compose.yaml down --remove-orphans

test:
	./scripts/validate_repo.sh

shell:
	TFG_REPO_ROOT=$$(pwd) docker compose -f compose/compose.yaml run --rm dev-shell bash
