<#
.SYNOPSIS
  The thirteen secrets, into SSM Parameter Store, read from a hidden prompt.

.DESCRIPTION
  The PowerShell twin of put-secrets.sh, for a machine whose shell is Command
  Prompt or PowerShell rather than Git Bash. Same parameters, same names, same
  result — run whichever one your terminal can run.

      powershell -ExecutionPolicy Bypass -File infra\aws\put-secrets.ps1

  Prompted rather than passed as arguments, which is the whole reason this
  exists. A secret on a command line lands in your shell history and in the
  process list; `Read-Host -AsSecureString` puts it in neither, and PSReadLine
  does not record Read-Host input.

  Values reach the AWS CLI through a temporary --cli-input-json file rather
  than through --value, for two reasons. It keeps the secret off the command
  line entirely, and it is the only thing that handles the Firebase
  service-account JSON correctly: PowerShell 5.1's native-argument quoting
  mangles embedded double quotes, and that blob is nothing but embedded double
  quotes. ConvertTo-Json escapes it properly.

  Press enter at a prompt to leave that parameter exactly as it is, so this is
  safe to re-run to fix one of them.

  Free. Parameter Store standard tier costs nothing and SecureString uses the
  account's default KMS key, which also costs nothing. Secrets Manager would
  have been $0.40 per secret per month.
#>

[CmdletBinding()]
param(
    # Not $Profile: that is an automatic variable in PowerShell holding the
    # path to the user's profile script, and shadowing it inside a script is
    # legal, confusing, and exactly the kind of thing that costs an hour.
    [string] $AwsProfile = $(if ($env:AWS_PROFILE) { $env:AWS_PROFILE } else { 'toktok' })
)

$ErrorActionPreference = 'Stop'

$Account = '907797501400'
$Region  = 'ap-southeast-1'
$Prefix  = '/toktok/prod'

# The CLI is not on PATH on this machine, and a script that fails with
# "aws is not recognized" sends somebody to install a thing they already have.
$aws = $null
$onPath = Get-Command aws -ErrorAction SilentlyContinue
if ($null -ne $onPath) {
    $aws = $onPath.Source
} else {
    foreach ($candidate in @(
        "$env:ProgramFiles\Amazon\AWSCLIV2\aws.exe",
        "${env:ProgramFiles(x86)}\Amazon\AWSCLIV2\aws.exe",
        "$env:LOCALAPPDATA\Programs\Amazon\AWSCLIV2\aws.exe"
    )) {
        if (Test-Path $candidate) { $aws = $candidate; break }
    }
}
if ($null -eq $aws) {
    throw "Could not find aws.exe. Install the AWS CLI v2, or add it to PATH."
}

$env:AWS_PROFILE = $AwsProfile
$env:AWS_DEFAULT_REGION = $Region

# Every line below this is a write, so the account is checked first. A profile
# that silently falls back to [default] does not fail — it succeeds in
# somebody else's account, which is the worst available outcome.
$caller = & $aws sts get-caller-identity --query Account --output text
if ($LASTEXITCODE -ne 0) {
    throw "aws sts get-caller-identity failed for profile '$AwsProfile'."
}
if ($caller.Trim() -ne $Account) {
    throw "Refusing to run: profile '$AwsProfile' is account $caller, not $Account."
}

Write-Host "Writing to $Prefix/* in $Region as profile '$AwsProfile'. Nothing is echoed."

function Set-Secret {
    param(
        [Parameter(Mandatory)] [string] $Name,
        [Parameter(Mandatory)] [string] $Note,
        # For a value that is a file on disk — the Firebase JSON — offer the
        # path first. Read-Host reads one line, so a multi-line paste would be
        # taken as answers to this prompt and the next twelve.
        [switch] $OfferFile
    )

    Write-Host ''
    Write-Host $Name -ForegroundColor Cyan
    Write-Host "  $Note"

    $plain = $null

    if ($OfferFile) {
        $path = Read-Host '  path to the file (or enter to paste the value instead)'
        if ($path) {
            $path = $path.Trim('"').Trim("'")
            if (-not (Test-Path $path)) {
                Write-Host "  no file at that path; skipped" -ForegroundColor Yellow
                return
            }
            $plain = [IO.File]::ReadAllText($path)
        }
    }

    if ($null -eq $plain) {
        $secure = Read-Host '  value (hidden, enter to skip)' -AsSecureString
        if ($secure.Length -eq 0) {
            Write-Host '  skipped'
            return
        }
        $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        try {
            $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
        } finally {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        }
    }

    if ([string]::IsNullOrWhiteSpace($plain)) {
        Write-Host '  empty; skipped'
        return
    }

    $payload = [ordered]@{
        Name      = "$Prefix/$Name"
        Value     = $plain
        Type      = 'SecureString'
        Overwrite = $true
    }
    $json = $payload | ConvertTo-Json -Compress -Depth 5

    # No BOM. The CLI reads file:// as bytes and a BOM makes it invalid JSON,
    # which is an error about syntax on a file nobody wrote by hand.
    $tmp = [IO.Path]::GetTempFileName()
    try {
        [IO.File]::WriteAllText($tmp, $json, (New-Object Text.UTF8Encoding($false)))
        & $aws ssm put-parameter --cli-input-json "file://$tmp" | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "put-parameter failed for $Name"
        }
        # The length only. Enough to catch a paste that lost half a JSON blob
        # or picked up a trailing newline, and not enough to be worth hiding.
        Write-Host "  stored, $($plain.Length) characters" -ForegroundColor Green
    } finally {
        # Overwritten before deletion, because a deleted file on NTFS is
        # recoverable and this one held a signing key.
        if (Test-Path $tmp) {
            [IO.File]::WriteAllText($tmp, (' ' * $json.Length), (New-Object Text.UTF8Encoding($false)))
            Remove-Item $tmp -Force
        }
        $plain = $null
    }
}

Set-Secret TOKTOK_JWT_SECRET `
    'From the Render dashboard, toktok-api -> Environment. Render generated it, so it is nowhere in git. A different value here logs out all 21 accounts.'

Set-Secret TOKTOK_DATABASE_URL `
    'The Neon URL, unchanged. postgresql+asyncpg://... Use the NON-pooler host: prepared statements and PgBouncer do not mix (see db/session.py).'

Set-Secret TOKTOK_REDIS_URL `
    'The new Redis. redis://default:PASSWORD@host:port for Redis Cloud; rediss:// (two s) if the endpoint is TLS.'

Set-Secret TOKTOK_S3_ENDPOINT_URL 'The Neon bucket endpoint, unchanged.'
Set-Secret TOKTOK_S3_PUBLIC_URL   'The Neon bucket public URL, unchanged.'
Set-Secret TOKTOK_S3_ACCESS_KEY   'Unchanged.'
Set-Secret TOKTOK_S3_SECRET_KEY   'Unchanged.'

Set-Secret TOKTOK_FIREBASE_CREDENTIALS `
    'The service-account JSON. Give the path to the .json file if you have it; a multi-line paste would be read as thirteen separate answers.' `
    -OfferFile

Set-Secret TOKTOK_GOOGLE_API_KEY 'Gemini. Unchanged.'
Set-Secret TOKTOK_SARVAM_API_KEY 'ASR and TTS. Unchanged.'
Set-Secret TOKTOK_RESEND_API_KEY 'Mail. Unchanged.'
Set-Secret TOKTOK_MAIL_FROM      'The from address. Unchanged.'

Write-Host ''
Write-Host "What is in $Prefix now:"
& $aws ssm describe-parameters `
    --parameter-filters "Key=Name,Option=BeginsWith,Values=$Prefix" `
    --query 'Parameters[].{Name:Name,Type:Type,Modified:LastModifiedDate}' `
    --output table

Write-Host ''
Write-Host 'Values are never printed by this script or by the task definition.'
Write-Host "To check one by hand:  aws ssm get-parameter --name $Prefix/NAME --with-decryption"
