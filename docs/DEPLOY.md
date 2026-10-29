# Deploying Tok-Tok

Production runs on AWS in `ap-southeast-1`, account `907797501400`. Neon keeps
the database and the object storage; Redis is managed and outside AWS; the
phone gets its JavaScript from EAS Update.

Everything here is reproducible from this repository. The two things that are
not in git, deliberately, are the secrets — they live in SSM Parameter Store
and are written by a script that prompts rather than by a command you type.

```
GitHub push to main
  └── .github/workflows/ci.yml
        ├── backend   lint · types · migrate · alembic check · pytest
        ├── frontend  generated client · typecheck · jest · web build
        └── deploy    needs: [backend, frontend]      ← hard gate
              ├── build and push  ECR  toktok-api:<sha>
              ├── register        infra/aws/toktok-api-taskdef.json
              ├── deploy          ECS Express Mode (Fargate + ALB + canary)
              ├── verify          /health reports <sha>, /ready all true
              ├── release         Amplify job for the web
              └── verify          the web app answers
```

## Why ECS Express Mode and not App Runner

App Runner was the obvious choice and it is unavailable: AWS
[closed it to new customers](https://docs.aws.amazon.com/apprunner/latest/dg/apprunner-availability-change.html)
and recommends ECS Express Mode instead. On this account
`apprunner list-services` returns `SubscriptionRequiredException`, which is the
service refusing the account rather than a missing permission.

It turned out to be the better answer anyway. App Runner does not support
WebSockets, and Tok-Tok's realtime layer is Socket.IO — it would have fallen
back to HTTP long-polling on every phone, silently. Express Mode puts an
Application Load Balancer in front, which handles WebSocket upgrades, and
still hands back `https://<name>.ecs.ap-southeast-1.on.aws/` with TLS
terminated for you. That last part is what makes running without a custom
domain possible at all: a bare ALB cannot hold a certificate for its own
`*.elb.amazonaws.com` name.

It also brings canary deployments and a 5XX rollback alarm, which is more than
Render had — and they work: the first revision-2 rollout registered the new
task in a second target group, shifted the listener, and drained the old one
over about eight minutes.

One correction worth recording, because the wrong version was written here
first. The task definition in `infra/aws/` is **not** needed because
`--primary-container` cannot carry secrets or sub-vCPU sizing; it can do both
(`create-express-gateway-service --generate-cli-skeleton` lists
`primaryContainer.secrets`, and `cpu`/`memory` are top-level). The file is
kept because it is versioned and reviewable, because rollback names a
registered revision, and because it states `stopTimeout`, logging and
`networkMode` that the flag form does not express.

## The layout

| Piece | Where | Notes |
|---|---|---|
| `toktok-api` | ECS Express Mode, Fargate, 0.5 vCPU / 1 GB | Root `Dockerfile`, port 8000, health check `/health`, min 1 task |
| `toktok-web` | Amplify Hosting, built from this repo | Avoids a second load balancer, which is about $24/month |
| Images | ECR `toktok-api`, `toktok-web` | Tagged `<short sha>` and `latest`; last 10 untagged expire |
| Secrets | SSM Parameter Store `/toktok/prod/*` | SecureString. Free at standard tier |
| Redis | Redis Cloud free tier, with Upstash as the fallback | Socket.IO backplane, arq queue, rate limits, presence. See the cost section — the free tier is chosen on connections, not commands |
| Database | Neon `toktok-sg`, branch `main` | Migrated on boot by `scripts/prestart.py` |
| Object storage | Neon buckets | The four `TOKTOK_S3_*` values |
| Logs | CloudWatch `/ecs/toktok-api` | 14-day retention, set in `bootstrap.sh` |

**The API must never scale to zero.** It runs the arq worker and its
once-a-minute cron in-process (`TOKTOK_RUN_WORKER_IN_API=true`), so a scaled-to-zero
API is a product that stops reminding anybody of anything. `minTaskCount` is 1
and that is a requirement, not a default.

**The health check is `/health`, not `/ready`.** `/ready` reports on Postgres,
Redis, storage, mail and the worker. Wiring that to the load balancer means a
Redis blip kills a task that is serving traffic perfectly well, and its
replacement boots into the same blip. `/ready` is for the deploy gate and for
you; `/health` is for the ALB.

## First-time set-up

### 1. Permissions

The deploy user needs real permissions. Attach `AdministratorAccess` to
`toktok-deploy` for the bootstrap, or a policy covering IAM role creation, EC2
describe, ECR, ECS, SSM and Amplify. Verify from the machine that will run it —
not from the console, which can be signed in as somebody else:

```bash
aws sts get-caller-identity --profile toktok     # must be 907797501400
aws ec2 describe-vpcs --profile toktok --region ap-southeast-1 \
  --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId'
```

If the second command says `UnauthorizedOperation`, the policy is not on this
user however it looks in the console. Common cause: it was attached to a role
or a group of the same name.

### 2. Bootstrap — free

```bash
AWS_PROFILE=toktok bash infra/aws/bootstrap.sh
```

Creates the default VPC if missing, the two IAM roles Express Mode needs, the
GitHub OIDC provider and deploy role, both ECR repositories with lifecycle
policies, the two plain SSM parameters and the log group. Idempotent — run it
again after a failure.

It refuses to run against the wrong account, and it creates nothing that costs
money.

### 3. Secrets — free, and never typed

Two scripts, same thirteen parameters, same result. Run whichever your shell
can run:

```bash
AWS_PROFILE=toktok bash infra/aws/put-secrets.sh          # Git Bash, WSL, macOS
```

```powershell
powershell -ExecutionPolicy Bypass -File infra\aws\put-secrets.ps1
```

Both prompt for each value hidden and report only the character count. Press
enter to skip one, so either is safe to re-run to fix a single parameter.
Nothing reaches your shell history or the process list, which is the entire
reason these are scripts and not a list of commands.

The PowerShell one passes values through a temporary `--cli-input-json` file
rather than `--value`. That keeps the secret off the command line, and it is
the only thing that carries the Firebase service-account JSON intact:
PowerShell 5.1 mangles embedded double quotes when quoting arguments for a
native executable, and that blob is nothing but embedded double quotes.
Verified by round-tripping a Firebase-shaped value through SSM — 158
characters out of 158, byte-identical.

It also offers a **file path** for the Firebase credentials rather than a
paste. `Read-Host` reads one line, so pasting a multi-line JSON would be taken
as the answer to that prompt and the twelve after it.

Neither script can be run on your behalf from a tool session: `Read-Host`
blocks on a terminal with no human attached, and the bash equivalent reads EOF
and silently skips every prompt. The prompts have to be typed by somebody.

**`TOKTOK_JWT_SECRET` is the one to be careful with.** `render.yaml` declared it
`generateValue: true`, so Render generated it and it exists nowhere in this
repository. Every access token and every stored refresh token is signed with
it. Copy the value from the Render dashboard; a fresh one is a forced sign-out
of every account and every phone.

### 4. GitHub

Repository → Settings → Secrets and variables → Actions → **Variables**.
All of these are variables, not secrets. With OIDC there is no AWS secret to
store, which is the point: a long-lived key in a CI system turns a repository
leak into an account leak.

| Variable | Value |
|---|---|
| `AWS_REGION` | `ap-southeast-1` |
| `AWS_ACCOUNT_ID` | `907797501400` |
| `AWS_ROLE_ARN` | `arn:aws:iam::907797501400:role/github-actions-toktok` |
| `ECR_REPOSITORY_API` | `toktok-api` |
| `ECS_SERVICE_API` | `toktok-api` |
| `AMPLIFY_APP_ID` | `d1323qwtkck7vy` |
| `API_URL` | `https://to-4485fcc95d3e42778bc5145c019128ea.ecs.ap-southeast-1.on.aws` |
| `WEB_URL` | `https://main.d1323qwtkck7vy.amplifyapp.com` |
| `DEPLOY_ENABLED` | `true` |

That is the whole list, and it should be checked against the file that reads
it rather than against this table:

```bash
grep -oE 'vars\.[A-Z_]+' .github/workflows/ci.yml | sort -u | sed 's/vars\.//'
grep -oE 'secrets\.[A-Z_]+' .github/workflows/ci.yml | sort -u   # empty, by design
```

A list maintained by hand drifts from the workflow, and the symptom is a
deploy that fails on an empty string.

`API_URL` is worth a note, because the obvious query returns `None`. The
endpoint is at `activeConfigurations[0].ingressPaths[0].endpoint`, not
`service.ingressPaths`:

```bash
aws ecs describe-express-gateway-service --profile toktok   --service-arn arn:aws:ecs:ap-southeast-1:907797501400:service/default/toktok-api   --query 'activeConfigurations[0].ingressPaths[0].endpoint' --output text
```

Set `DEPLOY_ENABLED` **last**. The other eight are inert on their own; that
one arms automatic production deploys on every push to `main` — including the
migration, since `prestart.py` runs `alembic upgrade head` on boot. Anything
other than exactly `true` and the job skips, which is also the brake.

Also create a `production` environment, which the deploy job names — without
it the job fails before doing anything. An environment with a required
reviewer turns every deploy into a decision; leave it unprotected for
automatic deploys.

### 5. The Amplify app

Connect this repository, branch `main`, and set two environment variables on
the app: `NEXT_PUBLIC_API_URL` and `NEXT_PUBLIC_WS_URL`, both the API URL.
They are inlined into the bundle at build time, so they must be right before a
build rather than after it. Turn off Amplify's own auto-build on push — the
workflow triggers it, after the API is verified, and two triggers would race.

## Deploying

Push to `main`. That is the whole of it.

The deploy job will not start unless both test jobs pass, and it will not run
at all on a pull request. A push whose tests fail changes nothing in
production.

To deploy without a code change, re-run the workflow from the Actions tab.

### What the verification actually proves

Waiting for the API to return 200 proves nothing: the old task answers 200 for
the whole of a rollout, so a failed deploy looks exactly like a successful one.
`/health` reports the commit it was built from, so the job waits for *this*
commit to be the one answering, and fails after ten minutes if it never is.

Then `/ready` must report every one of its five checks true. A deploy that is
live but cannot reach Redis has broken every socket and every queued job, and
should not be reported as green.

The web step asserts a 200 and claims no more. Whether the bundle points at the
right API cannot be checked from CI with any confidence — the value is inlined
into a hashed chunk rather than rendered into the page. The real check is
opening the site and logging in: a wrong API origin fails immediately and
loudly on CORS.

### Migrations

`scripts/prestart.py` runs `alembic upgrade head` on every boot, so **a push to
main runs a migration against production.** This is unchanged from Render and
is restated because it is easy to assume a new platform changed it.

Alembic locks its version table, so a canary task and the outgoing task cannot
race destructively — the loser waits. With `maxTaskCount: 2` that is the only
concurrency that can occur. If this ever runs more tasks, move the migration to
a separate step.

Before a migration that is not purely additive, dry-run it on a Neon branch:

Branch `main` in the Neon console — a branch is a copy of production including
its data — and point alembic at it:

```bash
export TOKTOK_DATABASE_URL="<the branch URL, non-pooler host>"
uv run alembic current        # confirms it is where production is
uv run alembic upgrade head
uv run alembic downgrade <the revision you started from>
uv run alembic upgrade head
```

Down and back up as well as up: a downgrade that does not work is a rollback
you do not have.

## Rolling back

| Symptom | Do this |
|---|---|
| A bad deploy, caught by the canary | Nothing. Express Mode's 5XX alarm holds it and the old task keeps serving. |
| A bad deploy that got through | Re-register the previous task definition revision and update the service. The image is still in ECR under its commit tag — which is why the deploy tags by SHA and not only `latest`. |
| The phone is broken but the server is fine | Publish an EAS update on the runtime the installed APK is on. Lands on the second launch. |
| The server is broken and you need Render back | `render.yaml` is still in git. Re-apply the blueprint and paste the secrets. Plan on an hour, almost all of it secrets. |

```bash
# The previous revision, by number
aws ecs describe-task-definition --task-definition toktok-api --profile toktok \
  --query 'taskDefinition.revision'

aws ecs update-express-gateway-service --profile toktok \
  --service-arn arn:aws:ecs:ap-southeast-1:907797501400:service/default/toktok-api \
  --task-definition-arn arn:aws:ecs:ap-southeast-1:907797501400:task-definition/toktok-api:<N> \
  --monitor-resources
```

## The phone

`EXPO_PUBLIC_API_URL` lives in `eas.json`, per build profile. `lib/config.ts`
reads it through `process.env`, which Metro **inlines into the JavaScript
bundle** — so the API URL ships in the bundle, not in the native binary.

That has a useful consequence: an EAS update can move an already-installed APK
between backends without a rebuild. Publish an update pointing at the new API
and the phone follows on its second launch; publish one pointing back and it
returns. About ninety seconds either way, no sideload.

```bash
# Move the installed build to a different backend
cd apps/mobile
npx eas-cli@latest update --branch preview --environment preview \
  --non-interactive --message "point at AWS"
```

A new native build is needed only when native code, permissions or
`runtimeVersion` change. Bump `runtimeVersion` and `android.versionCode` in
`app.json` together, and remember that an update published on runtime *N* will
not reach a build on runtime *N−1* — which is the mechanism that keeps two
backends cleanly separated during a cutover.

```bash
npx eas-cli@latest build --platform android --profile preview
```

## Costs

About $62 a month, and Render was $0, so the comparison worth having is against
nothing rather than against Render's bill.

| Line | $ / month |
|---|---|
| Fargate, 0.5 vCPU / 1 GB | 22.49 |
| Application Load Balancer | 24.24 |
| Amplify Hosting | ~2 |
| CloudWatch Logs | ~2 |
| ECR | 0.20 |
| SSM Parameter Store | 0 |
| Redis | 0, or ~5–8, or 11.68 — see below |

The load balancer is the single largest line and it is not optional — it is
what terminates TLS and carries the WebSocket upgrade. Running the web app on
Amplify rather than a second Express Mode service is what keeps there from
being two of them.

Two levers if it needs to come down: ARM64/Graviton takes roughly 20% off the
Fargate line, and `--cpu`/`--memory` in the task definition are the difference
between $22 and the $45 that Express Mode's 1 vCPU / 2 GB default would cost.

### Redis, and which free tier is survivable

There are two kinds of free tier and only one of them fits, so the choice is
about *what is metered* rather than about price.

**Metered on commands — Upstash.** arq polls for queued work whether or not
anything is queued, so the floor is set by the poll loop and not by traffic:

| `poll_delay` | commands/sec | per day | per month |
|---|---|---|---|
| 0.5s, arq's default | ~4 | ~350,000 | ~10.4M |
| 2s, what is set | ~1 | ~86,000 | ~2.6M |

Free tiers meter at 10,000 a day or 500,000 a month, so even at 2s the poll
loop alone is about five times over the more generous one — before a single
message, socket event or rate-limit check. Getting under it needs
`poll_delay` near 10s, which means a push notification arriving ten seconds
after the message. Not worth it. On pay-as-you-go, 2.6M commands is roughly
$5–8 a month.

**Metered on connections and memory — Redis Cloud.** 30 MB and 30 connections
free, no command accounting, which is why it is the one being tried first. 30
MB is ample: pub/sub stores nothing, and the queue, the rate-limit counters
and the presence keys are all small.

Connections are the thing to watch. Every client is created once at startup
and shared — `app.state.redis`, the Socket.IO publisher and subscriber, the
presence client, the arq pool, the embedded worker — so at rest this sits
around 12–16 of the 30.

**A deploy is where it would bite.** `maxTaskCount` is 2 and Express Mode
rolls out as a canary, so for a minute or two there are two tasks and the
count roughly doubles, to 24–32. If the cap is going to be hit, that is when,
and the symptom will present as a failed deploy rather than as a Redis limit.
Worth knowing before reading the logs.

**If it bites**, switch to Upstash pay-as-you-go: one parameter and a service
restart.

```bash
aws ssm put-parameter --profile toktok --region ap-southeast-1 \
  --name /toktok/prod/TOKTOK_REDIS_URL --type SecureString \
  --value 'rediss://...' --overwrite
```

Secrets are read at task start, so the service has to be redeployed — or the
task stopped — before the new URL is used. Note `rediss://` with two s's for
Upstash, which is TLS only; Redis Cloud's free endpoint is usually plain
`redis://`.

**ElastiCache Valkey `cache.t4g.micro`** remains the boring answer at about
$11.68 a month flat, in the default VPC beside the task, metered on nothing.

## Render, while it still exists

Keep `render.yaml` in git after the Render services are deleted. It is the
rollback artefact; mark it dead in a comment rather than removing the file.

The free Render instance was kept awake by an external ping at cron-job.org,
outside this repository — so there is nothing in git to remove. Delete that
cron **after** the Render services, not before: a sleeping Render instance
takes 72 seconds to answer its first request, which looks exactly like a
broken rollback target at the moment you might need one.
