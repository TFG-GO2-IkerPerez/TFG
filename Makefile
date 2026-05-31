.PHONY: bootstrap build dev-up sim-up sim-scenarios voice-demo voice-nav2-demo voice-nav2-stop voice-nav2-smoke voice-nav2-contract-smoke voice-nav2-desktop voice-up whisper-up vosk-up openai-up hw-up release-up release-validate release-validate-cold hw-release-up cold-reset down test repo-audit shell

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

voice-demo:
	bash ./scripts/run_voice_demo.sh

voice-nav2-demo:
	bash ./scripts/run_voice_nav2_demo.sh

voice-nav2-stop:
	bash ./scripts/stop_voice_nav2_demo.sh

voice-nav2-smoke:
	bash ./scripts/smoke_voice_nav2_motion.sh

voice-nav2-contract-smoke:
	bash ./scripts/smoke_voice_nav2_contract.sh

voice-nav2-desktop:
	bash ./scripts/install_v2_visualizacion_desktop.sh

voice-up:
	TFG_REPO_ROOT=$$(pwd) docker compose -f compose/compose.yaml --profile voice up -d voice-gateway-mock

whisper-up:
	TFG_REPO_ROOT=$$(pwd) docker compose -f compose/compose.yaml --profile asr-whisper up -d ros-mock-stack voice-gateway-whisper

vosk-up:
	TFG_REPO_ROOT=$$(pwd) docker compose -f compose/compose.yaml --profile asr-vosk up -d ros-mock-stack voice-gateway-vosk

openai-up:
	TFG_REPO_ROOT=$$(pwd) docker compose -f compose/compose.yaml --profile asr-openai up -d ros-mock-stack voice-gateway-openai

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

repo-audit:
	bash ./scripts/audit_public_repo.sh
	git diff --check

shell:
	TFG_REPO_ROOT=$$(pwd) docker compose -f compose/compose.yaml run --rm dev-shell bash
