terraform {
  required_version = ">= 1.9"
  required_providers {
    aws    = { source = "hashicorp/aws", version = "~> 6.0" }
    random = { source = "hashicorp/random", version = "~> 3.6" }
  }
  # shortcut: state is a local file (gitignored); move to an S3 backend once more than one person or CI runs terraform.
}

provider "aws" {
  region  = var.region
  profile = var.aws_profile
  default_tags {
    tags = { Project = var.name, ManagedBy = "terraform" } # every resource is findable and attributable on the bill
  }
}

data "aws_availability_zones" "available" { state = "available" }

locals {
  azs       = slice(data.aws_availability_zones.available.names, 0, 2) # RDS and the ALB both require 2 AZs
  use_https = var.domain_name != ""
}
