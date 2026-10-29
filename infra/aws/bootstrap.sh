#!/usr/bin/env bash
#
# Everything the AWS side needs once, before the first deploy.
#
# Nothing here costs money. It creates IAM roles, an OIDC trust, two empty ECR
# repositories and a set of SSM parameters — all free. The first charge is the
# load balancer and the Fargate task, which this script deliberately does not
# create: that command lives at the bottom, commented out, so that reading this
# file and running it are two different decisions.
#
# Idempotent. Every step either creates a thing or reports that it already
# exists, so a half-finished run is fixed by running it again.
#
#     AWS_PROFILE=toktok bash infra/aws/bootstrap.sh
#
# It will not run against the wrong account: the first thing it does is check
# the caller, because every other line here is a write.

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

ACCOUNT=907797501400
REGION=ap-southeast-1
REPO=rugvailabs/Tok-Tok

# The numeric ids GitHub puts in the OIDC subject, and the reason this script
# cannot build the subject from the name alone. See the trust policy below.
#
#   gh api repos/rugvailabs/Tok-Tok --jq '"\(.owner.id) \(.id)"'
OWNER_ID=273791926
REPO_ID=1379834811

# ---------------------------------------------------------------- the guard
#
# The whole point of a named profile is lost if a command silently falls back
# to the default one. `aws` with no profile uses `[default]`, which on this
# machine is a different account entirely.
: "${AWS_PROFILE:?set AWS_PROFILE=toktok}"
export AWS_DEFAULT_REGION="$REGION"

caller=$(aws sts get-caller-identity --query Account --output text)
if [ "$caller" != "$ACCOUNT" ]; then
  echo "refusing to run: profile $AWS_PROFILE is account $caller, not $ACCOUNT" >&2
  exit 1
fi
echo "account $caller, region $REGION, as $(aws sts get-caller-identity --query Arn --output text)"

exists() { "$@" >/dev/null 2>&1; }

# ------------------------------------------------------- 1. the default VPC
#
# Express Mode puts its load balancer in the account's default VPC and public
# subnets. An account that has never had one — or had it deleted — fails
# `create-express-gateway-service` with a message about subnets that reads like
# a bug in the command.
if aws ec2 describe-vpcs --filters Name=isDefault,Values=true \
     --query 'Vpcs[0].VpcId' --output text | grep -q '^vpc-'; then
  echo "default VPC: present"
else
  echo "default VPC: creating"
  aws ec2 create-default-vpc >/dev/null
fi

# ------------------------------------------ 1b. three service-linked roles
#
# Express Mode creates a load balancer and an auto scaling policy, and AWS
# creates the service-linked role for a service the first time an account uses
# it. An account that has never made an ALB has no
# `AWSServiceRoleForElasticLoadBalancing`, and `create-express-gateway-service`
# then fails with:
#
#     InvalidParameterException: Unable to assume the service linked role.
#     Please verify that the ECS service linked role exists.
#
# Which names the wrong role. `AWSServiceRoleForECS` existed; the two missing
# ones were for the load balancer and for application auto scaling, and the
# message mentions neither. Created here so the first deploy on a fresh
# account does not spend that hour.
for svc in ecs.amazonaws.com \
           elasticloadbalancing.amazonaws.com \
           ecs.application-autoscaling.amazonaws.com; do
  out=$(aws iam create-service-linked-role --aws-service-name "$svc" \
          --query 'Role.RoleName' --output text 2>&1) || true
  case "$out" in
    *"has been taken"*) echo "slr $svc: present" ;;
    *) echo "slr $svc: created $out" ;;
  esac
done

# --------------------------------------------- 2. the two Express Mode roles
#
# Named exactly as the documentation names them, because the GitHub action and
# every example assume these names and a different one is a thing to remember
# for ever.
ecs_trust='{"Version":"2012-10-17","Statement":[{"Effect":"Allow",
  "Principal":{"Service":"ecs-tasks.amazonaws.com"},"Action":"sts:AssumeRole"}]}'

infra_trust='{"Version":"2012-10-17","Statement":[{"Effect":"Allow",
  "Principal":{"Service":"ecs.amazonaws.com"},"Action":"sts:AssumeRole"}]}'

if exists aws iam get-role --role-name ecsTaskExecutionRole; then
  echo "ecsTaskExecutionRole: present"
else
  echo "ecsTaskExecutionRole: creating"
  aws iam create-role --role-name ecsTaskExecutionRole \
    --assume-role-policy-document "$ecs_trust" >/dev/null
fi
aws iam attach-role-policy --role-name ecsTaskExecutionRole \
  --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy

# The half the managed policy does not cover, and the one whose absence is
# hardest to diagnose: without it the task fails to start with
# ResourceInitializationError and does not say which parameter it could not
# read. See ecs-execution-ssm-policy.json.
aws iam put-role-policy --role-name ecsTaskExecutionRole \
  --policy-name toktok-read-prod-parameters \
  --policy-document "file://$(dirname "$0")/ecs-execution-ssm-policy.json"
echo "ecsTaskExecutionRole: SSM read attached"

if exists aws iam get-role --role-name ecsInfrastructureRoleForExpressServices; then
  echo "ecsInfrastructureRoleForExpressServices: present"
else
  echo "ecsInfrastructureRoleForExpressServices: creating"
  aws iam create-role --role-name ecsInfrastructureRoleForExpressServices \
    --assume-role-policy-document "$infra_trust" >/dev/null
fi
aws iam attach-role-policy --role-name ecsInfrastructureRoleForExpressServices \
  --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSInfrastructureRoleforExpressGatewayServices

# ------------------------------------------- 3. GitHub Actions, without keys
#
# OIDC rather than an access key in the repository. GitHub presents a
# short-lived token, AWS trusts it for this repository and this repository
# only, and there is nothing to leak, rotate, or find in a log six months from
# now.
#
# The thumbprint is not passed. The CLI has not needed one since AWS began
# trusting the GitHub root CA, and a hard-coded thumbprint is a thing that
# breaks on a day nobody is expecting it to.
oidc_arn="arn:aws:iam::${ACCOUNT}:oidc-provider/token.actions.githubusercontent.com"
if exists aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$oidc_arn"; then
  echo "GitHub OIDC provider: present"
else
  echo "GitHub OIDC provider: creating"
  aws iam create-open-id-connect-provider \
    --url https://token.actions.githubusercontent.com \
    --client-id-list sts.amazonaws.com >/dev/null
fi

# `sub` is pinned to this repository's `production` environment, and the
# environment rather than the branch is the part that is easy to get wrong.
#
# This first said `repo:${REPO}:ref:refs/heads/main`, which is the form every
# tutorial shows, and the deploy job failed with:
#
#     Could not assume role with OIDC:
#     Not authorized to perform sts:AssumeRoleWithWebIdentity
#
# A job that declares `environment:` gets a different subject claim —
# `repo:owner/name:environment:production` — and the ref form never appears in
# the token at all. So the policy was refusing a request it was written to
# allow, and the error says nothing about which claim did not match.
#
# Pinning to the environment is also the stronger of the two. The environment
# is where required reviewers and branch policies live, so a token carrying it
# has already passed whatever gate GitHub applies; a ref claim proves only
# which branch the workflow came from.
#
# And then it was refused a third time, with `sub` wildcarded to
# `repo:rugvailabs/Tok-Tok:*` — which proved the subject was never the failing
# condition, because that pattern cannot fail to match a name-based subject.
#
# The reason, finally read out of the token rather than reasoned about:
#
#   sub = repo:rugvailabs@273791926/Tok-Tok@1379834811:environment:production
#
# This organisation mints subjects with the numeric owner and repository ids
# embedded, so that a claim survives a rename and cannot be reused by a new
# repository that takes the old name. No name-based pattern matches it at all,
# which is why every attempt above failed with an error that named no claim.
#
# The ids are therefore load bearing. They are stable for the life of the
# repository, and the command to re-derive them is above.
#
# Not `repo:owner/*`, which lets any repository in the org deploy production
# and is the mistake this pattern is most often set up with — and which, as
# it turns out, would not even have worked here.
gh_trust=$(cat <<JSON
{"Version":"2012-10-17","Statement":[{
  "Effect":"Allow",
  "Principal":{"Federated":"${oidc_arn}"},
  "Action":"sts:AssumeRoleWithWebIdentity",
  "Condition":{
    "StringEquals":{
      "token.actions.githubusercontent.com:aud":"sts.amazonaws.com",
      "token.actions.githubusercontent.com:sub":"repo:rugvailabs@${OWNER_ID}/Tok-Tok@${REPO_ID}:environment:production"
    }
  }}]}
JSON
)

if exists aws iam get-role --role-name github-actions-toktok; then
  echo "github-actions-toktok: present, updating trust"
  aws iam update-assume-role-policy --role-name github-actions-toktok \
    --policy-document "$gh_trust"
else
  echo "github-actions-toktok: creating"
  aws iam create-role --role-name github-actions-toktok \
    --assume-role-policy-document "$gh_trust" >/dev/null
fi
aws iam put-role-policy --role-name github-actions-toktok \
  --policy-name toktok-deploy \
  --policy-document "file://$(dirname "$0")/github-actions-deploy-policy.json"

# -------------------------------------------------------- 4. two ECR repos
#
# Scan on push, because an image built from a base that picked up a CVE last
# week is worth knowing about and the scan is free.
#
# Immutable tags would be better and are deliberately not set: the deploy
# pushes both the commit tag and `latest`, and `latest` has to be allowed to
# move.
for name in toktok-api toktok-web; do
  if exists aws ecr describe-repositories --repository-names "$name"; then
    echo "ecr/$name: present"
  else
    echo "ecr/$name: creating"
    aws ecr create-repository --repository-name "$name" \
      --image-scanning-configuration scanOnPush=true >/dev/null
  fi
  # Ten untagged images is about a fortnight of deploys. Without this the
  # registry grows for ever at $0.10 a gigabyte a month, which is not much
  # and is also not nothing after a year.
  aws ecr put-lifecycle-policy --repository-name "$name" --lifecycle-policy-text '{
    "rules":[{"rulePriority":1,"description":"keep the last 10 untagged",
      "selection":{"tagStatus":"untagged","countType":"imageCountMoreThan","countNumber":10},
      "action":{"type":"expire"}}]}' >/dev/null
done

# ----------------------------------------------------- 5. the plain settings
#
# The two that change during the cutover, held in SSM rather than inline in
# the task definition so that moving the web app is a parameter edit and a
# restart rather than a commit.
#
# Placeholders. Overwrite them with the real web origin once Amplify has a URL
# — step 5 of the cutover — and note that the API has to restart to pick them
# up, because secrets are read at task start.
put_plain() {
  aws ssm put-parameter --name "$1" --type String --value "$2" --overwrite >/dev/null
  echo "ssm $1"
}
if exists aws ssm get-parameter --name /toktok/prod/TOKTOK_CORS_ORIGINS; then
  echo "ssm /toktok/prod/TOKTOK_CORS_ORIGINS: present, left alone"
else
  put_plain /toktok/prod/TOKTOK_CORS_ORIGINS "https://placeholder.invalid"
  put_plain /toktok/prod/TOKTOK_WEB_BASE_URL "https://placeholder.invalid"
fi

# -------------------------------------------------------------- 6. the logs
#
# Created here with a retention, because Express Mode creates it without one
# and "never expire" is a bill that grows quietly for log lines nobody will
# ever read.
#
# Unconditional. `describe-log-groups` exits 0 when it matches nothing, so
# guarding on it was a condition that was always true and read like a check.
# `create-log-group` is the thing that can fail, and the only way it fails
# here is the group already existing, which is the state we want.
aws logs create-log-group --log-group-name /ecs/toktok-api 2>/dev/null || true
aws logs put-retention-policy --log-group-name /ecs/toktok-api --retention-in-days 14
echo "log group /ecs/toktok-api: 14 day retention"

echo
echo "Done. Nothing created so far costs anything."
echo
echo "Still to do by hand, because they are secrets:"
echo "  bash infra/aws/put-secrets.sh    # prompts for each, echoes none"
echo
echo "The first paid command, when you are ready — about \$46/month:"
echo
cat <<'PAID'
  aws ecs register-task-definition --cli-input-json "$(
    jq 'walk(if type == "object" then
          with_entries(select(.key | startswith("_") | not)) else . end)' \
       infra/aws/toktok-api-taskdef.json |
    sed "s#IMAGE_PLACEHOLDER#907797501400.dkr.ecr.ap-southeast-1.amazonaws.com/toktok-api:TAG#"
  )"

  aws ecs create-express-gateway-service \
    --service-name toktok-api \
    --infrastructure-role-arn arn:aws:iam::907797501400:role/ecsInfrastructureRoleForExpressServices \
    --task-definition-arn <the ARN the command above printed> \
    --health-check-path /health \
    --scaling-target '{"minTaskCount":1,"maxTaskCount":2}' \
    --monitor-resources
PAID
