#!/usr/bin/env bash
#
# The thirteen secrets, into SSM Parameter Store, read from a prompt.
#
#     AWS_PROFILE=toktok bash infra/aws/put-secrets.sh
#
# Prompted rather than passed as arguments, and that is the whole reason this
# script exists. `aws ssm put-parameter --value hunter2` puts the secret in
# your shell history, in the process list for as long as the call takes, and
# in a terminal buffer somebody may screenshot. `read -s` puts it in none of
# those.
#
# Nothing is echoed. Nothing is written to a file. Press enter on a value to
# leave that parameter exactly as it is, so this is safe to re-run to fix one
# of them.
#
# Free: Parameter Store standard tier costs nothing, and SecureString uses the
# account's default KMS key, which also costs nothing. Secrets Manager would
# have been $0.40 per secret per month, or $5.20 a month for this list.

set -euo pipefail

# ------------------------------------------------- Git Bash mangles arguments
#
# On Windows, MSYS rewrites any argument that looks like an absolute POSIX
# path into a Windows path before handing it to a native binary. `aws.exe` is
# native, so `--name /toktok/prod/TOKTOK_JWT_SECRET` arrives as
# `C:/Program Files/Git/toktok/prod/TOKTOK_JWT_SECRET` and the API rejects it:
#
#     ValidationException: Parameter name must be a fully qualified name.
#
# Which is a true statement about a name nobody typed. The same applies to
# `--health-check-path /health` and to every other leading-slash value here.
#
# Both variables are needed — the first is honoured by older Git for Windows,
# the second by newer MSYS2 — and both are inert on Linux and macOS, where
# they are simply unused environment variables.
export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL='*'

REGION=ap-southeast-1
ACCOUNT=907797501400
PREFIX=/toktok/prod

: "${AWS_PROFILE:?set AWS_PROFILE=toktok}"
export AWS_DEFAULT_REGION="$REGION"

caller=$(aws sts get-caller-identity --query Account --output text)
if [ "$caller" != "$ACCOUNT" ]; then
  echo "refusing to run: profile $AWS_PROFILE is account $caller, not $ACCOUNT" >&2
  exit 1
fi

ask() {
  local name="$1" note="$2" value
  printf '\n%s\n  %s\n  value (hidden, enter to skip): ' "$name" "$note"
  read -rs value
  printf '\n'
  if [ -z "$value" ]; then
    echo "  skipped"
    return
  fi
  aws ssm put-parameter \
    --name "$PREFIX/$name" \
    --type SecureString \
    --value "$value" \
    --overwrite >/dev/null
  # The length only. Enough to catch a paste that lost half a JSON blob or
  # picked up a trailing newline, and not enough to be worth hiding.
  echo "  stored, ${#value} characters"
  unset value
}

echo "Writing to $PREFIX/* in $REGION. Nothing is echoed."

ask TOKTOK_JWT_SECRET \
  "From the Render dashboard, toktok-api -> Environment. Render generated it, so it is nowhere in git. A different value here logs out all 21 accounts."

ask TOKTOK_DATABASE_URL \
  "The Neon URL, unchanged. postgresql+asyncpg://... Use the NON-pooler host: prepared statements and PgBouncer do not mix (see db/session.py)."

ask TOKTOK_REDIS_URL \
  "The new Redis. rediss://... for Upstash — note the double s, it is TLS only."

ask TOKTOK_S3_ENDPOINT_URL "The Neon bucket endpoint, unchanged."
ask TOKTOK_S3_PUBLIC_URL   "The Neon bucket public URL, unchanged."
ask TOKTOK_S3_ACCESS_KEY   "Unchanged."
ask TOKTOK_S3_SECRET_KEY   "Unchanged."

ask TOKTOK_FIREBASE_CREDENTIALS \
  "The whole service-account JSON on one line. Paste it; do not type it."

ask TOKTOK_GOOGLE_API_KEY "Gemini. Unchanged."
ask TOKTOK_SARVAM_API_KEY "ASR and TTS. Unchanged."
ask TOKTOK_RESEND_API_KEY "Mail. Unchanged."
ask TOKTOK_MAIL_FROM      "The from address. Unchanged."

echo
echo "What is in $PREFIX now:"
aws ssm describe-parameters \
  --parameter-filters "Key=Name,Option=BeginsWith,Values=$PREFIX" \
  --query 'Parameters[].{Name:Name,Type:Type,Modified:LastModifiedDate}' \
  --output table

echo
echo "Values are never printed by this script or by the task definition."
echo "To check one by hand:  aws ssm get-parameter --name $PREFIX/NAME --with-decryption"
