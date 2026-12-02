# IAM lab (run from `infra/iam-lab`)

## 0. Apply
```
terraform init
terraform plan -var alert_email=you@example.com     # read it: 3 to add
terraform apply -var alert_email=you@example.com
```

## 1. Use the role (STS)
```
aws sts assume-role --role-arn <reader_role_arn> --role-session-name test --profile pt
```
Copy the three values into env vars (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`), then:
- `aws iam list-roles` → works
- `aws iam create-user --user-name x` → AccessDenied. **That is least privilege.**

Clear the env vars afterwards.

## 2. Drift
In the console, IAM → Roles → iam-lab-reader → add a tag. Run `terraform plan`.
**Question:** what does plan want to do, and why?

## 3. Import
Create a user `lab-imported` in the console. Add this, then run `plan` and `apply`:
```hcl
import {
  to = aws_iam_user.imported
  id = "lab-imported"
}
resource "aws_iam_user" "imported" {
  name = "lab-imported"
}
```
**Question:** why does plan say "1 to import" and not "1 to add"?

## 4. Rename without destroying
Rename `aws_iam_role.reader` to `aws_iam_role.read_only` (in both places it's referenced). Run `plan` and see "destroy and create". Now add:
```hcl
moved {
  from = aws_iam_role.reader
  to   = aws_iam_role.read_only
}
```
Run `plan` again. **Question:** what changed?

## 5. Clean up
`terraform destroy -var alert_email=you@example.com`
