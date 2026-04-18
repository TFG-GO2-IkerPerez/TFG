.PHONY: bootstrap build dev-up sim-up sim-scenarios voice-up whisper-up vosk-up hw-up release-up release-validate release-validate-cold hw-release-up cold-reset down test shell

bootstrap:
	./scripts/bootstrap_dev.sh

build:
	./scripts/build_docker_stack.sh

dev-up:
	TFG_REPO_ROOT=$$(pwd) docker compose -f compose/compose.yaml --profile dev up -d dev-shell

sim-up:
	./scripts/run_mock_stack.sh

sim-scenarios:
	./scripts/run_mock_scenarios.sh

voice-up:
	TFG_REPO_ROOT=$$(pwd) docker compose -f compose/compose.yaml --profile voice up -d voice-gateway-mock

whisper-up:
	TFG_REPO_ROOT=$$(pwd) docker compose -f compose/compose.yaml --profile asr-whisper up -d ros-mock-stack voice-gateway-whisper

vosk-up:
	TFG_REPO_ROOT=$$(pwd) docker compose -f compose/compose.yaml --profile asr-vosk up -d ros-mock-stack voice-gateway-vosk

hw-up:
	./scripts/run_hw_stack.sh

release-up:
	TFG_RELEASE_IMAGE=$${TFG_RELEASE_IMAGE:-ghcr.io/tfg-go2-ikerperez/robot-release:stable} docker compose -f compose/compose.yaml --profile release up -d voice-gateway-release

release-validate:
	./scripts/validate_ghcr_release.sh

release-validate-cold:
	./scripts/cold_reset_tfg_docker.sh
	./scripts/validate_ghcr_release.sh

cold-reset:
	./scripts/cold_reset_tfg_docker.sh

hw-release-up:
	./scripts/run_hw_release.sh

down:
	./scripts/down_tfg_stack.sh

test:
	./scripts/validate_repo.sh

shell:
	TFG_REPO_ROOT=$$(pwd) docker compose -f compose/compose.yaml run --rm dev-shell bash
