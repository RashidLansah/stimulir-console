from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]


def _read(path: str) -> str:
    return (REPO_ROOT / path).read_text(encoding="utf-8")


def test_release_tag_triggers_prod_backend_deploy() -> None:
    workflow = _read(".github/workflows/release-all.yml")

    assert "tags:" in workflow
    assert "'v*.*.*'" in workflow
    assert "uses: ./.github/workflows/deploy-backend.yml" in workflow
    assert "environment: prod" in workflow


def test_backend_deploy_builds_execution_engine_and_enables_prod_tool_sidecars() -> None:
    workflow = _read(".github/workflows/deploy-backend.yml")

    assert (
        'build_and_push_one "stimulir-agent-browser-service" '
        "docker/browser-service docker/browser-service/Dockerfile"
    ) in workflow
    assert 'EXTRA_ARGS+=(-var "execution_engine_enable_tool_sidecars=true")' in workflow
    assert '-var "image_tag=${IMAGE_TAG}"' in workflow


def test_embedded_doccli_pool_guard_is_baked_into_execution_engine_image() -> None:
    dockerfile = _read("docker/browser-service/Dockerfile")

    assert "FROM ghcr.io/tosi-n/doccli:v0.1.2 AS doccli_runtime" in dockerfile
    assert 'Path("/opt/tools/doccli/app/db.py")' in dockerfile
    assert "pool_pre_ping" in dockerfile
    assert "pool_recycle" in dockerfile
    assert "DOCCLI_PROCESS_INLINE" in dockerfile


def test_prod_execution_engine_exposes_doccli_health_when_tool_sidecars_enabled() -> None:
    terraform = _read("infra/terraform/env/prod/main.tf")

    assert "EXECUTION_ENGINE_ENABLE_DOCCLI" in terraform
    assert "DOCCLI_PROCESS_INLINE" in terraform
    assert "DOCCLI_DATABASE_URL" in terraform
    assert "HYBRIE_API_URL" in terraform
    assert "curl -fsS http://localhost:8003/health" in terraform


def test_execution_engine_entrypoint_backfills_doccli_hybrie_url_from_agent_model_base() -> None:
    entrypoint = _read("docker/browser-service/docker-entrypoint.sh")

    assert 'if [ -z "${HYBRIE_API_URL:-}" ] && [ -n "${AGENT_MODEL_BASE_URL:-}" ]; then' in entrypoint
    assert 'export HYBRIE_API_URL="${AGENT_MODEL_BASE_URL%/v1}"' in entrypoint
