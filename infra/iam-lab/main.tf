# IAM-only lab: everything here is allowed on the AWS Free plan and costs $0.
terraform {
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.0" }
  }
}

provider "aws" {
  region  = "ap-southeast-1"
  profile = "pt"
  default_tags { tags = { Project = "iam-lab" } }
}

variable "alert_email" {
  type        = string
  description = "Where the budget alarm emails go"
}

data "aws_caller_identity" "me" {}

# 1. Budget alarm: emails you when actual spend passes $1 in a month.
resource "aws_budgets_budget" "monthly" {
  name         = "iam-lab-monthly"
  budget_type  = "COST"
  limit_amount = "1"
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.alert_email]
  }
}

# 2. A role only your own account can assume, and only to read IAM.
resource "aws_iam_role" "reader" {
  name = "iam-lab-reader"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { AWS = "arn:aws:iam::${data.aws_caller_identity.me.account_id}:root" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "reader" {
  name = "read-iam-only"
  role = aws_iam_role.reader.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["iam:Get*", "iam:List*"]
      Resource = "*"
    }]
  })
}

output "reader_role_arn" {
  value = aws_iam_role.reader.arn
}
