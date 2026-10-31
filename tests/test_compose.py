"""M17.1: static checks of the demo files (ADR-042). Text only: no YAML library, no Docker."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
DOCKERFILES = [ROOT / "Dockerfile", ROOT / "ui" / "Dockerfile"]
EXACT_TAG = re.compile(r":\d+\.\d+\.\d+")

# What the Dockerfile COPYs and the services read: .dockerignore must not drop any of it.
KEPT = [
    "src",
    "migrations",
    "alembic.ini",
    "prompts",
    "pyproject.toml",
    "uv.lock",
    "README.md",
    "data/scenario_zxou8849202",
    "data/rates.json",
    "data/tariff_tree_subset.json",
    "data/synthetic/v1.sha256",
    "tests/fixtures/m14_agent",
]


def _images() -> list[str]:
    return re.findall(r"^\s+image:\s*(\S+)", COMPOSE, re.M)


def _froms() -> list[str]:
    out = []
    for f in DOCKERFILES:
        out += re.findall(r"^(?:FROM|COPY --from=)\s*(?:--\S+\s+)?(\S+)", f.read_text(), re.M)
    return out


def test_registry_images_have_an_exact_version_tag():
    registry = [i for i in _images() if not i.endswith(":local")]
    assert registry, "no registry image found"
    for image in registry:
        assert EXACT_TAG.search(image), f"{image}: pin an exact x.y.z tag"
        assert "latest" not in image


def test_dockerfile_bases_have_an_exact_version_tag():
    froms = _froms()
    assert len(froms) == 3  # python, uv, node
    for ref in froms:
        assert EXACT_TAG.search(ref), f"{ref}: pin an exact x.y.z tag"
        assert "latest" not in ref


def test_compose_has_no_sleep_and_orders_by_conditions():
    assert "sleep" not in COMPOSE
    assert "service_healthy" in COMPOSE and "service_completed_successfully" in COMPOSE
    assert COMPOSE.count("condition: service_completed_successfully") == 3  # seed, api, worker


def test_every_compose_variable_is_documented_in_env_example():
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    documented = set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", example, re.M))
    used = set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)", COMPOSE))
    assert used and used <= documented, sorted(used - documented)


def test_compose_defaults_are_named_as_demo_values_not_secrets():
    assert "demo-only-not-a-secret" in COMPOSE
    assert not re.search(r"\$\{POSTGRES_PASSWORD:\?", COMPOSE)


def test_dockerignore_keeps_what_the_image_reads():
    rules = [
        line.strip()
        for line in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    excluded = [r.rstrip("/") for r in rules if not r.startswith("!")]
    for path in KEPT:
        assert (ROOT / path).exists(), f"{path} is missing from the repository"
        for rule in excluded:
            pattern = re.escape(rule).replace(r"\*\*", ".*").replace(r"\*", "[^/]*")
            assert not re.fullmatch(pattern, path) and not path.startswith(rule + "/"), (
                f"{path} is excluded by .dockerignore rule {rule!r}"
            )


def test_dockerignore_excludes_secrets_and_generated_data():
    rules = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for must in (".env", ".env.*", "results/", "data/synthetic/v1/", "data/rendered/v1/"):
        assert must in rules
    assert "!.env.example" in rules


def test_dockerfile_copies_only_kept_paths():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    for path in (
        "data/scenario_zxou8849202",
        "data/synthetic/v1.sha256",
        "tests/fixtures/m14_agent",
    ):
        assert path in text
    assert "COPY . " not in text and "COPY --chown=app . " not in text


def test_demo_services_do_not_inherit_the_dev_env_file():
    assert "env_file" not in COMPOSE  # a dev .env must not carry model URLs into the demo
    assert "no-model-in-demo" in COMPOSE
