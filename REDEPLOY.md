# Redeploy notes

- Stack name: `partyrock-app`
- Region: `ap-southeast-5` (Malaysia)
- AWS profile: `sandbox` (account 472185123476 at the time of this deploy)
- Model: `global.anthropic.claude-haiku-4-5-20251001-v1:0`

To redeploy in a new sandbox, paste Prompt 2 again.

## Commands that were run

Sign-in (the `sandbox` profile in `~/.aws/config` uses SSO):

```powershell
aws sso login --profile sandbox
aws sts get-caller-identity --profile sandbox
```

Model check:

```powershell
aws bedrock-runtime converse --model-id global.anthropic.claude-haiku-4-5-20251001-v1:0 --messages file://msg.json --inference-config maxTokens=20 --profile sandbox --region ap-southeast-5
```

`msg.json` contains `[{"role":"user","content":[{"text":"hi"}]}]`.

Validate and deploy (no `sam build`, because the functions have no extra packages):

```powershell
sam validate --lint --template infra/template.yaml --profile sandbox --region ap-southeast-5
sam deploy --template-file infra/template.yaml --stack-name partyrock-app --resolve-s3 --capabilities CAPABILITY_IAM --region ap-southeast-5 --profile sandbox --no-confirm-changeset --no-fail-on-empty-changeset
```

Website (stack outputs feed these values; the API key is written straight into `frontend/config.js` and never printed):

```powershell
aws cloudformation describe-stacks --stack-name partyrock-app --query "Stacks[0].Outputs" --profile sandbox --region ap-southeast-5
aws apigateway get-api-key --api-key <ApiKeyId> --include-value --query value --output text --profile sandbox --region ap-southeast-5
aws s3 sync frontend/ s3://<FrontendBucketName>/ --delete --cache-control no-cache --profile sandbox --region ap-southeast-5
aws cloudfront create-invalidation --distribution-id <DistributionId> --paths "/*" --profile sandbox --region ap-southeast-5
```

Tests:

```powershell
curl.exe -s -w "%{http_code}" -X POST "<ApiUrl>issue-category" -H "Content-Type: application/json" -H "x-api-key: <key>" --data-binary "@testbody.json"
curl.exe -s -w "%{http_code}" -X POST "<ApiUrl>issue-category" -H "Content-Type: application/json" --data-binary "@testbody.json"   # expect 403
curl.exe -s -o NUL -w "%{http_code}" "<FrontendUrl>/"
```

## Values from this deploy

| Output | Value |
|---|---|
| FrontendUrl | https://d1f9qq3seg3ku7.cloudfront.net |
| ApiUrl | https://fke3o555tb.execute-api.ap-southeast-5.amazonaws.com/prod/ |
| FrontendBucketName | partyrock-app-frontendbucket-crrpnrboaotr |
| DistributionId | E13ZFLMWZ1BJG0 |
| ApiKeyId | sby43fptuh |

These change in a new sandbox. Read them again from the stack outputs.
