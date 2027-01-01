"""Текстовые сторожа конфигурации прода.

Прод живёт на общем сервере рядом с чужими проектами: ошибка в compose,
nginx или скрипте деплоя задевает соседей. Проверить настоящий запуск
без сервера нельзя, поэтому тесты держат ключевые строки файлов, как
``test_backup_script.py``.
"""

import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
COMPOSE = REPO_ROOT / "docker-compose.prod.yml"
NGINX = REPO_ROOT / "docker" / "nginx" / "sportmemo.conf"
NGINX_BOOTSTRAP = REPO_ROOT / "docker" / "nginx" / "sportmemo-bootstrap.conf"
DEPLOY = REPO_ROOT / "scripts" / "deploy-prod.sh"
DOCKERFILE = REPO_ROOT / "Dockerfile"
MAKEFILE = REPO_ROOT / "Makefile"


def read(path):
    return path.read_text(encoding="utf-8")


def active_text(path):
    """Текст без комментариев: запреты проверяют конфиг, не пояснения."""
    lines = read(path).splitlines()
    return "\n".join(line for line in lines if not line.strip().startswith("#"))


def service_block(text, name):
    """Вырезать блок сервиса `name` до следующего сервиса или `volumes:`."""
    match = re.search(
        rf"^  {name}:\n(.*?)(?=^  \S|^volumes:)",
        text,
        re.MULTILINE | re.DOTALL,
    )
    assert match, f"в compose нет сервиса {name}"
    return match.group(1)


class TestProdCompose:
    def test_project_name_and_no_minio(self):
        text = read(COMPOSE)
        assert re.search(r"^name: sportmemo$", text, re.MULTILINE)
        assert "minio" not in text.lower()

    def test_db_and_redis_do_not_publish_ports(self):
        text = read(COMPOSE)
        for name in ("db", "redis"):
            assert "ports:" not in service_block(text, name)

    def test_web_port_is_loopback_only(self):
        block = service_block(read(COMPOSE), "web")
        assert '"127.0.0.1:8005:8000"' in block

    def test_gunicorn_and_celery_limits(self):
        text = read(COMPOSE)
        web = service_block(text, "web")
        assert "gunicorn -w 2" in web
        assert "--max-requests 500" in web
        worker = service_block(text, "worker")
        assert "--concurrency=1" in worker
        assert "--max-tasks-per-child=50" in worker
        assert "runserver" not in text

    def test_memory_limits_for_all_services(self):
        text = read(COMPOSE)
        for name in ("db", "redis", "web", "worker"):
            assert "mem_limit:" in service_block(text, name), name

    def test_env_flags_and_env_file(self):
        text = read(COMPOSE)
        assert 'DEBUG: "False"' in text
        assert 'USE_S3: "True"' in text
        assert "env_file: .env" in service_block(text, "web")
        assert "env_file: .env" in service_block(text, "worker")

    def test_logging_rotation(self):
        text = read(COMPOSE)
        assert 'max-size: "10m"' in text
        assert 'max-file: "3"' in text


class TestProdNginx:
    def test_upload_limit_and_hsts(self):
        text = read(NGINX)
        assert "client_max_body_size 30m;" in text
        assert 'Strict-Transport-Security "max-age=86400"' in text
        code = active_text(NGINX)
        assert "includeSubDomains" not in code
        assert "preload" not in code

    def test_proxy_headers_and_static(self):
        text = read(NGINX)
        assert "X-Forwarded-Proto" in text
        assert "gzip_static on;" in text
        assert "alias /home/abo/sportmemo/staticfiles/;" in text
        assert "listen 443 ssl http2;" in text
        assert "return 301 https://sportmemo.ru" in text

    def test_no_auth_and_no_media_location(self):
        code = active_text(NGINX)
        assert "auth_basic" not in code
        assert "location /media/" not in code

    def test_bootstrap_has_acme_without_tls(self):
        text = read(NGINX_BOOTSTRAP)
        assert "acme-challenge" in text
        assert "ssl_certificate" not in active_text(NGINX_BOOTSTRAP)


class TestDeployScript:
    def test_script_syntax(self):
        subprocess.run(
            ["bash", "-n", str(DEPLOY)],
            check=True,
        )

    def test_master_only(self):
        text = read(DEPLOY)
        assert 'if [ "$branch" != "master" ]' in text

    def test_checks_and_static_manifest(self):
        text = read(DEPLOY)
        assert "manage.py check --deploy" in text
        assert "collectstatic --noinput" in text
        assert "staticfiles/staticfiles.json" in text

    def test_narrow_docker_prunes(self):
        text = read(DEPLOY)
        assert "docker builder prune -af" in text
        assert "docker image prune -f" in text
        code = active_text(DEPLOY)
        assert "system prune" not in code
        assert "image prune -a" not in code

    def test_healthz_uses_host_header(self):
        text = read(DEPLOY)
        assert "Host: ${PROD_HOST}" in text
        assert "http://127.0.0.1:8005/healthz/" in text


class TestDockerfile:
    def test_collectstatic_in_image(self):
        text = read(DOCKERFILE)
        assert "collectstatic --noinput" in text

    def test_safe_gunicorn_default(self):
        text = read(DOCKERFILE)
        assert '"-w", "2"' in text
        assert '"--max-requests", "500"' in text
        assert '"-w", "4"' not in text


class TestMakefile:
    def test_prod_targets_exist(self):
        text = read(MAKEFILE)
        for target in (
            "deploy:",
            "prod-ps:",
            "prod-logs:",
            "prod-shell:",
            "prod-restart:",
        ):
            assert re.search(rf"^{re.escape(target)}", text, re.MULTILINE), target

    def test_deploy_line(self):
        text = read(MAKEFILE)
        match = re.search(r"^deploy:.*?\n(.*?)\n", text, re.MULTILINE)
        assert match
        line = match.group(1)
        assert "taskman-prod" in line
        assert "--ff-only" in line
