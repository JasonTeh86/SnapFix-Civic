# SnapFix Civic: project rules

These rules apply to every chat in this workspace.

- Use AWS profile `sandbox` and region `ap-southeast-5` (Malaysia) on every `aws` and `sam` command (`--profile sandbox --region ap-southeast-5`).
- Never create IAM users or access keys. Never print, store or ask for secrets. Never `git push` without asking.
- Never delete anything outside this project's own CloudFormation stack.
- Keep all infrastructure in `infra/template.yaml` (infrastructure as code), not created by hand in the console.
