variable "name" {
  type    = string
  default = "portfolio-tracker"
}

variable "region" {
  type    = string
  default = "ap-southeast-1"
}

variable "aws_profile" {
  type    = string
  default = "pt"
}

variable "github_repo" {
  description = "owner/repo allowed to deploy via GitHub Actions OIDC"
  type        = string
  default     = "kuehlapis/portfolio-tracker"
}

variable "domain_name" {
  description = "e.g. pt.example.com. Empty = HTTP only on the load balancer's AWS hostname (not safe for real users)."
  type        = string
  default     = ""
}

variable "image_tag" {
  description = "Image tag for the first deploy; CI deploys new tags after that."
  type        = string
  default     = "latest"
}
