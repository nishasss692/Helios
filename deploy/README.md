# HELIOS AWS SAM Deployment Guide (Windows PowerShell)

## Architecture Summary
- **Compute:** AWS Lambda container image (`deploy/Dockerfile`, `public.ecr.aws/lambda/python:3.11` with `numpy`, `scipy`, `pandas`, `skyfield`, `de440s.bsp`, `mangum`, `boto3`).
- **API:** API Gateway HTTP API (`AWS::Serverless::HttpApi`) -> `HeliosApiFunction`.
- **Persistence:** 8 DynamoDB tables (one per entity, **1 RCU / 1 WCU** each; single GSI `by_plan_id` on `helios_tool_call` at 1 RCU / 1 WCU; **9 RCU / 9 WCU total**). Audit tables (`helios_tool_call`, `helios_plan_status_event`, `helios_approval`) are write-once (`ConditionExpression: attribute_not_exists(...)`) and the IAM `Deny` on `dynamodb:UpdateItem`, `dynamodb:DeleteItem`, and `dynamodb:DeleteTable` is scoped **only to `HeliosApiFunction`'s execution role**, so CloudFormation deploy and teardown (`sam delete`) still work.
- **Storage & Secrets:** S3 bucket (`HeliosArtifactsBucket`) for ensembles/snapshots + SSM Parameter (`/helios/approver_token`) for `HELIOS_APPROVER_TOKEN`.
- **Observability & Cost Guard:** CloudWatch Logs retention **7 days** + AWS Budget alarm (`$5` USD/month default).
- **2024 Isolation Guard:** `deploy/Dockerfile` copies only `data/snapshots/train/` and `data/snapshots/day1/` and runs `python deploy/check_no_2024.py data/snapshots` during image build, failing if any 2024 data is present.

---

## Prerequisites (Windows PowerShell)
- AWS CLI v2 (`aws configure`)
- AWS SAM CLI (`sam --version`)
- Docker Desktop running

---

## Step-by-Step Deploy (Windows PowerShell)

```powershell
# 1. Pre-flight check: verify no 2024 data in train/day1 before building
python deploy/check_no_2024.py data/snapshots/train
python deploy/check_no_2024.py data/snapshots/day1

# 2. Build container image & SAM artifacts
sam build --template-file deploy/template.yaml

# 3. Deploy (set your approver token and budget alert email)
sam deploy `
  --template-file .aws-sam/build/template.yaml `
  --stack-name helios-api `
  --capabilities CAPABILITY_IAM `
  --resolve-s3 `
  --resolve-image-repos `
  --parameter-overrides `
    ApproverTokenValue="REPLACE_WITH_STRONG_TOKEN" `
    BudgetAlertEmail="you@example.com" `
    BudgetLimitUsd=5

# 4. Verify /health
$ApiUrl = aws cloudformation describe-stacks --stack-name helios-api --query "Stacks[0].Outputs[?OutputKey=='ApiUrl'].OutputValue" --output text
Invoke-RestMethod "$ApiUrl/health"
```

---

## Teardown (Windows PowerShell)

```powershell
# 1. Empty the S3 artifacts bucket (required before stack deletion)
$Bucket = aws cloudformation describe-stacks --stack-name helios-api --query "Stacks[0].Outputs[?OutputKey=='ArtifactsBucket'].OutputValue" --output text
aws s3 rm "s3://$Bucket" --recursive

# 2. Delete the SAM stack (removes Lambda, HTTP API, DynamoDB tables, SSM param, LogGroup, Budget)
sam delete --stack-name helios-api --no-prompts
```

---

## Estimated AWS Free-Tier Usage
- **DynamoDB:** 8 tables + 1 GSI = **9 RCU + 9 WCU total** provisioned (`1 RCU / 1 WCU` each). AWS Free Tier includes **25 RCU + 25 WCU** permanently free, so DynamoDB stays \$0/month under normal free-tier limits.
- **Lambda:** 1M free requests + 400,000 GB-seconds/month free.
- **HTTP API:** 1M requests/month free (first 12 months).
- **CloudWatch Logs:** 5 GB ingestion/month free; 7-day retention bounds storage.
- **S3:** 5 GB standard storage free (first 12 months).

---

## Cost-Safety Checklist
- [ ] Set `BudgetAlertEmail` to a monitored inbox and `BudgetLimitUsd=5`.
- [ ] Confirm CloudWatch `RetentionInDays: 7` on `HeliosApiLogGroup`.
- [ ] Confirm DynamoDB tables use `1 RCU / 1 WCU` (`9 RCU / 9 WCU` total <= 25 free-tier limit, no auto-scaling spikes).
- [ ] Run `sam delete --stack-name helios-api --no-prompts` (after emptying S3) when done testing.
- [ ] Never package `data/snapshots/full/` or `data/raw/` into the container image (`check_no_2024.py` enforces this).
