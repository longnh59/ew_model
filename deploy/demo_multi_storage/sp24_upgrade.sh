#!/usr/bin/env bash
# Nâng EW trên DEV lên mã đang có trong /opt/ew_model, có sao lưu và kiểm tra khôi phục trước khi đổi bản.
# Không xóa volume, không tải PyPI. Dừng web, scheduler, outbox trong lúc sao lưu; bản mới chỉ chạy khi bản sao lưu khôi phục đúng.
set -euo pipefail
trap 'echo "DUNG o dong $LINENO"' ERR
DEMO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; R="$(cd "$DEMO/../.." && pwd)"
BK="${EW_BACKUP_DIR:-/root/ew_backup}"; TS="$(date +%Y%m%d_%H%M%S)"; F="$BK/ewdev_$TS.dump"
OLD="ew-model-dev-multidb:truoc-$TS"; TMP="ew-restore-check-$TS"
cd "$R/deploy/docker"
dc() { docker compose --env-file .env --env-file "$DEMO/.env.demo" -f compose.dev.yml -f compose.override.yml -f "$DEMO/compose.ew-multidb.yml" "$@"; }
COUNTS="SELECT table_name, (xpath('/row/c/text()', query_to_xml(format('SELECT count(*) AS c FROM %I.%I', table_schema, table_name), false, true, '')))[1]::text FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE' ORDER BY 1"

SHA="$(git -c safe.directory="$R" -C "$R" rev-parse HEAD)"; BR="$(git -c safe.directory="$R" -C "$R" rev-parse --abbrev-ref HEAD)"
NEW="ew-model-dev-multidb:moi-$TS"
[[ -z "$(git -c safe.directory="$R" -C "$R" status --porcelain --untracked-files=no)" ]] || { echo "Mã trong $R có sửa đổi chưa commit: ảnh sẽ không đúng với mã commit $SHA"; exit 1; }
grep -qx '\*\*/.demo_accounts.txt' "$R/.dockerignore" || { echo ".dockerignore chưa loại .demo_accounts.txt"; exit 1; }
echo "[1/5] Build $SHA ($BR)"
docker tag ew-model-dev-multidb:local "$OLD"
docker run --rm --entrypoint cat "$OLD" /opt/ew_model/requirements.txt | diff - "$R/datamind_deploy/requirements.txt" || { echo "requirements.txt đã đổi: cần build đầy đủ, không dùng lại image cũ"; exit 1; }
EW_GIT_SHA="$SHA" EW_GIT_BRANCH="$BR" docker compose --env-file .env -f compose.dev.yml -f compose.override.yml build web
docker build -t "$NEW" --build-arg SHA="$SHA" --build-arg BR="$BR" --build-arg OLD="$OLD" - <<'DOCKER'
ARG OLD
FROM ${OLD}
ARG SHA
ARG BR
USER root
RUN rm -rf /opt/ew_model
COPY --from=ew-model-dev:local --chown=ewops:ewops /opt/ew_model /opt/ew_model
ENV EW_GIT_SHA=$SHA EW_GIT_BRANCH=$BR
USER ewops
DOCKER

echo "[2/5] Dừng ứng dụng, sao lưu"
back_to_old() { trap - ERR INT TERM HUP; docker rm -f "$TMP" >/dev/null 2>&1 || true; dc start web scheduler outbox; echo "Đã chạy lại bản cũ, dữ liệu giữ nguyên."; }
trap 'echo "DUNG o dong $LINENO"; back_to_old' ERR
trap 'echo "Bị ngắt"; back_to_old; exit 1' INT TERM HUP
dc stop web scheduler outbox
mkdir -p "$BK"; chmod 700 "$BK"
dc exec -T postgres pg_dump -U ewdev -d ewdev -Fc > "$F"; chmod 600 "$F"
(cd "$BK" && sha256sum "$(basename "$F")" > "$(basename "$F").sha256")

echo "[3/5] Khôi phục thử vào CSDL tạm"
docker run -d --name "$TMP" --network none --tmpfs /var/lib/postgresql/data -e POSTGRES_USER=ewdev -e POSTGRES_DB=ewdev -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16-alpine >/dev/null
OK=0; for _ in $(seq 60); do if docker exec "$TMP" pg_isready -h 127.0.0.1 -U ewdev -d ewdev >/dev/null 2>&1; then OK=1; break; fi; sleep 1; done
[[ "$OK" == 1 ]]
docker exec -i "$TMP" pg_restore -U ewdev -d ewdev --no-owner --exit-on-error < "$F"
dc exec -T postgres psql -U ewdev -d ewdev -At -c "$COUNTS" > "$F.goc.txt"
docker exec "$TMP" psql -U ewdev -d ewdev -At -c "$COUNTS" > "$F.khoiphuc.txt"
diff "$F.goc.txt" "$F.khoiphuc.txt"
[[ -s "$F.goc.txt" ]]
docker rm -f "$TMP" >/dev/null
echo "Khôi phục đúng: $(wc -l < "$F.goc.txt") bảng khớp số dòng. Bản sao lưu: $F"

echo "[4/5] Chạy bản mới"
trap - INT TERM HUP
docker tag "$NEW" ew-model-dev-multidb:local
trap 'echo "DUNG o dong $LINENO. Bản mới có thể đã đổi dữ liệu; làm theo phần quay lại bản cũ trong docs/SP24_RELEASE_DECISION.md. Image cũ: $OLD, bản sao lưu: $F"' ERR
dc up -d --force-recreate --no-deps --wait --wait-timeout 300 web
dc up -d --force-recreate --no-deps --wait --wait-timeout 300 scheduler outbox

echo "[5/5] Kiểm tra"
curl -fsS http://127.0.0.1:8766/healthz | grep -o '"git_sha": *"[^"]*"' | grep "$SHA"
dc exec -T postgres psql -U ewdev -d ewdev -At -c "SELECT count(*)||' giám sát còn mã bảng kiểu cũ' FROM spm05_monitor WHERE asset_id IS NOT NULL AND asset_id NOT LIKE '%:%'"
echo "XONG. Image cũ: $OLD. Bản sao lưu: $F"
